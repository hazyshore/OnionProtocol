package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSelectedPreviewRuntime(t *testing.T) {
	build := t.TempDir()
	initial := filepath.Join(build, "unity-preview")
	if err := os.Mkdir(initial, 0700); err != nil {
		t.Fatal(err)
	}
	if selectedPreviewRuntime(build) != initial {
		t.Fatal("legacy dev directory")
	}
	selector := filepath.Join(initial, "active-runtime.txt")
	write := func(f, data string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(f), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(f, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
	}
	id := "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
	for _, bad := range []string{"", "../old", id[:63], id[:62] + ".."} {
		write(selector, bad)
		if selectedPreviewRuntime(build) != "" {
			t.Fatal("unsafe selector")
		}
	}
	dir := filepath.Join(build, "unity-preview-"+id)
	write(selector, id)
	write(filepath.Join(dir, "native", "Player", "OnionPreview.exe"), "player")
	if selectedPreviewRuntime(build) != "" {
		t.Fatal("accepted incomplete runtime")
	}
	write(filepath.Join(dir, "OnionBindings", "OnionBindings.exe"), "reader")
	if selectedPreviewRuntime(build) != dir {
		t.Fatal("failed to select matched runtime")
	}
}

func TestPreviewBundlePaths(t *testing.T) {
	root := filepath.Join(t.TempDir(), "临时 版本")
	path := func(rel string) string { return filepath.Join(root, filepath.FromSlash(rel)) }
	touch := func(rel string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path(rel)), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path(rel), []byte("fixture"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("PATH", "")
	if bundledRenderer(root) {
		t.Fatal("unexpected runtime")
	}
	touch("renderer/package.json")
	if _, _, err := sceneTools(root); err == nil {
		t.Fatal("incomplete renderer accepted")
	}
	if _, _, err := motionTools(root); err == nil {
		t.Fatal("missing bundled helper accepted")
	}
	touch("renderer/node.exe")
	touch("renderer/tools/unity_preview/prepare.mjs")
	touch("OnionBindings/OnionBindings.exe")
	node, script, err := sceneTools(root)
	if err != nil || node != path("renderer/node.exe") || script != path("renderer/tools/unity_preview/prepare.mjs") {
		t.Fatal(node, script, err)
	}
	helper, args, err := motionTools(root)
	if err != nil || helper != path("OnionBindings/OnionBindings.exe") || len(args) != 1 || args[0] != "--motion" {
		t.Fatal(helper, args, err)
	}
}
