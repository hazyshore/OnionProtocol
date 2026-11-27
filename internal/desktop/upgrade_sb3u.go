package desktop

import (
	"context"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

const upgradeHashPrefix = "/mods/upgrade-content/"
const upgradeHashChunk = int64(8 << 20)

var upgradeHashSlot = make(chan struct{}, 1)

type upgradeHashRequest struct {
	file   *os.File
	size   int64
	result chan uint32
}

func (a *App) upgradeContentHash(ctx context.Context, name string) uint32 {
	if a.upgrade.sb3uTest != nil {
		return a.upgrade.sb3uTest(ctx, name)
	}
	if a.ctx == nil || ctx.Err() != nil {
		return 0
	}
	select {
	case upgradeHashSlot <- struct{}{}:
	case <-ctx.Done():
		return 0
	}
	defer func() { <-upgradeHashSlot }()
	file, err := os.Open(name)
	if err != nil {
		return 0
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil || !stat.Mode().IsRegular() || stat.Size() <= 0 || stat.Size() >= 2<<30 {
		return 0
	}
	var header [7]byte
	if n, _ := file.ReadAt(header[:], 0); !strings.EqualFold(filepath.Ext(name), ".unity3d") && (n != len(header) || string(header[:]) != "UnityFS") {
		return 0
	}
	if total, available := modSystemMemory(); total > 0 && available < stat.Size()*3+(192<<20) {
		return 0
	}
	token := shareID()
	pending := &upgradeHashRequest{file: file, size: stat.Size(), result: make(chan uint32, 1)}
	a.upgrade.mu.Lock()
	if a.upgrade.sb3u == nil {
		a.upgrade.sb3u = make(map[string]*upgradeHashRequest)
	}
	a.upgrade.sb3u[token] = pending
	a.upgrade.mu.Unlock()
	defer func() { a.upgrade.mu.Lock(); delete(a.upgrade.sb3u, token); a.upgrade.mu.Unlock() }()
	runtime.EventsEmit(a.ctx, "upgrade:sb3u", token, stat.Size())
	timer := time.NewTimer(45 * time.Second)
	defer timer.Stop()
	select {
	case hash := <-pending.result:
		return hash
	case <-timer.C:
	case <-ctx.Done():
	}
	runtime.EventsEmit(a.ctx, "upgrade:sb3u-cancel", token)
	return 0
}

func (a *App) UpgradeContentHashResult(token string, value uint32) {
	a.upgrade.mu.Lock()
	pending := a.upgrade.sb3u[token]
	a.upgrade.mu.Unlock()
	if pending != nil {
		select {
		case pending.result <- value:
		default:
		}
	}
}

func (a *App) upgradeContent(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.NotFound(w, r)
		return
	}
	token := strings.TrimPrefix(r.URL.Path, upgradeHashPrefix)
	chunk, err := strconv.ParseInt(r.URL.Query().Get("chunk"), 10, 32)
	if err != nil || chunk < 0 || len(token) > 80 {
		http.NotFound(w, r)
		return
	}
	a.upgrade.mu.Lock()
	pending := a.upgrade.sb3u[token]
	a.upgrade.mu.Unlock()
	offset := chunk * upgradeHashChunk
	if pending == nil || offset >= pending.size {
		http.NotFound(w, r)
		return
	}
	length := min(upgradeHashChunk, pending.size-offset)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Content-Length", strconv.FormatInt(length, 10))
	_, _ = io.Copy(w, shareReader{r.Context(), io.NewSectionReader(pending.file, offset, length)})
}
