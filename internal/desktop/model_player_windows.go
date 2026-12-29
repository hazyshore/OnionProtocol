package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

// Each scene has its own mapping, work directory and socket. Only a fully
// initialized player can be handed to the next scene. No actor is cached.
const unityIdleTimeout = 30 * time.Second
const unityMaxScenes = 16

// Older native players read local-plugins.json immediately in Start.
// Only opt in if the managed player contains the new command-line switch.
func supportsLocalWait(base string) bool {
	return supportsPlayerFlag(base, "-awaitLocal")
}

func supportsPlayerFlag(base, flag string) bool {
	data, err := os.ReadFile(filepath.Join(base, "native", "Player", "OnionPreview_Data", "Managed", "Onion.Preview.dll"))
	if err != nil {
		return false
	}
	var marker []byte
	for _, ch := range flag {
		marker = append(marker, byte(ch), 0)
	}
	return bytes.Contains(data, marker)
}

type unityPlayer struct {
	cmd         *exec.Cmd
	job         windows.Handle
	origin, key string
	finished    chan struct{}
	exit        error
	scenes      int
	parkedOnce  bool
	// Only held between scenes, after all old frame writers have detached.
	control []byte
	wake    windows.Handle
	release func()
}

type unityPool struct {
	sync.Mutex
	idle       *unityPlayer
	timer      *time.Timer
	generation uint64
}

// The same DLL selection may point at different resources after an update.
// The player also re-hashes the libraries it loaded before accepting a switch.
func unityReuseKey(base, root, game, bepRoot, work string, choices UnityPluginChoices, shaders []string) string {
	h := sha256.New()
	config, err := json.Marshal([]any{base, root, game, bepRoot, choices.Enabled, choices.Trusted})
	if err != nil {
		return ""
	}
	h.Write(config)
	if len(choices.Enabled) > 0 {
		stamp, e := unityPluginStamp(bepRoot)
		if e != nil && !os.IsNotExist(e) {
			return ""
		}
		h.Write([]byte(stamp))
	}
	for _, name := range []string{"local-plugins.json", "grade.rgb", "az.json"} {
		data, e := os.ReadFile(filepath.Join(work, name))
		if e != nil && !os.IsNotExist(e) {
			return ""
		}
		fmt.Fprintf(h, "%s:%x\n", name, sha256.Sum256(data))
	}
	player := filepath.Join(base, "native", "Player")
	paths := []string{filepath.Join(player, "OnionPreview.exe"), filepath.Join(player, "OnionPreview_Data", "Managed", "Onion.Preview.dll")}
	for _, path := range append(paths, shaders...) {
		st, e := os.Stat(path)
		if e != nil {
			return ""
		}
		fmt.Fprintf(h, "%q:%d:%d\n", path, st.Size(), st.ModTime().UnixNano())
	}
	return hex.EncodeToString(h.Sum(nil))
}

func (pool *unityPool) take() (*unityPlayer, uint64) {
	pool.Lock()
	defer pool.Unlock()
	pool.generation++
	p := pool.idle
	if pool.timer != nil {
		pool.timer.Stop()
	}
	pool.idle, pool.timer = nil, nil
	return p, pool.generation
}

func (pool *unityPool) clear() {
	pool.Lock()
	defer pool.Unlock()
	pool.generation++
	if pool.timer != nil {
		pool.timer.Stop()
	}
	if pool.idle != nil {
		pool.idle.close()
	}
	pool.idle, pool.timer = nil, nil
}

func (pool *unityPool) put(p *unityPlayer, generation uint64) bool {
	pool.Lock()
	defer pool.Unlock()
	if pool.generation != generation || pool.idle != nil {
		return false
	}
	pool.idle = p
	pool.timer = time.AfterFunc(unityIdleTimeout, func() {
		pool.Lock()
		defer pool.Unlock()
		if pool.idle == p && pool.generation == generation {
			pool.idle, pool.timer = nil, nil
			p.close()
		}
	})
	return true
}

func unityJob() (windows.Handle, error) {
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return 0, err
	}
	limit := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	limit.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	if _, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&limit)), uint32(unsafe.Sizeof(limit))); err != nil {
		windows.CloseHandle(job)
		return 0, err
	}
	return job, nil
}

func startUnityPlayer(cmd *exec.Cmd, key string) (*unityPlayer, error) {
	job, err := unityJob()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		windows.CloseHandle(job)
		return nil, err
	}
	if err = unityWatchJob(cmd, job); err != nil {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		windows.CloseHandle(job)
		return nil, err
	}
	p := &unityPlayer{cmd: cmd, job: job, origin: cmd.Dir, key: key, finished: make(chan struct{}), scenes: 1}
	go func() { p.exit = cmd.Wait(); close(p.finished) }()
	return p, nil
}

func (p *unityPlayer) signal(state int32) {
	atomic.StoreInt32((*int32)(unsafe.Pointer(&p.control[0])), state)
	if p.wake != 0 {
		windows.SetEvent(p.wake)
	}
}

func (p *unityPlayer) close() {
	if p.control != nil {
		p.signal(-1)
	}
	select {
	case <-p.finished:
	case <-time.After(1200 * time.Millisecond):
		_ = p.cmd.Process.Kill()
		<-p.finished
	}
	windows.CloseHandle(p.job)
	if p.release != nil {
		p.release()
	}
	if p.parkedOnce {
		os.RemoveAll(p.origin)
	}
}

// The old slot is never reused for pixels. -2 asks Unity to drop the
// actor and finish GPU transfers. -3 acknowledges exclusive host ownership.
// -4 publishes a new mapping name and directory to the parked process.
func (p *unityPlayer) resume(ctx context.Context, s *unitySession, key string) bool {
	if key == "" || key != p.key || modelMemoryPressure() || len(p.control) < 16 {
		return false
	}
	payload := s.id + "\x00" + s.work
	if len(payload) > 32768 || len(payload) > len(p.control)-16 {
		return false
	}
	timer := time.NewTimer(1500 * time.Millisecond)
	defer timer.Stop()
	tick := time.NewTicker(10 * time.Millisecond)
	defer tick.Stop()
	sent := false
	for {
		select {
		case <-ctx.Done():
			return false
		case <-p.finished:
			return false
		case <-timer.C:
			return false
		case <-tick.C:
			if !sent {
				if atomic.LoadInt32((*int32)(unsafe.Pointer(&p.control[0]))) != -3 {
					continue
				}
				binary.LittleEndian.PutUint32(p.control[4:], uint32(len(payload)))
				copy(p.control[16:], payload)
				p.signal(-4)
				sent = true
			} else if regularPreviewFile(filepath.Join(s.work, "attached")) {
				p.release()
				p.control, p.release, p.wake = nil, nil, 0
				p.scenes++
				return true
			}
		}
	}
}

func (s *unitySession) detachPlayer(p *unityPlayer, release func()) {
	s.frame.Lock()
	p.control, p.wake, p.release = s.surface, s.wake, release
	s.surface = nil
	s.frame.Unlock()
}
