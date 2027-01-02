package desktop

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"image/png"
	"io"
	"math"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

// One private mapping per scene. The first int32 transfers ownership:
// 0 idle, 1 pose ready, 2 reply ready, 3 pick request, -1 quit. Payload starts at byte 16.
const unitySurfaceBytes = 16 + 3145728*4

// The first slot is unchanged for old players, edits, picking and stills.
// Two more let the GPU finish a playback frame during the next submission.
const unityMappingBytes = 3 * unitySurfaceBytes

// Keep card edits separate from the worker's stream. Either producer can
// finish first. Unity only adopts a hint matching the final scene bytes.
const cardFeedBytes = 16 << 20
const largeCardFeedBytes = 48 << 20

func publishCardTextures(view []byte, materials modelMaterialSet) {
	end, pixels := 4, 0
	// A fixed hint for a pinned shader. No path or shader name from the
	// card crosses the stream.
	if bytes.Contains(materials.edits, []byte(`"KKUTS"`)) {
		binary.LittleEndian.PutUint32(view[end:], 1)
		binary.LittleEndian.PutUint32(view[end+4:], 3)
		view[end+8] = 1
		end += 9
	}
	// Prioritize expensive maps while the reader and renderer overlap.
	// The budget counts source pixels, not just the smaller resident copies.
	type hint struct {
		data   []byte
		pixels int
	}
	side, budget := 2048, 32<<20
	if len(view) >= largeCardFeedBytes {
		side, budget = 4096, 128<<20
	}
	var candidates []hint
	for _, t := range materials.textures {
		if t.mime != "image/png" || len(t.data) > len(view)-end-8 {
			continue
		}
		cfg, err := png.DecodeConfig(bytes.NewReader(t.data))
		if err != nil || cfg.Width > side || cfg.Height > side {
			continue
		}
		n := cfg.Width * cfg.Height
		if n >= 256<<10 {
			candidates = append(candidates, hint{t.data, n})
		}
	}
	slices.SortFunc(candidates, func(a, b hint) int {
		if a.pixels != b.pixels {
			return b.pixels - a.pixels
		}
		return len(b.data) - len(a.data)
	})
	for _, t := range candidates {
		if len(t.data) > len(view)-end-8 || pixels+t.pixels > budget {
			continue
		}
		pixels += t.pixels
		binary.LittleEndian.PutUint32(view[end:], uint32(len(t.data)))
		binary.LittleEndian.PutUint32(view[end+4:], 1)
		end += 8 + copy(view[end+8:], t.data)
	}
	atomic.StoreUint32((*uint32)(unsafe.Pointer(&view[0])), uint32(end))
}

func newCardFeed(id string) ([]byte, func()) {
	capacity := cardFeedBytes
	if total, free := modSystemMemory(); total >= 14<<30 && free >= 6<<30 {
		capacity = largeCardFeedBytes
	}
	name, _ := windows.UTF16PtrFromString("Local\\OnionCardTextures-" + id)
	h, err := windows.CreateFileMapping(windows.InvalidHandle, nil, windows.PAGE_READWRITE, 0, uint32(capacity), name)
	if err != nil {
		if h != 0 {
			windows.CloseHandle(h)
		}
		return nil, nil
	}
	addr, err := windows.MapViewOfFile(h, windows.FILE_MAP_WRITE, 0, 0, uintptr(capacity))
	if err != nil {
		windows.CloseHandle(h)
		return nil, nil
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(addr)), capacity), func() {
		windows.UnmapViewOfFile(addr)
		windows.CloseHandle(h)
	}
}

type unityHost struct {
	sync.Mutex
	pool   unityPool
	scenes unitySceneCache
	active *unitySession
	last   <-chan struct{}
}
type unitySession struct {
	packed                 []byte
	id                     string
	cancel                 context.CancelFunc
	done                   chan struct{}
	published              chan struct{}
	previous               <-chan struct{}
	opening                <-chan struct{}
	park                   atomic.Bool
	retained               bool
	mu                     sync.Mutex
	state, message, layout string
	poseSize               int
	picking                bool
	frame                  sync.RWMutex
	wake, reply            windows.Handle
	signalled              bool
	surface                []byte
	work                   string
	draftVersion           uint32
	clipVersion            uint32
}
type unityLayout struct {
	Bytes         int                 `json:"bytes,omitempty"`
	AsyncFrames   bool                `json:"asyncFrames,omitempty"`
	FrameStream   string              `json:"frameStream,omitempty"`
	ClipSampling  bool                `json:"clipSampling,omitempty"`
	RenderStatus  json.RawMessage     `json:"renderStatus,omitempty"`
	Physics       json.RawMessage     `json:"physics,omitempty"`
	Plugins       map[string]string   `json:"plugins"`
	PluginTrust   json.RawMessage     `json:"pluginTrust,omitempty"`
	PluginEntries map[string][]string `json:"pluginEntries,omitempty"`
	Recovery      *struct {
		Joints []struct {
			Name  string
			Index int
		} `json:"joints"`
	} `json:"recovery,omitempty"`
	Bones int `json:"boneCount"`
	Rig   []struct {
		Name   string `json:"name"`
		Parent int    `json:"parent"`
	} `json:"rig,omitempty"`
	Driven []struct {
		Index  int `json:"index"`
		Driver int `json:"driver"`
	} `json:"driven,omitempty"`
	Meshes []struct {
		Instance string `json:"instance,omitempty"`
		Slots    []int  `json:"slots,omitempty"`
		Name     string `json:"name"`
		Role     string `json:"role"`
		Slot     int    `json:"slot"`
		Count    int    `json:"count"`
		Bones    []int  `json:"bones"`
	} `json:"meshes"`
	Expressions struct {
		Eyes, Mouths []struct{ Key string }
		Brows        bool
	} `json:"expressions"`
}

