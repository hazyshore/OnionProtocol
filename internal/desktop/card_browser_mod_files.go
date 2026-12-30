package desktop

import (
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// Automatic search is local to the extracted package. Never recursively
// enumerate a character library or arbitrary ancestors of a user's card.
func nearbyCardModDirs(cardFile string) []string {
	dir := filepath.Dir(cardFile)
	var roots []string
	for level := 0; level < 5 && filepath.Dir(dir) != dir; level++ {
		roots = append(roots, filepath.Join(dir, "mods"))
		switch strings.ToLower(filepath.Base(dir)) {
		case "female", "male", "chara", "userdata", "coordinate", "studio", "scene", "cards", "card", "characters", "女性", "男性", "性别未识别", "角色卡", "服装卡", "场景卡", "卡片":
			dir = filepath.Dir(dir)
		default:
			// A package can also put a custom-named character directory
			// alongside mods. Only check its immediate sibling.
			if level == 0 && filepath.Dir(filepath.Dir(dir)) != filepath.Dir(dir) {
				roots = append(roots, filepath.Join(filepath.Dir(dir), "mods"))
			}
			return roots
		}
	}
	return roots
}

func (a *App) findCardModFiles(ctx context.Context, plan *cardModPlan, paths []string, nearby bool, inspect func(string, string)) error {
	if len(paths) > 4096 {
		return errors.New("一次最多拖入 4096 个 Mod 或文件夹")
	}
	visited := map[string]bool{}
	maxEntries, maxMods := 4096, 256
	if len(paths) > 0 {
		maxEntries, maxMods = 50000, 4096
	}
	blocked := []string{}
	for _, key := range []string{"kk_mods", "kks_mods", "mod_repository", "mod_repository_2"} {
		if root := a.repository.configuredPath(key); root != "" {
			blocked = append(blocked, upgradeLongPath(root))
		}
	}
	var visit func(string, string, int)
	visit = func(path, source string, depth int) {
		if ctx.Err() != nil {
			return
		}
		if maxEntries <= 0 || maxMods <= 0 {
			plan.Limited = true
			return
		}
		if !filepath.IsAbs(path) || filepath.Dir(path) == path {
			plan.Invalid++
			return
		}
		if strings.EqualFold(filepath.Ext(path), ".zipmod") {
			if stat, err := os.Lstat(path); err == nil && !stat.IsDir() {
				maxMods--
				inspect(path, source)
				return
			}
		}
		if source == "nearby" {
			for _, base := range blocked {
				if _, err := modRelative(base, path); err == nil || sameModPath(base, path) {
					return
				}
			}
		}
		if visited[normalizedModKey(path)] {
			return
		}
		stat, err := browserTransferInfo(path)
		if err != nil || !stat.IsDir() {
			if source == "drop" {
				plan.Invalid++
			}
			return
		}
		visited[normalizedModKey(path)] = true
		dir, err := os.Open(path)
		if err != nil {
			plan.Invalid++
			return
		}
		defer dir.Close()
		for ctx.Err() == nil {
			entries, err := dir.ReadDir(128)
			for _, item := range entries {
				if maxEntries <= 0 || maxMods <= 0 {
					plan.Limited = true
					return
				}
				maxEntries--
				if item.Type()&(os.ModeSymlink|os.ModeIrregular) != 0 {
					continue
				}
				full := filepath.Join(path, item.Name())
				if item.IsDir() {
					if depth > 0 && !strings.HasPrefix(item.Name(), ".") && !strings.EqualFold(item.Name(), "_DuplicateArchive") && !strings.EqualFold(item.Name(), "OnionProtocol_Backups") {
						visit(full, source, depth-1)
					}
				} else if strings.EqualFold(filepath.Ext(item.Name()), ".zipmod") {
					maxMods--
					inspect(full, source)
				}
			}
			if err != nil {
				if err != io.EOF {
					plan.Invalid++
				}
				return
			}
		}
	}
	for _, path := range paths {
		visit(upgradeLongPath(filepath.Clean(path)), "drop", 12)
	}
	if nearby {
		file := cardBrowserFullPath(plan.card)
		for _, dir := range nearbyCardModDirs(file) {
			visit(dir, "nearby", 6)
		}
		// Give packaged mods priority over loose files in a very large card folder.
		if maxEntries > 1024 {
			maxEntries = 1024
		}
		visit(filepath.Dir(file), "nearby", 0)
	}
	return ctx.Err()
}
