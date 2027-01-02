package desktop

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type pluginState struct {
	mu            sync.Mutex
	inventories   map[string]PluginInventory
	unlocked      map[pluginUnlockKey]bool
	plan          *PluginInstallPlan
	draft         *PluginUploadDraft
	catalog       *PluginCatalog
	client        *http.Client
	host          string
	startupCancel context.CancelFunc
	started       bool
	cardCache     map[pluginDependencyCacheKey]pluginCardDependencyRecord
}

type PluginDependency struct {
	GUID    string `json:"guid"`
	Kind    string `json:"kind"`
	Minimum string `json:"minimumVersion"`
}
type PluginDeclaration struct {
	TypeName     string             `json:"typeName,omitempty"`
	GUID         string             `json:"guid"`
	Name         string             `json:"name"`
	Version      string             `json:"version"`
	Website      string             `json:"website"`
	Processes    []string           `json:"processes"`
	Dependencies []PluginDependency `json:"dependencies"`
}
type PluginRecord struct {
	ID              string              `json:"id"`
	Path            string              `json:"path"`
	Relative        string              `json:"relativePath"`
	File            string              `json:"fileName"`
	SHA256          string              `json:"sha256"`
	Enabled         bool                `json:"enabled"`
	Kind            string              `json:"kind"`
	Assembly        string              `json:"assemblyName"`
	FileVersion     string              `json:"fileVersion"`
	Author          string              `json:"author"`
	Description     string              `json:"description"`
	Declarations    []PluginDeclaration `json:"declarations"`
	References      []string            `json:"assemblyReferences"`
	ExtData         []string            `json:"extDataGuids"`
	Configs         []string            `json:"configs"`
	Error           string              `json:"error"`
	Name            string              `json:"name"`
	GUID            string              `json:"guid"`
	Version         string              `json:"version"`
	Compatibility   string              `json:"compatibility"`
	Load            string              `json:"load"`
	LoadMessage     string              `json:"loadMessage,omitempty"`
	Logs            []PluginLogResult   `json:"logs,omitempty"`
	Notices         []string            `json:"notices,omitempty"`
	Protection      PluginProtection    `json:"protection"`
	Missing         []string            `json:"missing"`
	Duplicates      []string            `json:"duplicates"`
	UsedBy          []string            `json:"usedBy"`
	HardUsedBy      []string            `json:"hardUsedBy"`
	SoftUsedBy      []string            `json:"softUsedBy"`
	ProcessMismatch bool                `json:"processMismatch"`
	LogPath         string              `json:"logPath,omitempty"`
	Issues          []string            `json:"issues"`
	snapshot        upgradeFile
}
type PluginInventory struct {
	Game    string         `json:"game"`
	BepInEx string         `json:"bepinex"`
	Ready   bool           `json:"ready"`
	Scanned bool           `json:"scanned"`
	Problem string         `json:"problem,omitempty"`
	Records []PluginRecord `json:"records"`
	root    string
}

func (a *App) pluginLocation(game string) (PluginInventory, error) {
	out := PluginInventory{Game: game, Records: []PluginRecord{}}
	if !slices.Contains([]string{"kk", "kks"}, game) {
		return out, errors.New("请选择 KK 或 KKS")
	}
	target := a.upgradeGame(game)
	if !target.Ready {
		return out, errors.New("请先配置 " + strings.ToUpper(game) + " 游戏目录")
	}
	out.root = target.Root
	out.BepInEx = upgradeLongPath(upgradeFirst(a.repository.configuredPath(game+"_bepinex"), filepath.Join(target.Root, "BepInEx")))
	rel, err := modRelative(target.Root, out.BepInEx)
	if err != nil {
		return out, errors.New("BepInEx 目录必须在当前游戏目录中")
	}
	if _, err = upgradeTarget(target.Root, filepath.ToSlash(rel), false); err != nil {
		return out, err
	}
	info, err := os.Stat(out.BepInEx)
	if err != nil || !info.IsDir() {
		return out, errors.New("BepInEx 目录不存在")
	}
	out.Ready = true
	return out, nil
}

func (a *App) PluginInventory(game string) PluginInventory {
	out, err := a.pluginLocation(game)
	if err != nil {
		out.Problem = err.Error()
		return out
	}
	a.plugins.mu.Lock()
	defer a.plugins.mu.Unlock()
	if prior, ok := a.plugins.inventories[game]; ok && sameModPath(prior.BepInEx, out.BepInEx) {
		return prior
	}
	return out
}

func (a *App) PluginScan(game string) (_ PluginInventory, logErr error) {
	a.stopPluginStartupScans()
	ctx, end, err := a.repository.beginJob("插件管理器", "扫描本地插件", &logErr)
	if err != nil {
		return PluginInventory{}, err
	}
	defer end()
	return a.scanPluginInventory(ctx, game)
}

func (a *App) scanPluginInventory(ctx context.Context, game string) (PluginInventory, error) {
	return a.scanPluginInventoryMode(ctx, game, false)
}

