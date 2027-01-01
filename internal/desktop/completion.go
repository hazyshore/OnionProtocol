package desktop

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type CompletionCard struct {
	Path string `json:"path"`
	Name string `json:"name"`
	Game string `json:"game"`
	Kind string `json:"kind"`
}
type CompletionQueue struct {
	Cards    []CompletionCard `json:"cards"`
	Warnings []string         `json:"warnings"`
}
type CompletionIndexState struct {
	Ready      bool    `json:"ready"`
	Count      int     `json:"count"`
	Updated    float64 `json:"updated"`
	Configured bool    `json:"configured"`
	CloudReady bool    `json:"cloudReady"`
}
type CompletionRow struct {
	ID                string                `json:"id"`
	Card              string                `json:"card"`
	CardPath          string                `json:"cardPath"`
	Game              string                `json:"game"`
	GUID              string                `json:"guid"`
	ResolvedGUID      string                `json:"resolvedGUID,omitempty"`
	Category          string                `json:"category,omitempty"`
	Slot              string                `json:"slot,omitempty"`
	LocalSlot         string                `json:"localSlot,omitempty"`
	Property          string                `json:"property,omitempty"`
	Source            string                `json:"source,omitempty"`
	TargetFolder      string                `json:"targetFolder,omitempty"`
	Shader            string                `json:"shader,omitempty"`
	Materials         int                   `json:"materials,omitempty"`
	Samples           []string              `json:"samples,omitempty"`
	Diagnostic        string                `json:"diagnostic,omitempty"`
	ModPath           string                `json:"modPath,omitempty"`
	CopyDirectory     string                `json:"copyDirectory,omitempty"`
	DownloadDirectory string                `json:"downloadDirectory,omitempty"`
	Name              string                `json:"name"`
	Local             string                `json:"local"`
	Cloud             string                `json:"cloud"`
	CloudPending      bool                  `json:"cloudPending,omitempty"`
	Candidates        []CompletionCandidate `json:"candidates,omitempty"`
	candidate         *shareCatalogMod
	cloudCandidates   []completionCloudEntry
	kind              string
}
type CompletionReport struct {
	customRoot string                // Native folder selection for the current download preview only.
	ID         string                `json:"id"`
	Revision   int                   `json:"revision"`
	Total      int                   `json:"total"`
	Rows       []CompletionRow       `json:"rows"`
	Warnings   []string              `json:"warnings"`
	CloudCheck *CompletionCloudCheck `json:"cloudCheck,omitempty"`
}
type CompletionResult struct {
	Report       CompletionReport       `json:"report"`
	Count        int                    `json:"count"`
	Reused       int                    `json:"reused,omitempty"`
	Skipped      int                    `json:"skipped"`
	Warnings     []string               `json:"warnings"`
	CloudIssues  []CompletionCloudIssue `json:"cloudIssues,omitempty"`
	SavedFolders []string               `json:"savedFolders,omitempty"`
	Canceled     bool                   `json:"canceled,omitempty"`
}
type completionState struct {
	mu         sync.Mutex
	configMu   sync.Mutex
	report     CompletionReport
	cloudHTTP  *http.Client
	downloads  []CompletionDownloadRecord
	view       *completionView
	selection  map[int]bool
	migrations completionMigrationCache
}

func (a *App) CompletionIndex() (CompletionIndexState, error) {
	ctx := context.Background()
	db, err := a.repository.connection()
	if err != nil {
		return CompletionIndexState{}, err
	}
	sources, err := a.repository.sources(ctx, db)
	if err != nil {
		return CompletionIndexState{}, err
	}
	cloud := a.completionCloudConfig()
	out := CompletionIndexState{CloudReady: cloud.Enabled && cloud.Endpoint != ""}
	for _, source := range sources {
		if st, err := os.Stat(source.Root); err != nil || !st.IsDir() {
			continue
		}
		out.Configured = true
		var count int
		var updated float64
		err = db.QueryRowContext(ctx, "SELECT total_valid,updated_at FROM zipmod_global_sources WHERE source_key=? AND source_root_key=?", source.Key, normalizedModKey(source.Root)).Scan(&count, &updated)
		if errors.Is(err, sql.ErrNoRows) {
			continue
		}
		if err != nil {
			return CompletionIndexState{}, err
		}
		out.Count += count
		out.Updated = max(out.Updated, updated)
	}
	out.Ready = out.Count > 0
	return out, nil
}

