package desktop

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

type upgradeTorrentSpec struct {
	URL        string
	SHA        string
	Size       int64
	Prefix     string
	Descriptor []byte
	Files      map[string]upgradeTorrentFile
}

type upgradeTorrentFile struct {
	Relative string
	HostPath string
	DiskPath string
	Size     int64
}

func upgradeTorrentFromManifest(m upgradeManifest, mirror string) *upgradeTorrentSpec {
	spec := &upgradeTorrentSpec{Prefix: m.TorrentRoot}
	if mirror != "" && m.TorrentArtifact.Key != "" {
		u, err := upgradeSourceURL(mirror)
		key, keyErr := upgradeRelative(m.TorrentArtifact.Key, false)
		artifact := m.TorrentArtifact
		sha, shaErr := hex.DecodeString(artifact.SHA)
		if err != nil || keyErr != nil || shaErr != nil || len(sha) != sha256.Size || artifact.Bytes < 0 || artifact.Bytes > 16<<20 ||
			u.User != nil || (u.Scheme != "http" && u.Scheme != "https") || strings.ContainsAny(key, "?#%") {
			return nil
		}
		u.Path, u.RawPath, u.RawQuery, u.Fragment = "/"+key, "", "", ""
		spec.URL, spec.SHA, spec.Size = u.String(), strings.ToLower(artifact.SHA), artifact.Bytes
		return spec
	}
	if m.TorrentFile == "" {
		return nil
	}
	source, err := upgradeSourceURL(m.From)
	dir, e := upgradeRemotePrefix(upgradeFirst(m.TorrentRoot, m.Server))
	file, f := upgradeRelative(m.TorrentFile, false)
	if err != nil || e != nil || f != nil || strings.Contains(file, "/") {
		return nil
	}
	switch {
	case source.Scheme == "mega" || upgradeMegaPublic(source):
		root, err := upgradeMegaRemoteRoot(source, dir)
		if err != nil {
			return nil
		}
		spec.URL = upgradeMegaObject(source, path.Join(root, file))
	case source.Scheme == "csb":
		_, prefix, err := upgradeS3Parts(source)
		if err != nil {
			return nil
		}
		spec.URL = upgradeS3Object(source, path.Join(prefix, dir, file))
	case source.Scheme == "file":
		name := upgradeLocalPath(source)
		if info, err := os.Stat(name); err == nil && info.Mode().IsRegular() {
			spec.URL = upgradeArchiveURL(name, file)
		} else {
			spec.URL = upgradeJoin(source, path.Join(dir, file))
		}
	default:
		spec.URL = upgradeJoin(source, path.Join(dir, file))
	}
	return spec
}

func (a *App) upgradeReadTorrent(ctx context.Context, client *http.Client, spec *upgradeTorrentSpec) ([]byte, map[string]upgradeTorrentFile, error) {
	if len(spec.Descriptor) > 0 {
		return spec.Descriptor, spec.Files, nil
	}
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	in, err := a.upgradeOpen(ctx, client, spec.URL)
	if err != nil {
		return nil, nil, err
	}
	defer in.Close()
	raw, err := upgradeReadLimited(in, 16<<20)
	if err != nil {
		return nil, nil, err
	}
	if (spec.Size > 0 && int64(len(raw)) != spec.Size) || (spec.SHA != "" && fmt.Sprintf("%x", sha256.Sum256(raw)) != spec.SHA) {
		return nil, nil, errors.New("Torrent 元数据校验失败")
	}
	files, err := upgradeParseTorrent(raw, spec.Prefix)
	return raw, files, err
}

var errUpgradeTorrent = errors.New("Torrent 元数据格式无效")

type upgradeBencode struct {
	raw        []byte
	pos, nodes int
}

