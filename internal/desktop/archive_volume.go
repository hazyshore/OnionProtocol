package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

var archiveOuterParts = regexp.MustCompile(`(?i)(.+)_part[0-9]+(?:_提取保留_([0-9]+))?$`)

type archiveVolumeName struct {
	base   string
	format string
	part   int
}

func parseArchiveVolume(name string) archiveVolumeName {
	if parts := archiveRARPart.FindStringSubmatchIndex(name); len(parts) != 0 {
		number, _ := strconv.Atoi(name[parts[2]:parts[3]])
		return archiveVolumeName{name[:parts[0]], "rar-parts", number}
	}
	if parts := archiveNumbered.FindStringIndex(name); len(parts) != 0 {
		number, _ := strconv.Atoi(name[parts[0]+1:])
		return archiveVolumeName{name[:parts[0]], "numbered", number}
	}
	if parts := archiveSplitSuffix.FindStringSubmatchIndex(name); len(parts) != 0 {
		number, _ := strconv.Atoi(name[parts[3]:])
		kind := strings.ToLower(name[parts[2]:parts[3]])
		if kind == "r" {
			return archiveVolumeName{name[:parts[0]], "rar", number + 2}
		}
		return archiveVolumeName{name[:parts[0]], "zip", number}
	}
	ext := strings.ToLower(filepath.Ext(name))
	switch ext {
	case ".rar":
		return archiveVolumeName{name[:len(name)-4], "rar", 1}
	case ".zip":
		return archiveVolumeName{name[:len(name)-4], "zip", -1}
	}
	return archiveVolumeName{name, "", 0}
}

func archiveFamily(ctx context.Context, path string) string {
	name := filepath.Base(path)
	if footer, wrapped, err := readArchiveOnion(path); wrapped && err == nil {
		return "onion:" + footer.Package
	}
	if archiveMediaFile(name) {
		if reader, err := zip.OpenReader(path); err == nil {
			defer reader.Close()
			if len(reader.File) == 1 {
				part := parseArchiveVolume(reader.File[0].Name)
				if archiveNestedName.MatchString(reader.File[0].Name) {
					if outer := archiveOuterParts.FindStringSubmatch(strings.TrimSuffix(name, filepath.Ext(name))); len(outer) != 0 {
						return "media-nested:" + strings.ToLower(outer[1]) + ":" + outer[2]
					}
					return "media-nested"
				}
				if part.format == "numbered" || part.format == "rar-parts" {
					generation := ""
					if outer := archiveOuterParts.FindStringSubmatch(strings.TrimSuffix(name, filepath.Ext(name))); len(outer) != 0 {
						generation = outer[2]
					}
					return "media:" + part.format + ":" + strings.ToLower(part.base) + ":" + generation
				}
			}
		}
		if file, err := os.Open(path); err == nil {
			part, _ := findLegacyStoredVolume(ctx, file)
			_ = file.Close()
			if part.name != "" {
				info := parseArchiveVolume(part.name)
				return "media:stored:" + info.format + ":" + strings.ToLower(info.base)
			}
		}
	}
	part := parseArchiveVolume(name)
	return part.format + ":" + strings.ToLower(part.base)
}

func discoverArchiveVolumes(source string) ([]string, error) {
	dir := filepath.Dir(source)
	base := parseArchiveVolume(filepath.Base(source))
	if base.format == "" {
		return []string{source}, nil
	}
	items, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	paths := map[int]string{}
	var numbers []int
	for _, item := range items {
		if !item.Type().IsRegular() {
			continue
		}
		part := parseArchiveVolume(item.Name())
		if part.format != base.format || !strings.EqualFold(part.base, base.base) {
			continue
		}
		if _, exists := paths[part.part]; exists {
			return nil, errors.New("存在重复的分卷编号")
		}
		paths[part.part] = filepath.Join(dir, item.Name())
		if part.part > 0 {
			numbers = append(numbers, part.part)
		}
	}
	firstPart := 1
	if base.format == "zip" {
		firstPart = -1
	}
	if paths[firstPart] == "" {
		return nil, errors.New("未找到首卷")
	}
	slices.Sort(numbers)
	for i, number := range numbers {
		if number != i+1 {
			return nil, fmt.Errorf("分卷不完整，缺少第 %d 卷", i+1)
		}
	}
	ordered := []string{paths[firstPart]}
	for _, number := range numbers {
		if number != firstPart {
			ordered = append(ordered, paths[number])
		}
	}
	return ordered, nil
}

func archiveRelatedSources(ctx context.Context, selected string) []string {
	family := archiveFamily(ctx, selected)
	if !strings.HasPrefix(family, "onion:") && !strings.HasPrefix(family, "media") {
		if items, err := discoverArchiveVolumes(selected); err == nil {
			return items
		}
		return []string{selected}
	}
	dir := filepath.Dir(selected)
	items, err := os.ReadDir(dir)
	if err != nil {
		return []string{selected}
	}
	paths := []string{selected}
	for _, item := range items {
		path := filepath.Join(dir, item.Name())
		if ctx.Err() != nil {
			break
		}
		if item.Type().IsRegular() && !sameModPath(path, selected) && archiveFamily(ctx, path) == family {
			paths = append(paths, path)
		}
	}
	return paths
}

func archiveSignature(path string) bool {
	file, err := os.Open(path)
	if err != nil {
		return false
	}
	defer file.Close()
	var head [8]byte
	n, err := io.ReadFull(file, head[:])
	if err != nil && n < 4 {
		return false
	}
	for _, magic := range []string{"PK\x03\x04", "PK\x05\x06", "7z\xbc\xaf\x27\x1c", "Rar!\x1a\x07"} {
		if bytes.HasPrefix(head[:n], []byte(magic)) {
			return true
		}
	}
	return false
}

func archiveProtectedInput(path string) bool {
	input, err := shareSingleFile(path)
	if err != nil {
		return false
	}
	if meta, err := shareCardMeta(input); err == nil && meta != nil {
		return true
	}
	file, err := input.open()
	if err != nil {
		return false
	}
	defer file.Close()
	manifest, err := inspectMod(file, input.info.Size())
	return err == nil && strings.EqualFold(strings.Trim(manifest.ManifestPath, "/\\"), "manifest.xml")
}
