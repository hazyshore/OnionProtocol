package desktop

import (
	"bytes"
	"context"
	"fmt"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestBrowserResolveAfterRatingScan(t *testing.T) {
	c := buildCatalog(t.TempDir(), map[string]indexedFile{
		"ready.png": {Card: &cardMetadata{Kind: "character", Game: "kk"}},
	})
	app := &App{library: &library{current: c, state: ScanStatus{Revision: 9}}}
	id := c.byName[0].ID
	if app.ResolveBrowserCards(8, []string{id}) != nil {
		t.Fatal("stale revision accepted")
	}
	cards := app.ResolveBrowserCards(9, []string{"gone", id})
	if len(cards) != 1 || cards[0].ID != id || cards[0].Kind != "character" {
		t.Fatalf("remaining preview cards: %+v", cards)
	}
}

func TestBrowserCompletionBeyondDragLimit(t *testing.T) {
	const count = browserTransferLimit + 73
	files := make(map[string]indexedFile, count)
	for i := range count {
		files[fmt.Sprintf("group/%05d.png", i)] = indexedFile{Card: &cardMetadata{Kind: "character", Game: "kks", Width: 252, Height: 352}}
	}
	app := &App{library: &library{current: buildCatalog(t.TempDir(), files)}}
	view := app.CardBrowserList("", "character", "name-desc", "", false)
	if view.Total != count || view.Strip == nil || len(view.Strip.IDs) != count {
		t.Fatal("incomplete card strip")
	}
	queue, err := app.CompletionBrowserCards(view.Strip.IDs)
	if err != nil || len(queue) != count {
		t.Fatalf("queued %d cards: %v", len(queue), err)
	}
	for i, card := range queue {
		if card.Name != fmt.Sprintf("%05d.png", count-1-i) || card.Kind != "character" || card.Game != "kks" {
			t.Fatalf("wrong queue entry %d: %+v", i, card)
		}
	}
	if partial, err := app.CompletionBrowserCards([]string{view.Strip.IDs[0], "stale"}); err == nil || len(partial) != 0 {
		t.Fatal("stale selection returned a partial queue")
	}
}

func TestBrowserCompletionMatchesFileQueue(t *testing.T) {
	repo, _, store, root := modFixture(t)
	app := &App{library: newLibrary(t.TempDir()), repository: repo}
	completionFixtureMod(t, filepath.Join(store, "example.zipmod"), "com.example.available")
	if _, err := repo.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	completionTestCard(t, filepath.Join(root, "a.png"), []completionRequirement{{GUID: "com.example.missing"}}, nil)
	indexTestWriter(t, root)("b.png", "KoiKatuClothes")
	indexTestWriter(t, root)("c.png", "KoiKatuStudio")
	app.library.open(root, false)
	waitForScan(t, app.library)
	list := app.CardBrowserList("", "all", "name", "", false)
	var ids, paths []string
	for _, card := range list.Cards {
		ids = append(ids, card.ID)
		paths = append(paths, cardBrowserFullPath(card))
	}
	want, err := app.CompletionQueuePaths(paths)
	if err != nil || len(want.Cards) != 3 {
		t.Fatalf("file queue: %+v %v", want, err)
	}
	got, err := app.CompletionBrowserCards(ids)
	if err != nil || !slices.Equal(got, want.Cards) {
		t.Fatalf("browser queue: %+v, expected %+v: %v", got, want.Cards, err)
	}
	report, err := app.CompletionCheck(got)
	if err != nil || completionFixtureRows(report)["com.example.missing"].Local != "not_found" {
		t.Fatalf("missing dependency not reported: %+v %v", report.Rows, err)
	}
}

func TestBrowserViewportPriorityAndDraftIsolation(t *testing.T) {
	root, oldRoot := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, root)
	for i := range 2 * pageSize {
		write(fmt.Sprintf("%03d.png", i), "KoiKatuCharaSun")
	}
	write("plain.png", "")
	if err := os.WriteFile(filepath.Join(root, "invalid.png"), []byte("oops"), 0600); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, oldRoot)("old.png", "KoiKatuClothes")
	old, err := scanDirectory(t.Context(), oldRoot, nil, &ScanStatus{}, func() {})
	if err != nil {
		t.Fatal(err)
	}
	l := newLibrary(t.TempDir())
	l.managed, l.roots, l.rootCatalogs = true, []string{oldRoot, root}, map[string]*catalog{oldRoot: buildCatalog(oldRoot, old)}
	l.rebuildCardCollectionLocked()
	l.state = ScanStatus{Running: true, Root: root}
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	l.cancel = cancel
	app := &App{library: l}
	var view BrowsePage
	var target string
	var first *browserJob
	prepare := func(queue *browserScan) map[string]v2BrowserEntry {
		draft := queue.catalog(root, nil)
		l.publishDraft(l.scanID, root, draft)
		view = app.CardBrowserList("", "all", "name", "", false)
		if view.Total != len(queue.jobs)+1 || view.Strip == nil || l.aboutLibrary().Cards != 1 {
			t.Fatal("draft displaced completed root")
		}
		target = view.Strip.IDs[2*pageSize-1]
		if _, _, err := l.selectedBrowserCards([]string{target}); err == nil {
			t.Fatal("pending card was actionable")
		}
		if _, err := app.FindCardBrowserDuplicates(CardBrowserQuery{}); err == nil {
			t.Fatal("duplicate check ran on unverified files")
		}
		rec := httptest.NewRecorder()
		l.ServeHTTP(rec, httptest.NewRequest("GET", "/media/tile/"+target, nil))
		if rec.Code != 404 {
			t.Fatal("unverified image served")
		}
		if got := app.ResolveBrowserCards(view.Revision+1, []string{target}); got != nil {
			t.Fatal("stale viewport reprioritized scan")
		}
		pending := app.ResolveBrowserCards(view.Revision, []string{target})
		if len(pending) != 1 || pending[0].Kind != "pending" {
			t.Fatal("incorrect pending state")
		}
		first, _ = queue.next(0)
		if first == nil || first.name != "095.png" {
			t.Fatal("jump was not prioritized")
		}
		// Hand this job back to the sequential pass before workers start.
		first.taken = false
		write("002.png", "KoiKatuClothes")
		return nil
	}
	var progress ScanStatus
	files, err := scanBrowserDirectory(ctx, root, nil, &progress, func() {}, nil, prepare, 2)
	if err != nil || progress.Scanned != 2*pageSize+2 || progress.Skipped != 2 || progress.Found != 2*pageSize-1 || len(files) != 2*pageSize {
		t.Fatalf("bad final enumeration: %+v %v", progress, err)
	}
	for i, name := range view.Strip.Names {
		id := view.Strip.IDs[i]
		current := app.ResolveBrowserCards(view.Revision, []string{id})[0]
		want := "character"
		switch name {
		case "old.png":
			want = "coordinate"
		case "002.png", "invalid.png":
			want = "failed"
		case "plain.png":
			want = "ordinary"
		}
		if current.Kind != want || current.File != name || current.Root != view.Folders[view.Strip.Dirs[i]].Root {
			t.Fatalf("%s resolved as %+v", name, current)
		}
		if _, _, err := l.selectedBrowserCards([]string{id}); (err == nil) != shareIsCard(want) {
			t.Fatalf("invalid selection guard for %s", name)
		}
	}
	l.cancelScan()
	if got := app.CardBrowserList("", "all", "name", "", false); got.Total != 1 || got.Cards[0].Root != oldRoot {
		t.Fatal("cancel lost completed root")
	}
	if got := app.ResolveBrowserCards(view.Revision, []string{target}); got != nil {
		t.Fatal("obsolete scan remained reachable")
	}
}

