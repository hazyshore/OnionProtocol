package desktop

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// One short-lived reader per preview. Only completed immutable responses
// are retained. Portraits, edits, plugin state and access IDs are per open.
const modelCacheBytes = 128 << 20
const modelMaxReplies = 6
const modelIdle = 25 * time.Second

type modelPacketEntry struct {
	key    [32]byte
	packet []byte
	outfit cachedOutfit
}
type modelSession struct {
	sync.Mutex
	helperDir string // Set only by isolated test hosts before starting a session.
	// Only the independent Unity exporter opts in to reuse across launches.
	persistent interface {
		lookup(scope, key [32]byte) []byte
		pending(scope, key [32]byte, data []byte)
	}
	scope    [32]byte
	entries  []modelPacketEntry
	wardrobe bool
	worker   *modelPipe
	idle     *time.Timer
}
type modelPipe struct {
	cmd     *exec.Cmd
	input   io.WriteCloser
	output  *bufio.Reader
	replies int
	files   map[string]modelFileStamp
}

type modelFileStamp struct{ modified, size int64 }

func modelMemoryPressure() bool {
	total, free := modSystemMemory()
	return total > 0 && free < max(2<<30, total/10)
}

// An OK envelope can still be missing a required component. Invalidate only
// the session containing that exact buffer, never a newer card's session.
func (s *modelSession) reject(data []byte) {
	s.Lock()
	defer s.Unlock()
	for _, entry := range s.entries {
		if len(data) > 0 && len(entry.packet) > 0 && &entry.packet[0] == &data[0] {
			s.entries = nil
			s.closeWorker()
			break
		}
	}
}

func (s *modelSession) closeWorker() {
	if s.idle != nil {
		s.idle.Stop()
		s.idle = nil
	}
	if p := s.worker; p != nil {
		s.worker = nil
		p.input.Close()
		p.cmd.Process.Kill()
		p.cmd.Wait()
	}
}
func (s *modelSession) clear() {
	s.Lock()
	defer s.Unlock()
	s.closeWorker()
	s.entries = nil
	s.wardrobe = false
}
func (s *modelSession) remember(key [32]byte, data []byte) {
	limit, count := modelCacheBytes, 3
	if s.wardrobe {
		limit, count = wardrobeBytes, wardrobeSlots
	}
	if cap(data) > limit {
		return
	}
	size := cap(data)
	n := 0
	for _, e := range s.entries {
		if e.key == key {
			continue
		}
		if n == count-1 || size+cap(e.packet) > limit {
			break
		}
		s.entries[n] = e
		n++
		size += cap(e.packet)
	}
	clear(s.entries[n:])
	s.entries = append(s.entries[:n], modelPacketEntry{})
	copy(s.entries[1:], s.entries[:n])
	s.entries[0] = modelPacketEntry{key: key, packet: data}
}

// The worker may retain bundles from earlier requests. Invalidate the
// process as well as its packet cache when the base resource set changes.
func (a *App) modelScope(root, game string) ([32]byte, error) {
	h := sha256.New()
	db := a.repository.indexFile()
	fmt.Fprintln(h, root, game, modelCoreVersion, db, a.repository.configuredPath(strings.ToLower(game)+"_mods"))
	stamp := func(path string, info os.FileInfo) {
		fmt.Fprintf(h, "%q:%d:%d\n", path, info.Size(), info.ModTime().UnixNano())
	}
	for _, dir := range modelResourceDirs {
		path := filepath.Join(root, "abdata", dir)
		files, err := os.ReadDir(path)
		if os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return [32]byte{}, err
		}
		for _, f := range files {
			if !strings.EqualFold(filepath.Ext(f.Name()), ".unity3d") {
				continue
			}
			info, err := f.Info()
			if err != nil {
				return [32]byte{}, err
			}
			stamp(filepath.Join(dir, f.Name()), info)
		}
	}
	paths := []string{filepath.Join(a.modelRuntimeDir(), modelWorkerName)}
	if db != "" {
		paths = append(paths, db, db+"-wal")
	}
	for _, f := range modelResourceFiles(game) {
		paths = append(paths, filepath.Join(root, f))
	}
	for _, f := range paths {
		st, err := os.Stat(f)
		if os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return [32]byte{}, err
		}
		stamp(f, st)
	}
	return [32]byte(h.Sum(nil)), nil
}

