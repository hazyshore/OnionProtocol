package desktop

import (
	"encoding/json"
	"fmt"
	"slices"
	"testing"
)

func TestBrowserTagMixedBatchAndUndo(t *testing.T) {
	a, root, _, _ := newBrowserTransferTestApp(t)
	write := indexTestWriter(t, root)
	for i := range 5 {
		write(fmt.Sprintf("%02d.png", i), "KoiKatuCharaSun")
	}
	a.library.refresh()
	waitForScan(t, a.library)
	var ids []string
	for _, c := range a.CardBrowserList("", "all", "name", "", false).Cards {
		ids = append(ids, c.ID)
	}
	change := func(ids []string, add bool, names ...string) BrowserTagResult {
		t.Helper()
		result, err := a.ChangeCardBrowserTags(ids, names, add)
		if err != nil {
			t.Fatal(err)
		}
		return result
	}
	count := func(filter BrowserTagFilter, want int) {
		t.Helper()
		b, _ := json.Marshal(filter)
		view := a.CardBrowserList("", "tags:"+string(b), "name", "", false)
		if view.Total != want {
			t.Fatalf("%s: got %d, want %d", b, view.Total, want)
		}
	}
	change(ids[:2], true, "精品")
	action := change(ids[:4], true, "精品", "原神", " 精品 ")
	if action.Changed != 6 || action.Token == "" || len(action.Delta) != 6 {
		t.Fatalf("bad batch: %+v", action)
	}
	if change(ids[:4], true, "精品").Changed != 0 {
		t.Fatal("duplicate edits should be no-ops")
	}
	change(ids[3:], true, "待修复")
	q := BrowserTagFilter{Include: []string{"精品", "原神"}, Exclude: []string{"待修复"}}
	count(q, 3)
	count(BrowserTagFilter{Any: true, Include: []string{"精品", "待修复"}}, 5)
	count(BrowserTagFilter{Base: "coordinate", Include: []string{"精品"}}, 0)
	if err := a.SaveCardBrowserTagFilter("已整理", q, false); err != nil {
		t.Fatal(err)
	}
	state, err := a.CardBrowserTags()
	if err != nil || state.Tagged != 5 || state.Counts["精品"] != 4 || !slices.Contains(state.Recent, "精品") || len(state.Filters) != 1 {
		t.Fatalf("settings: %+v %v", state, err)
	}
	if _, err := a.UndoCardBrowserTags(action.Token); err != nil {
		t.Fatal(err)
	}
	if _, err := a.UndoCardBrowserTags(action.Token); err == nil {
		t.Fatal("cannot undo twice")
	}
	count(BrowserTagFilter{Untagged: true}, 1)
	count(BrowserTagFilter{Include: []string{"精品"}}, 2)
	count(BrowserTagFilter{Include: []string{"原神"}}, 0)
	removed := change(ids, false, "精品", "待修复")
	if removed.Changed != 4 {
		t.Fatal(removed)
	}
	count(BrowserTagFilter{Untagged: true}, 5)
	if _, err := a.UndoCardBrowserTags(removed.Token); err != nil {
		t.Fatal(err)
	}
	count(BrowserTagFilter{Untagged: true}, 1)
	if err := a.SetCardBrowserTagShortcut(1, "精品"); err != nil {
		t.Fatal(err)
	}
	if err := a.SetCardBrowserTagShortcut(9, "精品"); err != nil {
		t.Fatal(err)
	}
	if err := a.EditCardBrowserTag("精品", "精选"); err != nil {
		t.Fatal(err)
	}
	state, err = a.CardBrowserTags()
	if err != nil || state.Shortcuts[0] != "" || state.Shortcuts[8] != "精选" || !slices.Contains(state.Filters["已整理"].Include, "精选") {
		t.Fatal("saved filter lost rename")
	}
	if err := a.SaveCardBrowserTagFilter("已整理", BrowserTagFilter{}, true); err != nil {
		t.Fatal(err)
	}
	if _, err := a.ChangeCardBrowserTags(append(ids, "missing"), []string{"错误"}, true); err == nil {
		t.Fatal("accepted stale card")
	}
	count(BrowserTagFilter{Include: []string{"错误"}}, 0)
	if _, err := a.ChangeCardBrowserTags(ids, []string{"错误", "  "}, true); err == nil {
		t.Fatal("accepted invalid tag")
	}
	count(BrowserTagFilter{Include: []string{"错误"}}, 0)
	// A later write in a second window must not be removed by a stale undo.
	prior := change(ids, true, "测试")
	change(ids[4:], false, "测试")
	change(ids[4:], true, "测试")
	if _, err := a.UndoCardBrowserTags(prior.Token); err == nil {
		t.Fatal("stale undo succeeded")
	}
	count(BrowserTagFilter{Include: []string{"测试"}}, 5)
}

func TestBrowserTagBatchBeyondDragLimit(t *testing.T) {
	const size = browserTransferLimit + 1
	root := t.TempDir()
	files := map[string]indexedFile{}
	for i := range size {
		files[fmt.Sprintf("卡片/%d.png", i)] = indexedFile{Card: &cardMetadata{Kind: "character", Game: "kk", Height: 352, Width: 252}}
	}
	l := newLibrary(t.TempDir())
	l.current = buildCatalog(root, files)
	a := &App{library: l}
	ids := a.CardBrowserList("", "all", "name", "", true).Strip.IDs
	result, err := a.ChangeCardBrowserTags(ids, []string{"大批量"}, true)
	if err != nil || result.Changed != size || len(result.Delta) != 0 {
		t.Fatal(result.Changed, err)
	}
	list := a.CardBrowserList("", "tag:大批量", "name", "", false)
	if list.Total != size || len(list.Strip.Tags) != size {
		t.Fatal("incomplete selection")
	}
	if _, err := a.UndoCardBrowserTags(result.Token); err != nil {
		t.Fatal(err)
	}
	if a.CardBrowserList("", "tag:大批量", "name", "", false).Total != 0 {
		t.Fatal("undo left tags")
	}
}
