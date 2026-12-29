package desktop

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestMergedSnapshotsIsolatedAndRevisionChecked(t *testing.T) {
	a := storageTestApp(t.TempDir())
	store := a.library.store
	first, second := t.TempDir(), t.TempDir()
	publish := func(root string, n int64) {
		t.Helper()
		body, err := packCardSnapshot(indexSnapshot{Version: indexVersion, Root: root, Files: map[string]indexedFile{"card.png": {Modified: time.Unix(99, 0), Bytes: n}}})
		if err != nil {
			t.Fatal(err)
		}
		if err = store.publishSnapshot(root, body); err != nil {
			t.Fatal(err)
		}
	}
	publish(first, 1)
	publish(second, 2)
	if _, err := os.Stat(filepath.Dir(store.indexPath(first))); !os.IsNotExist(err) {
		t.Fatal("created loose directory")
	}
	report, err := a.StorageAnalyze(false)
	if err != nil {
		t.Fatal(err)
	}
	publish(first, 3)
	r, err := a.StorageClean(report.Token, []string{"cardIndex"})
	if err != nil || r.Count != 1 || r.Skipped != 1 {
		t.Fatal(r, err)
	}
	got, err := store.loadBrowserSnapshot(first)
	if err != nil || got.Files["card.png"].Bytes != 3 {
		t.Fatal(got, err)
	}
	if _, err := store.mergedSnapshot(second); err == nil {
		t.Fatal("old snapshot survived cleanup")
	}
}

func TestOptimizePreservesTagsAndMarks(t *testing.T) {
	a := storageTestApp(t.TempDir())
	store := a.library.store
	root, other := t.TempDir(), t.TempDir()
	tags, err := openBrowserTagDatabase(store.legacyResourceDatabase(), false)
	if err != nil {
		t.Fatal(err)
	}
	defer tags.Close()
	if _, err = tags.Exec("INSERT INTO resource_user_tags VALUES('a','b','收藏',123);INSERT INTO resource_card_ratings VALUES('a','b',5)"); err != nil {
		t.Fatal(err)
	}
	db, err := a.repository.connection()
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	file := store.indexPath(root)
	old := indexSnapshot{Version: indexVersion, Root: root, Files: map[string]indexedFile{}}
	if err = replaceJSON(file, old); err != nil {
		t.Fatal(err)
	}
	mark := browserFolderMarksPath(store, root)
	storageTestWrite(t, mark, "favorite")
	dir := filepath.Dir(store.indexPath(other))
	manifest := filepath.Join(dir, oldManifest)
	if err = replaceJSON(manifest, map[string]any{"resource_index": map[string]any{"version": 2, "folder": other}}); err != nil {
		t.Fatal(err)
	}
	raw, _ := os.ReadFile(manifest)
	unknown := filepath.Join(filepath.Dir(store.indexPath(t.TempDir())), oldManifest)
	storageTestWrite(t, unknown, "unknown")
	result, err := a.StorageOptimize()
	if err != nil || result.Databases != 2 || result.Merged != 2 || result.Folders != 1 {
		t.Fatal(result, err)
	}
	var count int
	if err = tags.QueryRow("SELECT count(*) FROM resource_user_tags JOIN resource_card_ratings USING(path_key) WHERE tag='收藏' AND rating=5").Scan(&count); err != nil || count != 1 {
		t.Fatal(count, err)
	}
	for path, value := range map[string]string{mark: "favorite", unknown: "unknown"} {
		if b, err := os.ReadFile(path); err != nil || string(b) != value {
			t.Fatal(path, err)
		}
	}
	if _, err = store.mergedSnapshot(root); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(file); !os.IsNotExist(err) {
		t.Fatal("duplicate index remaining")
	}
	merged, err := openCardIndex(store.mergedPath(), false)
	if err != nil {
		t.Fatal(err)
	}
	defer merged.Close()
	var saved []byte
	if err = merged.QueryRow("SELECT manifest FROM legacy_scans WHERE folder=?", filepath.Base(dir)).Scan(&saved); err != nil || string(saved) != string(raw) {
		t.Fatal(err)
	}
	again, err := a.StorageOptimize()
	if err != nil || again.Merged != 0 || again.Folders != 0 {
		t.Fatal(again, err)
	}
}

func TestStaleMergedSnapshotCleanup(t *testing.T) {
	a := storageTestApp(t.TempDir())
	root := filepath.Join(t.TempDir(), "gone")
	data, err := packCardSnapshot(indexSnapshot{Version: indexVersion, Root: root, Files: map[string]indexedFile{}})
	if err != nil {
		t.Fatal(err)
	}
	if err = a.library.store.publishSnapshot(root, data); err != nil {
		t.Fatal(err)
	}
	report, err := a.StorageAnalyze(false)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	r, err := a.StorageClean(report.Token, []string{"stale"})
	if err != nil || r.Skipped != 1 || r.Count != 0 {
		t.Fatal(r, err)
	}
	if _, err = a.library.store.mergedSnapshot(root); err != nil {
		t.Fatal(err)
	}
}
