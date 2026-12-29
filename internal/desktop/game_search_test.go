package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestGameSearch(t *testing.T) {
	repo, _, _, _ := modFixture(t)
	a := &App{repository: repo}
	disk, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	makeInstall := func(dir, exe string) string {
		path := filepath.Join(disk, dir)
		upgradeText(t, filepath.Join(path, exe), "")
		for _, sub := range []string{"UserData", "abdata", "mods", "BepInEx"} {
			if err := os.Mkdir(filepath.Join(path, sub), 0700); err != nil {
				t.Fatal(err)
			}
		}
		return path
	}
	kk := makeInstall("我的整合包", "Koikatu.exe")
	kks := makeInstall("games/custom/sunshine", "KoikatsuSunshine.exe")
	alternate := makeInstall("other", "Koikatsu Party.exe")
	makeInstall("OnionProtocol_Backups/old", "Koikatu.exe")
	upgradeText(t, filepath.Join(disk, "partial", "Koikatu.exe"), "")
	upgradeText(t, filepath.Join(disk, "studio", "CharaStudio.exe"), "")
	search := func(ctx context.Context, deep bool) GameSearchResult {
		return a.findGames(ctx, []string{disk}, []string{kk, kk}, []string{disk}, deep, func(GameSearchResult) {})
	}
	quick := search(context.Background(), false)
	if len(quick.Matches) != 3 || quick.Visited != 0 || repo.configuredPath("kk_root") != "" {
		t.Fatalf("quick: %+v", quick)
	}
	all := search(context.Background(), true)
	if len(all.Matches) != 4 {
		t.Fatalf("deep: %+v", all)
	}
	for _, item := range all.Matches {
		if (item.Problem != "") != (filepath.Base(item.Path) == "partial") {
			t.Fatal(item)
		}
	}
	if _, err := a.UseGameInstall("kk", kks, ""); err == nil {
		t.Fatal("accepted wrong game")
	}
	if _, err := a.UseGameInstall("kk", alternate, ""); err != nil {
		t.Fatal(err)
	}
	if repo.configuredPath("kk_bepinex") != filepath.Join(alternate, "BepInEx") {
		t.Fatal("missing derived directory")
	}
	if _, err := a.UseGameInstall("kk", kk, ""); err == nil {
		t.Fatal("replaced a saved game")
	}
	remaining := search(context.Background(), true)
	if len(remaining.Matches) != 1 || remaining.Matches[0].Path != kks {
		t.Fatal(remaining)
	}
	if err := repo.setConfiguredPath("kks_root", filepath.Join(disk, "missing")); err != nil {
		t.Fatal(err)
	}
	replacement := search(context.Background(), true).Matches[0]
	if replacement.Previous == "" {
		t.Fatal("missing replacement warning")
	}
	if _, err := a.UseGameInstall("kks", replacement.Path, replacement.Previous); err != nil {
		t.Fatal(err)
	}
	if len(search(context.Background(), true).Matches) != 0 {
		t.Fatal("should ignore configured games")
	}
}

func TestGameSearchCancelled(t *testing.T) {
	repo, _, _, _ := modFixture(t)
	a := &App{repository: repo}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	disk := t.TempDir()
	result := a.findGames(ctx, []string{disk}, nil, nil, true, func(GameSearchResult) { cancel() })
	if !result.Stopped || result.Visited != 0 {
		t.Fatal(result)
	}
}

// Opt in to a read-only quick search using a fresh settings profile.
func TestGameSearchLocal(t *testing.T) {
	if os.Getenv("ONION_TEST_MENU_KK") == "" {
		t.Skip("set ONION_TEST_MENU_KK to verify an installed copy")
	}
	repo, _, _, _ := modFixture(t)
	a := &App{repository: repo}
	result, err := a.SearchGameInstalls("test", false)
	if err != nil {
		t.Fatal(err)
	}
	for _, game := range []string{"kk", "kks"} {
		want := os.Getenv("ONION_TEST_MENU_" + strings.ToUpper(game))
		if want == "" {
			continue
		}
		found := false
		for _, item := range result.Matches {
			if item.Game == game && sameModPath(want, item.Path) && item.Problem == "" {
				found = true
				t.Log(item.Game, item.Path, item.Exe)
			}
		}
		if !found {
			t.Errorf("did not detect %s", game)
		}
		if repo.configuredPath(game+"_root") != "" {
			t.Fatal("search changed a path")
		}
	}
}
