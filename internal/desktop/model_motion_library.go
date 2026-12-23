package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"time"

	wails "github.com/wailsapp/wails/v2/pkg/runtime"
)

// A motion ID is resolved only against the most recent catalog of this
// open card. The UI never sends filesystem paths, archive members or Python.
type externalMotionRef struct {
	Kind string
	Data json.RawMessage
}

// Keep the last successful index for each source and edition, not clip
// contents. Reuse it only for an identical root, rig and built-in catalog.
type motionIndex struct {
	signature [32]byte
	catalog   string
	refs      map[string]externalMotionRef
}
type externalMotions struct {
	previous map[string]motionIndex
	refs     map[string]externalMotionRef
	cancel   context.CancelFunc
	serial   uint64
}

func (l *externalMotions) clear() {
	if l.cancel != nil {
		l.cancel()
	}
	*l = externalMotions{serial: l.serial + 1, previous: l.previous}
}

type motionLibraryEntry struct {
	ID         string          `json:"id"`
	Label      string          `json:"label"`
	Group      string          `json:"group"`
	SourceName string          `json:"sourceName"`
	Duration   float64         `json:"duration,omitempty"`
	Origin     string          `json:"origin,omitempty"`
	Ref        json.RawMessage `json:"ref,omitempty"`
}

func motionReaderPath() string {
	var dirs []string
	if base := unityExecutableDir(); base != "" {
		dirs = append(dirs, filepath.Join(base, "..", "..", "tools", "unity_preview"))
	}
	if exe, e := os.Executable(); e == nil {
		dir := filepath.Dir(exe)
		dirs = append(dirs, filepath.Join(dir, "tools", "unity_preview"), filepath.Join(dir, "..", "tools", "unity_preview"))
	}
	if _, src, _, ok := runtime.Caller(0); ok && filepath.IsAbs(src) {
		dirs = append(dirs, filepath.Join(filepath.Dir(src), "..", "..", "tools", "unity_preview"))
	}
	for _, dir := range dirs {
		f := filepath.Join(dir, "motion_reader.py")
		if st, e := os.Stat(f); e == nil && st.Mode().IsRegular() {
			return f
		}
	}
	return ""
}
func runMotionReader(ctx context.Context, request modelFields) ([]byte, error) {
	program, args, err := motionTools(unityExecutableDir())
	if err != nil {
		return nil, err
	}
	payload, err := json.Marshal(request)
	if err != nil {
		return nil, err
	}
	cmd := upgradeHiddenCommand(ctx, program, args...)
	cmd.Dir = filepath.Dir(program)
	cmd.Stdin = bytes.NewReader(payload)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	const limit = 32 << 20
	raw, err := io.ReadAll(io.LimitReader(stdout, limit+1))
	if err != nil || len(raw) > limit {
		_ = cmd.Process.Kill()
	}
	wait := cmd.Wait()
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if err != nil {
		return nil, err
	}
	if len(raw) > limit {
		return nil, errors.New("动作数据过大")
	}
	if wait != nil {
		if len(args) == 1 && args[0] == "--motion" {
			return nil, fmt.Errorf("动作读取器退出，请检查预览组件是否完整 (%w)", wait)
		}
		return nil, fmt.Errorf("动作读取器退出，请检查 Python 和 UnityPy 安装：%w", wait)
	}
	var status struct{ Error string }
	if json.Unmarshal(raw, &status) != nil {
		return nil, errors.New("动作数据格式异常")
	}
	if status.Error != "" {
		return nil, errors.New(status.Error)
	}
	return raw, nil
}
func (a *App) motionRequestLocked(kind string) modelFields {
	m := &a.model
	req := modelFields{"kind": kind, "root": m.root, "bindings": m.motionBindings}
	if kind == "loader" {
		game := m.unityInfo.Game
		req["mods"] = upgradeFirst(a.repository.configuredPath(game+"_mods"), filepath.Join(m.root, "mods"))
		req["config"] = filepath.Join(upgradeFirst(a.repository.configuredPath(game+"_bepinex"), filepath.Join(m.root, "BepInEx")), "config", "AnimationLoader")
	}
	return req
}

func (a *App) ModelCancelMotionLibrary(id string) {
	m := &a.model
	m.Lock()
	defer m.Unlock()
	if id != "" && m.id == id && m.library.cancel != nil {
		m.library.cancel()
		m.library.cancel = nil
		m.library.serial++
	}
}

