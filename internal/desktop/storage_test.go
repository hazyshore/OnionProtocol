package desktop

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func storageTestApp(home string) *App {
	a := &App{ctx: context.Background(), library: newLibrary(filepath.Join(home, "CardBrowser")),
		repository: newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), nil),
		software:   softwareState{file: filepath.Join(home, "V3", "software-settings.json")}}
	a.repository.logs = &a.logs
	a.library.configureScan(filepath.Join(home, "file cache"), 6)
	return a
}
func storageTestWrite(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0600); err != nil {
		t.Fatal(err)
	}
}
func TestStorageMovedCards(t *testing.T) {
	home := t.TempDir()
	a := storageTestApp(home)
	old := filepath.Join(home, "original")
	index := a.library.store.indexPath(old)
	cache := filepath.Dir(index)
	b, _ := json.Marshal(indexSnapshot{Version: 1, Root: old})
	storageTestWrite(t, index, string(b))
	thumb := filepath.Join(cache, "thumbnails", strings.Repeat("a", 40)+".png")
	storageTestWrite(t, thumb, "thumb")
	legacy := filepath.Join(cache, "scan_manifest.json")
	src, _ := json.Marshal(map[string]any{"resource_index": map[string]any{"folder": old}})
	storageTestWrite(t, legacy, string(src))
	keep := []string{filepath.Join(cache, "resource_tags.json"), filepath.Join(cache, "resource_browser_cache.sqlite3"), filepath.Join(cache, "thumbnails", "personal.png"), filepath.Join(home, "cache", "resource_browser_cache.sqlite3"), a.repository.indexFile()}
	for _, file := range keep {
		storageTestWrite(t, file, "retain")
	}
	report, e := a.StorageAnalyze(false)
	if e != nil {
		t.Fatal(e)
	}
	if r := a.storage.plan.rows["stale"]; r == nil || r.Count != 3 {
		t.Fatalf("%+v", report)
	}
	if _, e = a.StorageClean(report.Token, []string{"browserDB"}); e == nil {
		t.Fatal("accepted database")
	}
	if _, e = a.StorageClean("old", []string{"stale"}); e == nil {
		t.Fatal("accepted stale token")
	}
	if e = os.Mkdir(old, 0700); e != nil {
		t.Fatal(e)
	}
	result, e := a.StorageClean(report.Token, []string{"stale"})
	if e != nil || result.Count != 0 || result.Skipped != 3 {
		t.Fatal(e, result)
	}
	if e = os.Rename(old, filepath.Join(home, "moved")); e != nil {
		t.Fatal(e)
	}
	report, e = a.StorageAnalyze(false)
	if e != nil {
		t.Fatal(e)
	}
	result, e = a.StorageClean(report.Token, []string{"stale"})
	if e != nil || result.Count != 3 {
		t.Fatal(e, result)
	}
	for _, p := range keep {
		if b, e := os.ReadFile(p); e != nil || string(b) != "retain" {
			t.Fatal(p)
		}
	}
	for _, p := range []string{index, thumb, legacy} {
		if _, e := os.Stat(p); !os.IsNotExist(e) {
			t.Fatal(p)
		}
	}
}
func TestStorageSelectionAndRevalidation(t *testing.T) {
	home := t.TempDir()
	a := storageTestApp(home)
	cache := a.repository.unityCache()
	file := filepath.Join(cache, strings.Repeat("b", 64)+".png")
	storageTestWrite(t, file, "one")
	storageTestWrite(t, filepath.Join(cache, "cover.png"), "dont")
	root := filepath.Join(home, "..", filepath.Base(home)+"-absent", "child")
	if storageMissing(root) || storageMissing("relative") || storageMissing("\\\\offline\\share\\test") {
		t.Fatal("offline source marked stale")
	}
	if e := a.StorageAuto(true); e != nil {
		t.Fatal(e)
	}
	r, e := a.StorageAnalyze(false)
	if e != nil || !r.Auto {
		t.Fatal(e, r)
	}
	if row := a.storage.plan.rows["modThumbs"]; row == nil || row.Count != 1 || row.Bytes != 3 {
		t.Fatal(r)
	}
	storageTestWrite(t, file, "updated")
	result, e := a.StorageClean(r.Token, []string{"modThumbs"})
	if e != nil || result.Skipped != 1 || result.Count != 0 {
		t.Fatal(e, result)
	}
	r, e = a.StorageAnalyze(false)
	result, e = a.StorageClean(r.Token, []string{"modThumbs"})
	if e != nil || result.Count != 1 || result.Bytes != 7 {
		t.Fatal(e, result)
	}
	if _, e = os.Stat(filepath.Join(cache, "cover.png")); e != nil {
		t.Fatal(e)
	}
	if _, e = a.StorageClean(r.Token, []string{"modThumbs"}); e == nil {
		t.Fatal("token reused")
	}
}
func TestStorageReadOnlyReport(t *testing.T) {
	out := os.Getenv("ONION_STORAGE_REPORT")
	if out == "" {
		t.Skip("optional local read-only analysis")
	}
	base, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	home := filepath.Join(base, "OnionProtocol")
	a := storageTestApp(home)
	a.repository = newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), legacyModConfig(home))
	prefs, err := a.software.preferences()
	if err != nil {
		t.Fatal(err)
	}
	a.library.configureScan(prefs.BrowserCache, prefs.ScanWorkers)
	var settings browserSettings
	_ = readJSON(filepath.Join(home, "CardBrowser", "settings.json"), &settings)
	a.library.roots = settings.Roots
	r, err := a.StorageAnalyze(os.Getenv("ONION_STORAGE_ASSETS") == "1")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := json.MarshalIndent(r, "", "  ")
	if err = os.WriteFile(out, body, 0600); err != nil {
		t.Fatal(err)
	}
}

