package desktop

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type UpgradeGame struct {
	InstallRoot string `json:"installRoot"`
	SourceKey   string `json:"sourceKey"`
	Separate    bool   `json:"separate"`
	Game        string `json:"game"`
	Root        string `json:"root"`
	Mods        string `json:"mods"`
	Ready       bool   `json:"ready"`
	GameReady   bool   `json:"gameReady"`
}

type UpgradeOptions struct {
	Destination  string        `json:"destination"`
	Repository   string        `json:"repository"`
	Games        []UpgradeGame `json:"games"`
	DownloadNode string        `json:"downloadNode"`
	Sources      []string      `json:"sources"`
	P2P          bool          `json:"p2p"`
	TorrentReady bool          `json:"torrentReady"`
	MegaReady    bool          `json:"megaReady"`
	AriaReady    bool          `json:"ariaReady"`
}

type upgradePreferences struct {
	Destination   string   `json:"download_destination"`
	Node          string   `json:"download_source"`
	Sources       []string `json:"sources"`
	P2P           bool     `json:"p2p_enabled"`
	UseAria       bool     `json:"use_aria2"`
	DownloadLimit int      `json:"download_limit"`
	DirectWorkers int      `json:"direct_concurrency"`
	RetentionDays int      `json:"staging_retention_days"`
	ListenPort    int      `json:"p2p_port"`
	PortForward   bool     `json:"p2p_port_forward"`
	UploadLimit   int      `json:"p2p_upload_limit"`
	Seed          bool     `json:"p2p_seed_after_complete"`
}

type upgradeState struct {
	mu           sync.Mutex
	plan         *UpgradePlan
	transfer     *upgradeTransfer
	http         *http.Client
	seeds        map[*exec.Cmd]upgradeSeed
	sb3u         map[string]*upgradeHashRequest
	sb3uTest     func(context.Context, string) uint32
	retry        *upgradeRetry
	active       bool
	closePending bool
	megaSession  string
}

type upgradeTransfer struct {
	link     *upgradeLinkSession
	mu       sync.Mutex
	resume   chan struct{}
	cooldown map[string]time.Time
	ftp      map[string]*upgradeFTPSession
	busy     map[string]int
	served   map[string]string
	resumed  map[string]int64
}

func (t *upgradeTransfer) pause(paused bool) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if paused && t.resume == nil {
		t.resume = make(chan struct{})
	} else if !paused && t.resume != nil {
		close(t.resume)
		t.resume = nil
	}
}

func (t *upgradeTransfer) wait(ctx context.Context) error {
	t.mu.Lock()
	resume := t.resume
	t.mu.Unlock()
	if resume != nil {
		select {
		case <-resume:
		case <-ctx.Done():
		}
	}
	return ctx.Err()
}

func (t *upgradeTransfer) paused() bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.resume != nil
}

type upgradeStream struct {
	ctx      context.Context
	source   io.Reader
	transfer *upgradeTransfer
}

func (r upgradeStream) Read(buffer []byte) (int, error) {
	if err := r.transfer.wait(r.ctx); err != nil {
		return 0, err
	}
	return r.source.Read(buffer)
}

func readUpgradeLegacySettings(repo *modRepository, out any) error {
	return json.Unmarshal(repo.legacy["mod_upgrade"], out)
}

func (a *App) upgradePrefs() upgradePreferences {
	var settings struct {
		Node    string            `json:"download_source"`
		Sources []json.RawMessage `json:"sources"`
		Custom  []json.RawMessage `json:"custom_sources"`
	}
	_ = json.Unmarshal(a.repository.legacy["mod_upgrade"], &settings)
	if len(settings.Sources) == 0 {
		settings.Sources = settings.Custom
	}
	out := upgradePreferences{Node: settings.Node, UseAria: true, Seed: true, DirectWorkers: 3, RetentionDays: 7}
	_ = json.Unmarshal(a.repository.legacy["mod_upgrade"], &out)
	out.Sources = []string{}
	for _, raw := range settings.Sources {
		var address string
		if json.Unmarshal(raw, &address) != nil {
			var item struct {
				URL string `json:"url"`
			}
			_ = json.Unmarshal(raw, &item)
			address = item.URL
		}
		if address = strings.TrimSpace(address); address != "" {
			out.Sources = append(out.Sources, address)
		}
	}
	legacySources := slices.Clone(out.Sources)
	if raw, err := os.ReadFile(filepath.Join(a.repository.profile, "mod-upgrade.json")); err == nil {
		_ = json.Unmarshal(raw, &out)
		for i, source := range out.Sources {
			for _, legacy := range legacySources {
				if source == upgradeSourceDisplay(legacy) {
					out.Sources[i] = legacy
					break
				}
			}
		}
	}
	if !slices.Contains([]string{"auto", "official", "betterrepack"}, out.Node) {
		out.Node = "auto"
	}
	if out.Destination != "repository" {
		out.Destination = "game"
	}
	out.DirectWorkers = min(8, max(1, out.DirectWorkers))
	out.RetentionDays = max(1, out.RetentionDays)
	out.DownloadLimit, out.UploadLimit = max(0, out.DownloadLimit), max(0, out.UploadLimit)
	if out.ListenPort < 1024 || out.ListenPort > 65535 {
		out.ListenPort = 0
	}
	return out
}

