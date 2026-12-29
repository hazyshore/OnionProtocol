package desktop

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestCardBrowserFocusLocalDependencies(t *testing.T) {
	repo, game, store, root := modFixture(t)
	a := &App{library: newLibrary(t.TempDir()), repository: repo}
	path := filepath.Join(root, "character.png")
	reqs := []completionRequirement{{GUID: "com.focus.missing"}, {GUID: "com.focus.installed"}, {GUID: "com.focus.duplicate"}, {GUID: "com.focus.store"}}
	completionTestCard(t, path, reqs, []string{"Example Shader"})
	a.library.open(root, false)
	waitForScan(t, a.library)
	page := a.library.browse("", "all", "name", 1)
	if page.Total != 1 {
		t.Fatal("missing test card")
	}
	card := page.Cards[0]
	info, err := a.CardBrowserFocus(card.ID, 1)
	if err != nil || info.Indexed || len(info.Mods) != 4 || info.ShaderCount != 1 {
		t.Fatalf("without index: %+v %v", info, err)
	}
	for _, r := range info.Mods {
		if r.State != "unknown" {
			t.Fatal(r)
		}
	}
	if _, err := os.Stat(repo.database); !os.IsNotExist(err) {
		t.Fatal("preview should not create an empty mod index")
	}
	if card.Game == "kks" {
		if err := repo.setConfiguredPath("kks_mods", game); err != nil {
			t.Fatal(err)
		}
	}
	completionFixtureMod(t, filepath.Join(game, "active.zipmod"), reqs[1].GUID)
	completionFixtureMod(t, filepath.Join(game, "first.zipmod"), reqs[2].GUID)
	completionFixtureMod(t, filepath.Join(game, "second.zipmod"), reqs[2].GUID)
	completionFixtureMod(t, filepath.Join(store, "available.zipmod"), reqs[3].GUID)
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	info, err = a.CardBrowserFocus(card.ID, 2)
	if err != nil || !info.Indexed || len(info.Mods) != 4 {
		t.Fatalf("with index: %+v %v", info, err)
	}
	for _, row := range info.Mods {
		want := map[string]string{reqs[0].GUID: "missing", reqs[1].GUID: "installed", reqs[2].GUID: "duplicate", reqs[3].GUID: "repository"}
		if row.State != want[row.GUID] {
			t.Fatalf("unexpected state: %+v", row)
		}
		if row.State == "duplicate" && len(row.Packages) != 2 {
			t.Fatal("duplicate packages lost")
		}
		if row.State != "duplicate" {
			continue
		}
		for _, pack := range row.Packages {
			if pack.Primary != row.GUID || pack.Candidate == nil || pack.Candidate.Path != filepath.Join(pack.Folder, pack.File) || pack.Candidate.Author != "Fixture" || pack.Candidate.Size <= 0 {
				t.Fatalf("missing comparison metadata: %+v", pack)
			}
		}
		left, right := *row.Packages[0].Candidate, *row.Packages[1].Candidate
		advice, err := a.ModRepositoryRecommend(left, right)
		if err != nil || advice.Side != "right" {
			t.Fatalf("recommendation: %+v %v", advice, err)
		}
		archived, err := a.ModRepositoryArchiveRecommended(row.GUID, left, right, right.Path)
		if err != nil || archived.Count != 1 {
			t.Fatalf("archive: %+v %v", archived, err)
		}
		check := func(token int, state string) {
			t.Helper()
			report, err := a.CardBrowserFocus(card.ID, token)
			if err != nil {
				t.Fatal(err)
			}
			for _, dep := range report.Mods {
				if dep.GUID == row.GUID && dep.State == state {
					return
				}
			}
			t.Fatalf("expected %s after refresh: %+v", state, report.Mods)
		}
		check(10, "installed")
		history, err := a.ModRepositoryDuplicateHistory()
		if err != nil || len(history) != 1 {
			t.Fatalf("history: %+v %v", history, err)
		}
		if _, err = a.ModRepositoryRestoreDuplicate(history[0].ID); err != nil {
			t.Fatal(err)
		}
		check(11, "duplicate")
	}
	if err := os.WriteFile(path, []byte("replaced"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := a.CardBrowserFocus(card.ID, 3); err == nil {
		t.Fatal("stale card returned old details")
	}
	if _, err := a.CardBrowserFocus("unlisted", 4); err == nil {
		t.Fatal("unknown card accepted")
	}
}
