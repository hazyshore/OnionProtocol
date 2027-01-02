package desktop

import (
	"archive/zip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

type ShareImportOptions struct {
	Source   string `json:"source"`
	Target   string `json:"target"`
	GameMode bool   `json:"gameMode"`
	Cards    bool   `json:"cards"`
	Mods     bool   `json:"mods"`
}

type ShareEntry struct {
	Source            string   `json:"source"`
	Relative          string   `json:"relative_source"`
	Name              string   `json:"name"`
	Kind              string   `json:"kind"`
	Category          string   `json:"category"`
	Game              string   `json:"game"`
	Author            string   `json:"author"`
	Generation        string   `json:"generation"`
	PackageName       string   `json:"package_name,omitempty"`
	SourceGroup       string   `json:"source_group,omitempty"`
	Context           string   `json:"context,omitempty"`
	Target            string   `json:"target"`
	TargetExists      bool     `json:"target_exists,omitempty"`
	Bytes             int64    `json:"size_bytes"`
	Reason            string   `json:"reason"`
	Status            string   `json:"status"`
	Error             string   `json:"error"`
	SHA256            string   `json:"source_sha256,omitempty"`
	Timeline          bool     `json:"scene_timeline_present,omitempty"`
	TimelineClass     string   `json:"scene_timeline_classification,omitempty"`
	TimelineDuration  float64  `json:"scene_timeline_duration_seconds,omitempty"`
	TimelineKnown     bool     `json:"scene_timeline_duration_known,omitempty"`
	AutoMotion        bool     `json:"scene_auto_motion_present,omitempty"`
	AutoMotionSources []string `json:"scene_auto_motion_sources,omitempty"`
	file              shareInputFile
	dest              string
	relativeTarget    string
	gender            string
	normalize         bool
	pack              bool
	recycle           bool
	move              bool
	scene             shareSceneClass
	normalizedAs      string
}

type SharePlanView struct {
	ID       string                `json:"id"`
	Kind     string                `json:"kind"`
	Source   string                `json:"source"`
	Output   string                `json:"output"`
	Cards    int                   `json:"cards"`
	Mods     int                   `json:"mods"`
	Ready    int                   `json:"ready"`
	Review   int                   `json:"awaiting_review,omitempty"`
	Ignored  int                   `json:"ignored"`
	Entries  []ShareEntry          `json:"entries"`
	Total    int                   `json:"total,omitempty"`
	Warnings []string              `json:"warnings"`
	Move     bool                  `json:"move"`
	Restored *ShareOrganizeOptions `json:"restored_options,omitempty"`
}

type sharePlan struct {
	SharePlanView
	temp         string
	sourceStamp  fs.FileInfo
	importFolder bool
	options      ShareOrganizeOptions
	info         shareInfo
	ignored      []string
	records      string
	duplicates   cleanupDuplicates
}

func (a *App) putSharePlan(plan *sharePlan) SharePlanView {
	if a.share.plans == nil {
		a.share.plans = map[string]*sharePlan{}
	}
	for id, old := range a.share.plans {
		if old.Kind == plan.Kind {
			if old.temp != "" && old.temp != plan.temp {
				_ = os.RemoveAll(old.temp)
			}
			delete(a.share.plans, id)
		}
	}
	plan.ID = shareID()
	a.share.plans[plan.ID] = plan
	if plan.Kind != "import" {
		a.share.completedID, a.share.completed = "", nil
		for i := range plan.Entries {
			if status := plan.Entries[i].Status; status == "review" || status == "stale" {
				plan.Review++
			}
		}
		return plan.organizationView()
	}
	view := plan.SharePlanView
	view.Entries = slices.Clone(view.Entries)
	return view
}

func openShareImportRoot(ctx context.Context, source string) (root, temp string, err error) {
	info, err := os.Stat(source)
	if err != nil {
		return "", "", err
	}
	if info.IsDir() {
		return source, "", nil
	}
	if !strings.EqualFold(filepath.Ext(source), ".zip") {
		return "", "", errors.New("请选择 ZIP 分享包或分类文件夹")
	}
	reader, err := zip.OpenReader(source)
	if err != nil {
		return "", "", err
	}
	defer reader.Close()
	if len(reader.File) > 200000 {
		return "", "", errors.New("分享包文件数量过多")
	}
	temp, err = os.MkdirTemp("", "onion-share-import-*")
	if err != nil {
		return "", "", err
	}
	keep := false
	defer func(path string) {
		if !keep {
			_ = os.RemoveAll(path)
		}
	}(temp)
	seen := map[string]bool{}
	var total uint64
	for _, member := range reader.File {
		if err := ctx.Err(); err != nil {
			return "", "", err
		}
		if member.Flags&1 != 0 {
			return "", "", errors.New("暂不支持加密的 ZIP 分享包")
		}
		actual, ok := shareLocal(member.Name)
		if !ok {
			return "", "", fmt.Errorf("分享包包含无效路径：%s", member.Name)
		}
		if member.FileInfo().IsDir() {
			continue
		}
		if !member.Mode().IsRegular() {
			continue
		}
		key := strings.ToLower(actual)
		if seen[key] {
			return "", "", fmt.Errorf("分享包包含重名路径：%s", member.Name)
		}
		seen[key] = true
		ext := strings.ToLower(filepath.Ext(actual))
		if ext != ".png" && !shareModExtension(ext) && key != "onion_share_info.json" {
			continue
		}
		if member.UncompressedSize64 > 32<<30 || total > 128<<30-member.UncompressedSize64 {
			return "", "", errors.New("分享包展开后过大")
		}
		total += member.UncompressedSize64
		if err = os.MkdirAll(filepath.Join(temp, filepath.Dir(actual)), 0o700); err != nil {
			return "", "", err
		}
		in, e := member.Open()
		if e != nil {
			return "", "", e
		}
		out, e := os.OpenFile(filepath.Join(temp, actual), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
		if e != nil {
			in.Close()
			return "", "", e
		}
		n, e := io.Copy(out, io.LimitReader(shareReader{ctx, in}, int64(member.UncompressedSize64)+1))
		e = errors.Join(e, in.Close(), out.Close())
		if e != nil {
			return "", "", e
		}
		if uint64(n) != member.UncompressedSize64 {
			return "", "", errors.New("分享包成员长度不符")
		}
	}
	keep = true
	return temp, temp, nil
}

func shareModExtension(ext string) bool {
	switch ext {
	case ".zipmod", ".zip", ".zi_mod", ".zi_":
		return true
	}
	return false
}

var shareModDirectoryToken = regexp.MustCompile("(?:^|[ _()\\[\\]{}+\\-])mods?$")

func shareModCategory(path string) bool {
	for _, part := range cleanupParts(path) {
		part = strings.ToLower(strings.TrimSpace(part))
		switch part {
		case "mod", "mods", "zipmod", "zipmods", "kkmod", "kkmods", "kksmod", "kksmods", "共享mod", "共享mods", "通用mod", "通用mods":
			return true
		}
		if shareModDirectoryToken.MatchString(part) {
			return true
		}
	}
	return false
}

func shareInspectMod(file shareInputFile) (modManifest, error) {
	f, err := file.open()
	if err != nil {
		return modManifest{}, err
	}
	defer f.Close()
	return inspectMod(f, file.info.Size())
}

func shareImportedInfo(root string) map[string]shareCardInfo {
	raw, err := shareReadJSON(filepath.Join(root, "onion_share_info.json"), 16<<20)
	var data shareInfo
	if err != nil || json.Unmarshal(raw, &data) != nil {
		return nil
	}
	result := map[string]shareCardInfo{}
	for _, item := range data.Cards {
		if item.ArchivePath != "" {
			result[strings.ToLower(strings.ReplaceAll(item.ArchivePath, "\\", "/"))] = item
		}
		if item.Name != "" {
			result[strings.ToLower(item.Name)] = item
		}
	}
	return result
}

func newShareEntry(file shareInputFile) ShareEntry {
	return ShareEntry{Source: file.path(), Relative: filepath.ToSlash(file.rel), Name: filepath.Base(file.rel), Bytes: file.info.Size(), file: file, Status: "pending"}
}

func (a *App) SharePreviewImport(options ShareImportOptions) (_ SharePlanView, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ctx, done := a.share.begin("预览分享导入", &logErr)
	defer done()
	path, err := sharePath(options.Source)
	if err != nil {
		return SharePlanView{}, err
	}
	stamp, err := os.Stat(path)
	if err != nil {
		return SharePlanView{}, err
	}
	var root, temp string
	cached := false
	for _, old := range a.share.plans {
		if old.Kind == "import" && old.temp != "" && sameModPath(path, old.Source) && old.sourceStamp != nil &&
			os.SameFile(stamp, old.sourceStamp) && stamp.Size() == old.sourceStamp.Size() && stamp.ModTime().Equal(old.sourceStamp.ModTime()) {
			root, temp, cached = old.temp, old.temp, true
			break
		}
	}
	if !cached {
		root, temp, err = openShareImportRoot(ctx, path)
		if err != nil {
			return SharePlanView{}, err
		}
	}
	plan := &sharePlan{SharePlanView: SharePlanView{Kind: "import", Source: path, Entries: []ShareEntry{}, Warnings: []string{}}, temp: temp, importFolder: !options.GameMode, sourceStamp: stamp}
	keep := false
	defer func() {
		if !keep && !cached && temp != "" {
			_ = os.RemoveAll(temp)
		}
	}()
	if !options.GameMode && strings.TrimSpace(options.Target) != "" {
		plan.Output, err = sharePath(options.Target)
		if err != nil {
			return SharePlanView{}, err
		}
		if temp == "" {
			if err = shareSeparated(path, plan.Output); err != nil {
				return SharePlanView{}, err
			}
		}
	}
	cardInfo := shareImportedInfo(root)
	games := map[string]bool{}
	groupGames := map[string]string{}
	var mods []ShareEntry
	err = shareFiles(root, true, func(file shareInputFile) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		entry := newShareEntry(file)
		ext := strings.ToLower(filepath.Ext(file.rel))
		if ext == ".png" {
			meta, e := shareCardMeta(file)
			if e != nil || meta == nil {
				entry.Status, entry.Reason = "ignored", "不是可识别的恋活卡片"
				plan.Entries = append(plan.Entries, entry)
				return nil
			}
			metadata := cardInfo[strings.ToLower(entry.Relative)]
			if metadata.Game == "" {
				metadata = cardInfo[strings.ToLower(entry.Name)]
			}
			entry.Kind = meta.Kind
			entry.Category = shareCardCategory(meta.Kind)
			entry.Game = strings.ToLower(metadata.Game)
			if entry.Game != "kk" && entry.Game != "kks" {
				entry.Game = meta.Game
			}
			if entry.Game == "" {
				entry.Game = "kk"
			}
			games[entry.Game] = true
			parts := cleanupParts(file.rel)
			if len(parts) >= 3 && strings.EqualFold(parts[1], "card") {
				groupGames[strings.ToLower(parts[0])] = entry.Game
			}
			plan.Cards++
			if !options.Cards {
				entry.Status = "ignored"
			}
			entry.dest = plan.Output
			entry.relativeTarget = file.rel
			if options.GameMode {
				category := meta.Kind
				if category == "character" {
					category = metadata.Gender
					if category != "female" && category != "male" {
						category = shareGenderFromCard(file, meta)
					}
				}
				entry.dest = a.repository.configuredPath(entry.Game + "_" + category)
				entry.relativeTarget = entry.Name
			}
			addShareDestination(plan, entry)
		} else if shareModExtension(ext) {
			m, e := shareInspectMod(file)
			if e != nil && !shareModCategory(file.rel) {
				return nil
			}
			plan.Mods++
			entry.Kind, entry.Category, entry.Author = "mod", "Mod", m.Author
			entry.Game = shareGameHint(file.rel)
			mods = append(mods, entry)
		}
		return nil
	})
	if err != nil {
		return SharePlanView{}, err
	}
	for _, entry := range mods {
		if !options.Mods {
			entry.Status = "ignored"
		}
		entry.dest = plan.Output
		entry.relativeTarget = entry.file.rel
		if !options.GameMode {
			addShareDestination(plan, entry)
			continue
		}
		targets := shareImportModGames(entry, games, groupGames, a.repository)
		if len(targets) == 0 || !options.Mods {
			if options.Mods {
				entry.Status, entry.Reason = "unavailable", "无法确定 Mod 的游戏目标"
			}
			plan.Entries = append(plan.Entries, entry)
			continue
		}
		for _, game := range targets {
			next := entry
			next.Game = game
			next.dest = a.repository.configuredPath(game + "_mods")
			next.relativeTarget = entry.Name
			addShareDestination(plan, next)
		}
	}
	if err := markShareImportTargets(ctx, plan.Entries); err != nil {
		return SharePlanView{}, err
	}
	keep = true
	return a.putSharePlan(plan), nil
}

func markShareImportTargets(ctx context.Context, entries []ShareEntry) error {
	roots := make(map[string]*os.Root)
	defer func() {
		for _, root := range roots {
			if root != nil {
				_ = root.Close()
			}
		}
	}()
	for i := range entries {
		if err := ctx.Err(); err != nil {
			return err
		}
		item := &entries[i]
		if item.Status != "pending" || item.dest == "" {
			continue
		}
		target, valid := shareLocal(item.relativeTarget)
		if !valid {
			continue
		}
		root, checked := roots[item.dest]
		if !checked {
			root, _ = os.OpenRoot(item.dest)
			roots[item.dest] = root
		}
		if root != nil {
			_, err := root.Lstat(target)
			item.TargetExists = err == nil
		}
	}
	return nil
}

func shareImportModGames(item ShareEntry, games map[string]bool, groups map[string]string, repository *modRepository) []string {
	targets := map[string]bool{}
	for game := range games {
		if repository.configuredPath(game+"_mods") != "" {
			targets[game] = true
		}
	}
	if targets[item.Game] {
		return []string{item.Game}
	}
	parts := cleanupParts(item.Relative)
	first := strings.ToLower(parts[0])
	switch first {
	case "mods", "mod", "zipmods", "zipmod", "共享", "shared", "通用":
		return shareKeys(targets)
	}
	if len(parts) >= 3 {
		switch strings.ToLower(parts[1]) {
		case "mods", "mod", "zipmods", "zipmod":
			if game := groups[first]; targets[game] {
				return []string{game}
			}
			return nil
		}
	}
	return shareKeys(targets)
}
func addShareDestination(plan *sharePlan, item ShareEntry) {
	if item.Kind == "scene" {
		item.Timeline, item.TimelineClass = item.scene.timeline, item.scene.classification
		item.TimelineDuration, item.TimelineKnown = item.scene.duration, item.scene.durationKnown
		item.AutoMotion, item.AutoMotionSources = len(item.scene.sources) > 0, item.scene.sources
	}
	if item.dest != "" {
		item.Target = filepath.Join(item.dest, item.relativeTarget)
		if item.Status == "pending" {
			plan.Ready++
		}
	} else if item.Status == "pending" {
		if plan.Kind == "repository" {
			item.Target = item.relativeTarget
			plan.Ready++
		} else {
			item.Status = "unavailable"
			item.Reason = "请选择或配置目标目录"
		}
	}
	plan.Entries = append(plan.Entries, item)
}

func shareCardCategory(kind string) string {
	switch kind {
	case "scene":
		return "场景卡"
	case "coordinate":
		return "服装卡"
	default:
		return "角色卡"
	}
}

func shareIsCard(kind string) bool {
	return kind == "character" || kind == "coordinate" || kind == "scene"
}
func (a *App) ShareApplyPlan(id string) (logged ShareResult, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ctx, done := a.share.begin("执行分享导入或文件整理", &logErr)
	defer done()
	defer func() {
		if logged.Output != "" {
			a.logs.add("分享整理导入", "处理结果：复制 %d，跳过 %d，错误 %d · %s", logged.Copied, logged.Skipped, logged.Errors, logged.Output)
		}
	}()
	plan := a.share.plans[id]
	if plan == nil {
		return ShareResult{}, errors.New("预览已失效，请重新扫描")
	}
	if plan.Ready == 0 {
		return ShareResult{}, errors.New("没有可执行的项目")
	}
	if plan.Kind == "import" && !plan.importFolder {
		if err := a.repository.gamesClosed(); err != nil {
			return ShareResult{}, err
		}
	}
	if plan.Kind == "import" && plan.importFolder && plan.temp == "" && plan.Output != "" {
		if err := shareSeparated(plan.Source, plan.Output); err != nil {
			return ShareResult{}, err
		}
	}
	result := ShareResult{Output: plan.Output, Warnings: []string{}, Missing: []string{}, Ignored: plan.Ignored}
	if plan.Kind != "import" {
		if plan.Output == "" {
			return result, errors.New("请先选择输出文件夹")
		}
		if err := shareSeparated(plan.Source, plan.Output); err != nil {
			return result, err
		}
		if err := os.MkdirAll(plan.Output, 0o700); err != nil {
			return result, err
		}
	}
	movedParents := map[string]bool{}
	if plan.Kind == "cleanup" {
		if err := a.initShareCleanupRecords(plan); err != nil {
			return result, err
		}
		if plan.options.Strict {
			plan.duplicates = cleanupDuplicates{}
		}
		var err error
		result.Manifest, err = saveShareCleanupManifest(plan, result, "executing")
		if err != nil {
			return result, err
		}
	}
	var meter *shareMeter
	if plan.Kind != "import" {
		ctx, meter = a.share.trackPlan(ctx, plan)
	}
	current := 0
	for i := range plan.Entries {
		if ctx.Err() != nil {
			result.Cancelled = true
			break
		}
		item := &plan.Entries[i]
		if meter == nil && (i%16 == 0 || i+1 == len(plan.Entries)) {
			a.share.report("正在处理", i, len(plan.Entries), filepath.Base(item.Source))
		}
		if item.Status != "pending" {
			result.Skipped++
			if item.Status == "review" || item.Status == "stale" {
				result.Review++
			}
			continue
		}
		if meter != nil {
			current++
			meter.next(item, current, plan.Ready)
		}
		copied, moved, err := executeShareItem(ctx, item, plan)
		if err != nil {
			if errors.Is(err, context.Canceled) {
				result.Cancelled = true
				break
			}
			result.Errors++
			item.Status, item.Error = "error", err.Error()
			if copied {
				result.Copied++
			}
			if len(result.Warnings) < 40 {
				result.Warnings = append(result.Warnings, item.Name+" · "+err.Error())
			}
			continue
		}
		if moved {
			item.Status = "moved"
			result.Moved++
			if plan.Kind == "cleanup" {
				rememberCleanupParents(plan.Source, item.Source, movedParents)
			}
		}
		if copied {
			if item.normalizedAs != "" {
				result.Normalized++
				switch item.normalizedAs {
				case "packed":
					result.Packed++
				case "restructured":
					result.Restructured++
				case "standardized":
					result.Standardized++
				}
				if !moved {
					item.Status = "normalized"
				}
			} else {
				result.Copied++
				if !moved {
					item.Status = "copied"
				}
			}
			if item.Kind == "mod" || item.Kind == "mod_dir" {
				result.Mods++
			} else if item.Kind == "character" || item.Kind == "scene" || item.Kind == "coordinate" {
				result.Cards++
			}
		} else if !moved {
			item.Status = "skipped"
			result.Skipped++
		}
		if plan.duplicates != nil && (copied || moved) && !item.recycle {
			plan.duplicates.remember(item)
		}
		if result.Output == "" && (copied || moved) {
			result.Output = item.dest
		}
	}
	if ctx.Err() != nil {
		result.Cancelled = true
	}
	if plan.Kind == "cleanup" {
		pruneShareMovedDirectories(plan, movedParents, &result)
		var err error
		a.share.report("正在保存整理报告", current, plan.Ready, "")
		result.Report, err = saveShareCleanupReport(plan, result)
		if err != nil {
			return result, err
		}
		stage := "completed"
		if result.Cancelled {
			stage = "cancelled"
		}
		path, err := saveShareCleanupManifest(plan, result, stage)
		if err != nil {
			return result, err
		}
		result.Manifest = path
	}
	if plan.Kind == "repository" {
		if err := saveShareFolderInfo(plan); err != nil {
			return result, err
		}
	}
	if plan.temp != "" {
		_ = os.RemoveAll(plan.temp)
	}
	if plan.Kind != "import" {
		result.Entries = plan.organizationView().Entries
		// Only keep a read-only result for paging. The applied plan cannot run again.
		if len(plan.Entries) > organizationPageSize {
			a.share.completedID, a.share.completed = id, plan.Entries
		}
	}
	delete(a.share.plans, id)
	return result, nil
}

func executeShareItem(ctx context.Context, item *ShareEntry, plan *sharePlan) (copied, moved bool, err error) {
	if err = ctx.Err(); err != nil {
		return false, false, err
	}
	if item.recycle {
		f, err := item.file.open()
		if err != nil {
			return false, false, err
		}
		f.Close()
		if err = recycleModFile(item.Source); err != nil {
			return false, false, err
		}
		return false, true, nil
	}
	if item.Kind == "mod_dir" && !item.pack {
		return false, false, errors.New("需要启用「修复并打包 Mod」才能整理原始 Mod 目录")
	}
	target, ok := shareLocal(item.relativeTarget)
	if !ok {
		return false, false, errors.New("无效的目标相对路径")
	}
	if item.dest == "" {
		return false, false, errors.New("未配置目标目录")
	}
	if plan.Kind == "import" && !plan.importFolder {
		root, err := os.Stat(item.dest)
		if err != nil || !root.IsDir() {
			return false, false, errors.New("游戏目标目录不存在")
		}
		if sameModPath(item.Source, filepath.Join(item.dest, target)) {
			return false, false, nil
		}
	} else if err := os.MkdirAll(item.dest, 0o700); err != nil {
		return false, false, err
	}
	if err = safeModDir(item.dest, filepath.Dir(target)); err != nil {
		return false, false, err
	}
	destination := filepath.Join(item.dest, target)
	duplicate := ""
	if plan.duplicates != nil {
		duplicate, err = plan.duplicates.find(ctx, item)
		if err != nil {
			return false, false, err
		}
	}
	if duplicate != "" {
		destination = duplicate
		cleanupAppendReason(item, "duplicate_hash:"+destination)
	} else if item.normalize || item.pack {
		if !item.pack && item.SHA256 == "" {
			input, err := item.file.open()
			if err != nil {
				return false, false, err
			}
			hash, err := shareFileHash(shareStream(ctx, input, "hash", "", item.Bytes))
			input.Close()
			if err != nil {
				return false, false, err
			}
			item.SHA256 = fmt.Sprintf("%x", hash)
		}
		same := false
		if plan.options.Strict {
			if _, e := os.Lstat(destination); e == nil {
				_, e = verifyNormalizedShareMod(ctx, item, destination)
				same = e == nil
			}
		}
		if !same {
			destination, err = uniqueShareTarget(destination)
			if err != nil {
				return false, false, err
			}
			item.normalizedAs, err = writeNormalizedShareMod(ctx, item, destination)
			copied = err == nil
		}
	} else {
		strict := plan.Kind == "import" || plan.options.Strict
		var digest *string
		if plan.Kind == "cleanup" {
			digest = &item.SHA256
		}
		destination, copied, err = shareCopy(ctx, item.file, destination, plan.Kind, strict, digest)
	}
	if err != nil {
		return false, false, err
	}
	item.Target = destination
	if !item.move || ctx.Err() != nil {
		return copied, false, nil
	}
	if item.normalize || item.pack {
		tree, err := verifyNormalizedShareMod(ctx, item, destination)
		if ctx.Err() != nil {
			return copied, false, nil
		}
		if err != nil {
			return copied, false, err
		}
		if item.pack {
			item.SHA256, err = shareTreeDigest(ctx, tree)
			if ctx.Err() != nil {
				return copied, false, nil
			}
			if err != nil {
				return copied, false, err
			}
			if err = appendShareMoveJournal(plan, item); err != nil {
				return copied, false, err
			}
			if err = removeVerifiedShareTree(ctx, item, tree); err != nil {
				return copied, false, err
			}
			return copied, true, nil
		}
	} else {
		input, err := item.file.open()
		if err != nil {
			return copied, false, err
		}
		output, err := os.Open(destination)
		if err != nil {
			input.Close()
			return copied, false, err
		}
		a, e1 := shareFileHash(shareStream(ctx, input, "source", "", item.Bytes))
		b, e2 := shareFileHash(shareStream(ctx, output, "target", filepath.Base(destination), item.Bytes))
		input.Close()
		output.Close()
		if ctx.Err() != nil {
			return copied, false, nil
		}
		if err = errors.Join(e1, e2); err != nil {
			return copied, false, err
		}
		if a != b {
			if plan.Kind == "repository" && !copied && !plan.options.Strict {
				return copied, false, nil
			}
			return copied, false, errors.New("复制校验失败，已保留源文件")
		}
		item.SHA256 = fmt.Sprintf("%x", a)
	}
	root, err := os.OpenRoot(item.file.root)
	if err != nil {
		return copied, false, err
	}
	defer root.Close()
	if ctx.Err() != nil {
		return copied, false, nil
	}
	check, err := item.file.open()
	if err != nil {
		return copied, false, err
	}
	check.Close()
	if plan.Kind == "cleanup" {
		if err = appendShareMoveJournal(plan, item); err != nil {
			return copied, false, err
		}
	}
	if err = root.Remove(item.file.rel); err != nil {
		return copied, false, err
	}
	return copied, true, nil
}

func saveShareFolderInfo(plan *sharePlan) error {
	var info = shareInfo{Schema: "onion.share_info.v1", Created: time.Now().Format(time.RFC3339), Layout: plan.options.Package.Layout}
	if info.Layout == "centralized" {
		info.Layout = "organized_categories"
	}
	for _, item := range plan.Entries {
		if item.Status != "copied" && item.Status != "moved" && item.Status != "skipped" {
			continue
		}
		if item.Kind != "character" && item.Kind != "coordinate" && item.Kind != "scene" {
			continue
		}
		rel, err := filepath.Rel(plan.Output, item.Target)
		if err != nil {
			continue
		}
		entry := shareCardInfo{Name: item.Name, ArchivePath: filepath.ToSlash(rel), Game: item.Game, Kind: item.Kind}
		if item.Kind == "character" {
			entry.Gender = item.Reason
		}
		info.Cards = append(info.Cards, entry)
	}
	output := filepath.Join(plan.Output, "onion_share_info.json")
	if _, err := os.Stat(output); errors.Is(err, fs.ErrNotExist) {
		if err = shareWriteNew(output, func(f *os.File) error { return json.NewEncoder(f).Encode(info) }); err != nil {
			return err
		}
	}
	readme := filepath.Join(plan.Output, "README.txt")
	if _, err := os.Stat(readme); errors.Is(err, fs.ErrNotExist) {
		return shareWriteNew(readme, func(f *os.File) error {
			_, err := fmt.Fprintf(f, "OnionProtocol 整理结果\n卡片 %d 张\nMod %d 个\n布局 %s\n%s\n", len(info.Cards), plan.Mods, info.Layout, strings.Join(plan.Warnings, "\n"))
			return err
		})
	}
	return nil
}
