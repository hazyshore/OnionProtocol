package desktop

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestCardBrowserRatings(t *testing.T) {
	a, root, target, _ := newBrowserTransferTestApp(t)
	write := indexTestWriter(t, root)
	for i := 0; i < pageSize+3; i++ {
		write(fmt.Sprintf("rating-%03d.png", i), "KoiKatuCharaSun")
	}
	a.library.refresh()
	waitForScan(t, a.library)
	browse := func(rating string) BrowsePage {
		return a.CardBrowserList("", `tags:{"base":"character","rating":"`+rating+`"}`, "name", "", false)
	}
	all := browse("")
	if all.Total != pageSize+3 || all.Strip == nil {
		t.Fatalf("missing strip: %d", all.Total)
	}
	first := all.Cards[0]
	source := cardBrowserFullPath(first)
	original, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	last := all.Strip.IDs[all.Total-1]
	for _, n := range []int{-1, 6} {
		if _, err := a.SetCardBrowserRating(first.ID, n); err == nil {
			t.Fatal("invalid rating", n)
		}
	}
	if _, err := a.SetCardBrowserRating("unknown", 3); err == nil {
		t.Fatal("invalid ID")
	}
	rate := func(id string, n int) {
		t.Helper()
		result, err := a.SetCardBrowserRating(id, n)
		if err != nil || result.Revision != result.Before+1 {
			t.Fatalf("rate %d: %+v %v", n, result, err)
		}
	}
	rate(first.ID, 4)
	rate(last, 5)
	if before, err := os.ReadFile(source); err != nil || !bytes.Equal(original, before) {
		t.Fatal("rating modified PNG")
	}
	if got := browse("0").Total; got != all.Total-2 {
		t.Fatalf("unrated: %d", got)
	}
	if got := browse("4+"); got.Total != 2 || got.Cards[1].Rating != 5 {
		t.Fatalf("threshold: %+v", got.Cards)
	}
	if got := browse("4"); got.Total != 1 || got.Cards[0].ID != first.ID {
		t.Fatal("exact rating")
	}
	if got := browse(""); got.Strip.Ratings[last] != 5 || len(got.Strip.Ratings) != 2 {
		t.Fatal("sparse ratings")
	}
	if got := a.library.browse("", "all", "name", 2); got.Cards[2].Rating != 5 {
		t.Fatal("page two rating")
	}
	if err := a.SetCardBrowserTag([]string{last}, "收藏", true); err != nil {
		t.Fatal(err)
	}
	scoped := a.CardBrowserList("", `tags:{"rating":"4+","include":["收藏"]}`, "name", "", true)
	if scoped.Total != 1 || scoped.Cards[0].ID != last {
		t.Fatal("rating and tag intersection")
	}
	rate(last, 0)
	if browse("1+").Total != 1 {
		t.Fatal("clearing rating")
	}
	renamed := filepath.Join(target, "renamed.png")
	if err := os.Rename(source, renamed); err != nil {
		t.Fatal(err)
	}
	if err := a.syncCardBrowserTags("move", source, renamed); err != nil {
		t.Fatal(err)
	}
	newFolder := filepath.Join(root, "renamed-folder")
	if err := os.Rename(target, newFolder); err != nil {
		t.Fatal(err)
	}
	if err := a.updateCardBrowserFolderTags(target, newFolder, false); err != nil {
		t.Fatal(err)
	}
	a.library.refresh()
	waitForScan(t, a.library)
	if got := browse("4"); got.Total != 1 || cardBrowserFullPath(got.Cards[0]) != filepath.Join(newFolder, "renamed.png") {
		t.Fatal("rating lost after moving and renaming", got.Cards)
	}
	_, store := a.library.browserCardSnapshot()
	tags, ratings := browserAnnotations(store.legacyResourceDatabase())
	if len(ratings) != 1 || len(tags) != 1 {
		t.Fatal("stale records after move", tags, ratings)
	}
}
