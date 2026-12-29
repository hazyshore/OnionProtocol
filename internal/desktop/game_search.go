package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

type GameInstall struct {
	Game     string `json:"game"`
	Path     string `json:"path"`
	Exe      string `json:"exe"`
	Previous string `json:"previous"`
	Problem  string `json:"problem"`
	Adjusted bool   `json:"adjusted,omitempty"`
}

type GameSearchResult struct {
	Matches []GameInstall `json:"matches"`
	Drive   string        `json:"drive"`
	Visited int           `json:"visited"`
	Stopped bool          `json:"stopped"`
}

type gameSearchState struct {
	mu     sync.Mutex
	id     string
	cancel context.CancelFunc
}

func (a *App) CancelGameSearch(id string) {
	s := &a.gameSearch
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cancel != nil && (s.id == id || id == "") {
		s.cancel()
	}
}

func localGameDrives() ([]string, error) {
	mask, err := windows.GetLogicalDrives()
	if err != nil {
		return nil, err
	}
	var drives []string
	for i := 0; i < 26; i++ {
		if mask&(1<<i) == 0 {
			continue
		}
		drive := fmt.Sprintf("%c:\\", 'A'+i)
		ptr, _ := windows.UTF16PtrFromString(drive)
		if windows.GetDriveType(ptr) == windows.DRIVE_FIXED {
			drives = append(drives, drive)
		}
	}
	return drives, nil
}

// Portable repacks often have no registry entry. Look at drive roots and
// common library folders as well, without recursively enumerating them.
func gameSearchLocations(drives []string) (hints, folders []string) {
	for _, key := range []string{`SOFTWARE\illusion\Koikatu\Koikatu`, `SOFTWARE\illusion\KoikatsuSunshine\KoikatsuSunshine`, `SOFTWARE\illusion\Koikatsu\Koikatsu`} {
		for _, hive := range []registry.Key{registry.CURRENT_USER, registry.LOCAL_MACHINE} {
			for _, view := range []uint32{registry.WOW64_32KEY, registry.WOW64_64KEY} {
				k, err := registry.OpenKey(hive, key, registry.QUERY_VALUE|view)
				if err != nil {
					continue
				}
				for _, name := range []string{"INSTALLDIR", "INSTALLDIR_HFP"} {
					if dir, _, err := k.GetStringValue(name); err == nil {
						hints = append(hints, strings.Trim(dir, `" `))
					}
				}
				k.Close()
			}
		}
	}
	for _, drive := range drives {
		for _, folder := range []string{"", "Games", "Game", "游戏", "ILLUSION", "Program Files", "Program Files (x86)", `SteamLibrary\steamapps\common`, `Steam\steamapps\common`, `Program Files (x86)\Steam\steamapps\common`} {
			folders = append(folders, filepath.Join(drive, folder))
		}
	}
	if home, err := os.UserHomeDir(); err == nil {
		folders = append(folders, filepath.Join(home, "Downloads"), filepath.Join(home, "Desktop"), filepath.Join(home, "Games"))
	}
	return hints, folders
}

func searchGameDirectory(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.IsDir() && info.Mode()&(os.ModeSymlink|os.ModeIrregular) == 0
}

func skipGameFolder(entry os.DirEntry) bool {
	if !entry.IsDir() || entry.Type()&(os.ModeSymlink|os.ModeIrregular) != 0 {
		return true
	}
	switch strings.ToLower(entry.Name()) {
	case "$recycle.bin", "system volume information", "windows", "windowsapps", "winsxs", "node_modules", ".git", "onionprotocol_backups", "$windows.~bt":
		return true
	}
	return false
}

// Read in batches to stay responsive even in folders with many thousands of cards.
func scanGameFolder(ctx context.Context, dir string, pending []string, check func(string) bool) []string {
	file, err := os.Open(dir)
	if err != nil {
		return pending
	}
	defer file.Close()
	base := len(pending)
	for ctx.Err() == nil {
		entries, readErr := file.ReadDir(256)
		for _, entry := range entries {
			if entry.IsDir() {
				if !skipGameFolder(entry) {
					pending = append(pending, filepath.Join(dir, entry.Name()))
				}
				continue
			}
			name := entry.Name()
			if len(name) < 4 || !strings.EqualFold(name[len(name)-4:], ".exe") {
				continue
			}
			for _, names := range settingsGameExecutables {
				if slices.ContainsFunc(names, func(exe string) bool { return strings.EqualFold(exe, name) }) && check(dir) {
					// No need to enumerate assets, mods or cards below a valid game.
					return pending[:base]
				}
			}
		}
		if readErr != nil {
			break
		}
	}
	return pending
}