func (a *App) CompletionChooseCards() ([]string, error) {
	<-a.ready
	return a.openMultipleFilesDialog(runtime.OpenDialogOptions{Title: "添加卡片", Filters: []runtime.FileFilter{{DisplayName: "恋活卡片", Pattern: "*.png"}}})
}
func (a *App) CompletionChooseFolder() (string, error) {
	<-a.ready
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "添加卡片文件夹"})
}
func (a *App) CompletionChooseDownloadFolder(id string) (string, error) {
	<-a.ready
	path, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择文件夹"})
	if err != nil || path == "" {
		return "", err
	}
	return a.setCompletionDownloadFolder(id, path)
}

func (a *App) CompletionChooseExport() (string, error) {
	<-a.ready
	return a.saveFileDialog(runtime.SaveDialogOptions{Title: "导出仍缺失清单", DefaultFilename: "missing_mod_guid_list.json", Filters: []runtime.FileFilter{{DisplayName: "JSON 清单", Pattern: "*.json"}}})
}

type CompletionCardSource struct {
	Key   string `json:"key"`
	Label string `json:"label"`
	Path  string `json:"path"`
}

func (a *App) CompletionCardSources() []CompletionCardSource {
	var sources []CompletionCardSource
	for _, game := range []string{"kk", "kks"} {
		for _, kind := range []struct{ key, label string }{{"female", "女性角色卡"}, {"male", "男性角色卡"}, {"coordinate", "服装卡"}, {"scene", "场景卡"}} {
			key := game + "_" + kind.key
			sources = append(sources, CompletionCardSource{key, strings.ToUpper(game) + " " + kind.label, a.repository.configuredPath(key)})
		}
	}
	return sources
}

func (a *App) CompletionChooseCardSource(key string) (string, error) {
	for _, source := range a.CompletionCardSources() {
		if source.Key != key {
			continue
		}
		<-a.ready
		path, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: a.uiTemplate("选择 {v0}目录", a.uiText(source.Label)), DefaultDirectory: source.Path})
		if err != nil || path == "" {
			return "", err
		}
		return path, a.repository.setConfiguredPath(key, path)
	}
	return "", errors.New("卡片目录无效")
}

func (a *App) CompletionQueuePaths(paths []string) (CompletionQueue, error) {
	return a.collectCompletionCards(paths, "", "")
}

// Browser cards have already been identified. Resolve only the selected IDs
// here. CompletionCheck reopens the actual files before checking dependencies.
func (a *App) CompletionBrowserCards(ids []string) ([]CompletionCard, error) {
	catalog, _ := a.library.browserCardSnapshot()
	out := make([]CompletionCard, 0, len(ids))
	for _, id := range ids {
		card, ok := catalog.cardByID(id)
		if !ok || card.Root == "" {
			return nil, errors.New("所选卡片已变化或尚未识别，请刷新卡片浏览器后重试")
		}
		path := cardBrowserFullPath(card)
		game := a.completionGame(&cardMetadata{Game: card.Game}, path, "")
		out = append(out, CompletionCard{Path: path, Name: filepath.Base(path), Game: game, Kind: card.Kind})
	}
	return out, nil
}

func (a *App) CompletionGameQueue(game, kind string) (CompletionQueue, error) {
	if game != "kk" && game != "kks" {
		return CompletionQueue{}, errors.New("游戏类型无效")
	}
	var keys []string
	switch kind {
	case "character":
		keys = []string{game + "_female", game + "_male"}
	case "coordinate", "scene":
		keys = []string{game + "_" + kind}
	default:
		return CompletionQueue{}, errors.New("卡片类型无效")
	}
	var roots []string
	for _, key := range keys {
		path := a.repository.configuredPath(key)
		if info, err := os.Stat(path); err == nil && info.IsDir() {
			roots = append(roots, path)
		}
	}
	if len(roots) == 0 {
		return CompletionQueue{}, fmt.Errorf("未配置 %s 的%s目录", strings.ToUpper(game), shareCardCategory(kind))
	}
	return a.collectCompletionCards(roots, game, kind)
}

