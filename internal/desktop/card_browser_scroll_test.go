package desktop

import (
	"bytes"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"
)

func TestBrowserWindowOrderAndLayout(t *testing.T) {
	files := make(map[string]indexedFile)
	for i := range 5*pageSize + 7 {
		meta := &cardMetadata{Kind: "character", Width: 252, Height: 352}
		if i%7 == 0 {
			meta = &cardMetadata{Kind: "scene", Width: 1280, Height: 720}
		}
		files[fmt.Sprintf("D/%04d.png", i)] = indexedFile{
			Card: meta, Bytes: int64(i % 13), Modified: time.Unix(int64(i%17), 0),
		}
	}
	l := &library{current: buildCatalog(t.TempDir(), files)}
	for _, order := range []string{"name", "name-desc", "size", "size-asc", "modified", "modified-asc"} {
		want := slices.Clone(l.current.byName)
		switch order {
		case "size", "size-asc":
			slices.SortStableFunc(want, func(a, b Card) int { return int(b.Bytes - a.Bytes) })
		case "modified", "modified-asc":
			slices.SortStableFunc(want, func(a, b Card) int { return b.Modified.Compare(a.Modified) })
		}
		if order == "name-desc" || order == "modified-asc" || order == "size-asc" {
			slices.Reverse(want)
		}
		first := l.browse("", "all", order, 1)
		cached := l.browseCache
		if first.Total != len(want) || first.Scenes != (len(want)+6)/7 || len(first.Layout)%3 != 0 {
			t.Fatalf("%s: bad window header", order)
		}
		from := 0
		for i := 0; i < len(first.Layout); i += 3 {
			end, width, height := first.Layout[i], first.Layout[i+1], first.Layout[i+2]
			for _, card := range want[from:end] {
				if card.Width != width || card.Height != height {
					t.Fatalf("%s: incorrect dimensions for %s", order, card.Name)
				}
			}
			from = end
		}
		if from != len(want) {
			t.Fatal("layout did not cover every result")
		}
		for _, n := range []int{6, 2, 5, 3, 4, 2} {
			page := l.browse("", "all", order, n)
			if cached != l.browseCache || len(page.Layout) != 0 || page.First != (n-1)*pageSize+1 ||
				len(page.Cards) != min(pageSize, len(want)-page.First+1) {
				t.Fatalf("%s: invalid page %d", order, n)
			}
			for j, card := range page.Cards {
				if card.ID != want[page.First-1+j].ID {
					t.Fatalf("%s: wrong card on page %d at %d", order, n, j)
				}
			}
		}
	}
	if got := l.browse("", "scene", "name", 2); got.Total != (len(files)+6)/7 {
		t.Fatal("filter reused the wrong window")
	}
	l.current = buildCatalog(t.TempDir(), nil)
	l.state.Revision++
	if got := l.browse("", "scene", "name", 2); got.Total != 0 {
		t.Fatal("old window survived a new catalog revision")
	}
}

func TestBrowserThumbCacheBounds(t *testing.T) {
	var cache browserThumbnailCache
	for i := range browserThumbCount {
		cache.put(fmt.Sprint(i), []byte{1})
	}
	cache.get("0")
	cache.put("extra", []byte{2})
	if cache.get("0") == nil || cache.get("1") != nil || cache.recent.Len() != browserThumbCount {
		t.Fatal("recently viewed thumbnails should outlive older entries")
	}
	cache.put("large", make([]byte, browserThumbBytes))
	if cache.bytes != browserThumbBytes || cache.recent.Len() != 1 {
		t.Fatal("cache did not enforce the encoded byte limit")
	}
}

func TestBrowserCachedThumbnailChecksSource(t *testing.T) {
	root := t.TempDir()
	write := indexTestWriter(t, root)
	write("sample.png", "KoiKatuCharaSun")
	l := newLibrary(t.TempDir())
	l.open(root, false)
	waitForScan(t, l)
	id := l.browse("", "all", "name", 1).Cards[0].ID
	thumb := func() *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		l.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/media/thumb/"+id, nil))
		return w
	}
	a, b := thumb(), thumb()
	if a.Code != 200 || b.Code != 200 || !bytes.Equal(a.Body.Bytes(), b.Body.Bytes()) || !bytes.Equal(a.Body.Bytes(), l.thumbCache.get(id)) {
		t.Fatal("thumbnail cache did not preserve the image")
	}
	write("sample.png", "KoiKatuChara")
	if w := thumb(); w.Code != http.StatusNotFound {
		t.Fatal("replaced file returned the old thumbnail")
	}
	if err := os.Remove(filepath.Join(root, "sample.png")); err != nil {
		t.Fatal(err)
	}
	if w := thumb(); w.Code != http.StatusNotFound {
		t.Fatal("deleted file returned a cached thumbnail")
	}
}