func (a *App) saveUpgradePrefs(prefs upgradePreferences) error {
	addresses := make([]string, 0, len(prefs.Sources))
	for _, source := range prefs.Sources {
		if safe := upgradeSourceDisplay(source); safe != "" {
			addresses = append(addresses, safe)
		}
	}
	prefs.Sources = addresses
	path := filepath.Join(a.repository.profile, "mod-upgrade.json")
	temp, err := stageJSON(path, prefs)
	if err != nil {
		return err
	}
	defer os.Remove(temp)
	return os.Rename(temp, path)
}

func (a *App) upgradeGame(game string) UpgradeGame {
	out := UpgradeGame{Game: game, Root: a.repository.configuredPath(game + "_root"), Mods: a.repository.configuredPath(game + "_mods")}
	if out.Root == "" && strings.EqualFold(filepath.Base(out.Mods), "mods") && filepath.IsAbs(out.Mods) {
		out.Root = filepath.Dir(out.Mods)
	}
	if !filepath.IsAbs(out.Root) {
		return out
	}
	root, err := filepath.EvalSymlinks(out.Root)
	if err != nil {
		return out
	}
	info, err := os.Stat(root)
	out.Ready = err == nil && info.IsDir() && filepath.Dir(root) != root
	if out.Ready {
		out.Root = root
		if out.Mods == "" {
			out.Mods = filepath.Join(root, "mods")
		}
	}
	return out
}

// Match both Windows DOS short names and long names in legacy journals
// without resolving a link to a different place in the game tree.
func upgradeLongPath(value string) string {
	if !filepath.IsAbs(value) {
		return value
	}
	value = filepath.Clean(value)
	current := value
	var tail []string
	for {
		pointer, err := windows.UTF16PtrFromString(current)
		if err != nil {
			return value
		}
		var buf [512]uint16
		n, err := windows.GetLongPathName(pointer, &buf[0], uint32(len(buf)))
		if n >= uint32(len(buf)) && n <= 32768 {
			wide := make([]uint16, n+1)
			n, err = windows.GetLongPathName(pointer, &wide[0], uint32(len(wide)))
			if err == nil && n > 0 && n < uint32(len(wide)) {
				return filepath.Join(append([]string{windows.UTF16ToString(wide)}, tail...)...)
			}
		}
		if err == nil && n > 0 && n < uint32(len(buf)) {
			return filepath.Join(append([]string{windows.UTF16ToString(buf[:])}, tail...)...)
		}
		parent := filepath.Dir(current)
		if parent == current {
			return value
		}
		tail = append([]string{filepath.Base(current)}, tail...)
		current = parent
	}
}

func (a *App) UpgradeSettings() UpgradeOptions {
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	prefs := a.upgradePrefs()
	repo, _ := modDownloadRepository(a.repository)
	out := UpgradeOptions{Destination: prefs.Destination, Repository: repo.Root, Games: []UpgradeGame{a.upgradeDestination("kk", prefs.Destination), a.upgradeDestination("kks", prefs.Destination)}, DownloadNode: prefs.Node, Sources: []string{},
		P2P: prefs.P2P, TorrentReady: a.upgradeHelper("monotorrent") != "", MegaReady: a.upgradeHelper("megacmd") != "", AriaReady: a.upgradeHelper("aria2") != ""}
	for i, g := range out.Games {
		out.Games[i].GameReady = g.Ready
		if prefs.Destination == "repository" {
			out.Games[i].GameReady = a.upgradeDestination(g.Game, "game").Ready
		}
	}
	for _, source := range prefs.Sources {
		if safe := upgradeSourceDisplay(source); safe != "" && !slices.Contains(out.Sources, safe) {
			out.Sources = append(out.Sources, safe)
		}
	}
	return out
}

func (a *App) UpgradeChooseGameRoot(game string) (UpgradeGame, error) {
	if game != "kk" && game != "kks" {
		return UpgradeGame{}, errors.New("请选择 KK 或 KKS")
	}
	<-a.ready
	current := a.upgradeGame(game)
	if !current.Ready {
		current.Root = ""
	}
	folder, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: a.uiTemplate("选择 {v0} 游戏目录", strings.ToUpper(game)), DefaultDirectory: current.Root})
	if folder == "" || err != nil {
		return a.upgradeGame(game), err
	}
	if !filepath.IsAbs(folder) || filepath.Dir(folder) == folder {
		return UpgradeGame{}, errors.New("请选择游戏安装文件夹")
	}
	if err = a.repository.setConfiguredPath(game+"_root", folder); err != nil {
		return UpgradeGame{}, err
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan, a.upgrade.retry = nil, nil
	a.upgrade.mu.Unlock()
	return a.upgradeGame(game), nil
}

