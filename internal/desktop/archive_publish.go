package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

func archiveUniquePath(path string) (string, error) {
	if _, err := os.Lstat(path); errors.Is(err, os.ErrNotExist) {
		return path, nil
	} else if err != nil {
		return "", err
	}
	dir, name := filepath.Dir(path), filepath.Base(path)
	ext := filepath.Ext(name)
	stem := strings.TrimSuffix(name, ext)
	for i := 1; i < 10000; i++ {
		candidate := filepath.Join(dir, fmt.Sprintf("%s_提取保留_%d%s", stem, i, ext))
		if _, err := os.Lstat(candidate); errors.Is(err, os.ErrNotExist) {
			return candidate, nil
		} else if err != nil {
			return "", err
		}
	}
	return "", errors.New("输出目录中的同名项目过多")
}

func publishArchiveOutput(ctx context.Context, pending, root string) error {
	items, err := os.ReadDir(pending)
	if err != nil {
		return err
	}
	type entry struct{ source, target string }
	moved := make([]entry, 0, len(items))
	rollback := func(original error) error {
		for i := len(moved) - 1; i >= 0; i-- {
			if err := moveModNoReplace(moved[i].target, moved[i].source); err != nil {
				original = errors.Join(original, fmt.Errorf("无法回退输出 %s：%w", moved[i].target, err))
			}
		}
		return original
	}
	for _, item := range items {
		if err := ctx.Err(); err != nil {
			return rollback(err)
		}
		target, err := archiveUniquePath(filepath.Join(root, item.Name()))
		if err != nil {
			return rollback(err)
		}
		source := filepath.Join(pending, item.Name())
		if err := moveModNoReplace(source, target); err != nil {
			return rollback(err)
		}
		moved = append(moved, entry{source, target})
	}
	if err := ctx.Err(); err != nil {
		return rollback(err)
	}
	return nil
}
