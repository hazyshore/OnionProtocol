package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"
)

var errUpgradeAriaSkipped = errors.New("此文件使用内置传输")

func upgradeDownloadCache(root, raw, relative string, size int64) (string, error) {
	suffix := path.Ext(relative)
	if suffix == "" || len(suffix) > 16 {
		suffix = ".download"
	}
	digest := sha256.Sum256([]byte(upgradeSourceRef(raw) + "|" + relative + "|" + strconv.FormatInt(max(0, size), 10)))
	key := hex.EncodeToString(digest[:])
	return upgradeTarget(root, path.Join(upgradeHistoryDir, ".downloads", key[:2], key+suffix), true)
}

func (a *App) upgradeAriaCache(ctx context.Context, root, binary, raw string, item UpgradeItem, transfer *upgradeTransfer, limit int) (string, error) {
	u, err := url.Parse(raw)
	if err != nil || binary == "" || item.RemoteSize < 0 || item.RemoteSize > upgradeMaxFile || (u.Scheme != "http" && u.Scheme != "https" && u.Scheme != "ftp") || strings.ContainsAny(raw, "\r\n") {
		return "", errUpgradeAriaSkipped
	}
	file, err := upgradeDownloadCache(root, raw, item.Path, item.RemoteSize)
	if err != nil {
		return "", err
	}
	rel, err := modRelative(root, filepath.Dir(file))
	if err != nil {
		return "", err
	}
	if err = safeModDir(root, rel); err != nil {
		return "", err
	}
	sidecar := file + ".aria2"
	if _, err := upgradeTarget(root, filepath.ToSlash(filepath.Join(rel, filepath.Base(sidecar))), true); err != nil {
		return "", err
	}
	finished := func() bool {
		info, err := os.Lstat(file)
		if err != nil || !info.Mode().IsRegular() || info.Size() != item.RemoteSize {
			return false
		}
		_, err = os.Lstat(sidecar)
		return errors.Is(err, os.ErrNotExist)
	}
	if finished() {
		return file, nil
	}
	args := []string{"--no-conf=true", "--enable-rpc=false", "--allow-overwrite=true", "--auto-file-renaming=false",
		"--continue=true", "--file-allocation=none", "--check-integrity=true", "--auto-save-interval=1",
		"--console-log-level=error", "--summary-interval=0", "--max-tries=1", "--connect-timeout=15", "--timeout=30", "--input-file=-"}
	if limit > 0 {
		args = append(args, fmt.Sprintf("--max-overall-download-limit=%d", limit))
	}
	for {
		if err := transfer.wait(ctx); err != nil {
			return "", err
		}
		cmd := upgradeHiddenCommand(ctx, binary, args...)
		// aria2 ignores the command-line --out for URI input lists. Use
		// per-download options so resume finds the exact shared cache file.
		cmd.Stdin = strings.NewReader(raw + "\n  dir=" + filepath.Dir(file) + "\n  out=" + filepath.Base(file) + "\n")
		if err := cmd.Start(); err != nil {
			return "", errors.New("无法启动 aria2 下载")
		}
		done := make(chan error, 1)
		go func() { done <- cmd.Wait() }()
		err := upgradeMonitorProcess(ctx, cmd, done, transfer, func() int64 {
			if info, err := os.Stat(file); err == nil {
				return info.Size()
			}
			return 0
		}, func(n int64) {
			a.repository.report("正在使用 aria2 下载", int(n), int(item.RemoteSize), item.Path)
		})
		if errors.Is(err, errUpgradePaused) {
			continue
		}
		if err != nil || !finished() {
			if ctx.Err() != nil {
				return "", ctx.Err()
			}
			return "", errors.New("aria2 下载未完成")
		}
		_ = os.Remove(sidecar + "__temp")
		return file, nil
	}
}
