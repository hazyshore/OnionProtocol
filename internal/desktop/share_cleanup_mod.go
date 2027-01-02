package desktop

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

type shareModProjection struct {
	members      map[string]*zip.File
	restructured bool
}

func projectShareMod(reader *zip.Reader) (shareModProjection, error) {
	projection := shareModProjection{members: map[string]*zip.File{}}
	prefix := ""
	common := true
	for _, member := range reader.File {
		if member.FileInfo().IsDir() {
			continue
		}
		name := strings.ReplaceAll(member.Name, "\\", "/")
		part, _, split := strings.Cut(name, "/")
		if !split {
			common = false
		}
		if prefix == "" {
			prefix = part
		} else if prefix != part {
			common = false
		}
	}
	if common && prefix != "" {
		projection.restructured = true
		prefix += "/"
	} else {
		prefix = ""
	}
	for _, member := range reader.File {
		if member.FileInfo().IsDir() {
			continue
		}
		if !member.Mode().IsRegular() {
			return projection, errors.New("Mod 包内有非常规文件")
		}
		name := strings.ReplaceAll(member.Name, "\\", "/")
		name = strings.TrimPrefix(name, prefix)
		rel, ok := shareLocal(name)
		if !ok {
			return projection, errors.New("Mod 包内路径无效")
		}
		key := strings.ToLower(filepath.ToSlash(rel))
		if projection.members[key] != nil {
			return projection, fmt.Errorf("Mod 包内路径重复：%s", name)
		}
		projection.members[key] = member
	}
	if len(projection.members) == 0 {
		return projection, errors.New("空 Mod 包")
	}
	return projection, nil
}

type sharePackedTree struct {
	root  string
	files map[string]shareInputFile
	dirs  []string
}

func inspectSharePackedTree(ctx context.Context, source string) (sharePackedTree, error) {
	result := sharePackedTree{root: source, files: map[string]shareInputFile{}}
	var layout cleanupModLayout
	handle, err := os.OpenRoot(source)
	if err != nil {
		return result, err
	}
	defer handle.Close()
	err = fs.WalkDir(handle.FS(), ".", func(p string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if err = ctx.Err(); err != nil {
			return err
		}
		if p == "." {
			return nil
		}
		if _, ok := shareLocal(p); !ok {
			return fmt.Errorf("Mod 目录有无效路径：%s", p)
		}
		st, err := entry.Info()
		if err != nil {
			return err
		}
		if st.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return fmt.Errorf("Mod 目录包含链接：%s", p)
		}
		if st.IsDir() {
			if !strings.HasPrefix(strings.ToLower(p)+"/", "abdata/") {
				return errors.New(cleanupMixedMod)
			}
			result.dirs = append(result.dirs, filepath.FromSlash(p))
			return nil
		}
		if !st.Mode().IsRegular() {
			return fmt.Errorf("Mod 目录有非常规文件：%s", p)
		}
		key := strings.ToLower(filepath.ToSlash(p))
		if _, exists := result.files[key]; exists {
			return fmt.Errorf("Mod 目录有重复路径：%s", p)
		}
		result.files[key] = shareInputFile{source, filepath.FromSlash(p), st}
		layout.add(key, st.Size())
		return nil
	})
	if err != nil {
		return result, err
	}
	if err := layout.check(); err != nil {
		return result, err
	}
	manifest, ok := result.files["manifest.xml"]
	if !ok {
		return result, errors.New(cleanupInvalidMod)
	}
	f, err := manifest.open()
	if err != nil {
		return result, err
	}
	defer f.Close()
	_, err = cleanupManifest(f)
	return result, err
}