func (a *App) UpgradeSaveOptions(node string, sources []string) error {
	if !slices.Contains([]string{"auto", "official", "betterrepack"}, node) || len(sources) > 32 {
		return errors.New("更新来源设置无效")
	}
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	prior := a.upgradePrefs()
	out := prior
	out.Node, out.Sources = node, []string{}
	for _, raw := range sources {
		raw = strings.TrimSpace(raw)
		original := raw
		for _, old := range prior.Sources {
			if upgradeSourceDisplay(old) == raw {
				original = old
				break
			}
		}
		u, err := upgradeSourceURL(original)
		if err != nil || (original == raw && (u.User != nil && u.Scheme != "mega" || upgradeSensitiveQuery(u))) {
			return errors.New("更新来源地址无效，或包含账号密码")
		}
		if !slices.Contains(out.Sources, raw) {
			out.Sources = append(out.Sources, raw)
		}
	}
	if err := a.saveUpgradePrefs(out); err != nil {
		return err
	}
	a.upgrade.plan = nil
	a.upgrade.retry = nil
	return nil
}

func (a *App) UpgradeSetP2P(enabled bool) error {
	if enabled && a.upgradeHelper("monotorrent") == "" {
		return errors.New("找不到 MonoTorrent 运行组件")
	}
	if !a.CanLeaveModRepository() {
		return errors.New("请等待当前更新操作结束")
	}
	a.upgrade.mu.Lock()
	prefs := a.upgradePrefs()
	prefs.P2P = enabled
	err := a.saveUpgradePrefs(prefs)
	if err == nil {
		a.upgrade.plan, a.upgrade.retry = nil, nil
	}
	a.upgrade.mu.Unlock()
	if err == nil && !enabled {
		a.stopUpgradeSeeds()
	}
	return err
}

func (a *App) UpgradeCancel() {
	a.ModRepositoryCancel()
	a.stopUpgradeSeeds()
}

func (a *App) beginUpgradeJob(action string, result *error) (context.Context, func(), error) {
	ctx, finish, err := a.repository.beginJob("Mod 升级", action, result)
	if err != nil {
		return nil, nil, err
	}
	a.upgrade.mu.Lock()
	a.upgrade.active = true
	a.upgrade.mu.Unlock()
	return ctx, func() {
		a.upgrade.mu.Lock()
		finish()
		closeRequested := a.upgrade.closePending
		a.upgrade.active, a.upgrade.closePending = false, false
		a.upgrade.mu.Unlock()
		if closeRequested && a.ctx != nil {
			go runtime.Quit(a.ctx)
		}
	}, nil
}

func (a *App) requestUpgradeClose() bool {
	a.upgrade.mu.Lock()
	active := a.upgrade.active
	if active {
		a.upgrade.closePending = true
	}
	a.upgrade.mu.Unlock()
	if active {
		a.ModRepositoryCancel()
	}
	return active
}

func (a *App) UpgradeRevealFile(planID, itemID string) error {
	a.upgrade.mu.Lock()
	plan := a.upgrade.plan
	a.upgrade.mu.Unlock()
	if plan == nil || planID != plan.ID {
		return errors.New("更新计划已失效，请重新检查")
	}
	for _, task := range plan.Tasks {
		for _, item := range task.Items {
			if item.ID == itemID {
				rel, err := modRelative(plan.Root, item.Target)
				if err != nil {
					return err
				}
				file, err := upgradeTarget(plan.Root, filepath.ToSlash(rel), false)
				if err != nil {
					return err
				}
				if !completionFileExists(file) {
					return nil
				}
				return showModFile(ModRow{Root: plan.Root, Path: file})
			}
		}
	}
	return errors.New("更新计划中没有该文件")
}

func (a *App) UpgradePause(paused bool) {
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	if a.upgrade.transfer != nil {
		a.upgrade.transfer.pause(paused)
	}
}

func (a *App) UpgradeCheck(game string, force bool) (_ UpgradePlan, logErr error) {
	if game != "kk" && game != "kks" {
		return UpgradePlan{}, errors.New("请选择 KK 或 KKS")
	}
	ctx, finish, err := a.beginUpgradeJob("检查 Mod 更新", &logErr)
	if err != nil {
		return UpgradePlan{}, err
	}
	defer finish()
	target := a.upgradeSelectedGame(game)
	if !target.Ready {
		return UpgradePlan{}, errors.New("请先在软件设置中配置所选的下载目录")
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan, a.upgrade.retry = nil, nil
	prefs := a.upgradePrefs()
	a.upgrade.mu.Unlock()
	plan, err := a.upgradeCheck(ctx, target, prefs, force)
	if err == nil {
		plan.findCached(ctx, target)
	}
	if ctx.Err() != nil {
		return UpgradePlan{}, modErr("检查 Mod 更新", ctx.Err())
	}
	if err != nil {
		return UpgradePlan{}, err
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan = &plan
	a.upgrade.mu.Unlock()
	return plan, nil
}