func (a *App) completionGame(meta *cardMetadata, path, hint string) string {
	if hint == "kk" || hint == "kks" {
		return hint
	}
	if meta.Game == "kk" || meta.Game == "kks" {
		return meta.Game
	}
	for _, game := range []string{"kks", "kk"} {
		for _, kind := range []string{"root", "mods", "female", "male", "coordinate", "scene"} {
			root := a.repository.configuredPath(game + "_" + kind)
			if root == "" {
				continue
			}
			if _, err := modRelative(root, path); err == nil {
				return game
			}
			if parent := filepath.Dir(root); (kind == "female" || kind == "male") && strings.EqualFold(filepath.Base(parent), "chara") {
				if _, err := modRelative(parent, path); err == nil {
					return game
				}
			}
		}
	}
	if a.repository.configuredPath("kk_mods") == "" && a.repository.configuredPath("kks_mods") != "" {
		return "kks"
	}
	return "kk"
}

func (a *App) collectCompletionCards(paths []string, game, kind string) (_ CompletionQueue, logErr error) {
	ctx, finish, err := a.repository.beginJob("Mod 缺失补全", "收集卡片", &logErr)
	if err != nil {
		return CompletionQueue{}, err
	}
	defer finish()
	out := CompletionQueue{Cards: []CompletionCard{}, Warnings: []string{}}
	seen := map[string]bool{}
	var done int
	add := func(file shareInputFile, explicit bool) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if !strings.EqualFold(filepath.Ext(file.rel), ".png") {
			return nil
		}
		path := file.path()
		key := normalizedModKey(path)
		if seen[key] {
			return nil
		}
		seen[key] = true
		done++
		if done%25 == 1 {
			a.repository.report("正在收集卡片", done, 0, filepath.Base(path))
		}
		meta, err := shareCardMeta(file)
		if err != nil || meta == nil {
			if explicit && len(out.Warnings) < 20 {
				out.Warnings = append(out.Warnings, filepath.Base(path)+" · 不是可识别的恋活卡片")
			}
			return nil
		}
		if kind != "" && meta.Kind != kind {
			return nil
		}
		out.Cards = append(out.Cards, CompletionCard{path, filepath.Base(path), a.completionGame(meta, path, game), meta.Kind})
		return nil
	}
	for _, raw := range paths {
		path, err := sharePath(raw)
		if err != nil {
			continue
		}
		stat, err := os.Stat(path)
		if err != nil {
			if len(out.Warnings) < 20 {
				out.Warnings = append(out.Warnings, filepath.Base(path)+" · 文件或目录不可访问")
			}
			continue
		}
		if stat.IsDir() {
			err = shareFiles(path, true, func(file shareInputFile) error { return add(file, false) })
		} else {
			var file shareInputFile
			file, err = shareSingleFile(path)
			if err == nil {
				err = add(file, true)
			}
		}
		if ctx.Err() != nil {
			return out, modErr("添加卡片", ctx.Err())
		}
		if err != nil && len(out.Warnings) < 20 {
			out.Warnings = append(out.Warnings, filepath.Base(path)+" · "+err.Error())
		}
	}
	return out, nil
}

func completionFileExists(path string) bool {
	_, err := completionStat(path)
	return err == nil
}

func completionStat(path string) (int64, error) {
	stat, err := os.Stat(path)
	if err != nil {
		return 0, err
	}
	if !stat.Mode().IsRegular() {
		return 0, errors.New("Mod 路径不是文件")
	}
	return stat.Size(), nil
}

func (a *App) CompletionCheck(cards []CompletionCard) (CompletionReport, error) {
	return a.checkCompletion(cards, true)
}