func (a *App) scanPluginInventoryMode(ctx context.Context, game string, quiet bool) (PluginInventory, error) {
	out, err := a.pluginLocation(game)
	if err != nil {
		return out, err
	}
	paths, err := pluginDiscover(ctx, out.BepInEx, []string{".", "plugins", "patchers"})
	if err != nil {
		return out, err
	}
	rows, err := a.pluginMetadataMode(ctx, out.BepInEx, paths, quiet)
	if err != nil {
		return out, err
	}
	pluginReadLog(out.BepInEx, rows, game)
	pluginGraph(rows, game)
	out.Records, out.Scanned = rows, true
	a.plugins.mu.Lock()
	if ctx.Err() != nil {
		a.plugins.mu.Unlock()
		return PluginInventory{}, ctx.Err()
	}
	if a.plugins.inventories == nil {
		a.plugins.inventories = map[string]PluginInventory{}
	}
	for i, p := range rows {
		if p.Protection.locked() && a.plugins.unlocked[unlockKey(game, p)] {
			rows[i].Protection.Unlocked = true
		}
	}
	a.plugins.inventories[game] = out
	a.plugins.mu.Unlock()
	a.logs.add("插件管理器", "%s 已扫描 %d 个 DLL", strings.ToUpper(game), len(rows))
	return out, nil
}

func (a *App) startPluginScans(parent context.Context) {
	a.plugins.mu.Lock()
	if a.plugins.started {
		a.plugins.mu.Unlock()
		return
	}
	ctx, cancel := context.WithCancel(parent)
	a.plugins.started, a.plugins.startupCancel = true, cancel
	a.plugins.mu.Unlock()
	go func() {
		defer cancel()
		for _, game := range []string{"kk", "kks"} {
			if ctx.Err() != nil {
				return
			}
			if a.repository.configuredPath(game+"_root") == "" {
				continue
			}
			if _, err := a.pluginLocation(game); err != nil {
				continue
			}
			if _, err := a.scanPluginInventoryMode(ctx, game, true); ctx.Err() == nil {
				if err != nil {
					a.logs.add("插件管理器", "%s 启动扫描失败：%v", strings.ToUpper(game), err)
				} else {
					runtime.EventsEmit(parent, "onion:plugin-startup-scan", game)
				}
			}
		}
	}()
}

func (a *App) stopPluginStartupScans() {
	a.plugins.mu.Lock()
	cancel := a.plugins.startupCancel
	a.plugins.startupCancel = nil
	if cancel != nil {
		cancel()
	}
	a.plugins.mu.Unlock()
}

func pluginDLL(name string) bool {
	lower := strings.ToLower(name)
	return strings.HasSuffix(lower, ".dll") || strings.HasSuffix(lower, ".dl_") || strings.HasSuffix(lower, ".dll.disabled")
}

func pluginDiscover(ctx context.Context, root string, folders []string) ([]string, error) {
	out := []string{}
	for _, folder := range folders {
		base, err := upgradeTarget(root, folder, false)
		if err != nil {
			return nil, err
		}
		err = filepath.WalkDir(base, func(file string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if d.IsDir() {
				if folder == "." && file != base {
					return fs.SkipDir
				}
				return nil
			}
			if d.Type().IsRegular() && pluginDLL(d.Name()) {
				out = append(out, file)
			}
			return nil
		})
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return nil, err
		}
	}
	slices.Sort(out)
	return out, nil
}

func (a *App) pluginMetadata(ctx context.Context, root string, paths []string) ([]PluginRecord, error) {
	return a.pluginMetadataMode(ctx, root, paths, false)
}

func (a *App) pluginMetadataMode(ctx context.Context, root string, paths []string, quiet bool) ([]PluginRecord, error) {
	rows := []PluginRecord{}
	if len(paths) == 0 {
		return rows, nil
	}
	host := upgradeFirst(a.plugins.host, a.upgradeHelper("plugin_metadata"))
	if host == "" {
		return nil, errors.New("找不到插件元数据解析组件")
	}
	dir, err := os.MkdirTemp("", "onion-plugin-scan-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(dir)
	req := filepath.Join(dir, "request.json")
	if err = os.WriteFile(req, []byte(rawModJSON(map[string]any{"version": 1, "bepinexPath": root, "files": paths})), 0o600); err != nil {
		return nil, err
	}
	cmd := upgradeHiddenCommand(ctx, host, req)
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, errors.New("无法启动插件元数据解析组件")
	}
	expected := map[string]string{}
	for _, file := range paths {
		expected[normalizedModKey(upgradeLongPath(file))] = file
	}
	scanner := bufio.NewScanner(pipe)
	scanner.Buffer(make([]byte, 64<<10), 4<<20)
	var parseErr error
	for scanner.Scan() {
		var event struct {
			PluginRecord
			Protocol int    `json:"version"`
			Event    string `json:"event"`
			Message  string `json:"message"`
			Current  int    `json:"current"`
			Total    int    `json:"total"`
		}
		if json.Unmarshal(scanner.Bytes(), &event) != nil {
			continue
		}
		switch event.Event {
		case "progress":
			if !quiet {
				a.repository.report("正在静态读取插件元数据", event.Current, event.Total, filepath.Base(event.Path))
			}
		case "error":
			parseErr = errors.New(event.Message)
		case "file":
			key := normalizedModKey(upgradeLongPath(event.Path))
			file := expected[key]
			if file == "" {
				parseErr = errors.New("解析组件返回了扫描范围外的文件")
				continue
			}
			delete(expected, key)
			if err := pluginFinalizeRecord(ctx, root, file, &event.PluginRecord); err != nil {
				parseErr = err
				continue
			}
			rows = append(rows, event.PluginRecord)
		}
	}
	if scanner.Err() != nil {
		_ = cmd.Process.Kill()
	}
	waitErr := cmd.Wait()
	if ctx.Err() != nil {
		return nil, modErr("扫描插件", ctx.Err())
	}
	if parseErr != nil {
		return nil, parseErr
	}
	if scanner.Err() != nil || waitErr != nil || len(expected) != 0 {
		return nil, errors.New("插件元数据扫描未完成")
	}
	return rows, nil
}

