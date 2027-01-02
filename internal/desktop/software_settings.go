package desktop

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type softwarePreferences struct {
	Palettes       map[string]json.RawMessage `json:"custom_palettes,omitempty"`
	Appearance     string                     `json:"appearance"`
	Palette        string                     `json:"palette"`
	Language       string                     `json:"language"`
	BrowserCache   string                     `json:"resource_browser_cache_dir"`
	AutoCleanStale bool                       `json:"auto_clean_stale_cards,omitempty"`
	ScanWorkers    int                        `json:"resource_browser_scan_workers"`
	Tools          map[string]string          `json:"tool_paths"`
}

type softwareState struct {
	mu            sync.Mutex
	file          string
	legacy        []string
	startLanguage string
}

type SoftwareSettings struct {
	Paths          map[string]string `json:"paths"`
	PathExists     map[string]bool   `json:"pathExists"`
	GameStatus     map[string]string `json:"gameStatus"`
	DetectedTools  map[string]string `json:"detectedTools"`
	ManualTools    map[string]bool   `json:"manualTools"`
	UnpackToSource bool              `json:"unpackToSource"`
	IndexActive    string            `json:"indexActive"`
	Workers        [3]int            `json:"workers"`
	WorkerLimits   [3]int            `json:"workerLimits"`
	Appearance     string            `json:"appearance"`
	Palette        string            `json:"palette"`
	Language       string            `json:"language"`
	ActiveLanguage string            `json:"activeLanguage"`
}

var softwareLanguages = map[string]bool{"system": true, "zh-CN": true, "zh-TW": true, "en-US": true, "ja-JP": true, "ko-KR": true, "ru-RU": true}

var softwarePathLabels = map[string]string{
	"kk_root": "KK 游戏根目录", "kks_root": "KKS 游戏根目录", "kk_mods": "KK Mods", "kks_mods": "KKS Mods",
	"mod_repository": "外部 Mod 仓库", "mod_repository_2": "外部 Mod 仓库 2", sceneExtractDirKey: "场景角色输出目录",
	"winrar": "WinRAR", "sevenzip": "7-Zip", "out_unpack": "解包输出目录", "out_pack": "伪装输出目录",
	"media_pool": "伪装素材池目录", "zipmod_index_dir": "Mod 索引目录", "resource_browser_cache_dir": "缓存目录",
}

var softwareToolNames = map[string]string{"winrar": "WinRAR.exe", "sevenzip": "7z.exe"}
var settingsGameExecutables = map[string][]string{
	"kk":  {"Koikatu.exe", "Koikatsu Party.exe", "Koikatsu.exe"},
	"kks": {"KoikatsuSunshine.exe"},
}
var settingsGameSubdirs = []struct{ key, path string }{
	{"mods", "mods"}, {"bepinex", "BepInEx"}, {"female", "UserData/chara/female"}, {"male", "UserData/chara/male"},
	{"coordinate", "UserData/coordinate"}, {"scene", "UserData/Studio/scene"},
}

func (s *softwareState) preferencesLocked() (softwarePreferences, error) {
	prefs := softwarePreferences{Appearance: "light", Palette: "glacier", Language: "zh-CN", ScanWorkers: 6, Tools: map[string]string{}}
	if s.file == "" {
		return prefs, nil
	}
	if err := readJSON(s.file, &prefs); errors.Is(err, os.ErrNotExist) {
		var old struct {
			Language string                     `json:"language"`
			Tools    map[string]string          `json:"tool_paths"`
			Paths    map[string]json.RawMessage `json:"koi_paths"`
		}
		readArchiveLegacy(s.legacy, &old)
		if softwareLanguages[old.Language] {
			prefs.Language = old.Language
		}
		for key, value := range old.Tools {
			prefs.Tools[key] = value
		}
		if prefs.Tools["sevenzip"] == "" {
			prefs.Tools["sevenzip"] = old.Tools["7zip"]
		}
		prefs.BrowserCache = modConfigString(old.Paths, "resource_browser_cache_dir")
		_ = json.Unmarshal(old.Paths["resource_browser_scan_workers"], &prefs.ScanWorkers)
	} else if err != nil {
		return prefs, errors.New("无法读取软件设置")
	}
	if prefs.Tools == nil {
		prefs.Tools = map[string]string{}
	}
	prefs.Palette = prefs.preset().Palette
	if !validAppearance(prefs.Appearance) {
		prefs.Appearance = "light"
	}
	if !softwareLanguages[prefs.Language] {
		prefs.Language = "zh-CN"
	}
	if !filepath.IsAbs(prefs.BrowserCache) {
		prefs.BrowserCache = ""
	}
	prefs.ScanWorkers = max(1, min(prefs.ScanWorkers, 8))
	return prefs, nil
}

