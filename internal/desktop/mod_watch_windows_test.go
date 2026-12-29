package desktop

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestModWatchRefreshesNestedArchivesAndWaitsForRepository(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	ctx, cancel := context.WithCancel(context.Background())
	source := ModSource{Key: "kk_mods", Label: "KK Mods", Game: "kk", Root: game}
	events := make(chan modIndexNotice, 12)
	w := &modWatcher{delay: 80 * time.Millisecond, emit: func(n modIndexNotice) { events <- n }}
	watch := newModWatchRoot(game, cancel)
	done := make(chan struct{})
	go func() { defer close(done); r.runModWatch(ctx, w, source, watch) }()
	defer func() {
		cancel()
		select {
		case <-done:
		case <-time.After(4 * time.Second):
			t.Fatal("watcher did not stop")
		}
	}()
	select {
	case <-watch.ready:
	case <-time.After(4 * time.Second):
		t.Fatal("subscription failed")
	}
	quiet := func() {
		t.Helper()
		select {
		case n := <-events:
			t.Fatalf("unexpected notification %+v", n)
		case <-time.After(3 * w.delay):
		}
	}
	next := func() modIndexNotice {
		t.Helper()
		select {
		case n := <-events:
			if n.Source != "kk_mods" || n.Failed {
				t.Fatalf("watch refresh: %+v", n)
			}
			return n
		case <-time.After(6 * time.Second):
			t.Fatal("no change notification")
			return modIndexNotice{}
		}
	}
	set := func(path, guid string) {
		t.Helper()
		writeFixtureMod(t, path, "<manifest><guid>"+guid+"</guid></manifest>", map[string][]byte{})
	}
	if err := os.WriteFile(filepath.Join(game, "note.txt"), []byte("ignored"), 0600); err != nil {
		t.Fatal(err)
	}
	set(filepath.Join(game, "_DuplicateArchive", "ignore.zipmod"), "ignore.test")
	set(filepath.Join(repo, "other.zipmod"), "other.test")
	quiet()
	var logged error
	_, release, err := r.beginJob("test", "hold", &logged)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(game, "nested", "shoes.zipmod")
	set(path, "example.shoes")
	set(filepath.Join(game, "stable.zipmod"), "example.stable")
	quiet()
	release()
	next()
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	stamp := func(guid string) float64 {
		t.Helper()
		var updated float64
		if err := db.QueryRow("SELECT updated_at FROM zipmod_global_index WHERE guid=?", guid).Scan(&updated); err != nil {
			t.Fatal(guid, err)
		}
		return updated
	}
	stable := stamp("example.stable")
	stamp("example.shoes")
	app := &App{repository: r}
	original, err := app.sculptMods("kk")
	if err != nil || original.entries["example.shoes"].Path != path {
		t.Fatal("initial catalog", err)
	}
	quiet()
	set(path, "example.boots")
	n := next()
	if n.Replaced != 1 || n.Added != 0 || n.Removed != 0 || n.scan == nil {
		t.Fatal(n)
	}
	app.model.refreshPreviewMods(*n.scan)
	updated, err := app.sculptMods("kk")
	if err != nil || updated.entries["example.boots"].Path != path || updated.entries["example.shoes"].Path != "" {
		t.Fatal("stale parts catalog", err)
	}
	stamp("example.boots")
	if stable != stamp("example.stable") {
		t.Fatal("unrelated file rewritten")
	}
	var count int
	if err := db.QueryRow("SELECT count(*) FROM zipmod_global_index WHERE guid IN ('example.shoes','ignore.test','other.test')").Scan(&count); err != nil || count != 0 {
		t.Fatal(count, err)
	}
	if err := os.Rename(filepath.Join(game, "nested"), filepath.Join(game, "renamed")); err != nil {
		t.Fatal(err)
	}
	if n := next(); n.Added != 1 || n.Removed != 1 {
		t.Fatal(n)
	}
	if err := os.Remove(filepath.Join(game, "renamed", "shoes.zipmod")); err != nil {
		t.Fatal(err)
	}
	if n := next(); n.Removed != 1 {
		t.Fatal(n)
	}
	if err := db.QueryRow("SELECT count(*) FROM zipmod_global_index").Scan(&count); err != nil || count != 1 {
		t.Fatal(count, err)
	}
	quiet()
}

func TestModIndexDeltaPreservesAliasesAndPromotesDuplicate(t *testing.T) {
	r, game, _, _ := modFixture(t)
	ctx := context.Background()
	a := filepath.Join(game, "A.zipmod")
	b := filepath.Join(game, "B.zipmod")
	manifest := `<manifest><guid>com.example.mod</guid><migrationInfo guidOld="com.example.old" guidNew="com.example.mod" /></manifest>`
	for _, path := range []string{a, b} {
		writeFixtureMod(t, path, manifest, map[string][]byte{})
	}
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	s := ModSource{Key: "kk_mods", Game: "kk", Label: "KK Mods", Root: game}
	if err := os.Remove(a); err != nil {
		t.Fatal(err)
	}
	n, err := r.refreshModSource(ctx, db, s, map[string]bool{"A.zipmod": true}, true)
	if err != nil || n.Removed != 1 {
		t.Fatal(n, err)
	}
	var count int
	if err := db.QueryRow("SELECT count(*) FROM zipmod_global_index WHERE path=?", b).Scan(&count); err != nil || count != 2 {
		t.Fatal(count, err)
	}
	// An interrupted write must not discard a usable index.
	if err := os.WriteFile(b, []byte("partial"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = r.refreshModSource(ctx, db, s, map[string]bool{"B.zipmod": true}, true); err == nil {
		t.Fatal("expected retry")
	}
	if err := db.QueryRow("SELECT count(*) FROM zipmod_global_index WHERE path=?", b).Scan(&count); err != nil || count != 2 {
		t.Fatal(count, err)
	}
	writeFixtureMod(t, b, `<manifest><guid>com.example.new</guid></manifest>`, map[string][]byte{})
	// Simulate an in-place replacement preserving both size and timestamp.
	st, err := os.Stat(b)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("UPDATE zipmod_cache SET size=?,mtime=? WHERE path=?", st.Size(), float64(st.ModTime().UnixNano())/1e9, normalizedModKey(b)); err != nil {
		t.Fatal(err)
	}
	n, err = r.refreshModSource(ctx, db, s, map[string]bool{"B.zipmod": true}, true)
	if err != nil || n.Replaced != 1 {
		t.Fatal(n, err)
	}
	if err := db.QueryRow("SELECT count(*) FROM zipmod_global_index WHERE guid!='com.example.new'").Scan(&count); err != nil || count != 0 {
		t.Fatal(count, err)
	}
}
