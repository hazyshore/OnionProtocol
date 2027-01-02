package desktop

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf8"

	"golang.org/x/sys/windows"
)

var gameManualDirs = map[string]string{
	"main": "manual", "studio": "manual_s", "vr": "manual_v", "theater": "manual_vt",
}

// Distributions use different names, including translated titles. Never take a
// file name from the webview or search inside the manual's asset directories.
func gameManual(root, target, language string) string {
	folder, ok := gameManualDirs[target]
	if !ok {
		return ""
	}
	dir, err := upgradeTarget(root, folder, false)
	if err != nil {
		return ""
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return ""
	}
	best, rank := "", -1
	for _, entry := range entries {
		name := strings.ToLower(entry.Name())
		ext := filepath.Ext(name)
		if ext != ".html" && ext != ".htm" {
			continue
		}
		path, err := upgradeTarget(dir, entry.Name(), false)
		if err != nil {
			continue
		}
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() {
			continue
		}
		base := strings.TrimSuffix(name, ext)
		score := 0
		switch {
		case base == "manual_"+strings.ToLower(language):
			score = 5
		case base == "manual_"+strings.Split(language, "-")[0]:
			score = 4
		case strings.HasPrefix(language, "zh") && (strings.Contains(base, "中文") || strings.Contains(base, "手册") || strings.Contains(base, "手冊")):
			score = 3
		case language == "ja-JP" && strings.Contains(base, "お読み"):
			score = 3
		case base == "index" || base == "manual" || base == "manual_en":
			score = 2
		case strings.Contains(base, "お読み"):
			score = 1
		}
		if score > rank {
			best, rank = path, score
		}
	}
	return best
}

func (a *App) OpenGameManual(game, expectedRoot, target string) error {
	root, err := a.menuRoot(game)
	if err != nil {
		return err
	}
	if root != expectedRoot {
		return errors.New("游戏目录已改变，请重新读取")
	}
	file := gameManual(root, target, a.SettingsActiveLanguage())
	if file == "" {
		return os.ErrNotExist
	}
	path, err := windows.UTF16PtrFromString(file)
	if err != nil {
		return err
	}
	return windows.ShellExecute(0, nil, path, nil, nil, windows.SW_SHOWNORMAL)
}

type GameOption struct {
	Enabled  bool   `json:"enabled"`
	Revision string `json:"revision"`
	Depends  bool   `json:"depends"`
	Locked   bool   `json:"locked"`
	ids      []string
}

// The original launcher switches plugin files, not their internal preferences.
// Use the inventory IDs so the plugin manager can verify snapshots and roll back.
func gameOptions(inv PluginInventory) (map[string]GameOption, bool) {
	options := map[string]GameOption{}
	if !inv.Ready {
		return options, false
	}
	for _, id := range []string{"console", "sfw", "experimental"} {
		if cfg, err := readLauncherConfig(inv, id); err == nil {
			options[id] = cfg.option
		}
	}
	if !inv.Scanned {
		return options, true
	}
	rescan := false
	files := make(map[string][]PluginRecord)
	for _, p := range inv.Records {
		if strings.HasPrefix(strings.ToLower(p.Relative), "plugins/") {
			key := strings.ToLower(pluginEnabledName(p.File))
			files[key] = append(files[key], p)
		}
	}
	for id, name := range map[string]string{"rim": "rimremover", "autosave": "autosave", "post": "postprocessingeffect"} {
		matches := files[name+".dll"]
		if id != "post" {
			matches = append(matches, files[inv.Game+"_"+name+".dll"]...)
		}
		if len(matches) != 1 {
			continue
		}
		if id == "post" {
			runtime := files["postprocessingruntime.dll"]
			if len(runtime) > 1 {
				continue
			}
			matches = append(matches, runtime...)
		}
		opt := GameOption{Enabled: true}
		for _, p := range matches {
			// The original launcher can rename a DLL while our inventory is cached.
			info, err := os.Lstat(p.Path)
			if err != nil || !info.Mode().IsRegular() || info.Size() != p.snapshot.Size || info.ModTime().UnixNano() != p.snapshot.MTime {
				rescan = true
				break
			}
			opt.ids = append(opt.ids, p.ID)
			opt.Enabled = opt.Enabled && p.Enabled
			opt.Depends = opt.Depends || len(p.UsedBy) > 0
			opt.Locked = opt.Locked || p.Protection.locked() && p.Enabled
		}
		if len(opt.ids) == len(matches) {
			opt.Revision = strings.Join(opt.ids, ":")
			options[id] = opt
		}
	}
	return options, rescan
}

type launcherConfig struct {
	option     GameOption
	path       string
	raw        []byte
	start, end int
}