func (a *App) checkCompletion(cards []CompletionCard, publish bool) (_ CompletionReport, logErr error) {
	if len(cards) == 0 {
		return CompletionReport{}, errors.New("请先添加卡片")
	}
	ctx, finish, err := a.repository.beginJob("Mod 缺失补全", "检查卡片依赖", &logErr)
	if err != nil {
		return CompletionReport{}, err
	}
	defer finish()
	index, err := a.CompletionIndex()
	if err != nil {
		return CompletionReport{}, err
	}
	if !index.Ready {
		return CompletionReport{}, errors.New("请先建立全局 Mod 索引")
	}
	db, err := a.repository.connection()
	if err != nil {
		return CompletionReport{}, err
	}
	out := CompletionReport{ID: shareID(), Rows: []CompletionRow{}, Warnings: []string{}}
	results, err := a.parseCompletionCards(ctx, db, cards)
	if err != nil {
		return CompletionReport{}, err
	}
	parsed := results[:0]
	var newCache []completionCacheRecord
	hasShaders := false
	for _, item := range results {
		if item.warning != "" {
			out.Warnings = append(out.Warnings, item.warning)
		}
		if item.path == "" {
			continue
		}
		if item.fresh {
			newCache = append(newCache, item.completionCacheRecord)
		}
		parsed = append(parsed, item)
		out.Total += len(item.requirements) + len(item.shaders)
		hasShaders = hasShaders || len(item.shaders) > 0
	}
	clear(results[len(parsed):])
	if len(parsed) == 0 && len(out.Warnings) > 0 {
		return CompletionReport{}, fmt.Errorf("没有可检查的卡片：%s", out.Warnings[0])
	}
	if err := writeCompletionCache(ctx, db, newCache); err != nil && ctx.Err() == nil {
		out.Warnings = append(out.Warnings, "卡片缓存写入失败 · "+err.Error())
	}
	a.repository.report("正在查询共用索引", 0, 0, "")
	catalog, err := a.completionCatalog(ctx, hasShaders)
	if err != nil {
		return CompletionReport{}, modErr("查询共用索引", err)
	}
	repos := []string{"mod_repository", "mod_repository_2"}
	lists := map[string]map[completionListKey]bool{}
	gameShaders := map[string]map[string][]completionIndexedMod{}
	var repoShaders map[string][]completionIndexedMod
	if hasShaders {
		repoShaders = catalog.shaderProviders(repos...)
	}
	type resolution struct {
		mod                         *shareCatalogMod
		state, diagnostic, migrated string
	}
	// Local matching only depends on these fields. Cards can have different
	// local slots and properties for the same repository file.
	type lookup struct{ game, guid, category, slot, others string }
	resolutions := map[lookup]resolution{}
	// Initial destinations depend only on the game. File operations still
	// revalidate the current settings and paths when the user confirms.
	type destinations struct{ copyRoot, downloadRoot string }
	roots := map[string]destinations{}
	out.Rows = make([]CompletionRow, 0, out.Total)
	for i, card := range parsed {
		if err := ctx.Err(); err != nil {
			return CompletionReport{}, modErr("检查卡片", err)
		}
		a.repository.report("正在匹配卡片依赖", i, len(parsed), filepath.Base(card.path))
		game := card.game
		gameSource := game + "_mods"
		baseRow := CompletionRow{Card: filepath.Base(card.path), CardPath: card.path, Game: card.game, Cloud: "unchecked", TargetFolder: completionCharacterFolder, kind: card.kind}
		dest, known := roots[game]
		if !known {
			copyDest, _ := completionTarget(a.repository, game, false)
			downloadDest, _ := completionDownloadDestination(a.repository, baseRow)
			dest = destinations{copyDest.Root, downloadDest.Root}
			roots[game] = dest
		}
		baseRow.DownloadDirectory = dest.downloadRoot
		for _, guid := range slices.Sorted(maps.Keys(card.requirements)) {
			req := card.requirements[guid]
			key := lookup{game: game, guid: guid, category: req.Category, slot: req.Slot}
			if len(req.OtherSlots) > 0 && catalog.hasMigration(guid, gameSource, repos) {
				key.others = rawModJSON(req.OtherSlots)
			}
			resolved, cached := resolutions[key]
			if !cached {
				hits := catalog.lookup(req, game)
				if i := slices.IndexFunc(hits.installed, func(m completionIndexedMod) bool { return m.Enabled }); i >= 0 {
					resolved = resolution{mod: &hits.installed[i].shareCatalogMod, state: "installed", diagnostic: "游戏目录 GUID 命中"}
				} else {
					mod, state, diagnostic := completionResolveRepository(hits.resolved, hits.repository, lists)
					resolved = resolution{mod: &mod.shareCatalogMod, state: state, diagnostic: diagnostic}
				}
				if mapped := resolved.mod.Primary; mapped != "" && mapped != guid && !slices.Contains(shareGUIDCandidates(guid), mapped) {
					resolved.migrated = mapped
					resolved.diagnostic = completionMigrationNote(req, mapped) + " · " + resolved.diagnostic
				}
				resolutions[key] = resolved
			}
			row := baseRow
			row.ID = fmt.Sprintf("%d", len(out.Rows)+1)
			row.GUID, row.Category, row.Slot, row.LocalSlot, row.Property, row.Source = guid, req.Category, req.Slot, req.LocalSlot, req.Property, req.Source
			if req.Source == "scene_modid" {
				row.TargetFolder = completionSceneFolder
			}
			row.Local, row.Name, row.Diagnostic, row.ModPath, row.candidate = resolved.state, resolved.mod.Name, resolved.diagnostic, resolved.mod.Path, resolved.mod
			row.ResolvedGUID = resolved.migrated
			if row.copyable() && dest.copyRoot != "" {
				row.CopyDirectory = filepath.Join(dest.copyRoot, completionCopyRelative(row.TargetFolder, row.candidate.Author))
			}
			out.Rows = append(out.Rows, row)
		}
		if len(card.shaders) > 0 && gameShaders[gameSource] == nil {
			gameShaders[gameSource] = catalog.shaderProviders(gameSource)
		}
		for _, key := range slices.Sorted(maps.Keys(card.shaders)) {
			shader := card.shaders[key]
			row := baseRow
			row.ID = fmt.Sprintf("%d", len(out.Rows)+1)
			row.Shader, row.Name, row.Materials, row.Samples, row.Source = shader.Name, shader.Name, shader.Count, shader.Samples, "materialeditor_shader"
			row.Local, row.Diagnostic = "shader_unmatched", "索引中未匹配到 Shader 提供者"
			if slices.Contains(completionBuiltinShaders, key) {
				row.Local, row.Diagnostic = "shader_builtin", "游戏内置 Shader"
			} else if mods := gameShaders[gameSource][key]; len(mods) > 0 {
				row.Local, row.Name, row.ModPath, row.Diagnostic = "shader_installed", mods[0].Name, mods[0].Path, "在游戏 Mods 中找到 Shader 提供者"
			} else if mods := repoShaders[key]; len(mods) > 0 {
				row.Local, row.Name, row.ModPath, row.Diagnostic, row.candidate = "shader_repository_available", mods[0].Name, mods[0].Path, "在外部仓库找到 Shader 提供者", &mods[0].shareCatalogMod
			}
			if row.copyable() && dest.copyRoot != "" {
				row.CopyDirectory = filepath.Join(dest.copyRoot, completionCopyRelative(row.TargetFolder, row.candidate.Author))
			}
			out.Rows = append(out.Rows, row)
		}
		parsed[i] = parsedCompletionCard{}
	}
	if !publish {
		return out, nil
	}
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	a.completion.report = out
	a.completion.view = nil
	a.completion.selection = nil
	return a.completion.report.publish(), nil
}

