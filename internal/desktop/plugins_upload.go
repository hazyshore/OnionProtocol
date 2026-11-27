package desktop

import (
	"archive/zip"
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
	"unicode"

	"github.com/google/uuid"
)

type PluginUploadItem struct {
	Name                   string   `json:"name"`
	File                   string   `json:"file"`
	Game                   string   `json:"game"`
	GUIDs                  []string `json:"guids"`
	Versions               []string `json:"versions"`
	Size                   int64    `json:"size"`
	artifact, sha, request string
	detected               map[string]any
}
type PluginUploadDraft struct {
	ID        string             `json:"id"`
	Game      string             `json:"game"`
	Directory string             `json:"directory"`
	Items     []PluginUploadItem `json:"items"`
	Ignored   []string           `json:"ignored"`
	temp      string
}
type PluginUploadResult struct {
	IDs      []string `json:"ids"`
	Skipped  int      `json:"skipped"`
	Warnings []string `json:"warnings"`
}

func (a *App) PluginSubmissionReady() (bool, error) {
	var status struct {
		Capabilities struct {
			Submissions bool `json:"submissions"`
		} `json:"capabilities"`
	}
	err := a.pluginAPI(context.Background(), a.pluginCloudConfig(), "GET", "device/status", nil, &status, true)
	return status.Capabilities.Submissions, err
}
func (a *App) PluginPrepareUpload(game, folder string) (_ PluginUploadDraft, logErr error) {
	ctx, end, err := a.repository.beginJob("插件管理器", "准备插件投稿", &logErr)
	if err != nil {
		return PluginUploadDraft{}, err
	}
	defer end()
	out := PluginUploadDraft{ID: shareID(), Game: game, Items: []PluginUploadItem{}, Ignored: []string{}}
	if game != "kk" && game != "kks" {
		return out, errors.New("请选择 KK 或 KKS")
	}
	dir, err := sharePath(folder)
	if err != nil {
		return out, err
	}
	st, err := os.Lstat(dir)
	if err != nil || !st.IsDir() || st.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
		return out, errors.New("请选择普通插件目录")
	}
	out.Directory = dir
	out.Game = a.pluginSubmissionSourceGame(dir, game)
	var files []string
	err = filepath.WalkDir(dir, func(file string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if d.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("上传来源包含链接")
		}
		if d.Type().IsRegular() && pluginDLL(d.Name()) {
			files = append(files, file)
			if len(files) > 2048 {
				return errors.New("上传目录超过插件文件数量限制")
			}
		}
		return nil
	})
	if err != nil {
		return out, err
	}
	records, err := a.pluginMetadata(ctx, dir, files)
	if err != nil {
		return out, err
	}
	temp, err := os.MkdirTemp("", "onion-plugin-upload-")
	if err != nil {
		return out, err
	}
	out.temp = temp
	ok := false
	defer func() {
		if !ok {
			_ = os.RemoveAll(temp)
		}
	}()
	seen := map[string]bool{}
	for i, p := range records {
		if ctx.Err() != nil {
			return out, ctx.Err()
		}
		if len(p.Declarations) == 0 || p.snapshot.Size > 256<<20 {
			out.Ignored = append(out.Ignored, p.File)
			continue
		}
		item, err := a.preparePluginUploadItem(ctx, p, pluginSubmissionRecordGame(p, out.Game), temp, i, len(records))
		if err != nil {
			if ctx.Err() != nil {
				return out, ctx.Err()
			}
			out.Ignored = append(out.Ignored, p.File+" · "+err.Error())
			continue
		}
		key := strings.ToLower(item.Game + "\x00" + strings.Join(item.GUIDs, "\x00") + "\x01" + strings.Join(item.Versions, "\x00"))
		if seen[key] {
			_ = os.Remove(item.artifact)
			out.Ignored = append(out.Ignored, p.File+" · 重复版本")
			continue
		}
		seen[key] = true
		out.Items = append(out.Items, item)
	}
	if len(out.Items) == 0 {
		return out, errors.New("目录中没有可提交的插件声明")
	}
	a.plugins.mu.Lock()
	old := a.plugins.draft
	a.plugins.draft = &out
	a.plugins.mu.Unlock()
	if old != nil {
		_ = os.RemoveAll(old.temp)
	}
	ok = true
	return out, nil
}

