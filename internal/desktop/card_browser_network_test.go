package desktop

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestCardBrowserNetwork(t *testing.T) {
	r, _, store, root := modFixture(t)
	a := &App{library: newLibrary(t.TempDir()), repository: r}
	for _, name := range []string{"a", "b", "c"} {
		completionTestCard(t, filepath.Join(root, name+".png"), []completionRequirement{
			{GUID: "com.network." + name}, {GUID: "com.network.shared"}, {GUID: "com.network.SHARED"},
		}, []string{"Not a Mod"})
	}
	a.library.open(root, false)
	waitForScan(t, a.library)
	cards := a.CardBrowserList("", "all", "name", "", false).Cards
	if len(cards) != 3 {
		t.Fatal(cards)
	}
	before, err := a.CardBrowserFocus(cards[0].ID, 1)
	if err != nil || before.ImportID == "" {
		t.Fatalf("focus: %+v %v", before, err)
	}
	if err := os.WriteFile(filepath.Join(root, "c.png"), []byte("changed"), 0600); err != nil {
		t.Fatal(err)
	}
	ids := []string{cards[0].ID, "unknown", cards[2].ID, cards[1].ID}
	var nodes []CardNetworkNode
	for len(nodes) < len(ids) {
		batch, err := a.CardBrowserNetwork(ids[len(nodes):])
		if err != nil || len(batch) == 0 {
			t.Fatalf("network: %v %v", batch, err)
		}
		nodes = append(nodes, batch...)
	}
	for i, node := range nodes {
		if node.ID != ids[i] {
			t.Fatal(nodes)
		}
	}
	if !slices.Equal(nodes[0].Mods, []string{"com.network.a", "com.network.shared"}) ||
		!slices.Equal(nodes[3].Mods, []string{"com.network.b", "com.network.shared"}) ||
		nodes[1].Mods != nil || nodes[2].Mods != nil {
		t.Fatal(nodes)
	}
	if _, err := a.CardBrowserNetwork(make([]string, 33)); err == nil {
		t.Fatal("accepted oversized batch")
	}
	if a.cardModImports.info.ImportID != before.ImportID {
		t.Fatal("network replaced the active preview import session")
	}
	if _, err := os.Stat(r.database); !os.IsNotExist(err) {
		t.Fatal("network created a Mod database")
	}
	completionFixtureMod(t, filepath.Join(store, "shared.zipmod"), "com.network.shared")
	if _, err := r.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	mods, err := a.CardBrowserNetworkMods(cards[1].ID)
	if err != nil || !slices.ContainsFunc(mods, func(row CardFocusDependency) bool {
		return len(row.Packages) > 0 && row.Packages[0].Thumbnail != "" && row.Packages[0].Name == "Fixture Mod"
	}) || a.cardModImports.info.ImportID != before.ImportID {
		t.Fatalf("network thumbnails: %+v %v", mods, err)
	}
}