// Wails serializes the callback and then quotes it again for WebView2.
// Keep the full report in Go and only clone one batch per call.
const completionBatchSize = 1024

func (report *CompletionReport) batch(offset int) []CompletionRow {
	return slices.Clone(report.Rows[offset:min(offset+completionBatchSize, len(report.Rows))])
}

// Called under completion.mu after each operation that changes the results.
func (report *CompletionReport) publish() CompletionReport {
	report.Revision++
	report.Total = len(report.Rows)
	first := *report
	first.Rows = report.batch(0)
	first.Warnings = slices.Clone(report.Warnings)
	return first
}

func (a *App) CompletionReportPage(id string, revision, offset int) ([]CompletionRow, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return nil, err
	}
	if report.Revision != revision || offset < 0 || offset >= len(report.Rows) {
		return nil, errors.New("检查结果已变化，请重新检查卡片")
	}
	return report.batch(offset), nil
}
func (a *App) completionCurrentReport(id string) (*CompletionReport, error) {
	if id == "" || id != a.completion.report.ID {
		return nil, errors.New("检查结果已失效，请重新检查卡片")
	}
	return &a.completion.report, nil
}

func completionScope(ids []string, selected bool) func(string) bool {
	if !selected {
		return func(string) bool { return true }
	}
	included := make(map[string]struct{}, len(ids))
	for _, id := range ids {
		included[id] = struct{}{}
	}
	return func(id string) bool {
		_, ok := included[id]
		return ok
	}
}
func (a *App) CompletionExport(id, target string) (_ int, logErr error) {
	task := a.logs.start("Mod 缺失补全", "导出缺失 Mod 清单")
	defer task.finish(context.Background(), &logErr)
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return 0, err
	}
	var list []modMissingRecord
	seen := map[modMissingRecord]bool{}
	for _, row := range report.Rows {
		if row.GUID == "" || row.Local != "not_found" && row.Local != "guid_only" && row.Local != "version_mismatch" {
			continue
		}
		record := modMissingRecord{GUID: row.GUID, Game: strings.ToUpper(row.Game), Card: row.Card}
		if !seen[record] {
			seen[record] = true
			list = append(list, record)
		}
	}
	if len(list) == 0 {
		return 0, errors.New("没有仍缺失的 Mod 可导出")
	}
	write := func(f *os.File) error {
		encoder := json.NewEncoder(f)
		encoder.SetIndent("", "  ")
		return encoder.Encode(list)
	}
	if ext := filepath.Ext(target); !strings.EqualFold(ext, ".json") {
		err = shareWriteNew(strings.TrimSuffix(target, ext)+".json", write)
	} else {
		target, err = sharePath(target)
		if err == nil {
			err = writeCompletionExport(target, write)
		}
	}
	if err != nil {
		return 0, err
	}
	return len(list), nil
}

