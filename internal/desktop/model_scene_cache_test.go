package desktop

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestSceneDigest(t *testing.T) {
	in := unityInputs{info: ModelInfo{ID: "request1", Game: "kk"}, token: "card", root: "game", packet: []byte("meshes"), materials: modelMaterialSet{textures: map[string]modelTexture{
		"b": {[]byte("png"), "image/png"}, "a": {[]byte("map"), "image/png"},
	}}}
	settings := map[string]any{"bones": true}
	stamp := sceneDigest{1}
	digest := func() sceneDigest {
		t.Helper()
		key, err := in.digest(stamp, settings)
		if err != nil {
			t.Fatal(err)
		}
		return key
	}
	key := digest()
	in.info.ID = "request2"
	if key != digest() {
		t.Fatal("session ID or unordered texture map prevented reuse")
	}
	for _, tc := range []struct {
		name   string
		change func()
	}{
		{"packet", func() { in.packet[0]++ }},
		{"outfit", func() { in.info.Outfit++ }},
		{"KKLT edition", func() { in.info.KKLTVersion = "2.6B" }},
		{"shoes", func() { in.info.Shoes++ }},
		{"card", func() { in.token = "replaced" }},
		{"game", func() { in.info.Game = "kks" }},
		{"source edition", func() { in.info.SourceGame = "kk" }},
		{"root", func() { in.root = "other" }},
		{"settings", func() { settings["bones"] = false }},
		{"texture", func() { in.materials.textures["a"].data[1]++ }},
		{"edits", func() { in.materials.edits = []byte("edited") }},
		{"geometry", func() { in.geometry = []byte("obj") }},
		{"converter", func() { stamp[0]++ }},
	} {
		tc.change()
		next := digest()
		if next == key {
			t.Fatalf("stale scene after changing %s", tc.name)
		}
		key = next
	}
}

func TestSceneCacheAdmissionAndStop(t *testing.T) {
	a := new(App)
	c := &a.unity.scenes
	add := func(id byte) {
		c.remember(unityScene{key: sceneDigest{id}, manifest: []byte("{}"), blob: []byte{id}}, 0)
	}
	add(1)
	add(2)
	add(3)
	c.lookup(sceneDigest{1})
	add(4)
	if len(c.entries) != 3 || c.entries[1].key[0] != 1 || c.entries[2].key[0] != 3 {
		t.Fatal("unexpected eviction")
	}
	a.ModelStop()
	add(5)
	if len(c.entries) != 0 {
		t.Fatal("late conversion repopulated a stopped preview")
	}
}

func TestSceneCacheRechecksSource(t *testing.T) {
	if modelMemoryPressure() {
		t.Skip("scene cache disabled")
	}
	t.Setenv("ONION_PIPELINE_AUDIT", "")
	root := t.TempDir()
	write := func(rel, data string) string {
		t.Helper()
		path := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
		return path
	}
	path := filepath.Join(root, "card.png")
	makeEditorFixture(t, path)
	card, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	in := unityInputs{path: path, token: card.token}
	script := write("tools/unity_preview/prepare.mjs", "converter")
	node := write("node.exe", "runtime")
	write("frontend/model-plugins.js", "v1")
	write("frontend/vendor/model/three.js", "three")
	var c unitySceneCache
	e, g, hit, err := c.restore(&in, root, node, script, nil)
	if hit || err != nil || e.key == (sceneDigest{}) {
		t.Fatal(hit, err)
	}
	write("scene.bin", "mesh")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	c.capture(ctx, root, e, g, []byte("{}"), 4)
	c.capture(context.Background(), root, e, g, []byte("{}"), 5)
	if len(c.entries) != 0 {
		t.Fatal("accepted cancelled or truncated conversion")
	}
	c.capture(context.Background(), root, e, g, []byte("{}"), 4)
	stage := t.TempDir()
	if _, _, hit, err := c.restore(&in, stage, node, script, nil); err != nil || !hit {
		t.Fatal(hit, err)
	}
	data, err := os.ReadFile(filepath.Join(stage, "scene.bin"))
	if err != nil || string(data) != "mesh" {
		t.Fatal("bad scene data")
	}
	write("card.png", "damaged")
	if _, _, hit, err := c.restore(&in, t.TempDir(), node, script, nil); err == nil || hit {
		t.Fatal("ignored replaced card")
	}
	write("frontend/model-plugins.js", "new version")
	if _, _, hit, err := c.restore(&in, t.TempDir(), node, script, nil); hit || err != nil {
		t.Fatal("module change did not miss cache")
	}
}
