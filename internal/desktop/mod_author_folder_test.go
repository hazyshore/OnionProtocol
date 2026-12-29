package desktop

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func writeAuthorFolderMod(t *testing.T, path, guid string) {
	t.Helper()
	writeFixtureMod(t, path, `<manifest><guid>`+guid+`</guid><author>星 / 夜</author><migrationInfo guidOld="old.`+guid+`" guidNew="`+guid+`"/></manifest>`,
		map[string][]byte{"abdata/chara/clothes.unity3d": []byte(path)})
}

func TestModAuthorFolderWithoutIndex(t *testing.T) {
	base := t.TempDir()
	r := newModRepository(filepath.Join(base, "profile"), filepath.Join(base, "cache"), nil)
	app := &App{repository: r}
	t.Cleanup(func() {
		if r.db != nil {
			r.db.Close()
		}
	})
	folder := filepath.Join(base, "下载")
	other := filepath.Join(base, "保留", "unrelated.zipmod")
	writeAuthorFolderMod(t, other, "other")
	writeAuthorFolderMod(t, filepath.Join(folder, "one.zipmod"), "same")
	writeAuthorFolderMod(t, filepath.Join(folder, "nested", "one.zipmod"), "same")
	writeAuthorFolderMod(t, filepath.Join(folder, "keep", "local.zipmod"), "keep")
	writeAuthorFolderMod(t, filepath.Join(folder, "Sideloader Modpack", "pack.zipmod"), "pack")
	writeAuthorFolderMod(t, filepath.Join(folder, "disabled.zi_"), "disabled")
	if err := os.WriteFile(filepath.Join(folder, "invalid.zipmod"), []byte("invalid"), 0600); err != nil {
		t.Fatal(err)
	}
	rules := ModRules{Sideloader: true, Protected: []ModRule{{Source: "all", Path: "keep"}}}
	plan, err := app.ModRepositoryPlanFolder(folder, rules)
	if err != nil || len(plan.Items) != 5 || plan.Counts["movable"] != 2 || plan.Counts["protected"] != 3 || len(plan.Warnings) != 1 {
		t.Fatalf("plan = %+v, %v", plan, err)
	}
	for _, item := range plan.Items {
		if _, err := os.Stat(item.Path); err != nil {
			t.Fatalf("preview changed %q: %v", item.Path, err)
		}
	}
	result, err := app.ModRepositoryApply(plan.ID, nil)
	if err != nil || result.Count != 2 || len(result.Warnings) != 0 {
		t.Fatalf("apply = %+v, %v", result, err)
	}
	out := filepath.Join(folder, "OnionProtocol Modpack", "Characters", "星 _ 夜")
	for _, file := range []string{other, filepath.Join(out, "one.zipmod"), filepath.Join(out, "one (1).zipmod"), filepath.Join(folder, "keep", "local.zipmod")} {
		if _, err := os.Stat(file); err != nil {
			t.Fatal(err)
		}
	}
	if page, err := app.ModRepositoryBrowsePage(ModBrowseQuery{}); err != nil || page.Indexed != 0 || len(page.Sources) != 0 {
		t.Fatalf("standalone folder indexed: %+v, %v", page, err)
	}
	if plan, err := app.ModRepositoryPlanFolder(folder, rules); err != nil || plan.Counts["movable"] != 0 {
		t.Fatalf("repeat preview = %+v, %v", plan, err)
	}
	if _, err := app.ModRepositoryPlanFolder(out, rules); err == nil {
		t.Fatal("accepted a folder inside an existing output")
	}
	if saved := app.ModRepositoryRules("author"); len(saved.Protected) != 0 || !saved.Compatibility {
		t.Fatalf("temporary rules changed global settings: %+v", saved)
	}
}

