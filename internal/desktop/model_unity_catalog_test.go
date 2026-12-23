package desktop

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestUnityCatalogIndependentOfInventoryOrderAndCard(t *testing.T) {
	inv := PluginInventory{Game: "kk", Records: []PluginRecord{
		{File: "KKAPI.dll", Enabled: true, Assembly: "KKAPI", GUID: "kkapi"},
		{File: "Other.dll", Relative: "plugins/Other.dll", Assembly: "Other", SHA256: "a", GUID: "other", Declarations: []PluginDeclaration{{GUID: "other"}}},
		{File: "Local.dll", Relative: "plugins/Local.dll", Assembly: "Local", SHA256: "b", References: []string{"KKAPI, Version=1.0.0.0"},
			Declarations: []PluginDeclaration{{GUID: "local", Dependencies: []PluginDependency{{GUID: "other"}, {GUID: "optional", Kind: "soft"}}}}},
	}}
	first := unityCatalog(inv)
	if len(first) != 3 || len(first[2].Missing) != 0 || !slices.Equal(first[2].Needs, []string{"api", first[1].Key}) {
		t.Fatal(first)
	}
	slices.Reverse(inv.Records)
	second := unityCatalog(inv)
	if second[0].Key != first[2].Key {
		t.Fatal("selection changed on reordering")
	}
	inv.Records[0].SHA256 = "new"
	if unityCatalog(inv)[0].Key == first[2].Key {
		t.Fatal("replacement inherited a previous selection")
	}
	settings := UnityPluginChoices{Enabled: []string{first[1].Key, first[2].Key}, Links: map[string]int{first[1].Key: 4, first[2].Key: 4}}
	if err := settings.validate(); err != nil {
		t.Fatal(err)
	}
	settings.Enabled = settings.Enabled[:1]
	if settings.validate() == nil {
		t.Fatal("split group")
	}
}

func TestUnityLocalStagingVerifiesSnapshot(t *testing.T) {
	dir, dst := t.TempDir(), t.TempDir()
	const name = "test.dll.disabled"
	data := []byte("controlled fixture")
	if err := os.WriteFile(filepath.Join(dir, name), data, 0600); err != nil {
		t.Fatal(err)
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer root.Close()
	row := unityCatalog(PluginInventory{Game: "kk", Records: []PluginRecord{{File: name, Relative: name, SHA256: fmt.Sprintf("%x", sha256.Sum256(data))}}})[0]
	if err := stageUnityFile(root, dst, row); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, name), []byte("changed"), 0600); err != nil {
		t.Fatal(err)
	}
	if stageUnityFile(root, dst, row) == nil {
		t.Fatal("accepted a changed DLL")
	}
	row.relative = "../test.dll"
	if stageUnityFile(root, dst, row) == nil {
		t.Fatal("accepted a non-local file")
	}
}
