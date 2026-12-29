package desktop

import (
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"unicode"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

// Preserve the Windows error until we can distinguish an offline drive
// from a missing folder or a directory we cannot enumerate.
func readGameDirectory(path string) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Readdirnames(1)
	if errors.Is(err, io.EOF) {
		return nil
	}
	return err
}

func gameDirectoryError(path string, err error) error {
	if errors.Is(err, os.ErrPermission) {
		return errors.New("无权读取游戏目录，请检查文件夹权限")
	}
	if errors.Is(err, windows.ERROR_DIRECTORY) {
		return errors.New("该路径不是文件夹，请选择游戏目录或游戏主程序")
	}
	volume := filepath.VolumeName(path)
	if len(volume) == 2 && volume[1] == ':' {
		if _, rootErr := os.Stat(volume + string(filepath.Separator)); rootErr != nil && !errors.Is(rootErr, os.ErrPermission) {
			return fmt.Errorf("%s 盘不可用，请检查磁盘连接或盘符", strings.ToUpper(volume[:1]))
		}
	}
	if errors.Is(err, os.ErrNotExist) {
		return errors.New("游戏目录不存在，请检查是否已移动或改名")
	}
	if errors.Is(err, windows.ERROR_NOT_READY) {
		return errors.New("磁盘尚未就绪，请检查连接后重新检测")
	}
	var pe *os.PathError
	if errors.As(err, &pe) {
		err = pe.Err
	}
	return fmt.Errorf("无法读取游戏目录 · %w", err)
}

func cleanGameInput(raw string) string {
	// Windows' copy-as-path, a BOM and bidi controls pasted from chat.
	return strings.Trim(strings.TrimSpace(strings.Map(func(r rune) rune {
		if unicode.Is(unicode.Cf, r) {
			return -1
		}
		return r
	}, raw)), " \t\"“”")
}

func gameForExe(name string) string {
	for game, names := range settingsGameExecutables {
		for _, exe := range names {
			if strings.EqualFold(name, exe) {
				return game
			}
		}
	}
	return ""
}

// Inspect both explicit selections and paths pasted into Settings. Finding
// a parent never changes preferences until the user accepts it.
func (a *App) InspectGamePath(game, raw string) (GameInstall, error) {
	if game != "" && len(settingsGameExecutables[game]) == 0 {
		return GameInstall{}, errors.New("不支持的游戏版本")
	}
	clean := cleanGameInput(raw)
	if clean == "" {
		return GameInstall{}, errors.New("请选择游戏目录或游戏主程序")
	}
	path, err := normalizeSettingsPath(clean)
	if err != nil {
		return GameInstall{}, err
	}
	info, err := os.Stat(path)
	if err != nil {
		return GameInstall{}, gameDirectoryError(path, err)
	}
	if !info.IsDir() {
		detected := gameForExe(filepath.Base(path))
		if detected == "" || !info.Mode().IsRegular() {
			return GameInstall{}, errors.New("请选择 KK 或 KKS 的游戏主程序，不能使用启动器或工作室程序")
		}
		if game != "" && game != detected {
			return GameInstall{}, fmt.Errorf("这是 %s 主程序，请选择 %s 的主程序", strings.ToUpper(detected), strings.ToUpper(game))
		}
		path = filepath.Dir(path)
	}
	if err := readGameDirectory(path); err != nil {
		return GameInstall{}, gameDirectoryError(path, err)
	}
	adjusted := false
	if detectSoftwareGameRoot(path) == "" {
		if parent := softwareGameAbove(path); parent != "" {
			path = parent
			adjusted = true
		}
	}
	if game == "" {
		game = detectSoftwareGameRoot(path)
		if game == "" {
			return GameInstall{}, errors.New("未找到 KK 或 KKS 主程序，请选择游戏安装目录")
		}
	}
	if err := a.checkSoftwareGameRoot(game, path); err != nil {
		return GameInstall{}, err
	}
	return GameInstall{Game: game, Path: path, Exe: gameExecutable(game, path), Previous: a.repository.configuredPath(game + "_root"), Adjusted: adjusted}, nil
}

func (a *App) ChooseGamePath(game string, exe bool) (string, error) {
	if game != "" && len(settingsGameExecutables[game]) == 0 {
		return "", errors.New("不支持的游戏版本")
	}
	<-a.ready
	var dir string
	if game != "" {
		dir = a.repository.configuredPath(game + "_root")
		if !readableSettingsDirectory(dir) {
			dir = ""
		}
	}
	if !exe {
		return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择游戏根目录", DefaultDirectory: dir})
	}
	names := settingsGameExecutables[game]
	if game == "" {
		names = append(append([]string{}, settingsGameExecutables["kk"]...), settingsGameExecutables["kks"]...)
	}
	return a.openFileDialog(runtime.OpenDialogOptions{Title: "选择游戏主程序", DefaultDirectory: dir, Filters: []runtime.FileFilter{
		{DisplayName: "游戏主程序", Pattern: strings.Join(names, ";")},
		{DisplayName: "可执行文件", Pattern: "*.exe"},
	}})
}

// Derive a small set of paths from saved locations. Do not enumerate the
// game tree, the contents of a card library, or disconnected drives.
func (a *App) gamePathHints(game string) []string {
	var hints []string
	seen := map[string]bool{}
	add := func(path string) {
		path = filepath.Clean(cleanGameInput(path))
		key := strings.ToLower(path)
		if filepath.IsAbs(path) && filepath.Dir(path) != path && !seen[key] {
			seen[key] = true
			hints = append(hints, path)
		}
	}
	root := cleanGameInput(a.repository.configuredPath(game + "_root"))
	add(root)
	if gameForExe(filepath.Base(root)) != "" {
		add(filepath.Dir(root))
	}
	fromChild := func(path string) {
		path = filepath.Clean(cleanGameInput(path))
		for i := 0; i < 8 && filepath.IsAbs(path) && filepath.Dir(path) != path; i++ {
			switch strings.ToLower(filepath.Base(path)) {
			case "mods", "userdata", "bepinex", "abdata":
				add(filepath.Dir(path))
			}
			path = filepath.Dir(path)
		}
	}
	fromChild(root)
	for _, sub := range settingsGameSubdirs {
		fromChild(a.repository.configuredPath(game + "_" + sub.key))
	}
	if l := a.library; l != nil {
		l.mu.Lock()
		fromChild(l.state.Root)
		for _, path := range l.roots[:min(32, len(l.roots))] {
			fromChild(path)
		}
		l.mu.Unlock()
	}
	return hints
}

func (a *App) GamePathSuggestions() []GameInstall {
	var matches []GameInstall
	seen := map[string]bool{}
	for _, game := range []string{"kk", "kks"} {
		for _, path := range a.gamePathHints(game) {
			key := normalizedModKey(path)
			if seen[key] {
				continue
			}
			seen[key] = true
			detected := detectSoftwareGameRoot(path)
			if detected == "" {
				continue
			}
			previous := a.repository.configuredPath(detected + "_root")
			if previous != "" && a.checkSoftwareGameRoot(detected, previous) == nil {
				continue
			}
			if item, err := a.InspectGamePath(detected, path); err == nil {
				matches = append(matches, item)
			}
		}
	}
	return matches
}

func (a *App) checkStartupGamePaths() {
	for _, game := range []string{"kk", "kks"} {
		if path := a.repository.configuredPath(game + "_root"); path != "" {
			if err := a.checkSoftwareGameRoot(game, path); err != nil {
				a.logs.add("软件设置", "%s · %s · %v", strings.ToUpper(game), path, err)
			}
		}
	}
}
