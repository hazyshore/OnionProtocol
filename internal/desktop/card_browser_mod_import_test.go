package desktop

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func cardImportFixture(t *testing.T, guids ...string) (*App, string, string, string, string) {
	t.Helper()
	repo, game, store, root := modFixture(t)
	a := &App{library: newLibrary(t.TempDir()), repository: repo}
	dir := filepath.Join(root, "UserData", "chara", "female")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	var reqs []completionRequirement
	for _, guid := range guids {
		reqs = append(reqs, completionRequirement{GUID: guid})
	}
	completionTestCard(t, filepath.Join(dir, "sample.png"), reqs, nil)
	a.library.open(root, false)
	waitForScan(t, a.library)
	card := a.CardBrowserList("", "all", "name", "", true).Cards[0]
	if card.Game == "kks" {
		if err := repo.setConfiguredPath("kks_mods", game); err != nil {
			t.Fatal(err)
		}
	}
	return a, card.ID, root, store, game
}

func TestCardBrowserModImport(t *testing.T) {
	a, id, root, store, game := cardImportFixture(t, "com.hair", "com.dress", "com.shoes", "com.done", "com.version", "com.othergame")
	completionFixtureMod(t, filepath.Join(store, "hair.zipmod"), "com.hair")
	completionFixtureMod(t, filepath.Join(game, "done.zipmod"), "com.done")
	if _, err := a.repository.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	info, err := a.CardBrowserFocus(id, 1)
	if err != nil || !info.Indexed || info.ImportID == "" {
		t.Fatal(info, err)
	}
	dress := filepath.Join(root, "mods", "衣服", "dress.zipmod")
	completionFixtureMod(t, dress, "com.dress")
	completionFixtureMod(t, filepath.Join(root, "mods", "unrelated.zipmod"), "com.unrelated")
	completionFixtureMod(t, filepath.Join(root, "mods", "done.zipmod"), "com.done")
	completionFixtureMod(t, filepath.Join(root, "UserData", "chara", "female", "v1.zipmod"), "com.version")
	drop := t.TempDir()
	shoes := filepath.Join(drop, "shoes.zipmod")
	completionFixtureMod(t, shoes, "com.shoes")
	writeFixtureMod(t, filepath.Join(drop, "v2.zipmod"), "<manifest><guid>com.version</guid><version>2</version></manifest>", map[string][]byte{})
	other := "kks"
	if info.Game == "kks" {
		other = "kk"
	}
	writeFixtureMod(t, filepath.Join(drop, "other.zipmod"), "<manifest><guid>com.othergame</guid><game>"+other+"</game></manifest>", map[string][]byte{})
	if err := os.WriteFile(filepath.Join(drop, "fake.zipmod"), []byte("broken"), 0600); err != nil {
		t.Fatal(err)
	}
	p, err := a.PreviewCardModImport(info.ImportID, []string{drop, shoes}, true)
	if err != nil || len(p.Groups) != 4 || p.Installed != 1 || p.Unrelated != 1 || p.Invalid != 1 || p.Incompatible != 1 {
		t.Fatalf("preview: %+v %v", p, err)
	}
	var ids []string
	chosen := map[string]CardModOption{}
	for _, g := range p.Groups {
		first := g.Options[0]
		if _, err := os.Stat(first.Target); !os.IsNotExist(err) {
			t.Fatal("preview wrote a file")
		}
		if g.GUID == "com.version" {
			if len(g.Options) != 2 {
				t.Fatal(g)
			}
			if _, err := a.CompareCardModImport(p.ID, first.ID, g.Options[1].ID); err != nil {
				t.Fatal(err)
			}
		}
		chosen[g.GUID] = first
		ids = append(ids, first.ID)
	}
	if chosen["com.hair"].Source != "repository" || chosen["com.dress"].Source != "nearby" || chosen["com.shoes"].Source != "drop" {
		t.Fatal(chosen)
	}
	result, err := a.ApplyCardModImport(p.ID, ids)
	if err != nil || result.Count != 4 || len(result.Warnings) != 0 {
		t.Fatal(result, err)
	}
	for _, o := range chosen {
		for _, path := range []string{o.Target, o.Path} {
			if _, err := os.Stat(path); err != nil {
				t.Fatal(err)
			}
		}
	}
	if _, err := a.ApplyCardModImport(p.ID, ids); err == nil {
		t.Fatal("plan replay")
	}
	report, err := a.CardBrowserFocus(id, 2)
	if err != nil {
		t.Fatal(err)
	}
	for _, row := range report.Mods {
		if row.GUID != "com.othergame" && row.State != "installed" {
			t.Fatal("dependency not refreshed", row)
		}
	}
}

