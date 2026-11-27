package desktop

import (
	"archive/zip"
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

type ArchiveUnpackOptions struct {
	Passwords    []string `json:"passwords"`
	DeleteSource bool     `json:"delete_source"`
	KeepTemp     bool     `json:"keep_temp"`
	Preserve     bool     `json:"preserve"`
}

type archiveSourceGroup struct {
	directory string
	relative  string
	files     []shareInputFile
}

var archiveNumbered = regexp.MustCompile(`(?i)\.[0-9]{3,}$`)
var archiveRARPart = regexp.MustCompile(`(?i)\.part([0-9]+)\.rar$`)
var archiveSplitSuffix = regexp.MustCompile(`(?i)\.([rz])[0-9]{2,3}$`)
var archiveNestedName = regexp.MustCompile(`(?i)^nested_L[2-4]_[0-9]+\.7z$`)

func archiveFileCandidate(name string) bool {
	ext := strings.ToLower(filepath.Ext(name))
	return ext == ".7z" || ext == ".zip" || ext == ".rar" ||
		archiveNumbered.MatchString(name) || archiveSplitSuffix.MatchString(name) || archiveMediaFile(name)
}

func collectArchiveSources(ctx context.Context, paths []string, preserve bool, relativeParents map[string]string) ([]archiveSourceGroup, error) {
	var groups []archiveSourceGroup
	groupIDs := map[string]int{}
	seen := map[string]bool{}
	parents := map[string]string{}
	if preserve {
		for path, relative := range relativeParents {
			if relative == "." || relative == "" {
				continue
			}
			clean, err := archiveSafeMember(relative)
			if err != nil {
				return nil, errors.New("待解包队列的相对目录无效")
			}
			parents[normalizedModKey(path)] = filepath.FromSlash(clean)
		}
	}
	add := func(path, relative string) {
		if seen[normalizedModKey(path)] || archiveProtectedInput(path) {
			return
		}
		input, err := shareSingleFile(path)
		if err != nil {
			return
		}
		seen[normalizedModKey(path)] = true
		key := normalizedModKey(filepath.Dir(path)) + "\x00" + strings.ToLower(relative) + "\x00" + archiveFamily(ctx, path)
		index, exists := groupIDs[key]
		if !exists {
			index = len(groups)
			groupIDs[key] = index
			groups = append(groups, archiveSourceGroup{directory: filepath.Dir(path), relative: relative})
		}
		groups[index].files = append(groups[index].files, input)
	}
	for _, path := range paths {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		info, err := os.Lstat(path)
		if err != nil {
			return nil, fmt.Errorf("待解包项目无法访问：%s", filepath.Base(path))
		}
		if info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return nil, errors.New("待解包项目包含链接")
		}
		if !info.IsDir() {
			for _, related := range archiveRelatedSources(ctx, path) {
				add(related, parents[normalizedModKey(path)])
			}
			continue
		}
		err = filepath.WalkDir(path, func(name string, entry fs.DirEntry, visitErr error) error {
			if visitErr != nil {
				return visitErr
			}
			if err := ctx.Err(); err != nil {
				return err
			}
			if entry.IsDir() && strings.HasPrefix(entry.Name(), ".onion-") {
				return filepath.SkipDir
			}
			if !entry.Type().IsRegular() || !archiveFileCandidate(entry.Name()) && !(filepath.Ext(entry.Name()) == "" && archiveSignature(name)) {
				return nil
			}
			if archiveMediaFile(entry.Name()) {
				_, wrapped, _ := readArchiveOnion(name)
				if !wrapped {
					reader, err := zip.OpenReader(name)
					if err != nil {
						if !strings.HasPrefix(archiveFamily(ctx, name), "media:stored:") {
							return nil
						}
					} else {
						_ = reader.Close()
					}
				}
			}
			relative := ""
			if preserve {
				relative, _ = filepath.Rel(path, filepath.Dir(name))
				if relative == "." {
					relative = ""
				}
			}
			add(name, relative)
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	if len(groups) == 0 {
		return nil, errors.New("没有找到待解包的文件")
	}
	return groups, nil
}

func unwrapLegacyVolume(ctx context.Context, source, staging string) ([]string, bool, error) {
	if !archiveMediaFile(source) {
		return nil, false, nil
	}
	reader, err := zip.OpenReader(source)
	if err != nil {
		path, err := recoverLegacyVolume(ctx, source, staging)
		if err != nil || path == "" {
			return nil, path != "", err
		}
		return []string{path}, true, nil
	}
	defer reader.Close()
	if len(reader.File) == 0 {
		return nil, true, errors.New("媒体封装中没有分卷")
	}
	var outputs []string
	for _, member := range reader.File {
		name, err := archiveSafeMember(member.Name)
		if err != nil || strings.Contains(name, "/") || !member.Mode().IsRegular() ||
			!archiveFileCandidate(name) || archiveMediaFile(name) {
			return nil, true, errors.New("媒体封装内分卷无效")
		}
		target := filepath.Join(staging, name)
		err = shareWriteNew(target, func(out *os.File) error {
			in, err := member.Open()
			if err != nil {
				return err
			}
			defer in.Close()
			n, err := io.Copy(out, shareReader{ctx, in})
			if err == nil && uint64(n) != member.UncompressedSize64 {
				err = errors.New("媒体封装中分卷大小不符")
			}
			return errors.Join(err, ctx.Err())
		})
		if err != nil {
			return nil, true, err
		}
		outputs = append(outputs, target)
	}
	return outputs, true, nil
}

func materializeArchives(ctx context.Context, paths []string, stage, image string, passwords []string) ([]string, error) {
	type onionGroup struct {
		count int
		parts map[int]bool
	}
	groups := map[string]onionGroup{}
	legacy := filepath.Join(stage, "legacy")
	if err := os.Mkdir(legacy, 0o700); err != nil {
		return nil, err
	}
	var inputs []string
	for _, path := range paths {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		footer, wrapped, err := readArchiveOnion(path)
		if err != nil {
			return nil, fmt.Errorf("%s：%w", filepath.Base(path), err)
		}
		if wrapped {
			group, exists := groups[footer.Package]
			if !exists {
				group = onionGroup{count: footer.Count, parts: map[int]bool{}}
				groups[footer.Package] = group
				if err := os.Mkdir(filepath.Join(stage, "pkg-"+footer.Package), 0o700); err != nil {
					return nil, err
				}
			}
			if group.count != footer.Count || group.parts[footer.Part] {
				return nil, errors.New("Onion 包分卷重复或总数不一致")
			}
			var output string
			target := filepath.Join(stage, "pkg-"+footer.Package)
			candidates := passwords
			if footer.Mode == "builtin" || footer.Mode == "image" {
				candidates = []string{""}
			} else if len(candidates) > 1 {
				candidates = candidates[1:]
			}
			for _, password := range candidates {
				output, err = openArchiveOnion(ctx, path, target, stage, footer, password, image)
				if err == nil || !errors.Is(err, errOnionAuthentication) {
					break
				}
			}
			if err != nil {
				return nil, fmt.Errorf("%s：%w", filepath.Base(path), err)
			}
			group.parts[footer.Part] = true
			inputs = append(inputs, output)
		} else if unpacked, ok, err := unwrapLegacyVolume(ctx, path, legacy); ok || err != nil {
			if err != nil {
				return nil, fmt.Errorf("%s：%w", filepath.Base(path), err)
			}
			inputs = append(inputs, unpacked...)
		} else {
			inputs = append(inputs, path)
		}
	}
	for _, group := range groups {
		if len(group.parts) != group.count {
			return nil, fmt.Errorf("Onion 包分卷不完整，已读到 %d / %d 个分卷", len(group.parts), group.count)
		}
	}
	seen := map[string]bool{}
	var first []string
	for _, input := range inputs {
		parts, err := discoverArchiveVolumes(input)
		if err != nil {
			return nil, fmt.Errorf("%s：%w", filepath.Base(input), err)
		}
		path := parts[0]
		if key := normalizedModKey(path); !seen[key] {
			seen[key] = true
			first = append(first, path)
		}
	}
	return first, nil
}

func archivePasswords(values []string) []string {
	result := []string{""}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if !strings.ContainsAny(value, "\x00\r\n") && !slices.Contains(result, value) {
			result = append(result, value)
		}
	}
	return result
}

func unpackArchiveGroup(ctx context.Context, tool, repair, root, image string, group archiveSourceGroup, options ArchiveUnpackOptions, unlock *archiveUnlock) (output, warning string, partial bool, resultErr error) {
	work, err := os.MkdirTemp(root, ".onion-unpack-")
	if err != nil {
		return "", "", false, err
	}
	var repairedFiles []string
	var original string
	var preserveOriginal bool
	name := group.files[0].rel
	if len(group.files) == 1 && archiveStandaloneName(name) {
		path := group.files[0].path()
		if _, wrapped, _ := readArchiveOnion(path); !wrapped {
			original = path
		}
	}
	defer func() {
		keepWork := options.KeepTemp
		var notes []string
		if warning != "" {
			notes = append(notes, warning)
		}
		if ctx.Err() == nil {
			for _, rebuilt := range repairedFiles {
				path, err := copyArchiveFallback(ctx, rebuilt, root)
				if err != nil {
					keepWork = true
					notes = append(notes, fmt.Sprintf("无法复制修复件，已保留在 %s（%v）", rebuilt, err))
				} else {
					output = root
					notes = append(notes, "已保留无法解包的修复件："+path)
				}
			}
			if preserveOriginal && len(repairedFiles) == 0 {
				path := original
				var err error
				if !sameModPath(filepath.Dir(original), root) {
					path, err = copyArchiveFallback(ctx, original, root)
				}
				if err != nil {
					notes = append(notes, fmt.Sprintf("无法复制到输出目录，原文件仍保留在 %s（%v）", original, err))
				} else {
					output = root
					notes = append(notes, "已保留未能解包的文件："+path)
				}
			}
		}
		if keepWork {
			notes = append(notes, "临时文件保留在 "+work)
		} else {
			_ = os.RemoveAll(work)
		}
		warning = strings.Join(notes, "。")
	}()
	uncommitted := filepath.Join(work, "output")
	if err := os.Mkdir(uncommitted, 0o700); err != nil {
		return "", "", false, err
	}
	inputs := make([]string, 0, len(group.files))
	for _, file := range group.files {
		inputs = append(inputs, file.path())
	}
	var failures []string
	completed := 0
	for round := 0; len(inputs) > 0; round++ {
		if round >= 4 {
			return "", "", false, errors.New("套层超过可处理范围")
		}
		stage := filepath.Join(work, fmt.Sprintf("round-%d", round))
		if err := os.Mkdir(stage, 0o700); err != nil {
			return "", "", false, err
		}
		archives, err := materializeArchives(ctx, inputs, stage, image, unlock.passwords)
		if err != nil {
			if original == "" || round != 0 || ctx.Err() != nil {
				return "", "", false, err
			}
			archives = []string{original}
		}
		inputs = nil
		for i, source := range archives {
			extracted := filepath.Join(stage, fmt.Sprintf("extract-%d", i))
			var rebuilt string
			var err error
			if original != "" && archiveStandaloneName(filepath.Base(source)) {
				rebuilt, err = extractArchiveWithRepair(ctx, tool, repair, extracted, source, name, unlock)
			} else {
				err = unlock.extract(ctx, tool, extracted, source, name)
			}
			if err != nil {
				if ctx.Err() != nil {
					return "", "", false, ctx.Err()
				}
				if rebuilt != "" {
					repairedFiles = append(repairedFiles, rebuilt)
				} else if original != "" && !errors.Is(err, errArchivePasswordSkipped) {
					preserveOriginal = true
				}
				failures = append(failures, fmt.Sprintf("%s：%v", filepath.Base(source), err))
				continue
			}
			if archiveNestedName.MatchString(filepath.Base(source)) {
				items, err := os.ReadDir(extracted)
				if err != nil {
					return "", "", false, err
				}
				if len(items) == 1 && items[0].Type().IsRegular() && strings.HasPrefix(items[0].Name(), "shell_L") && archiveMediaFile(items[0].Name()) {
					inputs = append(inputs, filepath.Join(extracted, items[0].Name()))
					continue
				}
			}
			if err := publishArchiveOutput(ctx, extracted, uncommitted); err != nil {
				return "", "", false, err
			}
			completed++
		}
	}
	if completed == 0 {
		return "", "", false, fmt.Errorf("未生成解包结果：%s", strings.Join(failures, "；"))
	}
	nestedWarnings, err := extractNestedArchives(ctx, tool, uncommitted, work, image, unlock)
	if err != nil {
		return "", "", false, err
	}
	failures = append(failures, nestedWarnings...)
	if err := publishArchiveOutput(ctx, uncommitted, root); err != nil {
		return "", "", false, err
	}
	warnings := failures
	if options.DeleteSource && len(failures) == 0 {
		failed := 0
		for _, file := range group.files {
			if !archiveRemoveUnchanged(file) {
				failed++
			}
		}
		if failed > 0 {
			warnings = append(warnings, fmt.Sprintf("%d 个源文件未能删除", failed))
		}
	}
	return root, strings.Join(warnings, "。"), len(failures) != 0, nil
}

func archiveStandaloneName(name string) bool {
	part := parseArchiveVolume(name)
	return part.format == "" || part.format == "zip" && part.part < 0 || part.format == "rar" && part.part == 1
}

func copyArchiveFallback(ctx context.Context, source, root string) (string, error) {
	target, err := archiveUniquePath(filepath.Join(root, filepath.Base(source)))
	if err != nil {
		return "", err
	}
	if err := archiveCopyNew(ctx, source, target); err != nil {
		return "", err
	}
	return target, nil
}