// Locate a single boolean value in the requested section. Preserve all other
// sections, whitespace, BOM and line endings, even for repeated key names.
func launcherBool(raw []byte, section, key string) (int, int, bool, error) {
	if !utf8.Valid(raw) {
		return 0, 0, false, errGameChanged
	}
	data := strings.TrimPrefix(string(raw), "\ufeff")
	offset := len(raw) - len(data)
	active, value := false, false
	start, end := -1, 0
	for _, line := range strings.Split(data, "\n") {
		s := strings.TrimSpace(line)
		if strings.HasPrefix(s, "[") {
			active = s == "["+section+"]"
		}
		if before, after, ok := strings.Cut(line, "="); active && ok && strings.TrimSpace(before) == key {
			token := strings.TrimSpace(after)
			if start >= 0 || (!strings.EqualFold(token, "true") && !strings.EqualFold(token, "false")) {
				return 0, 0, false, errGameChanged
			}
			start = offset + len(before) + 1 + strings.Index(after, token)
			end = start + len(token)
			value = strings.EqualFold(token, "true")
		}
		offset += len(line) + 1
	}
	if start < 0 {
		return 0, 0, false, errGameChanged
	}
	return start, end, value, nil
}

func readLauncherConfig(inv PluginInventory, id string) (cfg launcherConfig, err error) {
	var file, section, key string
	switch id {
	case "console":
		file, section, key = "config/BepInEx.cfg", "Logging.Console", "Enabled"
	case "sfw":
		patcher, e := upgradeTarget(inv.BepInEx, "patchers/KK_SFW_Patcher.dll", false)
		if e != nil || !completionFileExists(patcher) {
			return cfg, errGameChanged
		}
		file, section, key = "config/KK_SFW.cfg", "General", "Disable NSFW content"
	case "experimental":
		folder, e := upgradeTarget(inv.BepInEx, "LauncherEN", false)
		if e != nil {
			return cfg, e
		}
		if info, e := os.Stat(folder); e != nil || !info.IsDir() {
			return cfg, errGameChanged
		}
		file = "LauncherEN/ilikebleeding.txt"
	default:
		return cfg, errGameChanged
	}
	cfg.path, err = upgradeTarget(inv.BepInEx, file, false)
	if err != nil {
		return cfg, err
	}
	cfg.raw, err = readGameFile(cfg.path)
	if errors.Is(err, os.ErrNotExist) && id != "console" {
		cfg.option.Revision = "missing"
		return cfg, nil
	}
	if err != nil {
		return cfg, err
	}
	cfg.option.Revision = gameRevision(cfg.path, cfg.raw)
	if id == "experimental" {
		cfg.option.Enabled = true
	} else {
		cfg.start, cfg.end, cfg.option.Enabled, err = launcherBool(cfg.raw, section, key)
	}
	return cfg, err
}

func (a *App) SaveGameOption(game, expectedRoot, id, revision string, enabled, confirm bool) (err error) {
	ctx, done, err := a.repository.beginJob("游戏启动台", "保存启动选项", &err)
	if err != nil {
		return err
	}
	defer done()
	inv, err := a.pluginLocation(game)
	if err != nil {
		return err
	}
	if inv.root != expectedRoot {
		return errors.New("游戏目录已改变，请重新读取")
	}
	if err = gameWritable(inv.root); err != nil {
		return err
	}
	if id == "rim" || id == "autosave" || id == "post" {
		a.stopPluginStartupScans()
		inv = a.PluginInventory(game)
		options, _ := gameOptions(inv)
		opt, ok := options[id]
		if !ok || opt.Revision != revision || opt.Enabled == enabled {
			return errGameChanged
		}
		operation := "disable"
		if enabled {
			operation = "enable"
		}
		result, e := a.changePlugins(ctx, inv, operation, opt.ids, false, confirm)
		if e != nil {
			return e
		}
		if result.Batch.Status != "completed" {
			return errors.New(strings.Join(result.Batch.Errors, "\n"))
		}
		return nil
	}
	cfg, err := readLauncherConfig(inv, id)
	if err != nil {
		return err
	}
	if cfg.option.Revision != revision || cfg.option.Enabled == enabled {
		return errGameChanged
	}
	if revision == "missing" {
		content := "[General]\r\n\r\nDisable NSFW content = true\r\n"
		if id == "experimental" {
			content = "This file indicates that this game accepts experimental updates.\r\nPlease delete this file to stop accepting experimental updates.\r\n"
		}
		return shareWriteNew(cfg.path, func(f *os.File) error { _, e := f.WriteString(content); return e })
	}
	if id == "experimental" {
		if err = backupGameConfig(inv.root, cfg.path, cfg.raw); err != nil {
			return err
		}
		if current, e := readGameFile(cfg.path); e != nil || !bytes.Equal(current, cfg.raw) {
			return errGameChanged
		}
		return os.Remove(cfg.path)
	}
	rel, err := modRelative(inv.root, cfg.path)
	if err != nil {
		return err
	}
	return replaceGameConfig(inv.root, rel, cfg.raw, cfg.render(enabled))
}

func (cfg launcherConfig) render(enabled bool) []byte {
	next := append([]byte(nil), cfg.raw[:cfg.start]...)
	next = strconv.AppendBool(next, enabled)
	return append(next, cfg.raw[cfg.end:]...)
}