func (a *App) pluginSubmissionSourceGame(source, fallback string) string {
	source = upgradeLongPath(source)
	var games []string
	for _, game := range []string{"kk", "kks"} {
		for _, root := range []string{a.repository.configuredPath(game + "_root"), a.repository.configuredPath(game + "_bepinex")} {
			if !filepath.IsAbs(root) {
				continue
			}
			root = upgradeLongPath(root)
			if _, err := modRelative(root, source); err == nil || sameModPath(root, source) {
				games = append(games, game)
				break
			}
		}
	}
	if len(games) == 1 {
		return games[0]
	}
	return fallback
}

func pluginSubmissionRecordGame(record PluginRecord, fallback string) string {
	var games []string
	for _, entry := range record.Declarations {
		for _, alias := range entry.Processes {
			compact := strings.Map(func(r rune) rune {
				if unicode.IsLetter(r) || unicode.IsNumber(r) {
					return unicode.ToLower(r)
				}
				return -1
			}, alias)
			compact = strings.TrimSuffix(compact, "exe")
			if strings.HasPrefix(compact, "koikatsusunshine") || strings.HasPrefix(compact, "studioneov2") {
				pluginAddText(&games, "kks")
			}
			if slices.Contains([]string{"koikatu", "koikatuvr", "koikatsuparty", "koikatsupartyvr"}, compact) {
				pluginAddText(&games, "kk")
			}
		}
	}
	if len(games) == 1 {
		return games[0]
	}
	return fallback
}

func pluginMergeSubmissionDeclarations(values []PluginDeclaration) ([]PluginDeclaration, error) {
	var out []PluginDeclaration
	byGUID := map[string]int{}
	for _, d := range values {
		d.GUID, d.Name, d.Version = strings.TrimSpace(d.GUID), strings.TrimSpace(d.Name), strings.TrimSpace(d.Version)
		if d.GUID == "" || d.Version == "" {
			continue
		}
		key := strings.ToLower(d.GUID)
		i, ok := byGUID[key]
		if !ok {
			d.Dependencies = slices.Clone(d.Dependencies)
			d.Processes = slices.Clone(d.Processes)
			byGUID[key] = len(out)
			out = append(out, d)
			continue
		}
		prior := &out[i]
		if !strings.EqualFold(prior.Name, d.Name) || !strings.EqualFold(prior.Version, d.Version) {
			return nil, fmt.Errorf("同 GUID 的声明名称或版本不同：%s", d.GUID)
		}
		for _, dep := range d.Dependencies {
			if !slices.ContainsFunc(prior.Dependencies, func(existing PluginDependency) bool {
				return strings.EqualFold(strings.TrimSpace(existing.GUID), strings.TrimSpace(dep.GUID)) && strings.EqualFold(existing.Kind, dep.Kind) && strings.EqualFold(existing.Minimum, dep.Minimum)
			}) {
				prior.Dependencies = append(prior.Dependencies, dep)
			}
		}
		for _, process := range d.Processes {
			if !slices.ContainsFunc(prior.Processes, func(existing string) bool {
				return strings.EqualFold(strings.TrimSpace(existing), strings.TrimSpace(process))
			}) {
				prior.Processes = append(prior.Processes, process)
			}
		}
		prior.Website = upgradeFirst(prior.Website, d.Website)
	}
	return out, nil
}