func (s *softwareState) preferences() (softwarePreferences, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.preferencesLocked()
}

func (a *App) updateSoftwarePreferences(update func(*softwarePreferences)) error {
	a.software.mu.Lock()
	defer a.software.mu.Unlock()
	return a.updateSoftwarePreferencesLocked(update)
}

func (a *App) updateSoftwarePreferencesLocked(update func(*softwarePreferences)) error {
	prefs, err := a.software.preferencesLocked()
	if err != nil {
		return err
	}
	update(&prefs)
	if err := replaceJSON(a.software.file, prefs); err != nil {
		return err
	}
	if a.library != nil {
		a.library.configureScan(prefs.BrowserCache, prefs.ScanWorkers)
	}
	return nil
}

// Startup only needs the saved roots. Avoid probing tools, network shares and
// every configured directory just to decide whether to show the setup hint.
func (a *App) SettingsNeedsGameSetup() bool {
	<-a.ready
	if a.repository.configuredPath("kk_root") != "" || a.repository.configuredPath("kks_root") != "" {
		return false
	}
	status := a.library.status()
	return status.Root == "" && len(status.Roots) == 0
}

func (a *App) SettingsRead() (SoftwareSettings, error) {
	prefs, err := a.software.preferences()
	if err != nil {
		return SoftwareSettings{}, err
	}
	archive, err := a.ArchiveGetSettings()
	if err != nil {
		return SoftwareSettings{}, err
	}
	limits := modWorkerLimits()
	rules := a.repository.ruleSettings("unused")
	paths := map[string]string{"out_unpack": archive.Unpack, "out_pack": archive.Pack, "media_pool": archive.Media,
		"winrar": prefs.Tools["winrar"], "sevenzip": prefs.Tools["sevenzip"], "resource_browser_cache_dir": prefs.BrowserCache}
	for _, name := range []string{"kk_root", "kks_root", "kk_mods", "kks_mods", "mod_repository", "mod_repository_2", sceneExtractDirKey} {
		paths[name] = a.repository.configuredPath(name)
	}
	for _, game := range []string{"kk", "kks"} {
		for _, subdir := range settingsGameSubdirs {
			key := game + "_" + subdir.key
			paths[key] = a.repository.configuredPath(key)
		}
	}
	if sources, err := a.ModRepositorySources(); err == nil {
		for _, source := range sources {
			paths[source.Key] = source.Root
		}
	}
	active := filepath.Dir(a.repository.indexFile())
	paths["zipmod_index_dir"] = active
	sevenzip, winrar := a.archiveToolPaths()
	detected := map[string]string{"winrar": winrar, "sevenzip": sevenzip}
	manual := make(map[string]bool, len(detected))
	for key, path := range detected {
		manual[key] = paths[key] != ""
		paths[key] = upgradeFirst(paths[key], path)
	}
	exists := make(map[string]bool, len(paths))
	for key, path := range paths {
		if info, err := os.Stat(path); err == nil && info.IsDir() {
			exists[key] = true
		}
	}
	games := map[string]string{}
	for _, game := range []string{"kk", "kks"} {
		if root := paths[game+"_root"]; root != "" {
			if err := a.checkSoftwareGameRoot(game, root); err != nil {
				games[game] = err.Error()
			} else {
				games[game] = strings.ToUpper(game)
			}
		}
	}
	return SoftwareSettings{Paths: paths, PathExists: exists, GameStatus: games, UnpackToSource: archive.Source, IndexActive: active,
		DetectedTools: detected, ManualTools: manual,
		Workers: [3]int{prefs.ScanWorkers, rules.Workers, rules.SceneWorkers}, WorkerLimits: [3]int{8, limits[0], limits[1]},
		Appearance: prefs.Appearance, Palette: prefs.Palette, Language: prefs.Language, ActiveLanguage: a.SettingsActiveLanguage()}, nil
}