func (s *unitySession) openSurface() (func(), error) {
	name, err := windows.UTF16PtrFromString("Local\\OnionPreview-" + s.id)
	if err != nil {
		return nil, err
	}
	h, err := windows.CreateFileMapping(windows.InvalidHandle, nil, windows.PAGE_READWRITE, 0, unityMappingBytes, name)
	if err != nil {
		return nil, err
	}
	addr, err := windows.MapViewOfFile(h, windows.FILE_MAP_WRITE|windows.FILE_MAP_READ, 0, 0, unityMappingBytes)
	if err != nil {
		windows.CloseHandle(h)
		return nil, err
	}
	s.frame.Lock()
	// Each pair is private to this player. Older players ignore the events
	// and keep using the mapping flag alone.
	for suffix, dst := range map[string]*windows.Handle{"-wake": &s.wake, "-done": &s.reply} {
		eventName, _ := windows.UTF16PtrFromString("Local\\OnionPreview-" + s.id + suffix)
		*dst, _ = windows.CreateEvent(nil, 0, 0, eventName)
	}
	// MapViewOfFile returns native, page-aligned storage. Its lifetime is
	// guarded by frame, including the final quit signal and unmapping.
	s.surface = unsafe.Slice((*byte)(unsafe.Pointer(addr)), unityMappingBytes)
	s.frame.Unlock()
	return func() {
		s.frame.Lock()
		s.surface = nil
		for _, event := range []windows.Handle{s.wake, s.reply} {
			if event != 0 {
				windows.CloseHandle(event)
			}
		}
		windows.UnmapViewOfFile(addr)
		windows.CloseHandle(h)
		s.frame.Unlock()
	}, nil
}
func (a *App) unityFrame(w http.ResponseWriter, r *http.Request) {
	a.unity.Lock()
	s := a.unity.active
	a.unity.Unlock()
	w.Header().Set("Cache-Control", "no-store")
	if s == nil || r.URL.Query().Get("id") != s.id {
		w.WriteHeader(410)
		return
	}
	// The viewer starts fetching the layout while Unity is assembling the
	// actor. Wake that request on publication without waiting a poll cycle.
	if r.Method == "GET" && s.published != nil {
		select {
		case <-s.published:
		default:
			select {
			case <-s.published:
			case <-s.done:
			case <-r.Context().Done():
				return
			case <-time.After(300 * time.Millisecond):
			}
		}
	}
	s.mu.Lock()
	state, msg, layout, size := s.state, s.message, s.layout, s.poseSize
	picking := s.picking
	s.mu.Unlock()
	if state == "error" || state == "closed" {
		http.Error(w, msg, 410)
		return
	}
	if layout == "" {
		w.WriteHeader(202)
		return
	}
	if r.Method == "GET" {
		if r.URL.Query().Has("stock") {
			file, err := os.OpenInRoot(s.work, "stock.json")
			if err != nil {
				http.NotFound(w, r)
				return
			}
			defer file.Close()
			stat, err := file.Stat()
			if err != nil || stat.Size() > 24<<20 || !stat.Mode().IsRegular() {
				http.NotFound(w, r)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			_, _ = io.CopyN(w, file, stat.Size())
			return
		}
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, layout)
		return
	}
	if r.Method != "POST" {
		w.WriteHeader(405)
		return
	}
	if r.URL.Query().Has("pick") {
		if !picking {
			w.WriteHeader(http.StatusNotImplemented)
			return
		}
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 4))
		if err != nil || len(raw) != 4 {
			w.WriteHeader(400)
			return
		}
		s.frame.Lock()
		defer s.frame.Unlock()
		if s.surface == nil {
			w.WriteHeader(410)
			return
		}
		flag := (*int32)(unsafe.Pointer(&s.surface[0]))
		if atomic.LoadInt32(flag) != 0 {
			w.WriteHeader(409)
			return
		}
		copy(s.surface[16:20], raw)
		// Older players return just the ID. Do not read stale frame bytes
		// as UVs when a player has no floating-point pick target.
		binary.LittleEndian.PutUint32(s.surface[20:], 0x7fc00000)
		binary.LittleEndian.PutUint32(s.surface[24:], 0x7fc00000)
		atomic.StoreInt32(flag, 3)
		if s.wake != 0 {
			windows.SetEvent(s.wake)
		}
		deadline := time.Now().Add(5 * time.Second)
		for atomic.LoadInt32(flag) != 2 {
			if time.Now().After(deadline) {
				w.WriteHeader(504)
				return
			}
			time.Sleep(time.Millisecond)
		}
		hit := binary.LittleEndian.Uint32(s.surface[16:20])
		u := binary.LittleEndian.Uint32(s.surface[20:])
		v := binary.LittleEndian.Uint32(s.surface[24:])
		atomic.StoreInt32(flag, 0)
		if hit > 0xffffff {
			w.WriteHeader(500)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		if hit != 0 && u&0x7f800000 != 0x7f800000 && v&0x7f800000 != 0x7f800000 {
			fmt.Fprintf(w, `{"part":%d,"sub":%d,"uv":[%g,%g]}`, int(hit>>12)-1, hit&4095, math.Float32frombits(u), math.Float32frombits(v))
			return
		}
		fmt.Fprintf(w, `{"part":%d,"sub":%d}`, int(hit>>12)-1, hit&4095)
		return
	}
	if r.URL.Query().Has("skin") {
		s.importPreviewSkin(w, r)
		return
	}
	filters := r.URL.Query().Has("filters")
	sprite := r.URL.Query().Has("particle")
	projection := r.URL.Query().Has("projection")
	if projection || sprite || filters || r.URL.Query().Has("clip") || r.URL.Query().Has("draft") {
		// Changes are complete snapshots. Publish only after the whole body
		// is written, and only between frames of this session.
		clip := r.URL.Query().Has("clip")
		file, version, offset, limit := "draft.json", &s.draftVersion, 4, int64(72<<20)
		if projection {
			file, limit = "projection.r8", unityMaskBytes
		} else if sprite {
			file, limit = "particle.rgba", unitySpriteBytes
		} else if filters {
			file, limit = "filters.rgb", 2*filterBytes
		} else if clip {
			file, version, offset, limit = "clip.bin", &s.clipVersion, 8, 32<<20
		}
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, limit))
		valid := false
		switch {
		case projection:
			valid = len(raw) == unityMaskBytes
		case sprite:
			valid = len(raw) == unitySpriteBytes
		case filters:
			valid = len(raw) == 2*filterBytes
		case clip:
			valid = len(raw)%4 == 0
		default:
			valid = json.Valid(raw)
		}
		if err != nil || !valid {
			w.WriteHeader(400)
			return
		}
		s.frame.Lock()
		defer s.frame.Unlock()
		if s.surface == nil {
			w.WriteHeader(410)
			return
		}
		target := filepath.Join(s.work, file)
		if err = os.WriteFile(target+".new", raw, 0600); err == nil {
			err = os.Rename(target+".new", target)
		}
		if err != nil {
			w.WriteHeader(500)
			return
		}
		if !filters && !sprite && !projection {
			*version++
			binary.LittleEndian.PutUint32(s.surface[offset:], *version)
		}
		w.WriteHeader(204)
		return
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, int64(size+unityTrailerBytes+1)))
	if err != nil {
		w.WriteHeader(400)
		return
	}
	status := s.renderPose(raw, size, func(frame []byte) {
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Write(frame)
	})
	if status != 200 {
		w.WriteHeader(status)
	}
}