func writeCompletionExport(target string, write func(*os.File) error) error {
	tmp, err := os.CreateTemp(filepath.Dir(target), ".onion-completion-*.json")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	err = write(tmp)
	if err == nil {
		err = tmp.Sync()
	}
	if err = errors.Join(err, tmp.Close()); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), target)
}
func completionTarget(r *modRepository, game string, allowRepo bool) (ModSource, error) {
	games := []string{game}
	if game == "kk" && r.configuredPath("kk_mods") == "" {
		games = append(games, "kks")
	}
	for _, candidate := range games {
		key := candidate + "_mods"
		path := r.configuredPath(key)
		if stat, err := os.Stat(path); err == nil && stat.IsDir() {
			return ModSource{Key: key, Game: candidate, Root: path}, nil
		}
	}
	if allowRepo {
		for _, key := range []string{"mod_repository", "mod_repository_2"} {
			path := r.configuredPath(key)
			if stat, err := os.Stat(path); err == nil && stat.IsDir() {
				return ModSource{Key: key, Game: "repository", Root: path}, nil
			}
		}
	}
	return ModSource{}, fmt.Errorf("没有可用的 %s 游戏 Mods 目录", strings.ToUpper(game))
}
func completionManifestMatches(manifest modManifest, guid string) bool {
	for _, candidate := range shareGUIDCandidates(guid) {
		if manifest.GUID == candidate || slices.Contains(manifest.Aliases, candidate) {
			return true
		}
	}
	return false
}
func completionManifestHasShader(manifest modManifest, shader string) bool {
	return slices.ContainsFunc(manifest.Shaders, func(name string) bool { return strings.EqualFold(strings.TrimSpace(name), shader) })
}

func (row CompletionRow) copyable() bool {
	switch row.Local {
	case "available", "guid_only", "shader_repository_available", "downloaded_to_repository":
		return row.candidate != nil && row.candidate.Path != ""
	}
	return false
}

func (row CompletionRow) dependency() string {
	if row.Shader != "" {
		return row.Shader
	}
	return row.GUID
}

func (row CompletionRow) matches(manifest modManifest) bool {
	if row.Shader != "" {
		return completionManifestHasShader(manifest, row.Shader)
	}
	if row.ResolvedGUID != "" {
		return manifest.GUID == row.ResolvedGUID
	}
	return completionManifestMatches(manifest, row.GUID)
}

func (row *CompletionRow) copiedToGame(path string) {
	row.CloudPending = false
	if row.Shader != "" {
		row.Local = "shader_installed"
	} else {
		row.Local = "installed"
	}
	row.ModPath = path
	row.CopyDirectory = ""
}