func (a *App) ModelMotionLibrary(id, kind string, refresh bool) (string, error) {
	if kind != "studio" && kind != "loader" && kind != "poses" {
		return "", errors.New("未知的动作来源")
	}
	m := &a.model
	m.Lock()
	if id == "" || id != m.id {
		m.Unlock()
		return "", errors.New("角色已变更")
	}
	l := &m.library
	if l.cancel != nil {
		l.cancel()
	}
	l.serial++
	serial := l.serial

	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Minute)
	l.cancel = cancel
	defer cancel()
	req := a.motionRequestLocked(kind)
	existing := make([]string, 0, len(m.states))
	for state := range m.states {
		existing = append(existing, state)
	}
	sort.Strings(existing)
	req["existing"] = existing
	requestJSON, err := json.Marshal(req)
	if err != nil {
		m.Unlock()
		return "", err
	}
	signature := sha256.Sum256(requestJSON)
	indexKey := m.unityInfo.Game + "/" + kind
	if l.refs == nil {
		l.refs = make(map[string]externalMotionRef)
	}
	if kind != "poses" && !refresh {
		if snapshot, ok := l.previous[indexKey]; ok && snapshot.signature == signature {
			for k, v := range snapshot.refs {
				l.refs[k] = v
			}
			m.Unlock()
			return snapshot.catalog, nil
		}
	}
	m.Unlock()
	raw, err := runMotionReader(ctx, req)
	if err != nil {
		return "", err
	}
	var result struct {
		Items []motionLibraryEntry `json:"items"`
		Note  string               `json:"note"`
	}
	if err = json.Unmarshal(raw, &result); err != nil {
		return "", err
	}
	m.Lock()
	defer m.Unlock()
	if id != m.id || l.serial != serial {
		return "", context.Canceled
	}
	refs := make(map[string]externalMotionRef, len(result.Items))
	for i := range result.Items {
		row := &result.Items[i]
		if !strings.HasPrefix(row.ID, kind+"-") || len(row.Ref) == 0 {
			return "", errors.New("动作索引无效")
		}
		refs[row.ID] = externalMotionRef{kind, row.Ref}
		row.Ref = nil
	}
	body, err := json.Marshal(result)
	if err != nil {
		return "", err
	}
	for k, v := range l.refs {
		if v.Kind == kind {
			delete(l.refs, k)
		}
	}
	for k, v := range refs {
		l.refs[k] = v
	}
	catalog := string(body)
	if kind != "poses" {
		if l.previous == nil {
			l.previous = make(map[string]motionIndex)
		}
		l.previous[indexKey] = motionIndex{signature, catalog, refs}
	}
	return catalog, nil
}

// The caller owns m.Lock on entry. Release it before starting the worker.
func (a *App) loadExternalMotionLocked(id string, ref externalMotionRef) (string, error) {
	m := &a.model
	if m.cancel != nil {
		m.cancel()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	m.cancel = cancel
	defer cancel()
	req := a.motionRequestLocked(ref.Kind)
	req["ref"] = ref.Data
	m.Unlock()
	raw, err := runMotionReader(ctx, req)
	if err != nil {
		return "", err
	}
	m.Lock()
	defer m.Unlock()
	if id != m.id {
		return "", context.Canceled
	}
	return string(raw), nil
}

// Explicit selection outside UserData/studio/pose is read once and never
// registered as a path accessible through a client-supplied action ID.
func (a *App) ModelImportStudioPose(id string) (string, error) {
	file, err := a.openFileDialog(wails.OpenDialogOptions{Title: "选择 PoseLibrary 或 Studio 姿势", Filters: []wails.FileFilter{{DisplayName: "姿势文件", Pattern: "*.png;*.dat"}}})
	if err != nil || file == "" {
		return "", err
	}
	switch strings.ToLower(filepath.Ext(file)) {
	case ".png", ".dat":
	default:
		return "", errors.New("请选择 PNG 或 DAT 姿势文件")
	}
	m := &a.model
	m.Lock()
	if id == "" || id != m.id {
		m.Unlock()
		return "", errors.New("角色已变更")
	}
	req := a.motionRequestLocked("poses")
	req["poseFolder"] = filepath.Dir(file)
	req["ref"] = modelFields{"file": filepath.Base(file)}
	m.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	raw, err := runMotionReader(ctx, req)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}
