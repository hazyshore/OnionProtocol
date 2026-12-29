package desktop

import (
	"archive/zip"
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
)

const modDeepBundleLimit = int64(2 << 30)
const modDeepChunk = int64(8 << 20)

type modDeepInput struct {
	ModRow
	Size  int64
	MTime int64
}

type modDeepSession struct {
	mu     sync.Mutex
	base   string
	inputs map[string]modDeepInput
	staged map[string]string
	dir    string
	ctx    context.Context
	cancel context.CancelFunc
}

func newModDeepSession(base string, inputs map[string]modDeepInput) *modDeepSession {
	ctx, cancel := context.WithCancel(context.Background())
	return &modDeepSession{base: base, inputs: inputs, staged: make(map[string]string), ctx: ctx, cancel: cancel}
}

func (r *modRepository) setDeepSession(next *modDeepSession) {
	r.mu.Lock()
	previous := r.deep
	r.deep = next
	r.mu.Unlock()
	if previous != nil {
		previous.close()
	}
}

func (a *App) ModRepositoryFinishDeepComparison() { a.repository.setDeepSession(nil) }

func (s *modDeepSession) close() {
	s.cancel()
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, file := range s.staged {
		_ = os.Remove(file)
	}
	if s.dir != "" {
		_ = os.Remove(s.dir)
	}
}

func isUnityModBundle(name string) bool {
	switch strings.ToLower(filepath.Ext(name)) {
	case ".ab", ".assetbundle", ".bundle", ".unity3d":
		return true
	}
	return false
}

func (s *modDeepSession) stage(caller context.Context, id string, index int) (*os.File, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.ctx.Err(); err != nil {
		return nil, err
	}
	input, ok := s.inputs[id]
	if !ok {
		return nil, os.ErrNotExist
	}
	key := fmt.Sprintf("%s-%d", id, index)
	if file := s.staged[key]; file != "" {
		return os.Open(file)
	}
	opened, err := modOpenIndexed(input.ModRow)
	if err != nil {
		return nil, err
	}
	defer opened.Close()
	stat, err := opened.Stat()
	if err != nil {
		return nil, err
	}
	if stat.Size() != input.Size || stat.ModTime().UnixNano() != input.MTime {
		return nil, errors.New("压缩包在对比期间已变化，请重新分析")
	}
	archive, err := zip.NewReader(opened, stat.Size())
	if err != nil {
		return nil, err
	}
	if index >= len(archive.File) || index < 0 || !isUnityModBundle(archive.File[index].Name) {
		return nil, os.ErrNotExist
	}
	entry := archive.File[index]
	if entry.UncompressedSize64 > uint64(modDeepBundleLimit) {
		return nil, errors.New("单个 Unity 资源包超过 2 GiB")
	}
	if total, available := modSystemMemory(); total > 0 && int64(entry.UncompressedSize64) > unityModThumbnailLimit && available < int64(entry.UncompressedSize64)*2+(256<<20) {
		return nil, errors.New("可用内存不足，无法分析该 Unity 资源包")
	}
	if s.dir == "" {
		if err := os.MkdirAll(s.base, 0o700); err != nil {
			return nil, err
		}
		s.dir, err = os.MkdirTemp(s.base, "unity-deep-")
		if err != nil {
			return nil, err
		}
	}
	inputBytes, err := entry.Open()
	if err != nil {
		return nil, err
	}
	defer inputBytes.Close()
	temp, err := os.CreateTemp(s.dir, "bundle-*.bin")
	if err != nil {
		return nil, err
	}
	name := temp.Name()
	ctx, cancel := context.WithCancel(caller)
	stop := context.AfterFunc(s.ctx, cancel)
	defer cancel()
	defer stop()
	size, copyErr := io.Copy(temp, &modContextReader{ctx: ctx, reader: io.LimitReader(inputBytes, modDeepBundleLimit+1)})
	closeErr := temp.Close()
	if copyErr != nil || closeErr != nil || uint64(size) != entry.UncompressedSize64 {
		_ = os.Remove(name)
		if copyErr != nil {
			return nil, copyErr
		}
		if closeErr != nil {
			return nil, closeErr
		}
		return nil, errors.New("Unity 资源包长度与索引不符")
	}
	s.staged[key] = name
	return os.Open(name)
}

func (s *modDeepSession) release(id string, index int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	key := fmt.Sprintf("%s-%d", id, index)
	if name := s.staged[key]; name != "" {
		if err := os.Remove(name); err == nil || errors.Is(err, os.ErrNotExist) {
			delete(s.staged, key)
		}
	}
	if s.ctx.Err() != nil && s.dir != "" {
		_ = os.Remove(s.dir)
	}
}

func (r *modRepository) deepBundle(w http.ResponseWriter, req *http.Request) {
	r.mu.Lock()
	session := r.deep
	r.mu.Unlock()
	session.serveBundle(w, req)
}

func (session *modDeepSession) serveBundle(w http.ResponseWriter, req *http.Request) {
	if req.Method != http.MethodGet {
		http.NotFound(w, req)
		return
	}
	rel, ok := strings.CutPrefix(req.URL.Path, "/mods/deep/")
	id, rawIndex, cut := strings.Cut(rel, "/")
	index, err := strconv.Atoi(rawIndex)
	chunk, chunkErr := strconv.ParseInt(req.URL.Query().Get("chunk"), 10, 64)
	if !ok || !cut || err != nil || index < 0 || chunkErr != nil || chunk < 0 || chunk >= modDeepBundleLimit/modDeepChunk {
		http.NotFound(w, req)
		return
	}
	if session == nil {
		http.NotFound(w, req)
		return
	}
	file, err := session.stage(req.Context(), id, index)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			http.NotFound(w, req)
		} else {
			http.Error(w, err.Error(), http.StatusUnprocessableEntity)
		}
		return
	}
	stat, err := file.Stat()
	offset := chunk * modDeepChunk
	if err != nil || offset >= stat.Size() {
		_ = file.Close()
		http.NotFound(w, req)
		return
	}
	count := min(modDeepChunk, stat.Size()-offset)
	defer func() {
		_ = file.Close()
		if offset+count == stat.Size() || session.ctx.Err() != nil {
			session.release(id, index)
		}
	}()
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Content-Length", strconv.FormatInt(count, 10))
	_, _ = io.Copy(w, &modContextReader{ctx: req.Context(), reader: io.NewSectionReader(file, offset, count)})
}