func (a *App) SearchGameInstalls(id string, deep bool) (GameSearchResult, error) {
	s := &a.gameSearch
	s.mu.Lock()
	if s.cancel != nil {
		s.cancel()
	}
	ctx, cancel := context.WithCancel(context.Background())
	s.id, s.cancel = id, cancel
	s.mu.Unlock()
	defer func() {
		cancel()
		s.mu.Lock()
		if s.id == id {
			s.cancel = nil
		}
		s.mu.Unlock()
	}()
	drives, err := localGameDrives()
	if err != nil {
		return GameSearchResult{}, err
	}
	hints, folders := gameSearchLocations(drives)
	return a.findGames(ctx, drives, hints, folders, deep, func(result GameSearchResult) {
		if a.ctx != nil && ctx.Err() == nil {
			runtime.EventsEmit(a.ctx, "onion:game-search", id, result)
		}
	}), nil
}

func (a *App) findGames(ctx context.Context, drives, hints, folders []string, deep bool, report func(GameSearchResult)) GameSearchResult {
	out := GameSearchResult{Matches: []GameInstall{}}
	wanted := map[string]string{}
	for game := range settingsGameExecutables {
		path := a.repository.configuredPath(game + "_root")
		if path == "" || a.checkSoftwareGameRoot(game, path) != nil {
			wanted[game] = path
			hints = append(hints, a.gamePathHints(game)...)
			if path != "" {
				folders = append(folders, filepath.Dir(path))
			}
		}
	}
	if len(wanted) == 0 {
		return out
	}
	local := func(path string) bool {
		return filepath.IsAbs(path) && slices.ContainsFunc(drives, func(d string) bool { return strings.EqualFold(filepath.VolumeName(path), filepath.VolumeName(d)) })
	}
	seen := map[string]bool{}
	check := func(dir string) bool {
		if ctx.Err() != nil || !local(dir) || filepath.Dir(dir) == dir {
			return false
		}
		game := detectSoftwareGameRoot(dir)
		if game == "" {
			return false
		}
		prior, ok := wanted[game]
		if !ok {
			return true
		}
		root, err := filepath.EvalSymlinks(dir)
		if err != nil || !local(root) {
			return false
		}
		key := strings.ToLower(root)
		if valid, ok := seen[key]; ok {
			return valid
		}
		item := GameInstall{Game: game, Path: root, Exe: gameExecutable(game, root), Previous: prior}
		if err := a.checkSoftwareGameRoot(game, root); err != nil {
			item.Problem = err.Error()
		}
		out.Matches = append(out.Matches, item)
		seen[key] = item.Problem == ""
		return seen[key]
	}
	for _, dir := range hints {
		if local(dir) && searchGameDirectory(dir) {
			check(filepath.Clean(dir))
		}
	}
	for _, parent := range folders {
		if ctx.Err() != nil {
			break
		}
		if !local(parent) || !searchGameDirectory(parent) {
			continue
		}
		entries, _ := os.ReadDir(parent)
		for _, e := range entries {
			if ctx.Err() != nil {
				break
			}
			if !skipGameFolder(e) {
				check(filepath.Join(parent, e.Name()))
			}
		}
	}

	if deep {
		report(out)
		last := time.Now()
		for _, drive := range drives {
			if ctx.Err() != nil {
				break
			}
			out.Drive = drive
			pending := []string{drive}
			for len(pending) > 0 && ctx.Err() == nil {
				n := len(pending) - 1
				dir := pending[n]
				pending = pending[:n]
				out.Visited++
				if time.Since(last) > 300*time.Millisecond {
					report(out)
					last = time.Now()
				}
				before := len(out.Matches)
				pending = scanGameFolder(ctx, dir, pending, check)
				if len(out.Matches) != before {
					report(out)
				}
			}
		}
	}
	out.Stopped = ctx.Err() != nil
	return out
}

func (a *App) UseGameInstall(game, path, previous string) (string, error) {
	if len(settingsGameExecutables[game]) == 0 || !filepath.IsAbs(path) {
		return "", errors.New("请选择有效的游戏目录")
	}
	key := game + "_root"
	if current := a.repository.configuredPath(key); current != previous || current != "" && a.checkSoftwareGameRoot(game, current) == nil {
		return "", errors.New("游戏目录已设置或已变更，请重新搜索")
	}
	return a.SettingsSetPath(key, path)
}