func TestModAuthorFolderInsideGame(t *testing.T) {
	r, game, _, _ := modFixture(t)
	app := &App{repository: r}
	folder := filepath.Join(game, "incoming")
	sibling := filepath.Join(game, "other", "other.zipmod")
	writeAuthorFolderMod(t, sibling, "other")
	writeAuthorFolderMod(t, filepath.Join(folder, "a.zipmod"), "a")
	writeAuthorFolderMod(t, filepath.Join(folder, "keep", "b.zipmod"), "b")
	if _, err := r.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	rules := ModRules{Protected: []ModRule{{Source: "kk_mods", Path: "incoming/keep"}}}
	plan, err := app.ModRepositoryPlanFolder(folder, rules)
	if err != nil || len(plan.Items) != 2 || plan.Counts["movable"] != 1 || plan.Counts["protected"] != 1 {
		t.Fatalf("plan = %+v, %v", plan, err)
	}
	busy := errors.New("game running")
	r.checkGames = func() error { return busy }
	if _, err := app.ModRepositoryApply(plan.ID, nil); !errors.Is(err, busy) {
		t.Fatalf("missing game check: %v", err)
	}
	r.checkGames = func() error { return nil }
	plan, err = app.ModRepositoryPlanFolder(folder, rules)
	if err != nil {
		t.Fatal(err)
	}
	if result, err := app.ModRepositoryApply(plan.ID, nil); err != nil || result.Count != 1 {
		t.Fatalf("apply = %+v, %v", result, err)
	}
	if _, err := os.Stat(sibling); err != nil {
		t.Fatal(err)
	}
	page, err := app.ModRepositoryBrowsePage(ModBrowseQuery{Search: "old.a"})
	if err != nil || len(page.Rows) != 2 {
		t.Fatalf("index = %+v, %v", page, err)
	}
	for _, row := range page.Rows {
		if row.Path != filepath.Join(folder, "OnionProtocol Modpack", "Characters", "星 _ 夜", "a.zipmod") || row.Path != filepath.Join(game, row.Relative) {
			t.Fatalf("incorrect index path: %+v", row)
		}
	}
	global, err := r.makeAuthorPlan(context.Background(), rules)
	if err != nil || global.Counts["movable"] != 1 || global.Counts["protected"] != 2 {
		t.Fatalf("global preview must leave organized subfolder intact: %+v, %v", global, err)
	}
}

func TestModAuthorFolderInvalidOrChanged(t *testing.T) {
	r, game, _, _ := modFixture(t)
	app := &App{repository: r}
	for _, bad := range []string{"", ".", filepath.Dir(game), t.TempDir()} {
		if _, err := app.ModRepositoryPlanFolder(bad, ModRules{}); err == nil {
			t.Fatalf("accepted %q", bad)
		}
	}
	folder := filepath.Join(game, "incoming")
	writeAuthorFolderMod(t, filepath.Join(folder, "a.zipmod"), "a")
	plan, err := app.ModRepositoryPlanFolder(folder, ModRules{})
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(folder, folder+"-old"); err != nil {
		t.Fatal(err)
	}
	writeAuthorFolderMod(t, filepath.Join(folder, "a.zipmod"), "a")
	if _, err := app.ModRepositoryApply(plan.ID, nil); err == nil {
		t.Fatal("accepted a replaced folder")
	}
}

func TestModAuthorFolderDuplicateStaysInScope(t *testing.T) {
	r, game, _, _ := modFixture(t)
	app := &App{repository: r}
	folder := filepath.Join(game, "incoming")
	source := filepath.Join(folder, "a.zipmod")
	writeAuthorFolderMod(t, source, "one")
	data, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	out := filepath.Join("OnionProtocol Modpack", "Characters", "星 _ 夜")
	outside := filepath.Join(game, out, "sibling.zipmod")
	if err := os.MkdirAll(filepath.Dir(outside), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(outside, data, 0600); err != nil {
		t.Fatal(err)
	}
	r.recycleFile = func(file string) error {
		if !sameModPath(file, source) {
			t.Fatalf("unexpected recycle: %s", file)
		}
		return os.Rename(file, file+".recycled")
	}
	for i := 0; i < 2; i++ {
		if i == 1 {
			if err := os.WriteFile(source, data, 0600); err != nil {
				t.Fatal(err)
			}
		}
		plan, err := app.ModRepositoryPlanFolder(folder, ModRules{})
		if err != nil {
			t.Fatal(err)
		}
		result, err := app.ModRepositoryApply(plan.ID, nil)
		if err != nil || result.Count != 1-i || result.Recycled != i || len(result.Warnings) != 0 {
			t.Fatalf("apply %d = %+v, %v", i, result, err)
		}
	}
	for _, path := range []string{outside, filepath.Join(folder, out, "a.zipmod")} {
		if _, err := os.Stat(path); err != nil {
			t.Fatal(err)
		}
	}
}
