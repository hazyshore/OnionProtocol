package desktop

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

type ModSideloaderCleanup struct {
	Attempted bool     `json:"sideloader_cache_cleanup_attempted"`
	Deleted   []string `json:"sideloader_cache_deleted"`
	Missing   []string `json:"sideloader_cache_missing"`
	Errors    []string `json:"sideloader_cache_errors"`
	Skipped   string   `json:"sideloader_cache_skipped_reason"`
}

func (r *modRepository) gamesClosed() error {
	if r.checkGames != nil {
		return r.checkGames()
	}
	return ensureModGamesClosed()
}

func (r *modRepository) clearSideloaderCaches(sources []ModSource) ModSideloaderCleanup {
	result := ModSideloaderCleanup{Attempted: true, Deleted: []string{}, Missing: []string{}, Errors: []string{}}
	if err := r.gamesClosed(); err != nil {
		result.Skipped = err.Error()
		return result
	}
	seen := make(map[string]bool)
	for _, game := range []string{"kk", "kks"} {
		path := r.configuredPath(game + "_bepinex")
		if path == "" {
			for _, source := range sources {
				if source.Key == game+"_mods" && filepath.IsAbs(source.Root) {
					path = filepath.Join(filepath.Dir(source.Root), "BepInEx")
					break
				}
			}
		}
		if path == "" {
			continue
		}
		if !filepath.IsAbs(path) {
			result.Errors = append(result.Errors, path+"：BepInEx 必须为绝对路径")
			continue
		}
		resolved, err := filepath.EvalSymlinks(path)
		if err == nil {
			path = resolved
		} else if !errors.Is(err, fs.ErrNotExist) {
			result.Errors = append(result.Errors, fmt.Sprintf("%s：%v", path, err))
			continue
		}
		path = filepath.Clean(path)
		key := normalizedModKey(path)
		if seen[key] {
			continue
		}
		seen[key] = true
		cache := filepath.Join(path, "cache")
		switch err := removeModGameCache(path); {
		case errors.Is(err, fs.ErrNotExist):
			result.Missing = append(result.Missing, cache)
		case err != nil:
			result.Errors = append(result.Errors, fmt.Sprintf("%s：%v", cache, err))
		default:
			result.Deleted = append(result.Deleted, cache)
		}
	}
	return result
}

func removeModGameCache(path string) error {
	// Paths are derived from the configured BepInEx installation. Keep every
	// removal relative to that open directory and never walk a reparse point.
	if !filepath.IsAbs(path) || !strings.EqualFold(filepath.Base(path), "BepInEx") {
		return errors.New("无法确认 BepInEx 安装目录")
	}
	root, err := os.OpenRoot(path)
	if err != nil {
		return err
	}
	defer root.Close()
	info, err := root.Lstat("cache")
	if err != nil {
		return err
	}
	if !info.IsDir() || info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
		return errors.New("缓存路径不是普通目录")
	}
	var entries []string
	if err := fs.WalkDir(root.FS(), "cache", func(name string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("缓存目录包含链接")
		}
		entries = append(entries, name)
		return nil
	}); err != nil {
		return err
	}
	slices.Reverse(entries)
	for _, entry := range entries {
		if err := root.Remove(filepath.FromSlash(entry)); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
	}
	return nil
}

func (r *modRepository) finishArchive(result ModActionResult, batch ModArchiveBatch, sources []ModSource) (ModActionResult, error) {
	if result.Count > 0 {
		batch.ModSideloaderCleanup = r.clearSideloaderCaches(sources)
		result.Sideloader = &batch.ModSideloaderCleanup
		result.Warnings = append(result.Warnings, batch.Errors...)
		if batch.Skipped != "" {
			result.Warnings = append(result.Warnings, batch.Skipped)
		}
	}
	return result, saveModBatch(batch)
}
