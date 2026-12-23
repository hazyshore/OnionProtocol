//go:build unityprobe

package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

// Only cache the reader's immutable response. Re-evaluate the input card,
// plugins, shader rules, coordinate, package metadata and renderer every time.
const unityDiskLimit = 192 << 20
const unityEntryLimit = 96 << 20

var unityName = regexp.MustCompile("^[0-9a-f]{64}[.]packet$")

type unityCache struct {
	dir, name string
	data      []byte
	hit       bool
}

func unityKey(scope, key [32]byte) string {
	h := sha256.New()
	h.Write([]byte("unity-reader-1"))
	h.Write(scope[:])
	h.Write(key[:])
	return fmt.Sprintf("%x.packet", h.Sum(nil))
}
func (c *unityCache) lookup(scope, key [32]byte) []byte {
	name := unityKey(scope, key)
	path := filepath.Join(c.dir, name)
	st, err := os.Lstat(path)
	if err != nil || !st.Mode().IsRegular() || st.Size() <= 32 || st.Size() > unityEntryLimit+32 {
		return nil
	}
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	raw := make([]byte, int(st.Size()))
	if _, err = io.ReadFull(f, raw); err != nil {
		return nil
	}
	h := sha256.New()
	h.Write([]byte(name))
	h.Write(raw[32:])
	if !bytes.Equal(h.Sum(nil), raw[:32]) {
		return nil
	}
	if _, err = validateModelPacket(raw[32:]); err != nil {
		return nil
	}
	now := time.Now()
	_ = os.Chtimes(path, now, now)
	c.hit = true
	return raw[32:]
}
func (c *unityCache) pending(scope, key [32]byte, data []byte) {
	if len(data) > unityEntryLimit {
		return
	}
	c.name = unityKey(scope, key)
	c.data = data
}
func (c *unityCache) commit() error {
	defer func() { c.data = nil; c.name = "" }()
	if c.data == nil {
		return nil
	}
	if err := os.MkdirAll(c.dir, 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(c.dir, ".pending-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	h := sha256.New()
	h.Write([]byte(c.name))
	h.Write(c.data)
	_, err = f.Write(h.Sum(nil))
	if err == nil {
		_, err = f.Write(c.data)
	}
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	if err = os.Rename(f.Name(), filepath.Join(c.dir, c.name)); err != nil {
		return err
	}
	return c.prune()
}
func (c *unityCache) prune() error {
	entries, err := os.ReadDir(c.dir)
	if err != nil {
		return err
	}
	var files []os.FileInfo
	for _, entry := range entries {
		if !unityName.MatchString(entry.Name()) || !entry.Type().IsRegular() {
			continue
		}
		if st, e := entry.Info(); e == nil {
			files = append(files, st)
		}
	}
	sort.Slice(files, func(i, j int) bool { return files[i].ModTime().After(files[j].ModTime()) })
	var total int64
	for i, f := range files {
		total += f.Size()
		if i >= 4 || total > unityDiskLimit {
			if err := os.Remove(filepath.Join(c.dir, f.Name())); err != nil && !os.IsNotExist(err) {
				return err
			}
		}
	}
	return nil
}

func unityEdition(path string) (string, error) {
	if !filepath.IsAbs(path) || !strings.EqualFold(filepath.Ext(path), ".png") {
		return "", fmt.Errorf("invalid card path")
	}
	folder, err := os.OpenRoot(filepath.Dir(path))
	if err != nil {
		return "", err
	}
	defer folder.Close()
	name := filepath.Base(path)
	st, err := folder.Stat(name)
	if err != nil {
		return "", err
	}
	if !st.Mode().IsRegular() || st.Size() > editorMaxCardBytes {
		return "", fmt.Errorf("invalid card size")
	}
	card, err := inspectCardPrefix(folder, name, st, 192)
	if err != nil || card == nil || card.Kind != "character" {
		return "", fmt.Errorf("文件不是可识别的 KK/KKS 角色卡")
	}
	return strings.ToUpper(card.Game), nil
}

// StreamPreviewBatch publishes each complete scene atomically. The interactive
// player is starting in parallel and can display the first card immediately.
func StreamPreviewBatch(dir string) (err error) {
	if !filepath.IsAbs(dir) {
		return fmt.Errorf("expected absolute input directory")
	}
	defer func() {
		if err != nil {
			_ = os.WriteFile(filepath.Join(dir, "failed.txt"), []byte(err.Error()), 0600)
		}
	}()
	raw, err := os.ReadFile(filepath.Join(dir, "request.json"))
	if err != nil {
		return err
	}
	var request struct {
		Cards  []string
		Outfit int
		Cold   bool
	}
	if err = json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &request); err != nil {
		return err
	}
	if len(request.Cards) == 0 || len(request.Cards) > 256 || request.Outfit < -1 || request.Outfit > 512 {
		return fmt.Errorf("invalid batch")
	}
	edition := ""
	for _, path := range request.Cards {
		game, e := unityEdition(path)
		if e != nil {
			return e
		}
		if edition != "" && edition != game {
			return fmt.Errorf("请将 KK 和 KKS 角色卡分开选择")
		}
		edition = game
	}
	baseDir := unityExecutableDir()
	if baseDir == "" {
		exe, err := os.Executable()
		if err != nil {
			return err
		}
		baseDir = filepath.Dir(exe)
	}
	node, script, err := sceneTools(baseDir)
	if err != nil {
		return err
	}
	user, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	base := filepath.Join(user, "OnionProtocol")
	app := &App{repository: newModRepository(filepath.Join(base, "V3"), filepath.Join(base, "cache"), legacyModConfig(base))}
	defer app.ModelStop()
	cache := &unityCache{dir: filepath.Join(app.repository.profile, "unity-reader-v1")}
	if !request.Cold {
		app.model.session.persistent = cache
	}
	signal := func(name string, data []byte) error {
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path+".tmp", data, 0600); err != nil {
			return err
		}
		return os.Rename(path+".tmp", path)
	}
	if err = signal("edition.txt", []byte(edition)); err != nil {
		return err
	}
	// Only the scene pair is needed during playback. Do not leave copies of
	// the full reader response and each intermediate texture in every batch.
	work, err := os.MkdirTemp(dir, ".convert-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(work)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		ticker := time.NewTicker(150 * time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				if _, e := os.Stat(filepath.Join(dir, "cancel")); e == nil {
					cancel()
					app.ModelStop()
					return
				}
			}
		}
	}()
	for i, path := range request.Cards {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		key := fmt.Sprintf("card%d", i+1)
		out := filepath.Join(work, key)
		start := time.Now()
		cache.hit = false
		if err = app.exportPreviewFixture(path, request.Outfit, out, edition); err != nil {
			return fmt.Errorf("%s · %w", key, err)
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		reader := time.Since(start).Milliseconds()
		cmd := upgradeHiddenCommand(ctx, node, script, out)
		var diagnostic bytes.Buffer
		cmd.Stderr = &diagnostic
		if err = cmd.Run(); err != nil {
			return fmt.Errorf("%s conversion failed: %w %s", key, err, diagnostic.String())
		}
		ready := filepath.Join(dir, key)
		if err = os.Mkdir(ready, 0700); err != nil {
			return err
		}
		for _, name := range []string{"scene.bin", "scene.json", "extensions.json"} {
			if name == "extensions.json" {
				if _, e := os.Stat(filepath.Join(out, name)); os.IsNotExist(e) {
					continue
				}
			}
			if err = os.Rename(filepath.Join(out, name), filepath.Join(ready, name)); err != nil {
				return err
			}
		}
		if e := os.RemoveAll(out); e != nil {
			fmt.Println("Intermediate data retained:", e)
		}
		data, _ := json.Marshal(map[string]any{"key": key, "readMs": reader, "diskHit": cache.hit, "totalMs": time.Since(start).Milliseconds(), "readyUtc": time.Now().UnixMilli()})
		if err = signal(key+".ready", data); err != nil {
			return err
		}
		if e := cache.commit(); e != nil {
			fmt.Println("Cache unavailable:", e)
		}
	}
	return signal("done", []byte("OK"))
}
