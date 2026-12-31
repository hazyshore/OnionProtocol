package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"

	"golang.org/x/sys/windows"
)

func upgradeIsZipMod(name string) bool {
	return strings.HasSuffix(strings.TrimSuffix(strings.ToLower(name), ".disabled"), ".zipmod")
}

// Stream all entries, including ones the mod index normally skips. A successful
// central-directory read alone does not verify the compressed payloads.
func upgradeVerifyZipMod(ctx context.Context, file *os.File, size int64, transfer *upgradeTransfer) error {
	z, err := zip.NewReader(file, size)
	if err != nil {
		return errors.New("ZipMod 压缩包结构无效")
	}
	var manifest *zip.File
	var expanded uint64
	for _, member := range z.File {
		if member.FileInfo().IsDir() {
			continue
		}
		if member.UncompressedSize64 > uint64(upgradeMaxFile)*4-expanded {
			return errors.New("ZipMod 解压数据超过限制")
		}
		expanded += member.UncompressedSize64
		name := strings.ReplaceAll(member.Name, "\\", "/")
		if strings.EqualFold(path.Base(name), "manifest.xml") && (manifest == nil || len(name) < len(manifest.Name)) {
			manifest = member
		}
	}
	if manifest == nil || manifest.UncompressedSize64 > 2<<20 {
		return errors.New("ZipMod 缺少可读的 manifest.xml")
	}
	var xmlData bytes.Buffer
	for _, member := range z.File {
		if err := transfer.wait(ctx); err != nil {
			return err
		}
		if member.FileInfo().IsDir() {
			continue
		}
		reader, err := member.Open()
		if err != nil {
			return errors.New("ZipMod 内部文件无法打开")
		}
		crc := crc32.NewIEEE()
		var w io.Writer = crc
		if member == manifest {
			w = io.MultiWriter(crc, &xmlData)
		}
		n, err := io.Copy(w, upgradeStream{ctx, reader, transfer})
		closeErr := reader.Close()
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if err != nil || closeErr != nil || uint64(n) != member.UncompressedSize64 || crc.Sum32() != member.CRC32 {
			return errors.New("ZipMod 内部文件解压或 CRC32 校验失败")
		}
	}
	if _, err := parseModManifest(xmlData.Bytes()); err != nil {
		return errors.New("ZipMod 的 manifest.xml 无法解析或缺少 GUID")
	}
	return nil
}

// On the game volume new files occupy staging before being renamed. Originals
// coexist with backups until commit. Include extra cache copies used by each
// configured transport and reserve room for the replacement batch journal.
func upgradeSpaceEstimate(groups []upgradeSelectedPack, prefs upgradePreferences, aria bool) (uint64, int) {
	var total uint64
	unknown := 0
	var peak uint64
	for _, pack := range groups {
		var ftpCopies []uint64
		for _, item := range pack.items {
			total += 8192 + uint64(max(0, item.LocalSize))
			if item.Action == "extra" || item.Cached {
				continue
			}
			if item.RemoteSize < 0 {
				unknown++
				continue
			}
			n := uint64(item.RemoteSize)
			total += n
			if prefs.P2P && pack.torrent != nil {
				total += n
			}
			var ftp, retain bool
			for _, raw := range item.remote.addresses() {
				u, err := url.Parse(raw)
				if err != nil {
					continue
				}
				if u.Scheme == "ftp" && u.User != nil {
					ftp = true
				} else if aria && (u.Scheme == "http" || u.Scheme == "https" || u.Scheme == "ftp") {
					retain = true
				}
			}
			if retain {
				total += n
			} else if ftp {
				ftpCopies = append(ftpCopies, n)
			}
		}
		// FTP prefixes are removed after verification. At most one per
		// active worker coexists with the growing staged files.
		slices.Sort(ftpCopies)
		var extra uint64
		for _, n := range ftpCopies[max(0, len(ftpCopies)-max(1, prefs.DirectWorkers)):] {
			extra += n
		}
		peak = max(peak, extra)
	}
	return total + peak, unknown
}

func upgradeAvailableSpace(root string) (uint64, error) {
	dir, err := windows.UTF16PtrFromString(filepath.Clean(root) + string(filepath.Separator))
	if err != nil {
		return 0, err
	}
	var available uint64
	err = windows.GetDiskFreeSpaceEx(dir, &available, nil, nil)
	return available, err
}

func upgradeRequireSpace(available, needed uint64) error {
	if available < needed {
		return fmt.Errorf("游戏所在磁盘空间不足，预计至少需要 %.1f MiB，当前可用 %.1f MiB", float64(needed)/(1<<20), float64(available)/(1<<20))
	}
	return nil
}
