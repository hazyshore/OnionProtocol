package desktop

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
)

func (r *modRepository) recycleOrganizedDuplicate(ctx context.Context, db *sql.DB, item ModPlanItem, scope string) (bool, error) {
	destination := filepath.Dir(item.Destination)
	// An exact catalog match must occupy the listed path. Identical bytes
	// under a different filename will not satisfy a KKManager update.
	if item.catalogMatch {
		destination = item.Destination
	}
	rel, err := modRelative(scope, destination)
	if err != nil {
		return false, err
	}
	root, err := os.OpenRoot(scope)
	if err != nil {
		return false, err
	}
	defer root.Close()
	var kept string
	var hash string
	err = fs.WalkDir(root.FS(), filepath.ToSlash(rel), func(path string, entry fs.DirEntry, walkErr error) error {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if errors.Is(walkErr, fs.ErrNotExist) {
			return nil
		}
		if walkErr != nil {
			return walkErr
		}
		if entry.IsDir() && (item.catalogMatch || path != filepath.ToSlash(rel)) {
			return fs.SkipDir
		}
		if entry.IsDir() || entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || !isModArchive(path) {
			return nil
		}
		absolute := filepath.Join(scope, filepath.FromSlash(path))
		if sameModPath(absolute, item.Path) {
			return nil
		}
		stat, err := entry.Info()
		if err != nil {
			return err
		}
		if !stat.Mode().IsRegular() || stat.Size() != item.Size {
			return nil
		}
		if hash == "" {
			hash, err = modDigest(ctx, item.Path, scope)
			if err != nil {
				return err
			}
		}
		digest, err := modDigest(ctx, absolute, scope)
		if err != nil {
			return err
		}
		if digest == hash {
			kept = absolute
			return fs.SkipAll
		}
		return nil
	})
	if err != nil || kept == "" {
		return false, err
	}
	if err := ctx.Err(); err != nil {
		return false, err
	}
	current, err := os.Lstat(item.Path)
	if err != nil {
		return false, err
	}
	if !current.Mode().IsRegular() || current.Size() != item.Size || current.ModTime().UnixNano() != item.mtime {
		return false, errors.New("待整理文件自预览以来已改变")
	}
	for _, name := range []string{item.Path, kept} {
		resolved, err := filepath.EvalSymlinks(name)
		if err != nil {
			return false, err
		}
		rootPath, err := filepath.EvalSymlinks(scope)
		if err != nil {
			return false, err
		}
		if _, err := modRelative(rootPath, resolved); err != nil {
			return false, err
		}
		if digest, err := modDigest(ctx, name, scope); err != nil || digest != hash {
			return false, errors.New("重复文件自校验以来已改变")
		}
	}
	recycle := r.recycleFile
	if recycle == nil {
		recycle = recycleModFile
	}
	if err := recycle(item.Path); err != nil {
		return false, err
	}
	if err := updateModPath(db, item.manifest, item.sourceRoot, ModSource{}, item.Path, "", ""); err != nil {
		return true, fmt.Errorf("重复文件已送入回收站，索引更新失败：%w", err)
	}
	return true, nil
}
