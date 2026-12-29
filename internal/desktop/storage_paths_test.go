package desktop

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestDefaultCardCacheIsCentral(t *testing.T) {
	home, cards := t.TempDir(), t.TempDir()
	a := storageTestApp(home)
	a.library.configureScan("", 2)
	indexTestWriter(t, cards)("card.png", "KoiKatuChara")
	a.library.open(cards, true)
	if s := waitForScan(t, a.library); s.Error != "" || s.Warning != "" || s.Found != 1 {
		t.Fatal(s)
	}
	if _, err := os.Stat(filepath.Join(cards, ".onion_resource_cache")); !os.IsNotExist(err) {
		t.Fatalf("source cache created: %v", err)
	}
	index := a.library.store.mergedPath()
	if _, err := modRelative(filepath.Join(home, "CardBrowser", "cache"), index); err != nil {
		t.Fatal(index)
	}
	if _, err := os.Stat(index); err != nil {
		t.Fatal(err)
	}
	if report, err := a.StorageAnalyze(false); err != nil || a.storage.plan.rows["cardIndex"] == nil {
		t.Fatalf("expected central index, got %+v: %v", report, err)
	}
}

func TestLegacyCacheCleanupScope(t *testing.T) {
	a := storageTestApp(t.TempDir())
	cards, game, other := t.TempDir(), t.TempDir(), t.TempDir()
	a.library.roots = []string{cards, other}
	a.repository.prefs.Paths["kk_root"] = game
	gameCards := filepath.Join(game, "UserData", "chara", "female")
	cache := func(root string) string { return filepath.Join(root, ".onion_resource_cache") }
	add := func(root, origin string) string {
		index := filepath.Join(cache(root), "onion-v3-card-index.json")
		data, _ := json.Marshal(indexSnapshot{Version: indexVersion, Root: origin, Files: map[string]indexedFile{}})
		storageTestWrite(t, index, string(data))
		return index
	}
	index := add(cards, cards)
	add(gameCards, gameCards)
	mismatched := add(other, cards)
	keep := []string{filepath.Join(cards, "card.png"), filepath.Join(cache(cards), "resource_tags.json"), filepath.Join(cache(cards), "resource_browser_cache.sqlite3"), filepath.Join(cache(cards), "thumbnails", "personal.png")}
	for _, f := range keep {
		storageTestWrite(t, f, "keep")
	}
	report, err := a.StorageAnalyze(false)
	if err != nil || len(report.LegacyDirs) != 2 {
		t.Fatal(report, err)
	}
	result, err := a.StorageClean(report.Token, []string{"legacyCards"})
	if err != nil || result.Count != 2 {
		t.Fatal(result, err)
	}
	for _, f := range []string{index, cache(gameCards)} {
		if _, err := os.Stat(f); !os.IsNotExist(err) {
			t.Fatal(f, err)
		}
	}
	for _, f := range append(keep, mismatched) {
		if _, err := os.Stat(f); err != nil {
			t.Fatal(f, err)
		}
	}
	add(cards, cards)
	report, err = a.StorageAnalyze(false)
	if err != nil {
		t.Fatal(err)
	}
	storageTestWrite(t, index, "replaced")
	if result, err = a.StorageClean(report.Token, []string{"legacyCards"}); err != nil || result.Skipped != 1 || result.Count != 0 {
		t.Fatal(result, err)
	}
}

func TestCleanupReusesOutputAndPreservesHistory(t *testing.T) {
	a := storageTestApp(t.TempDir())
	source, output := t.TempDir(), t.TempDir()
	indexTestWriter(t, source)("test.png", "【KoiKatuChara】")
	opts := ShareOrganizeOptions{Source: source, Mode: "cleanup", Strict: true}
	if _, err := a.SharePreviewOrganization(opts); err == nil {
		t.Fatal("implicitly chose a sibling directory")
	}
	opts.Output = output
	report := filepath.Join(output, "cleanup_report.txt")
	storageTestWrite(t, report, "keep")
	run := func() ShareResult {
		plan, err := a.SharePreviewOrganization(opts)
		if err != nil || plan.Output != output {
			t.Fatal(plan, err)
		}
		result, err := a.ShareApplyPlan(plan.ID)
		if err != nil || result.Output != output || result.Errors != 0 {
			t.Fatal(result, err)
		}
		return result
	}
	first := run()
	second := run()
	if first.Manifest == second.Manifest || first.Report == second.Report || a.shareCleanupManifestPath(output) != second.Manifest {
		t.Fatal("history not isolated")
	}
	for _, f := range []string{first.Manifest, first.Report, second.Manifest, second.Report} {
		if _, err := modRelative(a.shareCleanupRecordsRoot(), f); err != nil {
			t.Fatal(f)
		}
		if _, err := os.Stat(f); err != nil {
			t.Fatal(err)
		}
	}
	if b, err := os.ReadFile(report); err != nil || string(b) != "keep" {
		t.Fatal("overwrote a user file")
	}
	if plan, err := a.ShareRestoreCleanup(first.Manifest); err != nil || plan.Ready != 0 {
		t.Fatal(plan, err)
	}
}