func (a *App) preparePluginUploadItem(ctx context.Context, p PluginRecord, game, temp string, index, total int) (PluginUploadItem, error) {
	item := PluginUploadItem{Name: p.Name, File: p.File, Game: game, request: uuid.NewString()}
	section := "plugins"
	if p.Kind == "patcher" || strings.HasPrefix(strings.ToLower(p.Relative), "patchers/") {
		section = "patchers"
	}
	target := "BepInEx/" + section + "/" + p.File
	if _, err := pluginSignedRelative(target); err != nil {
		return item, err
	}
	merged, err := pluginMergeSubmissionDeclarations(p.Declarations)
	if err != nil {
		return item, err
	}
	if len(merged) == 0 {
		return item, errors.New("未识别到可提交的插件声明")
	}
	names, dependencies, processes := []string{}, []string{}, []string{}
	var declarations []map[string]any
	for _, d := range merged {
		pluginAddText(&item.GUIDs, d.GUID)
		pluginAddText(&item.Versions, d.Version)
		pluginAddText(&names, upgradeFirst(d.Name, p.Name))
		deps := []map[string]string{}
		for _, dep := range d.Dependencies {
			kind := strings.ToLower(strings.TrimSpace(dep.Kind))
			dep.GUID, dep.Minimum = strings.TrimSpace(dep.GUID), strings.TrimSpace(dep.Minimum)
			if dep.GUID == "" {
				continue
			}
			pluginAddText(&dependencies, kind+":"+dep.GUID+":"+dep.Minimum)
			deps = append(deps, map[string]string{"guid": dep.GUID, "kind": kind, "minimum_version": dep.Minimum})
		}
		for _, process := range d.Processes {
			pluginAddText(&processes, strings.ToLower(strings.TrimSpace(process)))
		}
		proc := d.Processes
		if proc == nil {
			proc = []string{}
		}
		declarations = append(declarations, map[string]any{"file": target, "guid": d.GUID, "name": upgradeFirst(d.Name, p.Name), "version": d.Version,
			"author": p.Author, "description": p.Description, "assembly_name": p.Assembly, "dependencies": deps, "processes": proc, "website": d.Website})
	}
	for _, list := range [][]string{item.GUIDs, item.Versions, names, dependencies, processes} {
		slices.SortFunc(list, func(x, y string) int { return strings.Compare(strings.ToLower(x), strings.ToLower(y)) })
	}
	item.detected = map[string]any{"names": names, "guids": item.GUIDs, "versions": item.Versions, "dependencies": dependencies, "processes": processes, "file_count": 1}
	role := "plugin"
	if section == "patchers" {
		role = "patcher"
	}
	manifest := map[string]any{"schema": 1, "kind": "onionprotocol_plugin_submission", "game": game, "source_kind": "dll", "original_name": p.File,
		"detected": item.detected, "declarations": declarations, "files": []map[string]any{
			{"path": target, "size": p.snapshot.Size, "sha256": p.snapshot.SHA, "role": role, "entrypoint": true},
		}}
	item.artifact = filepath.Join(temp, item.request+".zip")
	a.repository.report("正在准备插件审核包", index, total, p.File)
	err = shareZip(item.artifact, func(archive *zip.Writer) error {
		if err := shareZipFile(archive, "submission-manifest.json", strings.NewReader(rawModJSON(manifest))); err != nil {
			return err
		}
		f, err := os.Open(p.Path)
		if err != nil {
			return err
		}
		defer f.Close()
		if err = shareZipFile(archive, "payload/"+target, io.LimitReader(shareReader{ctx, f}, p.snapshot.Size+1)); err != nil {
			return err
		}
		actual, err := upgradeFileState(ctx, p.Path, true)
		if err != nil || actual != p.snapshot {
			return errors.New("插件文件在封装期间变化")
		}
		return nil
	})
	if err != nil {
		return item, err
	}
	state, err := upgradeFileState(ctx, item.artifact, true)
	if err != nil {
		return item, err
	}
	if state.Size > 50<<20 {
		_ = os.Remove(item.artifact)
		return item, errors.New("审核包超过 50 MiB")
	}
	item.sha, item.Size = state.SHA, state.Size
	return item, nil
}