const unitySkinFloats = 13
const unityLightingFloats = 8
const unitySkinScaleFloats = 2
const unitySoftGlowFloats = 5
const unityParticleFloats = 19
const unityPhotoFloats = 27
const unityMaskBytes = 512 * 512
const unitySpriteBytes = 256 * 256 * 4
const unityUVHeader = 11
const unityUVSlots = 256
const unityTrailerBytes = (5 + 14 + 1 + 4 + 5 + 3 + 4 + unitySkinFloats + unityLightingFloats + unitySkinScaleFloats + 2 + unitySoftGlowFloats + unityParticleFloats + unityPhotoFloats + unityUVHeader + unityUVSlots) * 4

func unityPoseDimensions(raw []byte, size int) (int, int) {
	// Optional trailers: VMD camera, Unity compositing, brow rate, previous face selection and weights,
	// then binocular UV offsets and shader time, toon controls, shoe pose, skin, lighting and skin scales.
	const shotBytes, postBytes, browBytes, blendBytes, gazeBytes, toonBytes = 5 * 4, 14 * 4, 4, 4 * 4, 5 * 4, 3 * 4
	if size < 48*4 || len(raw) < size {
		return 0, 0
	}
	flags := math.Float32frombits(binary.LittleEndian.Uint32(raw[47*4:]))
	// Bits 11–12 select sampling. Bit 17 indicates a same-gamut byte
	// canvas for composited particle playback. None adds a trailer.
	if !(flags >= 0 && flags <= 262143 && flags == float32(int(flags))) {
		return 0, 0
	}
	const particlePost = 8 | 32768
	if int(flags)&131072 != 0 && int(flags)&particlePost != particlePost {
		return 0, 0
	}
	if int(flags)&1 != 0 {
		size += shotBytes
	}
	if int(flags)&8 != 0 {
		size += postBytes
	}
	if int(flags)&16 != 0 {
		size += browBytes
	}
	if int(flags)&4 != 0 {
		size += blendBytes
	}
	if int(flags)&2 != 0 {
		size += gazeBytes
	}
	if int(flags)&32 != 0 {
		size += toonBytes
	}
	if int(flags)&64 != 0 {
		if len(raw) < size+4*4 {
			return 0, 0
		}
		for i := 0; i < 4; i++ {
			v := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
			if i < 3 && (v < -90 || v > 90) || i == 3 && (v < -.1 || v > .5) {
				return 0, 0
			}
			size += 4
		}
	}
	// Both optional effect blocks contain unit values and a final boolean.
	for i, count := range [...]int{unitySkinFloats, unityLightingFloats} {
		if int(flags)&(128<<i) == 0 {
			continue
		}
		if len(raw) < size+count*4 {
			return 0, 0
		}
		for j := 0; j < count; j++ {
			value := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
			if !(value >= 0 && value <= 1) || j == count-1 && value != 0 && value != 1 {
				return 0, 0
			}
			size += 4
		}
	}
	if int(flags)&512 != 0 {
		if int(flags)&128 == 0 || len(raw) < size+unitySkinScaleFloats*4 {
			return 0, 0
		}
		for i := 0; i < unitySkinScaleFloats; i++ {
			v := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
			if !(v >= .5 && v <= 2.5) {
				return 0, 0
			}
			size += 4
		}
	}
	if int(flags)&8192 != 0 {
		if int(flags)&8 == 0 || len(raw) < size+8 {
			return 0, 0
		}
		revision := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
		mix := math.Float32frombits(binary.LittleEndian.Uint32(raw[size+4:]))
		if revision < 1 || revision > 0xffffff || revision != float32(int(revision)) || mix < 0 || mix > 1 {
			return 0, 0
		}
		size += 8
	}
	if int(flags)&16384 != 0 {
		if int(flags)&8 == 0 || len(raw) < size+unitySoftGlowFloats*4 {
			return 0, 0
		}
		for i := 0; i < unitySoftGlowFloats; i++ {
			v := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
			if !(v >= 0 && v <= 1) {
				return 0, 0
			}
			size += 4
		}
	}
	if int(flags)&32768 != 0 {
		if int(flags)&8 == 0 || len(raw) < size+unityParticleFloats*4 {
			return 0, 0
		}
		// Match PreviewParticles.cs, including signed travel and rotation.
		for i, bounds := range [unityParticleFloats][2]float32{
			{0, 1}, {0, 1}, {0, 1}, {0, 1}, {-1e7, 1e7}, {-1e7, 1e7}, {0, 1e7}, {.45, 20},
			{0, 1}, {0, 1}, {0, 1}, {0, 1}, {-1e7, 1e7}, {0, 1}, {0, 1}, {0, 1}, {0, 1}, {0, 1}, {0, 0xffffff},
		} {
			v := math.Float32frombits(binary.LittleEndian.Uint32(raw[size+i*4:]))
			if !(v >= bounds[0] && v <= bounds[1]) || i == unityParticleFloats-1 && float32(int(v)) != v {
				return 0, 0
			}
		}
		size += unityParticleFloats * 4
	}
	if int(flags)&65536 != 0 {
		if int(flags)&8 == 0 || len(raw) < size+unityPhotoFloats*4 {
			return 0, 0
		}
		var mode float32
		for i := 0; i < unityPhotoFloats; i++ {
			value := math.Float32frombits(binary.LittleEndian.Uint32(raw[size:]))
			size += 4
			switch i {
			case 10:
				if value != 0 && value != 1 {
					return 0, 0
				}
			case 12:
				if value < 0 || value > 4 || value != float32(int(value)) {
					return 0, 0
				}
				mode = value
			case 25:
				if !(value >= 0 && value <= 1e7) {
					return 0, 0
				}
			case 26:
				if value < 0 || value > 0xffffff || value != float32(int(value)) || (mode == 4) != (value > 0) {
					return 0, 0
				}
			default:
				if !(value >= 0 && value <= 1) {
					return 0, 0
				}
			}
		}
	}
	if int(flags)&1024 != 0 {
		// UV point, map ST, clamp flags, aspect, count, packed renderer IDs.
		if len(raw) < size+unityUVHeader*4 {
			return 0, 0
		}
		at := func(i int) float32 { return math.Float32frombits(binary.LittleEndian.Uint32(raw[size+4*i:])) }
		count := len(raw) - size - unityUVHeader*4
		if count < 4 || count > unityUVSlots*4 || count%4 != 0 || at(10) != float32(count/4) {
			return 0, 0
		}
		for i := 0; i < 2; i++ {
			if at(i) < 0 || at(i) > 1 || at(6+i) != 0 && at(6+i) != 1 || at(8+i) <= 0 || at(8+i) > 1 {
				return 0, 0
			}
		}
		for i := 0; i < count/4; i++ {
			slot := at(unityUVHeader + i)
			if slot < 4096 || slot > 0xffffff || float32(int(slot)) != slot {
				return 0, 0
			}
		}
		size += unityUVHeader*4 + count
	}
	if len(raw) != size {
		return 0, 0
	}
	for i := 0; i < size; i += 4 {
		if binary.LittleEndian.Uint32(raw[i:])&0x7f800000 == 0x7f800000 {
			return 0, 0
		}
	}
	width, height := int(math.Float32frombits(binary.LittleEndian.Uint32(raw))), int(math.Float32frombits(binary.LittleEndian.Uint32(raw[4:])))
	if width < 1 || height < 1 || width > 4096 || height > 4096 || width*height > 3145728 {
		return 0, 0
	}
	return width, height
}