func shareZipProjectionKeys[T any](items map[string]T) []string {
	keys := make([]string, 0, len(items))
	for key := range items {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	return keys
}

func shareTreeDigest(ctx context.Context, tree sharePackedTree) (string, error) {
	hash := sha256.New()
	var length [4]byte
	for _, key := range shareZipProjectionKeys(tree.files) {
		entry := tree.files[key]
		relative := filepath.ToSlash(entry.rel)
		binary.LittleEndian.PutUint32(length[:], uint32(len(relative)))
		hash.Write(length[:])
		io.WriteString(hash, relative)
		f, err := entry.open()
		if err != nil {
			return "", err
		}
		_, err = io.Copy(hash, shareStream(ctx, f, "hash", relative, entry.info.Size()))
		f.Close()
		if err != nil {
			return "", err
		}
	}
	return fmt.Sprintf("%x", hash.Sum(nil)), nil
}

func writeNormalizedShareMod(ctx context.Context, item *ShareEntry, destination string) (string, error) {
	if item.pack {
		tree, err := inspectSharePackedTree(ctx, item.file.path())
		if err != nil {
			return "", err
		}
		var size int64
		for _, source := range tree.files {
			size += source.info.Size()
		}
		if size != item.Bytes {
			return "", errors.New("Mod 目录在预览后发生变化，请重新扫描")
		}
		err = shareZip(destination, func(writer *zip.Writer) error {
			for _, key := range shareZipProjectionKeys(tree.files) {
				source := tree.files[key]
				f, err := source.open()
				if err != nil {
					return err
				}
				err = shareZipFile(writer, source.rel, shareStream(ctx, f, "pack", source.rel, source.info.Size()))
				f.Close()
				if err != nil {
					return err
				}
			}
			return ctx.Err()
		})
		return "packed", err
	}
	file, err := item.file.open()
	if err != nil {
		return "", err
	}
	defer file.Close()
	reader, err := zip.NewReader(file, item.file.info.Size())
	if err != nil {
		return "", err
	}
	projection, err := projectShareMod(reader)
	if err != nil {
		return "", err
	}
	if _, err = projection.cleanupManifest(item.file.rel); err != nil {
		return "", err
	}
	if !projection.restructured {
		err = shareWriteNew(destination, func(out *os.File) error {
			_, err := io.Copy(out, shareStream(ctx, file, "copy", "", item.Bytes))
			return errors.Join(err, ctx.Err())
		})
		return "standardized", err
	}
	err = shareZip(destination, func(writer *zip.Writer) error {
		for _, key := range shareZipProjectionKeys(projection.members) {
			member := projection.members[key]
			header := member.FileHeader
			full := strings.ReplaceAll(header.Name, "\\", "/")
			_, header.Name, _ = strings.Cut(full, "/")
			out, err := writer.CreateRaw(&header)
			if err != nil {
				return err
			}
			in, err := member.OpenRaw()
			if err != nil {
				return err
			}
			if _, err = io.Copy(out, shareStream(ctx, in, "pack", member.Name, int64(member.CompressedSize64))); err != nil {
				return err
			}
		}
		return ctx.Err()
	})
	return "restructured", err
}

func actualShareZIPMembers(z *zip.Reader) (map[string]*zip.File, error) {
	members := map[string]*zip.File{}
	for _, member := range z.File {
		if member.FileInfo().IsDir() {
			continue
		}
		path, ok := shareLocal(member.Name)
		if !ok || !member.Mode().IsRegular() {
			return nil, errors.New("整理后的 Mod 包含无效条目")
		}
		key := strings.ToLower(filepath.ToSlash(path))
		if members[key] != nil {
			return nil, errors.New("整理后的 Mod 包含重名条目")
		}
		members[key] = member
	}
	return members, nil
}

func verifyShareZIPContents(ctx context.Context, group map[string]*zip.File, readSource func(string) (io.ReadCloser, error)) error {
	for name, member := range group {
		if err := ctx.Err(); err != nil {
			return err
		}
		source, err := readSource(name)
		if err != nil {
			return err
		}
		inputHash, err := shareFileHash(shareStream(ctx, source, "source", name, member.FileInfo().Size()))
		source.Close()
		if err != nil {
			return err
		}
		out, err := member.Open()
		if err != nil {
			return err
		}
		outHash, err := shareFileHash(shareStream(ctx, out, "target", name, member.FileInfo().Size()))
		out.Close()
		if err != nil {
			return err
		}
		if inputHash != outHash {
			return fmt.Errorf("Mod 成员校验失败：%s", name)
		}
	}
	return nil
}

func verifyNormalizedShareMod(ctx context.Context, item *ShareEntry, destination string) (sharePackedTree, error) {
	tree := sharePackedTree{}
	target, err := shareSingleFile(destination)
	if err != nil {
		return tree, err
	}
	f, err := target.open()
	if err != nil {
		return tree, err
	}
	defer f.Close()
	if _, err = inspectMod(f, target.info.Size()); err != nil {
		return tree, err
	}
	mod, err := zip.NewReader(f, target.info.Size())
	if err != nil {
		return tree, err
	}
	output, err := actualShareZIPMembers(mod)
	if err != nil {
		return tree, err
	}
	hasData := false
	for name := range output {
		if strings.Contains("/"+name, "/abdata/") {
			hasData = true
			break
		}
	}
	if !hasData {
		return tree, errors.New("整理后的 Mod 缺少 abdata，已保留原件")
	}
	if item.pack {
		tree, err = inspectSharePackedTree(ctx, item.file.path())
		if err != nil {
			return tree, err
		}
		if len(tree.files) != len(output) {
			return tree, errors.New("Mod 目录与整理结果的文件数不一致")
		}
		err = verifyShareZIPContents(ctx, output, func(name string) (io.ReadCloser, error) {
			src, ok := tree.files[name]
			if !ok {
				return nil, fmt.Errorf("Mod 目录缺少条目：%s", name)
			}
			return src.open()
		})
		return tree, err
	}
	original, err := item.file.open()
	if err != nil {
		return tree, err
	}
	defer original.Close()
	z, err := zip.NewReader(original, item.file.info.Size())
	if err != nil {
		return tree, err
	}
	projection, err := projectShareMod(z)
	if err != nil {
		return tree, err
	}
	if len(projection.members) != len(output) {
		return tree, errors.New("原 Mod 与整理结果的文件数不一致")
	}
	err = verifyShareZIPContents(ctx, output, func(name string) (io.ReadCloser, error) {
		member := projection.members[name]
		if member == nil {
			return nil, fmt.Errorf("原 Mod 缺少条目：%s", name)
		}
		return member.Open()
	})
	return tree, err
}

func removeVerifiedShareTree(ctx context.Context, item *ShareEntry, tree sharePackedTree) error {
	parent, err := os.OpenRoot(item.file.root)
	if err != nil {
		return err
	}
	defer parent.Close()
	info, err := parent.Lstat(item.file.rel)
	if err != nil || !info.IsDir() || info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || !os.SameFile(info, item.file.info) {
		return errors.New("Mod 源目录在校验后发生变化")
	}
	handle, err := parent.OpenRoot(item.file.rel)
	if err != nil {
		return err
	}
	defer handle.Close()
	if err = ctx.Err(); err != nil {
		return err
	}
	now, err := inspectSharePackedTree(ctx, tree.root)
	if err != nil || len(now.files) != len(tree.files) || len(now.dirs) != len(tree.dirs) {
		return errors.New("Mod 源目录在校验后发生变化")
	}
	for key, before := range tree.files {
		after, ok := now.files[key]
		if !ok || !os.SameFile(before.info, after.info) || !before.info.ModTime().Equal(after.info.ModTime()) || before.info.Size() != after.info.Size() {
			return errors.New("Mod 源目录在校验后发生变化")
		}
	}
	// Remove only the verified entries. Newly added or inaccessible files remain.
	for _, entry := range tree.files {
		if err = handle.Remove(entry.rel); err != nil {
			return err
		}
	}
	slices.SortFunc(tree.dirs, func(a, b string) int { return len(b) - len(a) })
	for _, dir := range tree.dirs {
		if err = handle.Remove(dir); err != nil {
			return err
		}
	}
	if err = handle.Close(); err != nil {
		return err
	}
	return parent.Remove(item.file.rel)
}