func settingsDirectory(path string, create bool) (string, error) {
	if !filepath.IsAbs(path) {
		return "", errors.New("请选择有效的绝对目录")
	}
	if create {
		if err := os.MkdirAll(path, 0o700); err != nil {
			return "", err
		}
	}
	path, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", errors.New("文件夹不存在或无法访问")
	}
	info, err := os.Stat(path)
	if err != nil || !info.IsDir() {
		return "", errors.New("请选择文件夹")
	}
	return path, nil
}

func normalizeSettingsPath(raw string) (string, error) {
	raw = strings.Trim(strings.TrimSpace(raw), `"`)
	if strings.ContainsAny(raw, "\x00\r\n") {
		return "", errors.New("路径格式无效")
	}
	if raw == "" {
		return "", nil
	}
	if raw == "~" || strings.HasPrefix(raw, "~/") || strings.HasPrefix(raw, `~\`) {
		home, err := os.UserHomeDir()
		if err != nil {
			return "", err
		}
		raw = filepath.Join(home, raw[1:])
	}
	path, err := filepath.Abs(raw)
	if err != nil {
		return "", err
	}
	if resolved, err := filepath.EvalSymlinks(path); err == nil {
		path = resolved
	}
	return path, nil
}

func (a *App) SettingsRepositoryRisk(key, raw string) (string, error) {
	if key != "mod_repository" && key != "mod_repository_2" {
		return "", errors.New("仓库来源无效")
	}
	path, err := normalizeSettingsPath(raw)
	if path == "" || err != nil {
		return "", err
	}
	if err := a.checkSoftwareRepository(key, path); err != nil {
		return "", err
	}
	if filepath.Dir(path) == path {
		return "drive_root", nil
	}
	locations := map[string]string{"desktop": "desktop", "桌面": "desktop", "downloads": "downloads", "download": "downloads",
		"下载": "downloads", "documents": "documents", "document": "documents", "文档": "documents", "我的文档": "documents"}
	return locations[strings.ToLower(strings.TrimSpace(filepath.Base(path)))], nil
}

func validSoftwareTool(path, name string) bool {
	if !filepath.IsAbs(path) || !strings.EqualFold(filepath.Base(path), name) {
		return false
	}
	info, err := os.Stat(path)
	return err == nil && info.Mode().IsRegular()
}

func (a *App) SettingsSetPath(key, raw string) (string, error) {
	label := softwarePathLabels[key]
	if label == "" {
		return "", errors.New("设置目录无效")
	}
	if key == "kk_root" || key == "kks_root" {
		game := strings.TrimSuffix(key, "_root")
		if raw == "" {
			return "", a.setSoftwareGameRoot(game, "")
		}
		item, err := a.InspectGamePath(game, raw)
		if err != nil {
			return "", err
		}
		if item.Adjusted {
			return "", fmt.Errorf("所选目录是游戏子目录，请确认根目录 %s", item.Path)
		}
		return item.Path, a.setSoftwareGameRoot(game, item.Path)
	}
	raw, err := normalizeSettingsPath(raw)
	if err != nil {
		return "", err
	}
	if executable := softwareToolNames[key]; executable != "" {
		if raw != "" && !validSoftwareTool(raw, executable) {
			return "", fmt.Errorf("请选择有效的 %s 文件", executable)
		}
		return raw, a.updateSoftwarePreferences(func(p *softwarePreferences) { p.Tools[key] = raw })
	}
	if key == "zipmod_index_dir" {
		return a.repository.switchIndex(raw)
	}
	create := key == "out_unpack" || key == "out_pack" || key == "resource_browser_cache_dir"
	path := ""
	if raw != "" {
		if (key == "out_unpack" || key == "out_pack" || key == "media_pool") && filepath.Dir(raw) == raw {
			return "", errors.New("任务目录需要位于盘符根目录下的文件夹")
		}
		path, err = settingsDirectory(filepath.Clean(raw), create)
		if err != nil {
			return "", err
		}
	}
	switch key {
	case "out_unpack", "out_pack", "media_pool":
		a.archive.mu.Lock()
		defer a.archive.mu.Unlock()
		settings, err := a.archive.settings()
		if err != nil {
			return "", err
		}
		fields := map[string]*string{"out_unpack": &settings.Unpack, "out_pack": &settings.Pack, "media_pool": &settings.Media}
		*fields[key] = path
		_, err = a.saveArchiveSettingsLocked(settings)
		return path, err
	case "resource_browser_cache_dir":
		return path, a.updateSoftwarePreferences(func(p *softwarePreferences) { p.BrowserCache = path })
	case "mod_repository", "mod_repository_2":
		if err := a.checkSoftwareRepository(key, path); err != nil {
			return "", err
		}
	}
	if err := a.repository.setConfiguredPath(key, path); err != nil {
		return "", err
	}
	if key == sceneExtractDirKey {
		a.scene.mu.Lock()
		a.scene.lastFolder = ""
		a.scene.mu.Unlock()
	}
	return path, nil
}

func (a *App) setSoftwareGameRoot(game, path string) error {
	if path != "" {
		if err := a.checkSoftwareGameRoot(game, path); err != nil {
			return err
		}
	}
	resolved := map[string]string{game + "_root": path}
	for _, entry := range settingsGameSubdirs {
		value := ""
		if path != "" {
			value = filepath.Join(path, filepath.FromSlash(entry.path))
		}
		resolved[game+"_"+entry.key] = value
	}
	if err := a.repository.setConfiguredPaths(resolved); err != nil {
		return err
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan, a.upgrade.retry = nil, nil
	a.upgrade.mu.Unlock()
	return nil
}

func readableSettingsDirectory(path string) bool {
	return path != "" && readGameDirectory(path) == nil
}

func gameExecutable(game, path string) string {
	for _, name := range settingsGameExecutables[game] {
		if info, err := os.Lstat(filepath.Join(path, name)); err == nil && info.Mode().IsRegular() {
			return name
		}
	}
	return ""
}

func detectSoftwareGameRoot(path string) string {
	for _, game := range []string{"kk", "kks"} {
		if gameExecutable(game, path) != "" {
			return game
		}
	}
	return ""
}

func softwareGameAbove(path string) string {
	for parent := filepath.Dir(path); parent != path; parent = filepath.Dir(path) {
		if detectSoftwareGameRoot(parent) != "" {
			return parent
		}
		path = parent
	}
	return ""
}

func (a *App) checkSoftwareGameRoot(game, path string) error {
	if path == "" {
		return errors.New("未设置游戏目录")
	}
	if err := readGameDirectory(path); err != nil {
		return gameDirectoryError(path, err)
	}
	other := "kks"
	if game == "kks" {
		other = "kk"
	}
	if gameExecutable(game, path) == "" {
		if parent := softwareGameAbove(path); parent != "" {
			return fmt.Errorf("所选目录是游戏子目录，请选择根目录 %s", parent)
		}
		if gameExecutable(other, path) != "" {
			return fmt.Errorf("此目录是 %s 游戏目录，请选择 %s 的根目录", strings.ToUpper(other), strings.ToUpper(game))
		}
		return fmt.Errorf("请选择包含 %s 的游戏根目录", strings.Join(settingsGameExecutables[game], " 或 "))
	}
	if gameExecutable(other, path) != "" || sameModPath(path, upgradeLongPath(a.repository.configuredPath(other+"_root"))) {
		return errors.New("KK 和 KKS 需要使用独立的游戏目录")
	}
	var missing, unreadable []string
	for _, dir := range []string{"UserData", "abdata", "BepInEx", "mods"} {
		child := filepath.Join(path, dir)
		if stat, err := os.Stat(child); errors.Is(err, os.ErrNotExist) || err == nil && !stat.IsDir() {
			missing = append(missing, dir)
		} else if err != nil || !readableSettingsDirectory(child) {
			unreadable = append(unreadable, dir)
		}
	}
	var problems []string
	if len(missing) > 0 {
		problems = append(problems, "缺少必需目录 "+strings.Join(missing, "、"))
	}
	if len(unreadable) > 0 {
		problems = append(problems, "无法读取子目录 "+strings.Join(unreadable, "、"))
	}
	if len(problems) > 0 {
		return errors.New(strings.Join(problems, "。"))
	}
	return nil
}

func (a *App) checkSoftwareRepository(key, path string) error {
	if path == "" {
		return nil
	}
	if !readableSettingsDirectory(path) {
		return errors.New("无法读取外部 Mod 仓库目录")
	}
	if detectSoftwareGameRoot(path) != "" || softwareGameAbove(path) != "" {
		return errors.New("外部 Mod 仓库应放在游戏目录之外")
	}
	for _, game := range []string{"kk", "kks"} {
		for _, folder := range []string{game + "_root", game + "_mods"} {
			if configured := upgradeLongPath(a.repository.configuredPath(folder)); configured != "" {
				if _, err := modRelative(configured, path); sameModPath(configured, path) || err == nil {
					return errors.New("外部 Mod 仓库应放在游戏目录之外")
				}
			}
		}
	}
	other := "mod_repository_2"
	if key == other {
		other = "mod_repository"
	}
	if sameModPath(path, upgradeLongPath(a.repository.configuredPath(other))) {
		return errors.New("两个外部 Mod 仓库需要使用不同的目录")
	}
	return nil
}

func (a *App) SettingsChoosePath(key string) (string, error) {
	if key == "kk_root" || key == "kks_root" {
		return a.ChooseGamePath(strings.TrimSuffix(key, "_root"), false)
	}
	label := softwarePathLabels[key]
	if label == "" {
		return "", errors.New("设置目录无效")
	}
	<-a.ready
	current, err := a.SettingsRead()
	if err != nil {
		return "", err
	}
	options := runtime.OpenDialogOptions{Title: a.uiTemplate("选择 {v0}", a.uiText(label)), DefaultDirectory: current.Paths[key]}
	var chosen string
	if name := softwareToolNames[key]; name != "" {
		options.DefaultDirectory = filepath.Dir(upgradeFirst(current.Paths[key], current.DetectedTools[key]))
		options.Filters = []runtime.FileFilter{{DisplayName: label, Pattern: name}}
		chosen, err = a.openFileDialog(options)
	} else {
		chosen, err = a.openDirectoryDialog(options)
	}
	return chosen, err
}

func (a *App) SettingsOpenPath(key string) error {
	snapshot, err := a.SettingsRead()
	if err != nil {
		return err
	}
	path := snapshot.Paths[key]
	if softwareToolNames[key] != "" {
		if path != "" {
			path = filepath.Dir(path)
		}
	}
	if key == "resource_browser_cache_dir" && path == "" {
		path = a.repository.defaultIndex
		if _, err := settingsDirectory(path, true); err != nil {
			return err
		}
	}
	if key == "out_unpack" || key == "out_pack" {
		if _, err := settingsDirectory(path, true); err != nil {
			return err
		}
	}
	return a.ShareOpenFolder(path)
}

func (a *App) SettingsSetUnpackSource(value bool) error {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	settings, err := a.archive.settings()
	if err != nil {
		return err
	}
	settings.Source = value
	_, err = a.saveArchiveSettingsLocked(settings)
	return err
}

func (a *App) SettingsSetWorkers(group string, workers int) error {
	limits := modWorkerLimits()
	if workers < 1 {
		return errors.New("并发数无效")
	}
	switch group {
	case "scan":
		if workers <= 8 {
			return a.updateSoftwarePreferences(func(p *softwarePreferences) { p.ScanWorkers = workers })
		}
	case "card", "scene":
		return a.repository.setSoftwareWorkerCount(group, workers, limits)
	}
	return errors.New("并发数超出当前系统上限")
}

func (a *App) SettingsSetLanguage(language string) error {
	if !softwareLanguages[language] {
		return errors.New("界面语言无效")
	}
	return a.updateSoftwarePreferences(func(p *softwarePreferences) { p.Language = language })
}

func (a *App) SettingsActiveLanguage() string {
	a.software.mu.Lock()
	defer a.software.mu.Unlock()
	return upgradeFirst(a.software.startLanguage, "zh-CN")
}