func (s *unitySession) renderPose(raw []byte, size int, send func([]byte)) int {
	width, height := unityPoseDimensions(raw, size)
	if width == 0 {
		return 400
	}
	s.frame.Lock()
	defer s.frame.Unlock()
	if s.surface == nil {
		return 410
	}
	flag := (*int32)(unsafe.Pointer(&s.surface[0]))
	data := s.surface[16:]
	if atomic.LoadInt32(flag) != 0 {
		return 409
	}
	copy(data, raw)
	atomic.StoreInt32(flag, 1)
	if s.wake != 0 {
		windows.SetEvent(s.wake)
	}
	deadline := time.Now().Add(5 * time.Second)
	for atomic.LoadInt32(flag) != 2 {
		if time.Now().After(deadline) {
			return 504
		}
		if s.reply != 0 {
			ms := uint32(1)
			if s.signalled {
				ms = 50
			}
			if result, err := windows.WaitForSingleObject(s.reply, ms); err == nil && result == windows.WAIT_OBJECT_0 {
				s.signalled = true
			}
		} else {
			time.Sleep(time.Millisecond)
		}
	}
	// A full-window RGBA copy through the WebView is expensive. Most rows
	// contain only a narrow strip of the actor, with transparent margins.
	s.packed = unityPackRows(s.packed, data[:width*height*4], width, height)
	atomic.StoreInt32(flag, 0)
	send(s.packed)
	return 200
}

