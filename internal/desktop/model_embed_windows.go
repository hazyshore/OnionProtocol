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

// One private mapping per player. The first int32 transfers ownership:
// 0 idle, 1 pose ready, 2 reply ready, 3 pick request, -1 quit. Payload starts at byte 16.
const unitySurfaceBytes = 16 + 3145728*4

// The first slot is unchanged for old players, edits, picking and stills.
// Two more let the GPU finish a playback frame during the next submission.
const unityMappingBytes = 3 * unitySurfaceBytes

type unityHost struct {
	sync.Mutex
	active *unitySession
}
type unitySession struct {
	packed                 []byte
	id                     string
	cancel                 context.CancelFunc
	done                   chan struct{}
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
		atomic.StoreInt32(flag, 0)
		if hit > 0xffffff {
			w.WriteHeader(500)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(w, `{"part":%d,"sub":%d}`, int(hit>>12)-1, hit&4095)
		return
	}
	if r.URL.Query().Has("clip") || r.URL.Query().Has("draft") {
		// Changes are complete snapshots. Publish only after the whole body
		// is written, and only between frames of this session.
		clip := r.URL.Query().Has("clip")
		file, version, offset, limit := "draft.json", &s.draftVersion, 4, int64(72<<20)
		if clip {
			file, version, offset, limit = "clip.bin", &s.clipVersion, 8, 32<<20
		}
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, limit))
		if err != nil || (clip && len(raw)%4 != 0) || (!clip && !json.Valid(raw)) {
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
		*version++
		binary.LittleEndian.PutUint32(s.surface[offset:], *version)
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

const unityTrailerBytes = (5 + 14 + 1 + 4 + 5 + 3) * 4

func unityPoseDimensions(raw []byte, size int) (int, int) {
	// Optional trailers: VMD camera, Unity compositing, brow rate, previous face selection and weights,
	// then binocular UV offsets and shader time, toon ramp index and line controls.
	const shotBytes, postBytes, browBytes, blendBytes, gazeBytes, toonBytes = 5 * 4, 14 * 4, 4, 4 * 4, 5 * 4, 3 * 4
	if size < 48*4 || len(raw) < size {
		return 0, 0
	}
	flags := math.Float32frombits(binary.LittleEndian.Uint32(raw[47*4:]))
	if !(flags >= 0 && flags <= 63 && flags == float32(int(flags))) {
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

func unityPackRows(dst, pixels []byte, width, height int) []byte {
	size := 4 * height
	if cap(dst) < size {
		dst = make([]byte, size, size+len(pixels)/5)
	}
	dst = dst[:size]
	stride := width * 4
	// Compare transparent margins in vectorized blocks. The scalar tail
	// preserves the wire format, including odd widths and empty rows.
	var zero [256]byte
	for y := 0; y < height; y++ {
		row := pixels[y*stride : (y+1)*stride]
		l, r := 0, stride
		for l+len(zero) <= r && bytes.Equal(row[l:l+len(zero)], zero[:]) {
			l += len(zero)
		}
		for r-len(zero) >= l && bytes.Equal(row[r-len(zero):r], zero[:]) {
			r -= len(zero)
		}
		for l+8 <= r && binary.LittleEndian.Uint64(row[l:]) == 0 {
			l += 8
		}
		for r-8 >= l && binary.LittleEndian.Uint64(row[r-8:]) == 0 {
			r -= 8
		}
		binary.LittleEndian.PutUint16(dst[4*y:], uint16(l/4))
		binary.LittleEndian.PutUint16(dst[4*y+2:], uint16((r-l)/4))
		dst = append(dst, row[l:r]...)
	}
	return dst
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
func (a *App) ModelUnityStop(id string) {
	a.unity.Lock()
	s := a.unity.active
	if s == nil || s.id != id && id != "" {
		a.unity.Unlock()
		return
	}
	a.unity.active = nil
	a.unity.Unlock()
	s.cancel()
	select {
	case <-s.done:
	case <-time.After(3500 * time.Millisecond):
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
	a.model.Unlock()
	if id == "" || info.ID != id {
		return "", errors.New("角色已变更，请重试")
	}
	game := info.Game
	dir := a.repository.configuredPath(game + "_root")
	if err := a.checkSoftwareGameRoot(game, dir); err != nil {
		return "", err
	}
	if !a.ModelRuntimeReady() {
		return "", errors.New("内置角色解析器不完整，请重新解压完整版本")
	}
	a.ModelUnityStop("")
	ctx, cancel := context.WithCancel(context.Background())
	s := &unitySession{id: rand.Text(), cancel: cancel, done: make(chan struct{}), state: "starting"}
	a.unity.Lock()
	if old := a.unity.active; old != nil {
		old.cancel()
	}
	a.unity.active = s
	a.unity.Unlock()
	go func() {
		defer close(s.done)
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
func (s *unitySession) run(ctx context.Context, app *App, base, root, game, path, id string, choices UnityPluginChoices, settings map[string]any) error {
	plugins := choices.Enabled
	work, err := os.MkdirTemp("", "OnionUnity-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(work)
	s.work = work
	release, err := s.openSurface()
	if err != nil {
		return err
	}
	defer release()
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return err
	}
	defer windows.CloseHandle(job)
	limit := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	limit.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	if _, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&limit)), uint32(unsafe.Sizeof(limit))); err != nil {
		return err
	}
	args := []string{"-batchmode", "-lighting", "v3", "-force-d3d11", "-surface", "Local\\OnionPreview-" + s.id, "-nativeRoot", root, "-edition", strings.ToUpper(game), "-logFile", filepath.Join(work, "unity.log")}
	args = append(args, "-results", work, "-unityComposite", "1", "-streamSlots", "2")
	if grade := modelGrade(root, game); grade != nil {
		if err := os.WriteFile(filepath.Join(work, "grade.rgb"), grade, 0600); err != nil {
			return err
		}
	}
	builtin, extras, err := app.stageUnityPlugins(ctx, game, work, plugins)
	if err != nil {
		return err
	}
	if extras {
		builtin = append(builtin, "local")
	}
	if len(plugins) > 0 {
		if len(choices.Trusted) > 0 {
			args = append(args, "-previewTrust", strings.Join(choices.Trusted, ","))
		}
		if inv, e := app.pluginLocation(game); e == nil && sameModPath(root, inv.root) {
			args = append(args, "-previewBepRoot", inv.BepInEx)
		}
		args = append(args, "-plugins", "effects", "-previewPlugins", strings.Join(builtin, ","))
	}
	if slices.Contains(plugins, "material") {
		if paths := app.azPackages(ctx, game, root); len(paths) > 0 {
			data, _ := json.Marshal(map[string]any{"paths": paths})
			if err := os.WriteFile(filepath.Join(work, "az.json"), data, 0600); err != nil {
				return err
			}
		}
		if path := app.repository.previewShaderPackage(game, root); path != "" {
			args = append(args, "-shaderPack", path)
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
	if err = app.exportUnityData(id, stage, game, 0, time.Now(), settings); err != nil {
		return err
	}
	node, script, err := sceneTools(base)
	if err != nil {
		return err
	}
	reader := upgradeHiddenCommand(ctx, node, script, stage, "--live", "--hierarchy")
	reader.Dir = work
	if err = reader.Start(); err != nil {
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
	defer func() {
		select {
		case <-readerDone:
		default:
			_ = reader.Process.Kill()
			<-readerDone
		}
	}()
	if err = unityWatchJob(reader, job); err != nil {
		return err
	}
	args = append(args, "-stream", "yes")
	args = append(args, "-sceneRoot", work, "-cards", "card1")
	player := upgradeHiddenCommand(context.Background(), filepath.Join(base, "native", "Player", "OnionPreview.exe"), args...)
	player.Dir = work
	if err = player.Start(); err != nil {
		return err
	}
	finished := make(chan struct{})
	var exit error
	go func() { exit = player.Wait(); close(finished) }()
	defer func() {
		s.frame.Lock()
		atomic.StoreInt32((*int32)(unsafe.Pointer(&s.surface[0])), -1)
		if s.wake != 0 {
			windows.SetEvent(s.wake)
		}
		s.frame.Unlock()
		select {
		case <-finished:
		case <-time.After(1200 * time.Millisecond):
			_ = player.Process.Kill()
			<-finished
		}
	}()

	if err = unityWatchJob(player, job); err != nil {
		return err
	}
	ticker := time.NewTicker(80 * time.Millisecond)
	defer ticker.Stop()
	ready := false
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-finished:
			if exit != nil {
				return fmt.Errorf("Unity 提前退出：%w", exit)
			}
			return nil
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
			ready = true
		}
	}
}