func (r *upgradeBencode) value(depth int) (any, error) {
	r.nodes++
	if r.pos >= len(r.raw) || depth > 40 || r.nodes > 600000 {
		return nil, errUpgradeTorrent
	}
	switch r.raw[r.pos] {
	case 'i':
		start := r.pos + 1
		off := strings.IndexByte(string(r.raw[start:min(len(r.raw), start+24)]), 'e')
		if off < 1 {
			return nil, errUpgradeTorrent
		}
		n, err := strconv.ParseInt(string(r.raw[start:start+off]), 10, 64)
		r.pos = start + off + 1
		return n, err
	case 'l', 'd':
		isDict := r.raw[r.pos] == 'd'
		r.pos++
		var list []any
		dict := map[string]any{}
		for r.pos < len(r.raw) && r.raw[r.pos] != 'e' {
			value, err := r.value(depth + 1)
			if err != nil {
				return nil, err
			}
			if !isDict {
				list = append(list, value)
				continue
			}
			key, ok := value.(string)
			if !ok || len(key) > 256 {
				return nil, errUpgradeTorrent
			}
			if _, exists := dict[key]; exists {
				return nil, errUpgradeTorrent
			}
			value, err = r.value(depth + 1)
			if err != nil {
				return nil, err
			}
			dict[key] = value
		}
		if r.pos == len(r.raw) {
			return nil, errUpgradeTorrent
		}
		r.pos++
		if isDict {
			return dict, nil
		}
		return list, nil
	default:
		start := r.pos
		off := strings.IndexByte(string(r.raw[start:min(len(r.raw), start+12)]), ':')
		if off < 1 {
			return nil, errUpgradeTorrent
		}
		length, err := strconv.Atoi(string(r.raw[start : start+off]))
		start += off + 1
		if err != nil || length < 0 || length > len(r.raw)-start {
			return nil, errUpgradeTorrent
		}
		r.pos = start + length
		return string(r.raw[start:r.pos]), nil
	}
}

func upgradeParseTorrent(raw []byte, prefix string) (map[string]upgradeTorrentFile, error) {
	r := upgradeBencode{raw: raw}
	value, err := r.value(0)
	root, _ := value.(map[string]any)
	info, _ := root["info"].(map[string]any)
	if err != nil || r.pos != len(raw) || info == nil {
		return nil, errUpgradeTorrent
	}
	name, _ := info["name"].(string)
	if alt, ok := info["name.utf-8"].(string); ok {
		name = alt
	}
	name, err = upgradeRelative(name, false)
	if err != nil || strings.Contains(name, "/") {
		return nil, errUpgradeTorrent
	}
	prefix, err = upgradeRemotePrefix(prefix)
	if err != nil {
		return nil, errUpgradeTorrent
	}
	output := map[string]upgradeTorrentFile{}
	diskSeen := map[string]bool{}
	add := func(raw string, n int64, multiple bool) error {
		clean, err := upgradeRelative(raw, false)
		if err != nil || n < 0 || n > upgradeMaxFile {
			return errUpgradeTorrent
		}
		physical := clean
		if multiple && !strings.HasPrefix(strings.ToLower(clean), strings.ToLower(name)+"/") {
			physical = path.Join(name, clean)
		}
		if diskSeen[strings.ToLower(physical)] {
			return errUpgradeTorrent
		}
		diskSeen[strings.ToLower(physical)] = true
		rel := clean
		if prefix != "" {
			var matches bool
			rel, matches = upgradeUnderPrefix(clean, prefix)
			if !matches {
				if shortened, ok := upgradeUnderPrefix(prefix, name); ok && shortened != "" {
					rel, matches = upgradeUnderPrefix(clean, shortened)
				}
			}
			if !matches && strings.EqualFold(prefix, name) && multiple {
				rel, matches = clean, true
			}
			if !matches || rel == "" {
				return nil
			}
		}
		if tail, ok := upgradeUnderPrefix(rel, name); ok && tail != "" && multiple {
			rel = tail
		}
		key := strings.ToLower(rel)
		if _, present := output[key]; present {
			return errUpgradeTorrent
		}
		output[key] = upgradeTorrentFile{Relative: rel, HostPath: clean, DiskPath: physical, Size: n}
		return nil
	}
	if entries, multi := info["files"].([]any); multi {
		for _, value := range entries {
			entry, _ := value.(map[string]any)
			parts, _ := entry["path"].([]any)
			if alt, ok := entry["path.utf-8"].([]any); ok {
				parts = alt
			}
			attrs, _ := entry["attr"].(string)
			n, valid := entry["length"].(int64)
			if entry == nil || len(parts) == 0 || !valid || strings.Contains(attrs, "l") {
				return nil, errUpgradeTorrent
			}
			var components []string
			for _, p := range parts {
				s, ok := p.(string)
				if !ok || strings.ContainsAny(s, "/\\") {
					return nil, errUpgradeTorrent
				}
				components = append(components, s)
			}
			if err := add(strings.Join(components, "/"), n, true); err != nil {
				return nil, err
			}
		}
	} else if n, ok := info["length"].(int64); ok {
		if err := add(name, n, false); err != nil {
			return nil, err
		}
	}
	if len(output) == 0 {
		return nil, errors.New("Torrent 中没有符合安装目录的文件")
	}
	return output, nil
}

