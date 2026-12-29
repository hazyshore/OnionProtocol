package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCardBrowserGender(t *testing.T) {
	root, dir := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, root)
	// Deliberately inverted filenames ensure that the Parameter block wins.
	write("Koikatu_F.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x82\xa3sex\x00\xa8fullname\xa3Lee"))))
	write("Koikatu_M.png", string(browserCharacterWithParameter("【KoiKatuCharaSun】", []byte("\x81\xa3sex\x01"))))
	write("missing.png", string(browserCharacterPayload()))
	write("invalid.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x81\xa3sex\x02"))))
	write("outfit.png", "KoiKatuClothes")
	a := &App{library: newLibrary(dir)}
	a.library.open(root, false)
	waitForScan(t, a.library)
	list := func(gender string) BrowsePage {
		return a.CardBrowserList("", "tags:"+rawModJSON(BrowserTagFilter{Gender: gender}), "name", "", true)
	}
	male, female, unknown := list("male"), list("female"), list("unknown")
	if male.Total != 1 || male.Cards[0].File != "Koikatu_F.png" || female.Total != 1 || female.Cards[0].Game != "kks" || unknown.Total != 2 {
		t.Fatalf("male %v female %v unknown %v", male.Cards, female.Cards, unknown.Cards)
	}
	if a.CardBrowserList("Lee", "all", "name", "", true).Total != 1 {
		t.Fatal("name no longer searchable")
	}
	if _, err := a.SetCardBrowserRating(male.Cards[0].ID, 5); err != nil {
		t.Fatal(err)
	}
	if err := a.SetCardBrowserTag([]string{male.Cards[0].ID}, "收藏", true); err != nil {
		t.Fatal(err)
	}
	for _, gender := range []string{"female", "male"} {
		q := "tags:" + rawModJSON(BrowserTagFilter{Base: "kk", Gender: gender, Rating: "4+", Include: []string{"收藏"}})
		if got := a.CardBrowserList("", q, "name", "", false); (got.Total == 1) != (gender == "male") {
			t.Fatal("combined filter", gender, got.Cards)
		}
	}
	// A pre-gender V3 index remains browsable before the first filtered query.
	store := a.library.store
	snap, err := store.loadBrowserSnapshot(root)
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range snap.Files {
		if f.Card != nil {
			f.Card.Gender = ""
		}
	}
	if err := replaceJSON(store.indexPath(root), snap); err != nil {
		t.Fatal(err)
	}
	a.library = newLibrary(dir)
	a.library.open(root, false)
	if !a.library.status().Cached || a.library.status().Running {
		t.Fatal("unfiltered cached open rescanned")
	}
	if !list("male").GenderPending {
		t.Fatal("missing metadata did not start background refresh")
	}
	waitForScan(t, a.library)
	if got := list("male"); got.Total != 1 || got.GenderPending {
		t.Fatal("legacy refresh", got)
	}
	a.library = newLibrary(dir)
	a.library.open(root, false)
	if got := list("unknown"); got.Total != 2 || got.GenderPending {
		t.Fatal("unrecognized values were not cached", got)
	}
}

func TestCardBrowserGenderLegacyNames(t *testing.T) {
	root := t.TempDir()
	indexTestWriter(t, root)("card.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x81\xa3sex\x00"))))
	dir, err := os.OpenRoot(root)
	if err != nil {
		t.Fatal(err)
	}
	defer dir.Close()
	info, err := os.Stat(filepath.Join(root, "card.png"))
	if err != nil {
		t.Fatal(err)
	}
	legacy := v2BrowserEntry{Size: info.Size(), Modified: info.ModTime().UnixNano(), Kind: "character", Name: "旧名字", Nickname: "昵称"}
	meta, err := readBrowserMetadata(dir, "card.png", info, nil, false, legacy)
	if err != nil || meta == nil || meta.Title != "旧名字" || meta.Nickname != "昵称" || meta.Gender != "male" {
		t.Fatalf("V2 names: %+v %v", meta, err)
	}
}
