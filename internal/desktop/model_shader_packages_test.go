package desktop

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestKKLTShaderPackageSelection(t *testing.T) {
	repo, mods, _, root := modFixture(t)
	for k, dir := range map[string]string{"kk_root": root, "kks_root": root, "kks_mods": mods} {
		if err := repo.setConfiguredPath(k, dir); err != nil {
			t.Fatal(err)
		}
	}
	app := &App{repository: repo}
	installed := filepath.Join(mods, "renamed.zipmod")
	writeFixtureMod(t, installed, "<manifest><guid>NightOwlZzz.KKLT</guid><version>1.6.4</version></manifest>", map[string][]byte{})
	writeFixtureMod(t, filepath.Join(mods, "unrelated.zipmod"), "<manifest><guid>test.kklt</guid></manifest>", map[string][]byte{})
	ctx := context.Background()
	if got := app.previewShaderPackages(ctx, "kk", root).kklt; !slices.Equal(got, []string{installed}) {
		t.Fatalf("expected enabled package by GUID, got %q", got)
	}
	local := filepath.Join(repo.profile, "preview-shaders", "kk", "KKLT.zipmod")
	if err := os.MkdirAll(filepath.Dir(local), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(local, []byte("player must validate contents"), 0600); err != nil {
		t.Fatal(err)
	}
	if got := app.previewShaderPackages(ctx, "kk", root).kklt; !slices.Equal(got, []string{installed, local}) {
		t.Fatalf("installed shader must precede fallback: %q", got)
	}
	if got := app.previewShaderPackages(ctx, "kks", root); len(got.kklt)+len(got.paths) != 0 {
		t.Fatalf("KK shaders passed to KKS: %q", got)
	}
	if got := app.previewShaderPackages(ctx, "kk", t.TempDir()); len(got.kklt)+len(got.paths) != 0 {
		t.Fatalf("unexpected root: %q", got)
	}
}

func TestKKLTPairedPinsAndFallback(t *testing.T) {
	digest := func(s string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(s))) }
	pins := map[string][2]string{digest("A"): {"test-A", digest("one")}, digest("B"): {"test-B", digest("two")}}
	paths := previewShaderFiles{paths: []string{"az.zipmod"}}
	for i, pair := range [][2]string{{"unknown", "one"}, {"A", "two"}, {"B", "two"}, {"A", "one"}} {
		path := filepath.Join(t.TempDir(), fmt.Sprintf("renamed-%d.zipmod", i))
		writeFixtureMod(t, path, pair[0], map[string][]byte{kkltBundle: []byte(pair[1])})
		paths.kklt = append(paths.kklt, path)
	}
	selectVersion := func(path string) string {
		z, err := zip.OpenReader(path)
		if err != nil {
			t.Fatal(err)
		}
		defer z.Close()
		return identifyKKLT(&z.Reader, pins)
	}
	selected, version := paths.selectKKLT(selectVersion)
	if version != "test-B" || !slices.Equal(selected, []string{"az.zipmod", paths.kklt[2]}) {
		t.Fatal(selected, version)
	}
	c := new(kkltCache)
	if files, v := paths.selectKKLT(c.versionOf); v != "" || !slices.Equal(files, paths.paths) {
		t.Fatal("unknown package accepted", files, v)
	}
	if len(kkltPins()) != 19 {
		t.Fatal("unexpected manifest count")
	}
}
