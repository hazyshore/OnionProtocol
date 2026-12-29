package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash"
	"io"
	"os"
	"path"
	"path/filepath"
	"strings"
	"time"

	"golang.org/x/sys/windows"
)

// The key binds a prefix to one server, destination and checksum. For
// size-only files the journal must also match a fresh FTP MDTM response.
type upgradePrefix struct {
	Bytes int64
	SHA   string
	Stamp int64
}
type upgradePartial struct {
	file               *os.File
	meta               string
	digest             hash.Hash
	saved, total, want int64
	stamp              int64
}

func upgradePartialName(item UpgradeItem, raw string) string {
	key := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%d|%s|%d|%d|%d", upgradeSourceRef(raw), normalizedModKey(item.Target), item.RemoteSize, item.remote.SHA, item.remote.CRC, item.remote.contentCRC, item.remote.SB3U)))
	return hex.EncodeToString(key[:])
}

func upgradeReadPrefix(meta string, size int64) upgradePrefix {
	var prior upgradePrefix
	if stat, e := os.Lstat(meta); e == nil && stat.Mode().IsRegular() && stat.Size() < 1024 && readJSON(meta, &prior) == nil && prior.Bytes > 0 && prior.Bytes < size && len(prior.SHA) == 64 {
		return prior
	}
	return upgradePrefix{}
}

// A newly started batch may have a different worker order. Prefer the
// server with the most saved bytes before balancing fresh downloads.
func upgradeResumeCandidate(root string, item UpgradeItem, sources []string) int {
	best := -1
	var longest int64
	for i, raw := range sources {
		if !strings.HasPrefix(raw, "ftp:") {
			continue
		}
		name := upgradePartialName(item, raw)
		meta, err := upgradeTarget(root, path.Join(upgradeHistoryDir, ".downloads", name[:2], name+".ftpstate"), true)
		if err != nil {
			continue
		}
		if p := upgradeReadPrefix(meta, item.RemoteSize); p.Bytes > longest {
			best, longest = i, p.Bytes
		}
	}
	return best
}

func upgradeOpenPartial(ctx context.Context, root string, item UpgradeItem, raw string, modified time.Time) (*upgradePartial, error) {
	if item.RemoteSize <= 0 || !item.hasRemoteChecksum() && modified.IsZero() {
		return nil, nil
	}
	name := upgradePartialName(item, raw)
	rel := path.Join(upgradeHistoryDir, ".downloads", name[:2])
	if err := safeModDir(root, filepath.FromSlash(rel)); err != nil {
		return nil, err
	}
	data, err := upgradeTarget(root, path.Join(rel, name+".ftppart"), true)
	if err != nil {
		return nil, err
	}
	meta, err := upgradeTarget(root, path.Join(rel, name+".ftpstate"), true)
	if err != nil {
		return nil, err
	}
	f, err := os.OpenFile(data, os.O_RDWR|os.O_CREATE, 0600)
	if err != nil {
		return nil, err
	}
	ok := false
	defer func() {
		if !ok {
			f.Close()
		}
	}()
	var info windows.ByHandleFileInformation
	if err = windows.GetFileInformationByHandle(windows.Handle(f.Fd()), &info); err != nil || info.NumberOfLinks != 1 || info.FileAttributes&(windows.FILE_ATTRIBUTE_REPARSE_POINT|windows.FILE_ATTRIBUTE_DIRECTORY) != 0 {
		return nil, errors.New("FTP 续传缓存路径无效")
	}
	p := &upgradePartial{file: f, meta: meta, digest: sha256.New(), want: item.RemoteSize, stamp: modified.UnixNano()}
	if prior := upgradeReadPrefix(meta, p.want); prior.Bytes > 0 && prior.Stamp == p.stamp {
		if n, e := io.CopyN(p.digest, shareReader{ctx, f}, prior.Bytes); e == nil && n == prior.Bytes && hex.EncodeToString(p.digest.Sum(nil)) == prior.SHA {
			p.total, p.saved = prior.Bytes, prior.Bytes
		} else {
			p.digest.Reset()
		}
	}
	if err = ctx.Err(); err != nil {
		return nil, err
	}
	if err = f.Truncate(p.total); err != nil {
		return nil, err
	}
	if _, err = f.Seek(p.total, io.SeekStart); err != nil {
		return nil, err
	}
	ok = true
	return p, nil
}

func (p *upgradePartial) checkpoint() error {
	if p.total == p.saved || p.total == 0 || p.total >= p.want {
		return nil
	}
	if err := p.file.Sync(); err != nil {
		return err
	}
	if err := replaceJSON(p.meta, upgradePrefix{p.total, hex.EncodeToString(p.digest.Sum(nil)), p.stamp}); err != nil {
		return err
	}
	p.saved = p.total
	return nil
}

func (p *upgradePartial) Write(b []byte) (int, error) {
	n, err := p.file.Write(b)
	p.digest.Write(b[:n])
	p.total += int64(n)
	if err == nil && p.total-p.saved >= 4<<20 {
		err = p.checkpoint()
	}
	return n, err
}

func (p *upgradePartial) finish(keep bool) {
	if keep && p.total > 0 && p.total < p.want {
		_ = p.checkpoint()
		_ = p.file.Close()
		return
	}
	_ = p.file.Close()
	_ = os.Remove(p.meta)
	_ = os.Remove(p.file.Name())
}

type upgradeResumedStream struct {
	io.Reader
	io.Closer
}
