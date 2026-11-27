package desktop

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
)

func consolidateArchiveVolumes(ctx context.Context, root string) error {
	type key struct{ format, base string }
	type part struct {
		path  string
		first bool
	}
	groups := map[key][]part{}
	if err := filepath.WalkDir(root, func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if entry.Type().IsRegular() {
			volume := parseArchiveVolume(entry.Name())
			if volume.format != "" {
				k := key{volume.format, volume.base}
				first := volume.part == -1 || volume.format != "zip" && volume.part == 1
				groups[k] = append(groups[k], part{path, first})
			}
		}
		return nil
	}); err != nil {
		return err
	}
	for _, volumes := range groups {
		var directory string
		firstCount := 0
		for _, volume := range volumes {
			if volume.first {
				directory = filepath.Dir(volume.path)
				firstCount++
			}
		}
		if firstCount != 1 {
			continue
		}
		for _, volume := range volumes {
			if err := ctx.Err(); err != nil {
				return err
			}
			if filepath.Dir(volume.path) != directory {
				_ = moveModNoReplace(volume.path, filepath.Join(directory, filepath.Base(volume.path)))
			}
		}
	}
	return nil
}

func extractNestedArchives(ctx context.Context, tool, content, scratch, image string, unlock *archiveUnlock) ([]string, error) {
	var warnings []string
	rejected := map[string]bool{}
	for depth := 0; depth < 15; depth++ {
		if err := consolidateArchiveVolumes(ctx, content); err != nil {
			return warnings, err
		}
		groups, err := collectArchiveSources(ctx, []string{content}, false, nil)
		if err != nil {
			break
		}
		hits := 0
		for index, group := range groups {
			if rejected[group.files[0].path()] {
				continue
			}
			stage := filepath.Join(scratch, fmt.Sprintf("inner-%d-%d", depth, index))
			if err := os.Mkdir(stage, 0o700); err != nil {
				return warnings, err
			}
			paths := make([]string, 0, len(group.files))
			for _, file := range group.files {
				paths = append(paths, file.path())
			}
			archives, err := materializeArchives(ctx, paths, stage, image, unlock.passwords)
			if err != nil {
				rejected[group.files[0].path()] = true
				warnings = append(warnings, "内层文件保留："+group.files[0].rel)
				continue
			}
			extracted := filepath.Join(stage, "content")
			if len(archives) != 1 {
				rejected[group.files[0].path()] = true
				continue
			}
			if err := unlock.extract(ctx, tool, extracted, archives[0], group.files[0].rel); err != nil {
				rejected[group.files[0].path()] = true
				if errors.Is(err, errArchivePasswordSkipped) {
					warnings = append(warnings, "已跳过密码输入，保留内层文件："+group.files[0].rel)
				} else if filepath.Ext(group.files[0].rel) == "" {
					warnings = append(warnings, "未能解开无后缀内层压缩包："+group.files[0].rel)
				}
				continue
			}
			if err := publishArchiveOutput(ctx, extracted, group.directory); err != nil {
				return warnings, err
			}
			for _, file := range group.files {
				// These files were created inside our private extraction tree.
				if !archiveRemoveUnchanged(file) {
					rejected[file.path()] = true
				}
			}
			hits++
		}
		if hits == 0 {
			break
		}
	}
	return warnings, ctx.Err()
}