// A dev update may arrive while the previous player still has its DLLs
// mapped. Pin one verified pair of player and reader directories per process.
var developmentRuntime = sync.OnceValue(func() string {
	_, file, _, ok := runtime.Caller(0)
	if !ok || !filepath.IsAbs(file) {
		return ""
	}
	return selectedPreviewRuntime(filepath.Join(filepath.Dir(file), "..", "..", "build"))
})

func unityExecutableDir() string {
	exe, _ := os.Executable()
	base := filepath.Dir(exe)
	dirs := []string{filepath.Join(base, "unity-preview"), filepath.Join(base, "build", "unity-preview")}
	// go run places the temporary binary outside the source tree.
	if strings.Contains(strings.ToLower(base), "go-build") {
		if dev := developmentRuntime(); dev != "" {
			dirs = append(dirs, dev)
		}
	}
	for _, d := range dirs {
		if st, err := os.Stat(filepath.Join(d, "native", "Player", "OnionPreview.exe")); err == nil && st.Mode().IsRegular() {
			return filepath.Clean(d)
		}
	}
	return ""
}
func (a *App) ModelUnityReady() bool { return unityExecutableDir() != "" }

func (s *unitySession) status(state, msg string) {
	s.mu.Lock()
	s.state = state
	s.message = msg
	s.mu.Unlock()
}

// Only ordinary card and outfit changes request a handoff. Retry, plugin
// reconfiguration and explicit close still terminate the active player.
func (a *App) ModelUnityPark(id string) {
	a.unity.Lock()
	defer a.unity.Unlock()
	if s := a.unity.active; s != nil && s.id == id && id != "" {
		a.unity.active = nil
		s.park.Store(true)
		s.cancel()
	}
}

func (a *App) ModelUnityStop(id string) {
	a.unity.Lock()
	if s := a.unity.active; s != nil && (id == "" || s.id == id) {
		a.unity.active = nil
		s.cancel()
	}
	done := a.unity.last
	a.unity.Unlock()
	// A switch can prepare its scene in a separate directory while the old
	// player exits. Application shutdown waits even after a named stop.
	if id == "" {
		if done != nil {
			select {
			case <-done:
			case <-time.After(3500 * time.Millisecond):
			}
		}
		a.unity.pool.clear()
	}
}

