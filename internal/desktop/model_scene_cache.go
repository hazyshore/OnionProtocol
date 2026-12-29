package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"sync"
)

// Only converted, immutable scene data lives here. The card, KKEx records,
// launch options, player state and frame surfaces are prepared on each open.
const unitySceneBudget = 96 << 20
const unitySceneSlots = 3

type sceneDigest [32]byte
type unityScene struct {
	key            sceneDigest
	manifest, blob []byte
}

func (s unityScene) size() int { return cap(s.manifest) + cap(s.blob) }

type unitySceneCache struct {
	sync.Mutex
	generation uint64
	entries    []unityScene
}

func (c *unitySceneCache) clear() {
	c.Lock()
	defer c.Unlock()
	c.generation++
	c.entries = nil
}

func (c *unitySceneCache) lookup(key sceneDigest) (unityScene, uint64) {
	c.Lock()
	defer c.Unlock()
	for i, e := range c.entries {
		if e.key == key {
			copy(c.entries[1:i+1], c.entries[:i])
			c.entries[0] = e
			return e, c.generation
		}
	}
	return unityScene{}, c.generation
}

func (c *unitySceneCache) remember(e unityScene, generation uint64) {
	c.Lock()
	defer c.Unlock()
	if c.generation != generation || e.size() > unitySceneBudget || len(e.blob) == 0 || len(e.manifest) == 0 {
		return
	}
	next := make([]unityScene, 1, unitySceneSlots)
	next[0] = e
	used := e.size()
	for _, prior := range c.entries {
		if prior.key == e.key {
			continue
		}
		if len(next) == unitySceneSlots || used+prior.size() > unitySceneBudget {
			break
		}
		next = append(next, prior)
		used += prior.size()
	}
	c.entries = next
}

// Input paths are internal, resolved by sceneTools. Include development
// modules as well as the packaged renderer so a rebuild invalidates hits.
func unityConverterStamp(node, script string) (sceneDigest, error) {
	root := filepath.Join(filepath.Dir(script), "..", "..", "frontend")
	modules, err := filepath.Glob(filepath.Join(root, "model-*.js"))
	if err != nil {
		return sceneDigest{}, err
	}
	files := append(modules, node, script, filepath.Join(root, "vendor", "model", "three.js"))
	hash := sha256.New()
	for _, file := range files {
		st, err := os.Stat(file)
		if err != nil {
			return sceneDigest{}, err
		}
		fmt.Fprintf(hash, "%q:%d:%d\n", file, st.Size(), st.ModTime().UnixNano())
	}
	return sceneDigest(hash.Sum(nil)), nil
}

func (in *unityInputs) digest(stamp sceneDigest, settings map[string]any) (sceneDigest, error) {
	info := in.info
	info.ID = "" // per-open access capability, never used by prepare.mjs
	meta, err := json.Marshal([]any{info, in.token, in.root, in.top, in.emblemBundle, settings})
	if err != nil {
		return sceneDigest{}, err
	}
	hash := sha256.New()
	hash.Write(stamp[:])
	write := func(data []byte) {
		var n [8]byte
		binary.LittleEndian.PutUint64(n[:], uint64(len(data)))
		hash.Write(n[:])
		hash.Write(data)
	}
	write(meta)
	write(in.packet)
	write(in.geometry)
	write(in.materials.edits)
	names := make([]string, 0, len(in.materials.textures))
	for name := range in.materials.textures {
		names = append(names, name)
	}
	slices.Sort(names)
	for _, name := range names {
		t := in.materials.textures[name]
		write([]byte(name))
		write([]byte(t.mime))
		write(t.data)
	}
	return sceneDigest(hash.Sum(nil)), nil
}

func (c *unitySceneCache) restore(in *unityInputs, stage, node, script string, settings map[string]any) (unityScene, uint64, bool, error) {
	if modelMemoryPressure() {
		c.clear()
		return unityScene{}, 0, false, nil
	}
	if os.Getenv("ONION_PIPELINE_AUDIT") == "1" {
		return unityScene{}, 0, false, nil
	}
	stamp, err := unityConverterStamp(node, script)
	if err != nil {
		return unityScene{}, 0, false, nil
	}
	key, err := in.digest(stamp, settings)
	if err != nil {
		return unityScene{}, 0, false, err
	}
	cached, generation := c.lookup(key)
	if len(cached.blob) == 0 {
		return unityScene{key: key}, generation, false, nil
	}
	if err := in.writeExtensions(stage); err != nil {
		return unityScene{}, 0, false, err
	}
	if err := os.WriteFile(filepath.Join(stage, "scene.bin"), cached.blob, 0600); err != nil {
		return unityScene{}, 0, false, err
	}
	if err := os.WriteFile(filepath.Join(stage, "scene.json"), cached.manifest, 0600); err != nil {
		return unityScene{}, 0, false, err
	}
	return unityScene{}, generation, true, nil
}

// Publish only after Unity has accepted the scene. Do not let a cancelled
// conversion or a late completion after ModelStop repopulate the cache.
func (c *unitySceneCache) capture(ctx context.Context, stage string, entry unityScene, generation uint64, manifest []byte, size int) {
	if entry.key == (sceneDigest{}) || ctx.Err() != nil || size <= 0 || size > unitySceneBudget-cap(manifest) || modelMemoryPressure() {
		return
	}
	f, err := os.OpenInRoot(stage, "scene.bin")
	if err != nil {
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() != int64(size) {
		return
	}
	entry.manifest = manifest
	entry.blob = make([]byte, size)
	if _, err = io.ReadFull(f, entry.blob); err == nil && ctx.Err() == nil {
		c.remember(entry, generation)
	}
}
