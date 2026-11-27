package desktop

import (
	"slices"
	"testing"
	"time"
)

func TestBrowserFolderCountsRecursiveQueryAndSizeOrder(t *testing.T) {
	modified := time.Date(2026, 11, 27, 10, 0, 0, 0, time.UTC)
	metadata := &cardMetadata{Kind: "character", Game: "kk"}
	library := &library{current: buildCatalog(`D:\卡片`, map[string]indexedFile{
		"A.png":            {Bytes: 100, Modified: modified, Card: metadata},
		"Folder/B.png":     {Bytes: 300, Modified: modified, Card: metadata},
		"Folder/Sub/C.png": {Bytes: 200, Modified: modified, Card: metadata},
	})}
	page := library.browseFolder("", "all", "size-asc", 1, "Folder", true)
	if page.Total != 2 || page.Cards[0].Name != "C" || page.Cards[1].Name != "B" {
		t.Fatalf("recursive folder with ascending size order: %+v", page)
	}
	if !slices.Equal(page.Folders, []BrowserFolder{{Path: ".", Count: 1}, {Path: "Folder", Count: 1}, {Path: "Folder/Sub", Count: 1}}) {
		t.Fatalf("folder summaries should show direct card counts: %+v", page.Folders)
	}
	if direct := library.browseFolder("", "all", "name", 1, "Folder", false); direct.Total != 1 || direct.Cards[0].Name != "B" {
		t.Fatalf("direct folder filter: %+v", direct)
	}
	if got := library.browseFolder("角色卡", "all", "size", 1, ".", true); got.Total != 3 || got.Cards[0].Name != "B" {
		t.Fatalf("card type search through the root folder: %+v", got)
	}
}
