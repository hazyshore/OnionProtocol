package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Only extract files the browser can use. Workspaces are per preview,
// owned by the native process, and never chosen by a frontend path.
type cardArchives struct {
	dir     string
	tool    string
	count   int
	bytes   int64
	origins map[string]string
}

func isCardArchive(path string) bool {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".zip", ".7z", ".rar":
		return true
	}
	return false
}

func (w *cardArchives) close() {
	if w.dir != "" {
		_ = os.RemoveAll(w.dir)
	}
}

func (w *cardArchives) origin(path string) string {
	for root, archive := range w.origins {
		if rel, err := modRelative(root, path); err == nil {
			return archive + " › " + rel
		}
	}
	return path
}

func (w *cardArchives) unpack(ctx context.Context, a *App, path, password string, modsOnly bool) (string, error) {
	if w.dir == "" {
		w.tool = a.archiveSevenZipPath(a.archiveConfiguredTools())
		if w.tool == "" {
			return "", errors.New("找不到 7-Zip，请在软件设置中配置压缩工具")
		}
		tmp, err := os.MkdirTemp("", "onion-card-intake-")
		if err != nil {
			return "", err
		}
		w.dir = upgradeLongPath(tmp)
		w.origins = make(map[string]string)
	}
	info, err := browserTransferInfo(path)
	if err != nil || !info.Mode().IsRegular() {
		return "", errors.New("压缩包不存在或不是普通文件")
	}
	pass := archivePasswordArg(password)
	raw, err := runArchiveTool(ctx, w.tool, w.dir, "l", "-slt", "-ba", "-sccUTF-8", pass, "--", path)
	if err != nil {
		return "", err
	}
	rows, err := archiveListing(raw)
	if err != nil {
		return "", err
	}
	selected := map[string]archiveMember{}
	var size int64
	for key, item := range rows {
		ext := strings.ToLower(filepath.Ext(item.name))
		if item.directory || !(ext == ".zipmod" || !modsOnly && ext == ".png") {
			continue
		}
		if len(selected)+w.count >= 20000 || item.size > (16<<30)-w.bytes-size {
			return "", errors.New("本批解压内容超过 20000 个文件或 16 GB，请分批处理")
		}
		size += item.size
		selected[key] = item
	}
	if len(selected) == 0 {
		if modsOnly {
			return "", errors.New("压缩包中没有 .zipmod 文件")
		}
		return "", errors.New("压缩包中没有 PNG 或 .zipmod 文件")
	}
	if current, e := os.Stat(path); e != nil || !browserTransferUnchanged(info, current) {
		return "", errors.New("压缩包已变化，请重新拖入")
	}
	target, err := os.MkdirTemp(w.dir, "pack-")
	if err != nil {
		return "", err
	}
	// A bad member or password can leave a partial extraction. Do not keep
	// those bytes alongside the other successfully staged packages.
	defer func() {
		if _, ok := w.origins[target]; !ok {
			_ = os.RemoveAll(target)
		}
	}()
	args := []string{"x", "-y", "-aos", "-sccUTF-8", pass, "-o" + target, "-ir!*.zipmod"}
	if !modsOnly {
		args = append(args, "-ir!*.png")
	}
	args = append(args, "--", path)
	if _, err = runArchiveTool(ctx, w.tool, w.dir, args...); err != nil {
		return "", fmt.Errorf("解压失败，请检查密码和文件完整性：%w", err)
	}
	if err = verifyArchiveTree(target, selected); err != nil {
		return "", err
	}
	w.bytes += size
	w.count += len(selected)
	w.origins[target] = path
	return target, ctx.Err()
}