// Use the same resolved card, coordinate, shoes and plugin switches as the UI.
func (a *App) ModelUnityOpen(id string, plugins UnityPluginChoices, settings map[string]any) (string, error) {
	if err := plugins.validate(); err != nil {
		return "", err
	}
	base := unityExecutableDir()
	if base == "" {
		return "", errors.New("找不到独立 Unity 预览器")
	}
	a.model.Lock()
	info, path := a.model.unityInfo, a.model.sourcePath
	early := a.model.opening
	if early != nil && early.id == id && a.model.pending == id {
		info, path = ModelInfo{ID: id, Game: early.game}, early.path
	} else {
		early = nil
	}
	a.model.Unlock()
	if id == "" || info.ID != id {
		return "", errors.New("角色已变更，请重试")
	}
	game := info.Game
	dir := a.repository.configuredPath(game + "_root")
	if early != nil && !sameModPath(dir, early.root) {
		return "", errors.New("游戏目录已变更，请重新加载角色")
	}
	if err := a.checkSoftwareGameRoot(game, dir); err != nil {
		return "", err
	}
	if !a.ModelRuntimeReady() {
		return "", errors.New("内置角色解析器不完整，请重新解压完整版本")
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := &unitySession{id: rand.Text(), cancel: cancel, done: make(chan struct{}), published: make(chan struct{}), state: "starting"}
	if early != nil {
		s.opening = early.done
	}
	a.unity.Lock()
	if old := a.unity.active; old != nil {
		old.cancel()
	}
	s.previous = a.unity.last
	a.unity.active, a.unity.last = s, s.done
	a.unity.Unlock()
	go func() {
		defer s.finish()
		defer cancel()
		if err := s.run(ctx, a, base, dir, game, path, id, plugins, settings); err != nil && ctx.Err() == nil {
			s.status("error", err.Error())
			a.logs.add("角色预览", "Unity · %v", err)
		} else {
			s.status("closed", "")
		}
	}()
	return s.id, nil
}

// A cancelled conversion may finish before its predecessor. Preserve the
// ordering barrier for the next player without holding the host lock.
func (s *unitySession) finish() {
	if s.previous != nil {
		<-s.previous
	}
	close(s.done)
}

func unityWatchJob(cmd *exec.Cmd, job windows.Handle) error {
	p, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(cmd.Process.Pid))
	if err != nil {
		return err
	}
	defer windows.CloseHandle(p)
	return windows.AssignProcessToJobObject(job, p)
}
func (repo *modRepository) previewShaderPackage(edition, root string) string {
	source := edition + "_mods"
	if !sameModPath(root, repo.configuredPath(edition+"_root")) {
		return ""
	}
	mods := repo.configuredPath(source)
	if mods == "" {
		mods = filepath.Join(root, "mods")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	id := base64.RawURLEncoding.EncodeToString([]byte(source + "\x00xukmi.shaders.vanillaplus"))
	row, err := repo.find(ctx, id)
	if err != nil || !sameModPath(row.Root, mods) || !strings.EqualFold(filepath.Ext(row.Path), ".zipmod") {
		return ""
	}
	file, err := modOpenIndexed(row)
	if err != nil {
		return ""
	}
	defer file.Close()
	return row.Path
}
func (s *unitySession) cleanWork() {
	if s.retained {
		// Only the process directory (log, plugin files and isolated config)
		// must survive the first scene. Discard card data and draft snapshots.
		os.RemoveAll(filepath.Join(s.work, "card1"))
		for _, file := range []string{"request.json", "clip.bin", "stock.json", "draft.json", "filters.rgb", "particle.rgba", "projection.r8", "skin-maps.bin"} {
			os.Remove(filepath.Join(s.work, file))
		}
	} else {
		os.RemoveAll(s.work)
	}
}
func (s *unitySession) run(ctx context.Context, app *App, base, root, game, path, id string, choices UnityPluginChoices, settings map[string]any) error {
	plugins := choices.Enabled
	work, err := os.MkdirTemp("", "OnionUnity-")
	if err != nil {
		return err
	}
	defer s.cleanWork()
	s.work = work
	release, err := s.openSurface()
	if err != nil {
		return err
	}
	defer func() {
		if release != nil {
			release()
		}
	}()
	job, err := unityJob()
	if err != nil {
		return err
	}
	defer windows.CloseHandle(job)
	var shaders []string
	args := []string{"-batchmode", "-lighting", "v3", "-force-d3d11", "-surface", "Local\\OnionPreview-" + s.id, "-nativeRoot", root, "-edition", strings.ToUpper(game), "-logFile", filepath.Join(work, "unity.log")}
	args = append(args, "-results", work, "-unityComposite", "1", "-streamSlots", "2")
	if s.opening != nil {
		args = append(args, "-textureFeed", id)
	}
	if grade := modelGrade(root, game); grade != nil {
		if err := os.WriteFile(filepath.Join(work, "grade.rgb"), grade, 0600); err != nil {
			return err
		}
	}
	var builtin []string
	extras := slices.ContainsFunc(plugins, isLocalPluginKey)
	var staged chan error
	if extras && s.opening != nil && supportsLocalWait(base) {
		staged = make(chan error, 1)
		for _, plugin := range plugins {
			if !isLocalPluginKey(plugin) {
				builtin = append(builtin, plugin)
			}
		}
		args = append(args, "-awaitLocal", "1")
	} else {
		builtin, extras, err = app.stageUnityPlugins(ctx, game, work, plugins, s.opening != nil)
		if err != nil {
			return err
		}
	}
	if extras {
		builtin = append(builtin, "local")
	}
	bepRoot := filepath.Join(root, "BepInEx")
	if len(plugins) > 0 {
		if len(choices.Trusted) > 0 {
			args = append(args, "-previewTrust", strings.Join(choices.Trusted, ","))
		}
		if inv, e := app.pluginLocation(game); e == nil && sameModPath(root, inv.root) {
			bepRoot = inv.BepInEx
			args = append(args, "-previewBepRoot", inv.BepInEx)
		}
		args = append(args, "-plugins", "effects", "-previewPlugins", strings.Join(builtin, ","))
	}
	stageAz := func(late bool) error {
		paths, version := app.previewShaderPackages(ctx, game, root).selectKKLT(app.model.kklt.versionOf)
		shaders = append(shaders, paths...)
		pack := app.repository.previewShaderPackage(game, root)
		if pack != "" {
			shaders = append(shaders, pack)
		}
		if len(paths) > 0 || pack != "" {
			data, _ := json.Marshal(map[string]any{"paths": paths, "shaderPack": pack, "kkltVersion": version})
			if err := os.WriteFile(filepath.Join(work, "az.json"), data, 0600); err != nil {
				return err
			}
		}
		if pack != "" && !late {
			args = append(args, "-shaderPack", pack)
		}
		return nil
	}
	lateAz := false
	if slices.Contains(plugins, "material") {
		lateAz = s.opening != nil && supportsPlayerFlag(base, "-lateAz")
		if lateAz {
			args = append(args, "-lateAz", "1")
		} else if err = stageAz(false); err != nil {
			return err
		}
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	raw, _ := json.Marshal(map[string]any{"cards": []string{path}})
	if err = os.WriteFile(filepath.Join(work, "request.json"), raw, 0600); err != nil {
		return err
	}
	stage := filepath.Join(work, "card1")
	if err = os.Mkdir(stage, 0700); err != nil {
		return err
	}
	node, script, err := sceneTools(base)
	if err != nil {
		return err
	}
	var entry unityScene
	var generationScene uint64
	var stopConversion func()
	defer func() {
		if stopConversion != nil {
			stopConversion()
		}
	}()
	startConverter := func(early bool) error {
		params := []string{script, stage, "--live", "--hierarchy"}
		if early {
			params = append(params, "--await-input")
		}
		reader := upgradeHiddenCommand(ctx, node, params...)
		reader.Dir = work
		if err := reader.Start(); err != nil {
			return err
		}
		readerDone := make(chan struct{})
		go func() {
			defer close(readerDone)
			if err := reader.Wait(); ctx.Err() == nil {
				if err != nil {
					_ = os.WriteFile(filepath.Join(work, "failed.txt"), []byte("Unity 角色场景转换失败"), 0600)
				} else {
					_ = os.WriteFile(filepath.Join(work, "card1.ready"), []byte("ok"), 0600)
				}
			}
		}()
		stopConversion = func() {
			select {
			case <-readerDone:
			default:
				_ = reader.Process.Kill()
				<-readerDone
			}
		}
		if err := unityWatchJob(reader, job); err != nil {
			return err
		}
		return nil
	}
	primed := false
	if s.opening != nil && !modelMemoryPressure() {
		if src, e := os.ReadFile(script); e == nil && bytes.Contains(src, []byte("--await-input")) {
			primed = true
		}
	}
	// For switches, conversion overlaps retirement of the previous player.
	// On the first card Unity can instead initialize while the reader works.
	view := unityEditionView{session: s.id}
	defer view.close()
	prepareScene := func() error {
		inputs, err := app.unityInputs(id, game)
		if err != nil {
			return err
		}
		if inputs.info.SourceGame != "" && slices.Contains(plugins, "api") {
			inputs.editionView = &view
		}
		var hit bool
		entry, generationScene, hit, err = app.unity.scenes.restore(&inputs, stage, node, script, settings)
		if err != nil {
			return err
		}
		if hit {
			if err = os.WriteFile(filepath.Join(work, "card1.ready"), []byte("ok"), 0600); err != nil {
				return err
			}
		} else {
			if err = inputs.export(stage, true, 0, time.Now(), settings); err != nil {
				return err
			}
			if !primed {
				return startConverter(false)
			}
		}
		if primed {
			signal := []byte("1")
			if hit {
				signal[0] = '0'
			}
			tmp := filepath.Join(stage, "input.tmp")
			if err := os.WriteFile(tmp, signal, 0600); err != nil {
				return err
			}
			return os.Rename(tmp, filepath.Join(stage, "input.ready"))
		}
		return nil
	}
	if s.opening == nil {
		if err = prepareScene(); err != nil {
			return err
		}
	}
	var key string
	if staged == nil && !lateAz {
		key = unityReuseKey(base, root, game, bepRoot, work, choices, shaders)
	}
	args = append(args, "-stream", "yes", "-reuse", "1")
	args = append(args, "-sceneRoot", work, "-cards", "card1")
	player := upgradeHiddenCommand(context.Background(), filepath.Join(base, "native", "Player", "OnionPreview.exe"), args...)
	player.Dir = work
	// Do not run two Unity players (or their local plugins) concurrently.
	if s.previous != nil {
		select {
		case <-s.previous:
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(3500 * time.Millisecond):
			return errors.New("上一个预览播放器未能及时退出，请重试")
		}
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	p, generation := app.unity.pool.take()
	if p != nil && !p.resume(ctx, s, key) {
		p.close()
		p = nil
	}
	if ctx.Err() != nil {
		if p != nil {
			s.detachPlayer(p, release)
			release = nil
			p.close()
		}
		return ctx.Err()
	}
	if p == nil {
		p, err = startUnityPlayer(player, key)
		if err != nil {
			return err
		}
	}
	ready := false
	defer func() {
		s.detachPlayer(p, release)
		release = nil
		if ready && s.park.Load() && key != "" && p.scenes < unityMaxScenes && !modelMemoryPressure() && regularPreviewFile(filepath.Join(work, "reuse.ready")) {
			p.signal(-2)
			p.parkedOnce = true
			if app.unity.pool.put(p, generation) {
				s.retained = p.origin == work
				return
			}
		}
		p.close()
	}()
	if primed {
		if err = startConverter(true); err != nil {
			return err
		}
	}
	// The cold player reads az.json only after card1.ready. Let Unity
	// initialize while the reader is still scanning the mod directories.
	if lateAz {
		if err = stageAz(true); err != nil {
			return err
		}
	}
	if staged != nil {
		stageCtx, stop := context.WithCancel(ctx)
		go func() {
			defer close(staged)
			_, _, e := app.stageUnityPlugins(stageCtx, game, work, plugins, true)
			staged <- e
		}()
		defer func() {
			stop()
			for range staged {
			}
		}()
		select {
		case err = <-staged:
			if err != nil {
				return err
			}
		case <-ctx.Done():
			return ctx.Err()
		case <-p.finished:
			return errors.New("等待本机插件时播放器提前退出")
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
	}
	if staged != nil || lateAz {
		key = unityReuseKey(base, root, game, bepRoot, work, choices, shaders)
		p.key = key
	}
	if staged != nil {
		if err = os.WriteFile(filepath.Join(work, "local.ready"), []byte("1"), 0600); err != nil {
			return err
		}
	}
	if s.opening != nil {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-p.finished:
			return errors.New("Unity 启动时提前退出")
		case <-s.opening:
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if err = prepareScene(); err != nil {
			return err
		}
	}
	ticker := time.NewTicker(8 * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-p.finished:
			if p.exit != nil {
				return fmt.Errorf("Unity 提前退出：%w", p.exit)
			}
			return errors.New("Unity 播放器已退出")
		case <-ticker.C:
			if msg, e := os.ReadFile(filepath.Join(work, "failed.txt")); e == nil {
				return errors.New(string(msg))
			}
			if ready {
				continue
			}
			version, e := os.ReadFile(filepath.Join(work, "surface.ready"))
			if e != nil || len(version) == 0 {
				continue
			} else if string(version) != "4" && string(version) != "5" && string(version) != "6" {
				return errors.New("请同步更新 Unity 预览播放器")
			}
			view.close() // Native card binding has finished before surface.ready.
			raw, e := os.ReadFile(filepath.Join(work, "card1", "scene.json"))
			if e != nil {
				return e
			}
			var layout unityLayout
			if e = json.Unmarshal(raw, &layout); e != nil {
				return e
			}
			if layout.Bones < 1 || layout.Bones > 8192 || len(layout.Meshes) > 2048 {
				return errors.New("Unity 模型数据无效")
			}
			layout.ClipSampling = string(version) == "6"
			if (string(version) != "4") != (len(layout.Rig) > 0) {
				return errors.New("Unity 骨架与播放器版本不一致")
			}
			if status, err := os.ReadFile(filepath.Join(work, "render-status.json")); err == nil && len(status) <= 256<<10 && json.Valid(status) {
				layout.RenderStatus = status
			}
			if len(plugins) > 0 {
				if trust, e := os.ReadFile(filepath.Join(work, "plugin-trust.json")); e == nil && len(trust) <= 128<<10 && json.Valid(trust) {
					layout.PluginTrust = trust
				}
				status, e := os.ReadFile(filepath.Join(work, "plugins.json"))
				if e != nil || json.Unmarshal(status, &layout.Plugins) != nil {
					return errors.New("请更新 Unity 播放器后重试")
				}
			}
			if extras {
				var summary struct {
					Items []struct {
						Key, Status string
						Entries     []string
					}
				}
				body, e := os.ReadFile(filepath.Join(work, "local-status.json"))
				if e != nil || len(body) > 4<<20 || json.Unmarshal(body, &summary) != nil {
					return errors.New("请更新 Unity 本机插件组件")
				}
				layout.PluginEntries = make(map[string][]string)
				for _, item := range summary.Items {
					if isLocalPluginKey(item.Key) {
						layout.Plugins[item.Key] = item.Status
						layout.PluginEntries[item.Key] = item.Entries
					}
				}
			}
			if slices.Contains(plugins, "bpc") || slices.Contains(plugins, "colliders") {
				raw, e := os.ReadFile(filepath.Join(work, "physics.json"))
				if e != nil || len(raw) > 65536 || !json.Valid(raw) {
					return errors.New("请同步更新 Unity 物理组件")
				}
				layout.Physics = raw
			}
			size := 4 * (48 + len(layout.Meshes) + 10*layout.Bones)
			if len(layout.Rig) > 0 {
				size += 3 * 4
			}
			if layout.ClipSampling {
				size += 3 * 4
			}
			sceneBytes := layout.Bytes
			layout.Bytes = 0
			layout.AsyncFrames = s.playbackSlotsReady()
			layout.FrameStream = s.startFrameStream(ctx, size)
			data, e := json.Marshal(layout)
			if e != nil {
				return e
			}
			var capabilities struct{ Picking bool }
			_ = json.Unmarshal(layout.RenderStatus, &capabilities)
			s.mu.Lock()
			s.picking = capabilities.Picking
			s.layout = string(data)
			s.poseSize = size
			s.state = "ready"
			s.mu.Unlock()
			close(s.published)
			ready = true
			app.unity.scenes.capture(ctx, stage, entry, generationScene, raw, sceneBytes)
			ticker.Reset(500 * time.Millisecond)
		}
	}
}
