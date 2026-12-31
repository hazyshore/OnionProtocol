package desktop

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

type GameModStats struct {
	Files     int     `json:"files"`
	Bytes     int64   `json:"bytes"`
	Duplicate int     `json:"duplicate"`
	Bad       int     `json:"bad"`
	Updated   float64 `json:"updated"`
}

type GamePluginIssue struct {
	Name    string   `json:"name"`
	Reasons []string `json:"reasons"`
	Failed  bool     `json:"failed"`
}

type GameDiagnostics struct {
	Folders    map[string]string `json:"folders"`
	Executable string            `json:"executable"`
	Version    string            `json:"version"`
	BepInEx    string            `json:"bepinex"`
	Core       bool              `json:"core"`
	Display    bool              `json:"display"`
	Scanned    bool              `json:"scanned"`
	Sideloader bool              `json:"sideloader"`
	Plugins    int               `json:"plugins"`
	Enabled    int               `json:"enabled"`
	Issues     []GamePluginIssue `json:"issues"`
	Mods       *GameModStats     `json:"mods"`
	Free       *uint64           `json:"free"`
}

func (a *App) checkedGameRoot(game, expected string) (string, error) {
	root, err := a.menuRoot(game)
	if err != nil {
		return "", err
	}
	if root != expected {
		return "", errors.New("游戏目录已改变，请重新读取")
	}
	return root, nil
}

// Read the exact indexed source, not a label whose root may have changed in
// Settings. The cache has one row per file, unlike the GUID/alias index.
func (r *modRepository) gameModStats(game, root string) *GameModStats {
	if !completionFileExists(r.indexFile()) {
		return nil
	}
	db, err := r.connection()
	if err != nil {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 1500*time.Millisecond)
	defer cancel()
	var stats GameModStats
	err = db.QueryRowContext(ctx, `SELECT duplicate_count,bad_file_count,updated_at,
        (SELECT count(*) FROM zipmod_cache WHERE root=s.source_root_key),
        (SELECT coalesce(sum(size),0) FROM zipmod_cache WHERE root=s.source_root_key)
        FROM zipmod_global_sources s WHERE source_key=? AND source_root_key=?`,
		game+"_mods", normalizedModKey(root)).Scan(&stats.Duplicate, &stats.Bad, &stats.Updated, &stats.Files, &stats.Bytes)
	if err != nil {
		return nil
	}
	return &stats
}

func (a *App) GameDiagnostics(game, expected string) (GameDiagnostics, error) {
	root, err := a.checkedGameRoot(game, expected)
	if err != nil {
		return GameDiagnostics{}, err
	}
	out := GameDiagnostics{Folders: map[string]string{"root": root}, Issues: []GamePluginIssue{}}
	inv := a.PluginInventory(game)
	for id, relative := range map[string]string{"user": "UserData", "female": "UserData/chara/female", "male": "UserData/chara/male", "outfits": "UserData/coordinate", "scenes": "UserData/Studio/scene", "screens": "UserData/cap", "mods": "mods"} {
		path, e := upgradeTarget(root, relative, false)
		if e == nil && gameDirectoryExists(path) {
			out.Folders[id] = path
		}
	}
	if inv.Ready {
		if path, e := upgradeTarget(inv.BepInEx, "plugins", false); e == nil && gameDirectoryExists(path) {
			out.Folders["plugins"] = path
		}
		if core, e := upgradeTarget(inv.BepInEx, "core/BepInEx.dll", false); e == nil && completionFileExists(core) {
			out.Core = true
			out.BepInEx = aboutExecutableVersion(core)
		}
	}
	out.Executable = gameTargets(game, root)["main"]
	if out.Executable != "" {
		out.Version = aboutExecutableVersion(filepath.Join(root, out.Executable))
	}
	_, _, _, err = readGameDisplay(root)
	out.Display = err == nil
	if free, e := upgradeAvailableSpace(root); e == nil {
		out.Free = &free
	}
	out.Scanned = inv.Scanned
	for _, p := range inv.Records {
		if !strings.HasPrefix(strings.ToLower(p.Relative), "plugins/") {
			continue
		}
		out.Plugins++
		if !p.Enabled {
			continue
		}
		out.Enabled++
		if strings.EqualFold(p.File, "Sideloader.dll") || strings.EqualFold(p.File, game+"_Sideloader.dll") {
			out.Sideloader = true
		}
		if p.Compatibility == "incompatible" || len(p.Duplicates) > 0 || p.Error != "" || p.Load == "failed" {
			out.Issues = append(out.Issues, GamePluginIssue{p.File, p.Issues, p.Load == "failed"})
		}
	}
	if mods := out.Folders["mods"]; mods != "" {
		configured := a.repository.configuredPath(game + "_mods")
		if configured == "" || sameModPath(upgradeLongPath(configured), mods) {
			out.Mods = a.repository.gameModStats(game, upgradeFirst(configured, mods))
		}
	}
	return out, nil
}

func gameDirectoryExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && info.IsDir()
}

type GameLogEntry struct {
	Line    string `json:"line"`
	Count   int    `json:"count"`
	Warning bool   `json:"warning"`
	Source  string `json:"source"`
}
type GameLog struct {
	File     string         `json:"file"`
	Updated  int64          `json:"updated"`
	Tail     bool           `json:"tail"`
	Errors   int            `json:"errors"`
	Warnings int            `json:"warnings"`
	Entries  []GameLogEntry `json:"entries"`
}

var gameLogLevel = regexp.MustCompile(`(?i)^\[\s*(error|fatal|warning|warn)\s*:\s*([^\]]*)\]`)
var gameLogFailure = regexp.MustCompile(`(?i)(\b[\w.]*exception\s*:|^error\b|^fatal\b|could not load (?:file|assembly|plugin)|missing dependenc|cannot load \[|failed to load (?:assembly|plugin))`)

func (log *GameLog) analyze(raw []byte) {
	lines := strings.Split(strings.ToValidUTF8(string(raw), "�"), "\n")
	// Keep the newest errors visible even if a plugin floods the log with
	// distinct warnings. Only retain counts for entries we can display.
	seen := map[string]int{}
	var failures, warnings []GameLogEntry
	if log.Tail && len(lines) > 1 {
		lines = lines[1:]
	}
	for i := len(lines) - 1; i >= 0; i-- {
		s := strings.TrimSpace(strings.TrimPrefix(lines[i], "\ufeff"))
		if s == "" {
			continue
		}
		if len(s) > 4096 {
			s = strings.ToValidUTF8(s[:4096], "�")
		}
		entry := GameLogEntry{Count: 1}
		if m := gameLogLevel.FindStringSubmatch(s); m != nil {
			entry.Warning = strings.HasPrefix(strings.ToLower(m[1]), "warn")
			entry.Source = strings.TrimSpace(m[2])
		} else if !gameLogFailure.MatchString(s) {
			continue
		}
		if entry.Warning {
			log.Warnings++
		} else {
			log.Errors++
		}
		bucket := &failures
		if entry.Warning {
			bucket = &warnings
		}
		if idx, ok := seen[s]; ok {
			(*bucket)[idx].Count++
			continue
		}
		if len(failures) >= 100 || entry.Warning && len(warnings) >= 100 {
			continue
		}
		runes := []rune(s)
		entry.Line = string(runes[:min(len(runes), 800)])
		seen[s] = len(*bucket)
		*bucket = append(*bucket, entry)
	}
	log.Entries = append(log.Entries, failures...)
	log.Entries = append(log.Entries, warnings[:min(len(warnings), 100-len(failures))]...)
}

// Limit log reads to this installation. Shared LocalLow folders may refer to
// another copy of the same game, so don't attribute those errors to this one.
func (a *App) GameLatestLog(game, expected string) (GameLog, error) {
	log := GameLog{Entries: []GameLogEntry{}}
	root, err := a.checkedGameRoot(game, expected)
	if err != nil {
		return log, err
	}
	var newest os.FileInfo
	consider := func(base, rel string) {
		file, e := upgradeTarget(base, rel, false)
		if e != nil {
			return
		}
		if info, e := os.Lstat(file); e == nil && info.Mode().IsRegular() && info.Size() > 0 && (newest == nil || info.ModTime().After(newest.ModTime())) {
			newest = info
			log.File = file
		}
	}
	if inv, e := a.pluginLocation(game); e == nil {
		consider(inv.BepInEx, "LogOutput.log")
	}
	consider(root, "output_log.txt")
	for _, name := range gameTargets(game, root) {
		consider(root, strings.TrimSuffix(name, ".exe")+"_Data/output_log.txt")
	}
	if newest == nil {
		return log, nil
	}
	log.Updated = newest.ModTime().UnixMilli()
	f, err := os.Open(log.File)
	if err != nil {
		return log, err
	}
	defer f.Close()
	data := make([]byte, min(newest.Size(), 2<<20))
	offset := newest.Size() - int64(len(data))
	log.Tail = offset > 0
	if _, err = f.ReadAt(data, offset); err != nil {
		return log, err
	}
	log.analyze(data)
	return log, nil
}