func (s *modelSession) start(dir string) error {
	if !filepath.IsAbs(dir) {
		return errors.New("找不到内置角色解析器")
	}
	cmd := upgradeHiddenCommand(context.Background(), filepath.Join(dir, modelWorkerName), "--character")
	cmd.Dir = dir
	in, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		in.Close()
		return err
	}
	if err = cmd.Start(); err != nil {
		in.Close()
		out.Close()
		return err
	}
	s.worker = &modelPipe{cmd: cmd, input: in, output: bufio.NewReaderSize(out, 64<<10), files: map[string]modelFileStamp{}}
	return nil
}
func (p *modelPipe) exchange(ctx context.Context, request []byte) ([]byte, error) {
	stop := context.AfterFunc(ctx, func() { p.cmd.Process.Kill() })
	defer stop()
	if _, err := p.input.Write(append(request, '\n')); err != nil {
		return nil, err
	}
	// Limit the entire reply, including diagnostics. A failed or interrupted
	// exchange always discards the pipe before another request starts.
	var line []byte
	for left := 256 << 20; left > 0; {
		chunk, err := p.output.ReadSlice('\n')
		left -= len(chunk)
		if left < 0 {
			break
		}
		line = append(line, chunk...)
		if err == bufio.ErrBufferFull {
			continue
		}
		if err != nil {
			return nil, err
		}
		line = bytes.TrimSpace(line)
		if len(line) > 0 && line[0] == '{' {
			return line, nil
		}
		line = nil
	}
	return nil, errors.New("模型数据超过预览内存上限")
}
func (a *App) sessionPacket(ctx context.Context, root string, character modelFields, mark func(string), isolated func() ([]byte, error)) ([]byte, error) {
	s := &a.model.session
	s.Lock()
	defer s.Unlock()
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	game := character["game"].(string)
	req := modelFields{"mode": "character", "root": root, "character": character}
	dir := a.modelRuntimeDir()
	once := func() ([]byte, error) { return runModelWorker(ctx, dir, req, 256<<20) }
	if isolated != nil {
		once = isolated
	}
	scope, err := a.modelScope(root, game)
	if err != nil || scope != s.scope {
		s.closeWorker()
		s.entries = nil
		s.scope = scope
		if err != nil {
			return once()
		}
	}
	data, err := modelWorkerRequest(req)
	if err != nil {
		return nil, err
	}
	var mode byte
	if isolated != nil {
		mode = 1
	}
	key := sha256.Sum256(append(data, mode))
	refs := map[string]modelFileStamp{}
	for _, group := range []string{"pieces", "faceReferences"} {
		items, _ := character[group].([]modelFields)
		for _, part := range items {
			if path, _ := part["path"].(string); path != "" {
				ts, _ := part["modified"].(int64)
				size, _ := part["size"].(int64)
				refs[path] = modelFileStamp{ts, size}
				if s.worker != nil {
					if old, found := s.worker.files[path]; found && old != refs[path] {
						s.closeWorker()
					}
				}
			}
		}
	}
	if modelMemoryPressure() {
		s.closeWorker()
		s.entries = nil
		return once()
	}
	for i, entry := range s.entries {
		if entry.key == key {
			copy(s.entries[1:i+1], s.entries[:i])
			s.entries[0] = entry
			mark("packetHit")
			return entry.packet, nil
		}
	}
	if s.persistent != nil {
		if packet := s.persistent.lookup(scope, key); packet != nil {
			s.remember(key, packet)
			mark("diskHit")
			return packet, nil
		}
	}
	remember := func(packet []byte) {
		s.remember(key, packet)
		if s.persistent != nil {
			s.persistent.pending(scope, key, packet)
		}
	}
	if isolated != nil {
		mark("isolated")
		packet, err := isolated()
		if err == nil && ctx.Err() == nil {
			if after, e := a.modelScope(root, game); e == nil && after == scope {
				remember(packet)
			}
		}
		return packet, err
	}
	if s.worker == nil {
		if err = s.start(dir); err != nil {
			return once()
		}
		mark("newWorker")
	} else {
		mark("warmWorker")
	}
	p := s.worker
	timed, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	packet, err := p.exchange(timed, data)
	if timed.Err() != nil {
		s.closeWorker()
		return nil, timed.Err()
	}
	if err != nil {
		s.closeWorker()
		mark("retry")
		return once()
	}
	if _, err = validateModelPacket(packet); err != nil {
		s.closeWorker()
		return nil, err
	}
	for path, ts := range refs {
		p.files[path] = ts
	}
	p.replies++
	if after, e := a.modelScope(root, game); e != nil || after != scope {
		s.closeWorker()
		s.entries = nil
		return packet, nil
	}
	if modelMemoryPressure() {
		s.closeWorker()
		s.entries = nil
		return packet, nil
	}
	if p.replies >= modelMaxReplies {
		s.closeWorker()
	} else {
		if s.idle != nil {
			s.idle.Stop()
		}
		generation := p.replies
		s.idle = time.AfterFunc(modelIdle, func() {
			s.Lock()
			defer s.Unlock()
			if s.worker == p && generation == p.replies {
				s.closeWorker()
			}
		})
	}
	remember(packet)
	return packet, nil
}
