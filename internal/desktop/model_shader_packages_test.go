package desktop

import (
	"context"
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
	if got := app.previewShaderPackages(ctx, "kk", root); !slices.Equal(got, []string{installed}) {
		t.Fatalf("expected enabled package by GUID, got %q", got)
	}
	local := filepath.Join(repo.profile, "preview-shaders", "kk", "KKLT.zipmod")
	if err := os.MkdirAll(filepath.Dir(local), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(local, []byte("player must validate contents"), 0600); err != nil {
		t.Fatal(err)
	}
	if got := app.previewShaderPackages(ctx, "kk", root); !slices.Contains(got, local) {
		t.Fatalf("local preview package was skipped: %q", got)
	}
	if got := app.previewShaderPackages(ctx, "kks", root); len(got) != 0 {
		t.Fatalf("KK shaders passed to KKS: %q", got)
	}
	if got := app.previewShaderPackages(ctx, "kk", t.TempDir()); len(got) != 0 {
		t.Fatalf("unexpected root: %q", got)
	}
}