func TestStorageAutoOnlyRemovesVerifiedMissingRoots(t *testing.T) {
	home := t.TempDir()
	a := storageTestApp(home)
	if err := a.updateSoftwarePreferences(func(p *softwarePreferences) { p.BrowserCache = filepath.Join(home, "file cache") }); err != nil {
		t.Fatal(err)
	}
	add := func(dir, origin string) string {
		name := a.library.store.indexPath(dir)
		payload, _ := json.Marshal(indexSnapshot{Version: indexVersion, Root: origin})
		storageTestWrite(t, name, string(payload))
		return name
	}
	gone := filepath.Join(home, "gone")
	obsolete := add(gone, gone)
	live := add(home, home)
	mismatched := add(filepath.Join(home, "unknown"), gone)
	unavailable := filepath.Join(home, "missing-parent", "gone")
	notVerified := add(unavailable, unavailable)
	a.cleanStaleCards(a.ctx)
	if _, e := os.Stat(obsolete); e != nil {
		t.Fatal("cleanup ran without opt-in")
	}
	if err := a.StorageAuto(true); err != nil {
		t.Fatal(err)
	}
	a.cleanStaleCards(a.ctx)
	if _, e := os.Stat(obsolete); !os.IsNotExist(e) {
		t.Fatal(e)
	}
	for _, path := range []string{live, mismatched, notVerified} {
		if _, e := os.Stat(path); e != nil {
			t.Fatal(e)
		}
	}
}
func TestStorageAssetsExcludedFromCleanup(t *testing.T) {
	dir := t.TempDir()
	home := filepath.Join(dir, "profile")
	a := storageTestApp(home)
	root := filepath.Join(dir, "cards")
	a.library.roots = []string{root, filepath.Join(root, "nested")}
	a.repository.prefs.Paths["mod_repository"] = root
	a.repository.prefs.Paths["mod_repository_2"] = root
	storageTestWrite(t, filepath.Join(root, "nested", "card.png"), "source")
	storageTestWrite(t, filepath.Join(root, "mod.zipmod"), "mod")
	storageTestWrite(t, filepath.Join(root, ".onion_resource_cache", "onion-v3-card-index.json"), "unknown")
	if _, e := a.StorageAnalyze(false); e != nil {
		t.Fatal(e)
	}
	if a.storage.plan.rows["cards"] != nil || len(a.storage.plan.files) != 0 {
		t.Fatal("counted assets or unsafe cache")
	}
	r, e := a.StorageAnalyze(true)
	if e != nil {
		t.Fatal(e)
	}
	for _, id := range []string{"cards", "mods"} {
		row := a.storage.plan.rows[id]
		if row == nil || row.Count != 1 || row.Cleanable {
			t.Fatalf("%+v", r)
		}
		if _, e := a.StorageClean(r.Token, []string{id}); e == nil {
			t.Fatal("asset selected for cleanup")
		}
	}
}