func TestBrowserTileUsesOnlyBoundedPNG(t *testing.T) {
	root := t.TempDir()
	originals := map[string][]byte{}
	for _, width := range []int{252, 1024} {
		var b bytes.Buffer
		if err := png.Encode(&b, image.NewRGBA(image.Rect(0, 0, width, 352))); err != nil {
			t.Fatal(err)
		}
		name := fmt.Sprintf("%d.png", width)
		originals[name] = bytes.Clone(b.Bytes())
		if err := os.WriteFile(filepath.Join(root, name), append(b.Bytes(), "KoiKatuCharaSun"...), 0600); err != nil {
			t.Fatal(err)
		}
	}
	l := newLibrary(t.TempDir())
	l.open(root, false)
	if s := waitForScan(t, l); s.Found != 2 {
		t.Fatal(s)
	}
	for _, c := range l.current.byName {
		rec := httptest.NewRecorder()
		l.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/media/tile/"+c.ID, nil))
		if rec.Code != 200 || bytes.Contains(rec.Body.Bytes(), []byte("KoiKatuCharaSun")) {
			t.Fatal("bad tile response")
		}
		if c.Width == 252 {
			if !bytes.Equal(rec.Body.Bytes(), originals[c.File]) || l.thumbCache.get(c.ID) != nil {
				t.Fatal("small preview was re-encoded")
			}
		} else {
			cfg, err := png.DecodeConfig(rec.Body)
			if err != nil || cfg.Width > 192 || cfg.Height > 272 || l.thumbCache.get(c.ID) == nil {
				t.Fatal("large preview bypassed resizing")
			}
		}
	}
}