type upgradeTorrentRequest struct {
	TorrentPath   string   `json:"torrentPath"`
	Destination   string   `json:"destination"`
	Cache         string   `json:"cacheDirectory"`
	Selected      []string `json:"selectedPaths"`
	ListenPort    int      `json:"listenPort"`
	PortForward   bool     `json:"portForward"`
	DownloadLimit int      `json:"downloadLimit"`
	UploadLimit   int      `json:"uploadLimit"`
	Seed          bool     `json:"seedAfterComplete"`
	Completion    string   `json:"completionPath"`
}

type upgradeSeed struct {
	destination string
	stopped     chan struct{}
}

func (a *App) upgradeTorrentPack(ctx context.Context, client *http.Client, batch *UpgradeBatch, pack upgradeSelectedPack, transfer *upgradeTransfer, prefs upgradePreferences) (map[string]string, error) {
	if !prefs.P2P || pack.torrent == nil {
		return nil, nil
	}
	binary := a.upgradeHelper("monotorrent")
	if binary == "" {
		return nil, errors.New("找不到 MonoTorrent 运行组件")
	}
	raw, files, err := a.upgradeReadTorrent(ctx, client, pack.torrent)
	if err != nil {
		return nil, err
	}
	selected := map[string]upgradeTorrentFile{}
	var paths []string
	for _, item := range pack.items {
		if item.Action == "extra" {
			continue
		}
		file, ok := files[strings.ToLower(item.Path)]
		if !ok || item.RemoteSize >= 0 && item.RemoteSize != file.Size {
			continue
		}
		selected[item.ID] = file
		paths = append(paths, file.HostPath)
	}
	if len(paths) == 0 {
		return nil, nil
	}
	key := sha256.Sum256([]byte(pack.id))
	destination := filepath.Join(batch.Staging, "torrent-"+hex.EncodeToString(key[:8]))
	cache := filepath.Join(destination, ".monotorrent-cache")
	if _, err := upgradeBatchAsset(batch, cache); err != nil {
		return nil, err
	}
	rel, err := modRelative(batch.Root, cache)
	if err != nil {
		return nil, err
	}
	if err := safeModDir(batch.Root, rel); err != nil {
		return nil, err
	}
	torrent := filepath.Join(cache, "upgrade.torrent")
	if err := shareWriteNew(torrent, func(out *os.File) error { _, err := out.Write(raw); return err }); err != nil {
		return nil, err
	}
	marker := filepath.Join(cache, "complete.marker")
	request := upgradeTorrentRequest{TorrentPath: torrent, Destination: destination, Cache: cache, Selected: paths,
		ListenPort: prefs.ListenPort, PortForward: prefs.PortForward, DownloadLimit: prefs.DownloadLimit, UploadLimit: prefs.UploadLimit, Seed: prefs.Seed, Completion: marker}
	requestFile := filepath.Join(cache, "request.json")
	if err := shareWriteNew(requestFile, func(out *os.File) error { return json.NewEncoder(out).Encode(request) }); err != nil {
		return nil, err
	}
	defer os.Remove(requestFile)
	defer os.Remove(marker)
	for {
		if err := transfer.wait(ctx); err != nil {
			return nil, err
		}
		err = a.upgradeRunTorrent(ctx, binary, requestFile, request, pack.name, transfer)
		if !errors.Is(err, errUpgradePaused) {
			break
		}
	}
	if err != nil {
		return nil, err
	}
	result := map[string]string{}
	for id, file := range selected {
		for _, rel := range []string{file.DiskPath, file.HostPath} {
			name := filepath.Join(destination, filepath.FromSlash(rel))
			target, err := upgradeBatchAsset(batch, name)
			if err != nil {
				continue
			}
			if info, err := os.Lstat(target); err == nil && info.Mode().IsRegular() && info.Size() == file.Size {
				result[id] = target
				break
			}
		}
	}
	return result, nil
}