func pluginFinalizeRecord(ctx context.Context, root, file string, p *PluginRecord) error {
	rel, err := modRelative(root, file)
	if err != nil {
		return err
	}
	p.ID, p.Path, p.Relative, p.File = shareID(), file, filepath.ToSlash(rel), filepath.Base(file)
	p.snapshot, err = upgradeFileState(ctx, file, true)
	if err != nil || !p.snapshot.Exists {
		return fmt.Errorf("插件文件在扫描期间发生变化：%s", p.File)
	}
	p.SHA256 = p.snapshot.SHA
	var name, version string
	p.Name, p.Version = upgradeFirst(p.Assembly, p.File), p.FileVersion
	for _, decl := range p.Declarations {
		if p.GUID == "" && decl.GUID != "" {
			p.GUID = decl.GUID
		}
		name, version = upgradeFirst(name, decl.Name), upgradeFirst(version, decl.Version)
		if decl.GUID == "" || filepath.Base(decl.GUID) != decl.GUID || strings.ContainsAny(decl.GUID, "\\/") {
			continue
		}
		rel := "config/" + decl.GUID + ".cfg"
		if cfg, err := upgradeTarget(root, rel, false); err == nil && completionFileExists(cfg) {
			p.Configs = append(p.Configs, rel)
		}
	}
	p.Name, p.Version = upgradeFirst(name, p.Name), upgradeFirst(version, p.Version)
	return nil
}

func pluginGUIDs(p PluginRecord) []string {
	var out []string
	seen := map[string]bool{}
	add := func(guid string) {
		guid = strings.TrimSpace(guid)
		key := strings.ToLower(guid)
		if guid != "" && !seen[key] {
			out = append(out, guid)
			seen[key] = true
		}
	}
	for _, guid := range p.ExtData {
		add(guid)
	}
	for _, decl := range p.Declarations {
		add(decl.GUID)
	}
	return out
}

func (a *App) PluginChooseSource(folder bool) (string, error) {
	<-a.ready
	if folder {
		return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择插件目录"})
	}
	return a.openFileDialog(runtime.OpenDialogOptions{Title: "安装插件", Filters: []runtime.FileFilter{{DisplayName: "插件或压缩包", Pattern: "*.dll;*.dl_;*.dll.disabled;*.zip;*.7z;*.rar"}}})
}

func (a *App) PluginOpen(game, id, kind string) error {
	out := a.PluginInventory(game)
	if !out.Ready {
		return errors.New(out.Problem)
	}
	if kind == "directory" {
		dir, err := upgradeTarget(out.BepInEx, "plugins", false)
		if err != nil {
			return err
		}
		return a.ShareOpenFolder(dir)
	}
	for _, p := range out.Records {
		if p.ID != id {
			continue
		}
		switch kind {
		case "file":
			return showModFile(ModRow{Root: out.BepInEx, Path: p.Path})
		case "config":
			if len(p.Configs) == 0 {
				return errors.New("没有找到匹配 GUID 的配置文件")
			}
			file, err := upgradeTarget(out.BepInEx, p.Configs[0], false)
			if err != nil {
				return err
			}
			if !completionFileExists(file) {
				return errors.New("配置文件不存在")
			}
			nativePath, err := windows.UTF16PtrFromString(file)
			if err != nil {
				return err
			}
			if windows.ShellExecute(0, nil, nativePath, nil, nil, windows.SW_SHOWNORMAL) == nil {
				return nil
			}
			system, err := windows.GetSystemDirectory()
			if err != nil {
				return err
			}
			cmd := exec.Command(filepath.Join(system, "notepad.exe"), file)
			if err = cmd.Start(); err != nil {
				return err
			}
			return cmd.Process.Release()
		}
	}
	return errors.New("请先选择插件")
}