func completionRegistered(r *modRepository, ctx context.Context, dest ModSource, file string, manifest modManifest) error {
	stat, err := os.Stat(file)
	if err != nil {
		return err
	}
	rel, err := modRelative(dest.Root, file)
	if err != nil {
		return err
	}
	ext := strings.ToLower(filepath.Ext(file))
	manifest.Path, manifest.Root, manifest.Relative, manifest.File, manifest.Size, manifest.Enabled = file, dest.Root, rel, filepath.Base(file), stat.Size(), ext == ".zipmod" || ext == ".zip"
	if manifest.Name == "" {
		manifest.Name = strings.TrimSuffix(manifest.File, filepath.Ext(manifest.File))
	}
	db, err := r.connection()
	if err != nil {
		return err
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	now := modTimestamp()
	var key string
	err = tx.QueryRowContext(ctx, "SELECT source_root_key FROM zipmod_global_sources WHERE source_key=?", dest.Key).Scan(&key)
	if errors.Is(err, sql.ErrNoRows) {
		key = normalizedModKey(dest.Root)
		label := map[string]string{"mod_repository": "Mod 仓库", "mod_repository_2": "Mod 仓库 2", "kk_mods": "KK Mods", "kks_mods": "KKS Mods"}[dest.Key]
		_, err = tx.ExecContext(ctx, `INSERT INTO zipmod_global_sources(source_key,source_label,game,source_root,source_root_key,updated_at) VALUES(?,?,?,?,?,?)`, dest.Key, label, dest.Game, dest.Root, key, now)
	}
	if err != nil {
		return err
	}
	if key != normalizedModKey(dest.Root) {
		return errors.New("目标目录设置已更改，请重新建立全局索引")
	}
	// The shared index has one winner per GUID. Replace a disabled or stale
	// winner after publishing an active file.
	for _, guid := range append([]string{manifest.GUID}, manifest.Aliases...) {
		var previous string
		var enabled bool
		err = tx.QueryRowContext(ctx, `SELECT path, enabled FROM zipmod_global_index WHERE source_key=? AND guid=?`, dest.Key, guid).Scan(&previous, &enabled)
		if errors.Is(err, sql.ErrNoRows) {
			continue
		}
		if err != nil {
			return err
		}
		if !enabled && manifest.Enabled || !completionFileExists(previous) {
			if _, err = tx.ExecContext(ctx, `DELETE FROM zipmod_global_index WHERE source_key=? AND guid=?`, dest.Key, guid); err != nil {
				return err
			}
		}
	}
	if err = insertMovedMod(tx, dest, manifest, now); err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO zipmod_cache(root,path,relative_path,mtime,size,ok,payload,updated_at) VALUES (?,?,?,?,?,1,?,?)
		ON CONFLICT(root,path) DO UPDATE SET relative_path=excluded.relative_path,mtime=excluded.mtime,size=excluded.size,ok=1,payload=excluded.payload,updated_at=excluded.updated_at`,
		normalizedModKey(dest.Root), normalizedModKey(file), rel, float64(stat.ModTime().UnixNano())/1e9, stat.Size(), rawModJSON(manifest), now)
	if err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `UPDATE zipmod_global_sources SET total_valid=(SELECT count(*) FROM zipmod_global_index WHERE source_key=?),
		updated_at=? WHERE source_key=?`, dest.Key, now, dest.Key)
	if err != nil {
		return err
	}
	return tx.Commit()
}

func completionCopyFile(ctx context.Context, row *CompletionRow, destination ModSource) (string, modManifest, error) {
	return completionCopyValidated(ctx, row, destination, nil)
}

// The card preview can impose extra checks on the very same open file
// that will be copied, before any destination directory is created.
func completionCopyValidated(ctx context.Context, row *CompletionRow, destination ModSource, validate func(os.FileInfo, modManifest) error) (string, modManifest, error) {
	f, err := modOpenIndexed(row.candidate.ModRow)
	if err != nil {
		return "", modManifest{}, err
	}
	defer f.Close()
	stat, err := f.Stat()
	if err != nil {
		return "", modManifest{}, err
	}
	m, err := inspectMod(f, stat.Size())
	if err != nil || !row.matches(m) {
		return "", m, errors.New("仓库文件已改变，请重新建立索引")
	}
	if validate != nil {
		if err := validate(stat, m); err != nil {
			return "", m, err
		}
	}
	relative := completionCopyRelative(row.TargetFolder, m.Author)
	if err = safeModDir(destination.Root, relative); err != nil {
		return "", m, err
	}
	target := filepath.Join(destination.Root, relative, filepath.Base(row.candidate.Path))
	if _, err = os.Lstat(target); err == nil {
		return target, m, os.ErrExist
	} else if !errors.Is(err, os.ErrNotExist) {
		return target, m, err
	}
	err = shareWriteNew(target, func(out *os.File) error {
		n, err := io.Copy(out, shareReader{ctx, f})
		if err == nil && n != stat.Size() {
			return errors.New("仓库文件大小已改变")
		}
		return errors.Join(err, ctx.Err())
	})
	return target, m, err
}

func completionCopyRelative(folder, author string) string {
	if folder == "" {
		folder = completionCharacterFolder
	}
	return filepath.Join(folder, cleanModName(author, "Unknown", 80))
}

func (a *App) CompletionCopy(id string, ids []string, selected bool) (_ CompletionResult, logErr error) {
	ctx, finish, err := a.repository.beginJob("Mod 缺失补全", "从本地复制缺失 Mod", &logErr)
	if err != nil {
		return CompletionResult{}, err
	}
	defer finish()
	if err = a.repository.gamesClosed(); err != nil {
		return CompletionResult{}, err
	}
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return CompletionResult{}, err
	}
	sources, err := a.ModRepositorySources()
	if err != nil {
		return CompletionResult{}, err
	}
	roots := map[string]string{}
	for _, source := range sources {
		roots[source.Key] = source.Root
	}
	out := CompletionResult{Warnings: []string{}}
	type copiedMod struct {
		Path     string
		Manifest modManifest
	}
	copied := map[string]copiedMod{}
	inScope := completionScope(ids, selected)
	for i := range report.Rows {
		row := &report.Rows[i]
		if !row.copyable() || !inScope(row.ID) {
			continue
		}
		if ctx.Err() != nil {
			out.Canceled = true
			break
		}
		if !sameModPath(roots[row.candidate.Source], row.candidate.Root) {
			out.Warnings = append(out.Warnings, row.dependency()+" · 仓库目录已更改，请重新检查")
			continue
		}
		dest, err := completionTarget(a.repository, row.Game, false)
		if err != nil {
			out.Warnings = append(out.Warnings, row.dependency()+" · "+err.Error())
			continue
		}
		key := dest.Key + "\x00" + row.TargetFolder + "\x00" + normalizedModKey(row.candidate.Path)
		if copy, ok := copied[key]; ok {
			if row.matches(copy.Manifest) {
				row.copiedToGame(copy.Path)
				out.Skipped++
			} else {
				out.Warnings = append(out.Warnings, row.dependency()+" · 仓库文件已改变，请重新建立索引")
			}
			continue
		}
		a.repository.report("正在复制到游戏 Mods", out.Count, 0, row.dependency())
		path, m, err := completionCopyFile(ctx, row, dest)
		if errors.Is(err, os.ErrExist) {
			out.Skipped++
			continue
		}
		if err != nil {
			out.Warnings = append(out.Warnings, row.dependency()+" · "+err.Error())
			continue
		}
		out.Count++
		copied[key] = copiedMod{path, m}
		row.copiedToGame(path)
		if err = completionRegistered(a.repository, context.Background(), dest, path, m); err != nil {
			out.Warnings = append(out.Warnings, filepath.Base(path)+" · "+err.Error())
		}
	}
	for i := range report.Rows {
		row := &report.Rows[i]
		if row.copyable() {
			if dest, err := completionTarget(a.repository, row.Game, false); err == nil {
				key := dest.Key + "\x00" + row.TargetFolder + "\x00" + normalizedModKey(row.candidate.Path)
				if copy, ok := copied[key]; ok && row.matches(copy.Manifest) {
					row.copiedToGame(copy.Path)
				}
			}
		}
	}
	out.Report = report.publish()
	return out, nil
}