func (a *App) upgradeRunTorrent(ctx context.Context, binary, requestFile string, request upgradeTorrentRequest, label string, transfer *upgradeTransfer) error {
	cmd := upgradeHiddenCommand(context.Background(), binary, requestFile)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	if err = cmd.Start(); err != nil {
		return errors.New("无法启动 MonoTorrent")
	}
	done := make(chan error, 1)
	var moved atomic.Int64
	go func() {
		in := bufio.NewScanner(stdout)
		for in.Scan() {
			var event struct {
				Event string `json:"event"`
				Done  int64  `json:"completed"`
				Total int64  `json:"total"`
			}
			if json.Unmarshal(in.Bytes(), &event) == nil && event.Event == "progress" {
				moved.Store(event.Done)
				a.repository.report("正在使用 MonoTorrent 下载", int(event.Done), int(event.Total), label)
			}
		}
		done <- cmd.Wait()
	}()
	tick := time.NewTicker(200 * time.Millisecond)
	defer tick.Stop()
	success := func() bool {
		info, err := os.Lstat(request.Completion)
		return err == nil && info.Mode().IsRegular()
	}
	lastChanged := time.Now()
	var previous int64
	for {
		select {
		case err := <-done:
			if err == nil && success() {
				return nil
			}
			return errors.New("MonoTorrent 未完成所选文件")
		case <-ctx.Done():
			_ = cmd.Process.Kill()
			<-done
			return ctx.Err()
		case <-tick.C:
			if success() {
				if !request.Seed {
					select {
					case <-done:
					case <-time.After(3 * time.Second):
						_ = cmd.Process.Kill()
						<-done
					}
					return nil
				}
				a.upgrade.mu.Lock()
				seed := upgradeSeed{request.Destination, make(chan struct{})}
				if a.upgrade.seeds == nil {
					a.upgrade.seeds = map[*exec.Cmd]upgradeSeed{}
				}
				a.upgrade.seeds[cmd] = seed
				a.upgrade.mu.Unlock()
				go func() {
					<-done
					a.upgrade.mu.Lock()
					delete(a.upgrade.seeds, cmd)
					close(seed.stopped)
					a.upgrade.mu.Unlock()
				}()
				return nil
			}
			if transfer.paused() {
				_ = cmd.Process.Kill()
				<-done
				return errUpgradePaused
			}
			if now := moved.Load(); now != previous {
				previous, lastChanged = now, time.Now()
			}
			if time.Since(lastChanged) > 3*time.Minute {
				_ = cmd.Process.Kill()
				<-done
				return errors.New("MonoTorrent 下载超时")
			}
		}
	}
}

func (a *App) stopUpgradeSeeds() { a.stopUpgradeSeedsUnder("") }

func (a *App) stopUpgradeSeedsUnder(dir string) {
	a.upgrade.mu.Lock()
	var wait []chan struct{}
	for cmd, seed := range a.upgrade.seeds {
		if _, err := modRelative(dir, seed.destination); dir == "" || err == nil {
			_ = cmd.Process.Kill()
			wait = append(wait, seed.stopped)
		}
	}
	a.upgrade.mu.Unlock()
	deadline := time.NewTimer(3 * time.Second)
	defer deadline.Stop()
	for _, stopped := range wait {
		select {
		case <-stopped:
		case <-deadline.C:
			return
		}
	}
}

func (a *App) activeUpgradeSeed(dir string) bool {
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	for _, seed := range a.upgrade.seeds {
		if _, err := modRelative(dir, seed.destination); err == nil {
			return true
		}
	}
	return false
}