func (a *App) PluginDiscardUpload(id string) {
	a.plugins.mu.Lock()
	draft := a.plugins.draft
	if draft != nil && draft.ID == id {
		a.plugins.draft = nil
	} else {
		draft = nil
	}
	a.plugins.mu.Unlock()
	if draft != nil {
		_ = os.RemoveAll(draft.temp)
	}
}
func (a *App) PluginUpload(id string, confirmed bool) (_ PluginUploadResult, logErr error) {
	out := PluginUploadResult{IDs: []string{}, Warnings: []string{}}
	if !confirmed {
		return out, errors.New("请先确认上传审核包")
	}
	ctx, end, err := a.repository.beginJob("插件管理器", "提交插件投稿", &logErr)
	if err != nil {
		return out, err
	}
	defer end()
	a.plugins.mu.Lock()
	draft := a.plugins.draft
	if draft != nil && draft.ID == id {
		a.plugins.draft = nil
	} else {
		draft = nil
	}
	a.plugins.mu.Unlock()
	if draft == nil {
		return out, errors.New("上传预览已失效")
	}
	defer func() {
		if len(out.Warnings) > 0 || ctx.Err() != nil {
			a.plugins.mu.Lock()
			a.plugins.draft = draft
			a.plugins.mu.Unlock()
		} else {
			_ = os.RemoveAll(draft.temp)
		}
	}()
	cfg := a.pluginCloudConfig()
	for _, item := range draft.Items {
		if ctx.Err() != nil {
			return out, modErr("上传插件", ctx.Err())
		}
		id, duplicate, err := a.pluginUploadOne(ctx, cfg, upgradeFirst(item.Game, draft.Game), item)
		if err != nil {
			out.Warnings = append(out.Warnings, item.File+" · "+err.Error())
			continue
		}
		if duplicate {
			out.Skipped++
		} else {
			out.IDs = append(out.IDs, id)
		}
	}
	return out, nil
}
func (a *App) pluginUploadOne(ctx context.Context, cfg pluginCloudConfig, game string, item PluginUploadItem) (string, bool, error) {
	cur, err := upgradeFileState(ctx, item.artifact, true)
	if err != nil || !cur.Exists || cur.SHA != item.sha || cur.Size != item.Size {
		return "", false, errors.New("审核包已变化")
	}
	var issued struct {
		ID        string `json:"submission_id"`
		Duplicate bool   `json:"duplicate"`
		Upload    struct {
			URL     string            `json:"url"`
			Expires int64             `json:"expires_at"`
			Headers map[string]string `json:"headers"`
		} `json:"upload"`
	}
	payload := map[string]any{"schema": 1, "request_id": item.request, "game": game, "source_kind": "dll", "original_name": item.File, "artifact": map[string]any{"size": item.Size, "sha256": item.sha, "content_type": "application/zip"}, "detected": item.detected, "client_version": pluginClientVersion}
	if err = a.pluginSubmissionAPI(ctx, cfg, "submissions/request", payload, &issued); err != nil {
		return "", false, err
	}
	if !pluginIdentifier.MatchString(issued.ID) {
		return "", false, errors.New("审核编号无效")
	}
	if issued.Duplicate {
		return issued.ID, true, nil
	}
	if issued.Upload.Expires <= time.Now().Unix() {
		return "", false, errors.New("匿名上传地址已过期")
	}
	headers := map[string]string{"Content-Type": "application/zip"}
	for name, value := range issued.Upload.Headers {
		if strings.ContainsAny(name+value, "\r\n\x00") {
			return "", false, errors.New("上传请求头无效")
		}
		if slices.Contains([]string{"host", "content-length", "cookie", "proxy-authorization"}, strings.ToLower(name)) {
			continue
		}
		headers[name] = value
	}
	put := func() error {
		if issued.Upload.Expires <= time.Now().Unix() {
			return errors.New("匿名上传地址已过期")
		}
		f, err := os.Open(item.artifact)
		if err != nil {
			return err
		}
		defer f.Close()
		upload, end := context.WithTimeout(ctx, 3*time.Minute)
		defer end()
		progress := &upgradeProgressStream{Reader: shareReader{upload, f}, onBytes: func(n int64) { a.repository.report("正在上传审核包", int(n), int(item.Size), item.File) }}
		res, err := pluginNet(upload, a.pluginHTTP(), "PUT", issued.Upload.URL, progress, headers, item.Size)
		if err != nil {
			return err
		}
		_, _ = io.Copy(io.Discard, io.LimitReader(res.Body, 4096))
		res.Body.Close()
		return nil
	}
	for range 2 {
		err = put()
		if !errors.Is(err, errPluginTransport) || ctx.Err() != nil {
			break
		}
	}
	if err != nil {
		return "", false, err
	}
	var result struct {
		ID       string `json:"submission_id"`
		Accepted *bool  `json:"accepted"`
	}
	if err = a.pluginSubmissionAPI(ctx, cfg, "submissions/"+issued.ID+"/complete", map[string]any{"request_id": item.request, "size": item.Size, "sha256": item.sha}, &result); err != nil {
		return "", false, err
	}
	if result.Accepted != nil && !*result.Accepted {
		return "", false, fmt.Errorf("审核服务未接受 %s", item.File)
	}
	id := upgradeFirst(result.ID, issued.ID)
	if !pluginIdentifier.MatchString(id) {
		return "", false, errors.New("审核编号无效")
	}
	return id, false, nil
}

func (a *App) pluginSubmissionAPI(ctx context.Context, cfg pluginCloudConfig, route string, payload, output any) error {
	var err error
	for range 2 {
		err = a.pluginAPI(ctx, cfg, "POST", route, payload, output, true)
		if !errors.Is(err, errPluginTransport) || ctx.Err() != nil {
			return err
		}
	}
	return err
}
