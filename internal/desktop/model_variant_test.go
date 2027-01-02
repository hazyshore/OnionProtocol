package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestModelExportVariantProtectsExistingFiles(t *testing.T) {
	dir := t.TempDir()
	app := new(App)
	path := filepath.Join(dir, "服装.png")
	if err := os.WriteFile(path, []byte("original"), 0600); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"", "../服装.png", "sub/file.png", "sub\\file.png", "C:escape.png", "file:stream.png", ".png", "a.jpg", path} {
		if _, err := app.ModelExportVariant("test", dir, name, nil, nil); err == nil {
			t.Errorf("accepted %q", name)
		}
	}
	result, err := app.ModelExportVariant("test", dir, "服装.png", nil, nil)
	if err != nil || result.Verified || result.Output != path {
		t.Fatal("did not skip existing target", result, err)
	}
	if b, err := os.ReadFile(path); err != nil || string(b) != "original" {
		t.Fatal("modified existing file", err)
	}
	if _, err = app.ModelExportVariant("stale", dir, "next.png", nil, nil); err == nil {
		t.Fatal("stale draft saved")
	}
	if _, err = os.Stat(filepath.Join(dir, "next.png")); !os.IsNotExist(err) {
		t.Fatal("partial file published")
	}
}
