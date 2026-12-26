package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestUnityEntryFiltersAndMinimums(t *testing.T) {
	decl := func(guid, proc string) PluginDeclaration {
		d := PluginDeclaration{GUID: guid, Version: "1.2.0"}
		if proc != "" {
			d.Processes = []string{proc}
		}
		return d
	}
	studio := decl("studio", "CharaStudio.exe")
	studio.Dependencies = []PluginDependency{{GUID: "studio.tools"}}
	consumer := decl("consumer", "Koikatu.exe")
	consumer.Dependencies = []PluginDependency{{GUID: "provider", Minimum: "1.4.0"}}
	inv := PluginInventory{Game: "kk", Records: []PluginRecord{
		{Relative: "a.dll", Declarations: []PluginDeclaration{studio, decl("runtime", "Koikatu")}},
		{Relative: "b.dll", Declarations: []PluginDeclaration{consumer}},
		{Relative: "c.dll", Declarations: []PluginDeclaration{decl("provider", "")}},
		{Relative: "d.dll", Declarations: []PluginDeclaration{studio}},
		{Relative: "e.dll", Declarations: []PluginDeclaration{consumer, decl("fallback", "")}},
	}}
	rows := unityCatalog(inv)
	if len(rows[0].Missing) != 0 || rows[0].Entries != 1 || len(rows[0].Skipped) != 1 || rows[0].Block != "" {
		t.Fatal(rows[0])
	}
	if len(rows[1].Missing) != 1 || !strings.Contains(rows[1].Missing[0], "1.4.0") {
		t.Fatal(rows[1])
	}
	if !strings.Contains(rows[3].Block, "CharaStudio") || rows[4].Entries != 1 || len(rows[4].Missing) > 0 {
		t.Fatal(rows)
	}
	updated := decl("provider", "")
	updated.Version = "1.5.0"
	inv.Records = append(inv.Records, PluginRecord{Relative: "new.dll", Declarations: []PluginDeclaration{updated}})
	rows = unityCatalog(inv)
	if len(rows[1].Missing) != 0 || !slices.Equal(rows[1].Needs, []string{rows[5].Key}) {
		t.Fatal(rows[1])
	}
	inv.Game = "kks"
	if unityCatalog(inv)[0].Block == "" {
		t.Fatal("accepted KK process on KKS")
	}
}

func TestUnityInventoryChangeDetection(t *testing.T) {
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "plugins", "nested"), 0700); err != nil {
		t.Fatal(err)
	}
	stamp := func() string {
		s, err := unityPluginStamp(dir)
		if err != nil {
			t.Fatal(err)
		}
		return s
	}
	before := stamp()
	file := filepath.Join(dir, "plugins", "nested", "Extra.dll")
	if err := os.WriteFile(file, []byte("a"), 0600); err != nil {
		t.Fatal(err)
	}
	added := stamp()
	if added == before || added != stamp() {
		t.Fatal("unstable stamp or new plugin missed")
	}
	if err := os.WriteFile(file, []byte("updated"), 0600); err != nil {
		t.Fatal(err)
	}
	if stamp() == added {
		t.Fatal("update missed")
	}
	if err := os.Remove(file); err != nil {
		t.Fatal(err)
	}
	if stamp() != before {
		t.Fatal("removal missed")
	}
	if err := os.Mkdir(filepath.Join(dir, "core"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "core", "BepInEx.dll"), []byte("core"), 0600); err != nil {
		t.Fatal(err)
	}
	if stamp() == before {
		t.Fatal("BepInEx core change missed")
	}
}

func TestUnitySoftAssemblyReferenceRemainsOptional(t *testing.T) {
	base := PluginRecord{Relative: "MoreOutfits.dll", Assembly: "MoreOutfits", Declarations: []PluginDeclaration{{GUID: "moreoutfits"}}}
	child := PluginRecord{Relative: "Pushup.dll", References: []string{"MoreOutfits, Version=1.0.0.0"},
		Declarations: []PluginDeclaration{{GUID: "pushup", Dependencies: []PluginDependency{{GUID: "moreoutfits", Kind: "soft"}}}}}
	inv := PluginInventory{Game: "kk", Records: []PluginRecord{base, child}}
	if row := unityCatalog(inv)[1]; len(row.Needs) != 0 || row.Entries != 1 {
		t.Fatal(row)
	}
	child.Declarations[0].Dependencies[0].Kind = "hard"
	rows := unityCatalog(inv)
	if !slices.Equal(rows[1].Needs, []string{rows[0].Key}) {
		t.Fatal(rows)
	}
}

// Optional, read-only audit. Runs the same metadata reader as the UI.
// No plugin entry points are executed and no game process is created.
func TestUnityLocalInventoryAudit(t *testing.T) {
	out := os.Getenv("ONION_PLUGIN_AUDIT")
	if out == "" {
		t.Skip("local plugin audit disabled")
	}
	for _, game := range []string{"kk", "kks"} {
		root := os.Getenv("ONION_" + strings.ToUpper(game) + "_BEPINEX")
		if !filepath.IsAbs(root) || !filepath.IsAbs(out) {
			t.Fatal("absolute paths required")
		}
		ctx := context.Background()
		paths, err := pluginDiscover(ctx, root, []string{".", "plugins", "patchers"})
		if err != nil {
			t.Fatal(err)
		}
		a := &App{repository: &modRepository{profile: t.TempDir()}}
		a.plugins.host = os.Getenv("ONION_METADATA_HOST")
		data, err := a.pluginMetadataMode(ctx, root, paths, true)
		if err != nil {
			t.Fatal(err)
		}
		rows := unityCatalog(PluginInventory{Game: game, Records: data})
		if len(rows) != len(paths) || len(rows) == 0 {
			t.Fatal("incomplete inventory")
		}
		b, err := json.MarshalIndent(rows, "", "  ")
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(out, game+"-catalog.json"), b, 0600); err != nil {
			t.Fatal(err)
		}
		t.Logf("%s · %d files", game, len(rows))
	}
}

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