func TestCardBrowserModImportRecheck(t *testing.T) {
	a, id, root, _, game := cardImportFixture(t, "com.new")
	path := filepath.Join(root, "mods", "new.zipmod")
	completionFixtureMod(t, path, "com.new")
	info, err := a.CardBrowserFocus(id, 1)
	if err != nil || info.Indexed {
		t.Fatal(info, err)
	}
	preview := func() CardModPreview {
		t.Helper()
		p, err := a.PreviewCardModImport(info.ImportID, nil, true)
		if err != nil || len(p.Groups) != 1 {
			t.Fatal(p, err)
		}
		return p
	}
	apply := func(p CardModPreview) (CardModResult, error) {
		return a.ApplyCardModImport(p.ID, []string{p.Groups[0].Options[0].ID})
	}
	p := preview()
	if _, err := a.ApplyCardModImport(p.ID, []string{"untrusted"}); err == nil {
		t.Fatal("untrusted ID")
	}
	p = preview()
	a.repository.checkGames = func() error { return errors.New("game running") }
	if _, err := apply(p); err == nil {
		t.Fatal("game guard bypassed")
	}
	a.repository.checkGames = func() error { return nil }
	p = preview()
	completionFixtureMod(t, path, "com.different")
	if r, err := apply(p); err != nil || r.Count != 0 || len(r.Warnings) != 1 {
		t.Fatal("changed source", r, err)
	}
	completionFixtureMod(t, path, "com.new")
	p = preview()
	completionFixtureMod(t, filepath.Join(game, "already.zipmod"), "com.new")
	if r, err := apply(p); err != nil || r.Count != 0 || len(r.Warnings) != 1 {
		t.Fatal("ignored new duplicate", r, err)
	}
	if _, err := os.Stat(p.Groups[0].Options[0].Target); !os.IsNotExist(err) {
		t.Fatal("unexpected copy")
	}
	a.CancelCardModImport(info.ImportID)
	if _, err := a.PreviewCardModImport(info.ImportID, nil, true); err == nil {
		t.Fatal("closed preview accepted")
	}
}

func TestCardBrowserModImportVersionAndIsolation(t *testing.T) {
	a, id, root, _, game := cardImportFixture(t, "com.same")
	completionFixtureMod(t, filepath.Join(game, "installed.zipmod"), "com.same")
	writeFixtureMod(t, filepath.Join(root, "mods", "different.zipmod"), "<manifest><guid>com.same</guid><version>2.0</version></manifest>", map[string][]byte{})
	if _, err := a.repository.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	info, err := a.CardBrowserFocus(id, 1)
	if err != nil {
		t.Fatal(err)
	}
	p, err := a.PreviewCardModImport(info.ImportID, nil, true)
	if err != nil || len(p.Groups) != 1 || !p.Groups[0].ReviewOnly || len(p.Groups[0].Options) != 2 {
		t.Fatal(p, err)
	}
	l, r := p.Groups[0].Options[0], p.Groups[0].Options[1]
	if l.Blocked == "" || r.Blocked == "" {
		t.Fatal("installed version was selectable")
	}
	if _, err := a.CompareCardModImport(p.ID, l.ID, r.ID); err != nil {
		t.Fatal(err)
	}
	peer := &browserPeer{owner: a, pid: 75}
	if _, err := a.applyCardMods(&peer.imports, p.ID, []string{r.ID}); err == nil {
		t.Fatal("cross-window plan accepted")
	}
	if _, err := a.ApplyCardModImport(p.ID, []string{r.ID}); err == nil {
		t.Fatal("overwrote installed version")
	}
}

func TestCardBrowserModImportFirstIndex(t *testing.T) {
	a, id, root, _, game := cardImportFixture(t, "com.fresh")
	completionFixtureMod(t, filepath.Join(root, "mods", "fresh.zipmod"), "com.fresh")
	info, err := a.CardBrowserFocus(id, 1)
	if err != nil || info.Indexed {
		t.Fatal(err)
	}
	p, err := a.PreviewCardModImport(info.ImportID, nil, true)
	if err != nil || len(p.Groups) != 1 {
		t.Fatal(p, err)
	}
	o := p.Groups[0].Options[0]
	if r, err := a.ApplyCardModImport(p.ID, []string{o.ID}); err != nil || r.Count != 1 || len(r.Warnings) > 0 {
		t.Fatal(r, err)
	}
	if _, err := modRelative(game, o.Target); err != nil {
		t.Fatal(err)
	}
	refreshed, err := a.CardBrowserFocus(id, 2)
	if err != nil || !refreshed.Indexed || refreshed.Mods[0].State != "installed" {
		t.Fatal(refreshed, err)
	}
}

func TestCardWindowModImport(t *testing.T) {
	a, id, _, _, _ := cardImportFixture(t, "com.independent")
	dir := t.TempDir()
	path := filepath.Join(dir, "File.zipmod")
	completionFixtureMod(t, path, "com.independent")
	peer := &browserPeer{owner: a, pid: 50}
	call := func(name string, out any, args ...any) {
		t.Helper()
		req := BrowserWindowCall{Method: name}
		for _, v := range args {
			raw, err := json.Marshal(v)
			if err != nil {
				t.Fatal(err)
			}
			req.Args = append(req.Args, raw)
		}
		var reply string
		if err := peer.Call(req, &reply); err != nil {
			t.Fatal(name, err)
		}
		if out != nil {
			if err := json.Unmarshal([]byte(reply), out); err != nil {
				t.Fatal(err)
			}
		}
	}
	var info CardFocusInfo
	call("CardBrowserFocus", &info, id, 1)
	var p CardModPreview
	call("PreviewCardModImport", &p, info.ImportID, []string{path}, false)
	if len(p.Groups) != 1 {
		t.Fatal(p)
	}
	o := p.Groups[0].Options[0]
	// A new, unrelated file appeared at the intended path during review.
	completionFixtureMod(t, o.Target, "com.other")
	before, err := os.ReadFile(o.Target)
	if err != nil {
		t.Fatal(err)
	}
	var result CardModResult
	call("ApplyCardModImport", &result, p.ID, []string{o.ID})
	after, err := os.ReadFile(o.Target)
	if err != nil || result.Count != 0 || len(result.Warnings) != 1 || string(before) != string(after) {
		t.Fatal("target changed", result, err)
	}
	call("CancelCardModImport", nil, info.ImportID)
}
