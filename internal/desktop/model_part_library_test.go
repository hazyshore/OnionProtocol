package desktop

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPartLibrarySlotLimits(t *testing.T) {
	for kind := 100; kind <= 130; kind++ {
		n := 0
		for _, group := range []string{"shoes", "clothing", "hair", "accessory"} {
			if catalogCategory(group, kind) {
				n++
			}
		}
		if catalogCategory("shoes", kind) != (kind == 112) || n > 1 {
			t.Fatalf("category %d maps to %d picker sections", kind, n)
		}
	}
	r := &sculptCard{segments: []*editorMP{mpEditorMap()}}
	parts := &editorMP{kind: 'a'}
	for range garmentNames {
		p := mpEditorMap()
		p.set("id", mpEditorValue(0))
		parts.items = append(parts.items, p)
	}
	r.segments[0].set("parts", parts)
	if r.writeGarments(&editorCard{}, 0, []ModelGarmentEdit{{Index: 8, ID: 1, GUID: "A"}, {Index: 8, ID: 2, GUID: "B"}}) == nil {
		t.Fatal("two entries accepted for the same shoe slot")
	}
}

func TestLocalShoeDefaultColors(t *testing.T) {
	clothes, parts := mpEditorMap(), &editorMP{kind: 'a'}
	clothes.set("parts", parts)
	for range garmentNames {
		p, layers := mpEditorMap(), &editorMP{kind: 'a'}
		p.set("colorInfo", layers)
		for range 4 {
			layer, color := mpEditorMap(), &editorMP{kind: 'a'}
			for range 4 {
				color.items = append(color.items, mpEditorValue(float32(1)))
			}
			layer.set("baseColor", color)
			layer.set("pattern", mpEditorValue(0))
			layers.items = append(layers.items, layer)
		}
		parts.items = append(parts.items, p)
	}
	c := &editorCard{}
	records, err := sculptResolverInfo(c)
	if err != nil {
		t.Fatal(err)
	}
	row := sculptModRow("old", "outfit0.ChaFileClothes.ShoesOuter", 42, 112)
	records.items = append(records.items, mpEditorValue(row.append(nil)))
	test := func(edit ModelGarmentEdit, want bool) {
		t.Helper()
		result := requestedShoeColors(c, 0, clothes, []ModelGarmentEdit{edit})
		if _, ok := result[edit.Index]; ok != want {
			t.Fatalf("%+v: %v", edit, result)
		}
	}
	test(ModelGarmentEdit{Index: 8, ID: 42, GUID: "OLD"}, false)
	test(ModelGarmentEdit{Index: 7, ID: 42, GUID: "old"}, true)
	test(ModelGarmentEdit{Index: 8, ID: 42, Path: "suit.png"}, false)
	test(ModelGarmentEdit{Index: 6, ID: 42, GUID: "new"}, false)
	edit := ModelGarmentEdit{Index: 8, ID: 42, GUID: "new"}
	layers := parts.items[8].at("colorInfo")
	layers.items[1].set("pattern", mpEditorValue(5))
	test(edit, false)
	layers.items[1].set("pattern", mpEditorValue(0))
	test(edit, true)
	dyes := [][]float32{{.2, .3, .4, 1}, {.7, .4, .1, 1}, {.9, .8, .7, 1}}
	if err := applyShoeColors(clothes, 8, dyes); err != nil {
		t.Fatal(err)
	}
	test(edit, false)
	if !plainShoePalette(parts.items[7].at("colorInfo")) {
		t.Fatal("changed indoor shoes")
	}
	for i, layer := range layers.items {
		for j, v := range layer.at("baseColor").items {
			want := float32(1)
			if i < 3 {
				want = dyes[i][j]
			}
			if v.value != want {
				t.Fatalf("layer %d channel %d: %v", i, j, v.value)
			}
		}
	}
}

// Optional local round trip through the existing reader. No game or desktop
// process is needed, and the output goes into the temporary test directory.
func TestLocalPartLibraryShoes(t *testing.T) {
	path := os.Getenv("ONION_SHOE_CARD")
	if path == "" {
		t.Skip("requires local KK/KKS card and installed shoe mods")
	}
	home, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	home = filepath.Join(home, "OnionProtocol")
	a := &App{repository: newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), legacyModConfig(home))}
	a.model.session.helperDir = os.Getenv("ONION_TEST_CHARACTER_CORE")
	defer a.ModelStop()
	original, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	before, err := readSculpt(original, 0)
	if err != nil {
		t.Fatal(err)
	}
	info, err := a.ModelOpen(path, 0)
	if err != nil {
		t.Fatal(err)
	}
	page, err := a.ModelBrowseParts(info.ID, "", "shoes", 0)
	if err != nil || len(page.Items) < 3 {
		t.Fatal(err, len(page.Items))
	}
	t.Log(info.Game, "shoe candidates", len(page.Items))
	for _, asset := range page.Items {
		if asset.Type != 112 {
			t.Fatal("not footwear")
		}
	}
	picks := page.Items[:3]
	makeShoe := func(index, pick int) ModelGarmentEdit {
		s := picks[pick]
		return ModelGarmentEdit{Index: index, ID: s.ID, GUID: s.GUID}
	}
	draft := ModelSculptDraft{Garments: []ModelGarmentEdit{makeShoe(8, 0)}}
	if pkg := os.Getenv("ONION_TEST_ACCESSORY"); pkg != "" {
		list, err := a.ModelBrowseParts(info.ID, pkg, "accessory", 0)
		if err != nil || len(list.Items) == 0 {
			t.Fatal("missing accessory", err)
		}
		asset := list.Items[0]
		empty, _ := (ModelSlotEdit{Type: 120}).part(nil)
		index := 0
		for index < len(before.slots) && before.slots[index].Type != 120 {
			index++
		}
		slot := sculptSlot(index, empty)
		slot.Type, slot.ID, slot.Source, slot.GUID, slot.Parent = asset.Type, asset.ID, -1, asset.GUID, asset.Parent
		draft.Slots = []ModelSlotEdit{slot}
		t.Log("auto slot", index+1, asset.Name)
	}
	for step, shoes := range []int{1, 0, 1} {
		if step == 1 {
			draft.Garments = append(draft.Garments, makeShoe(7, 1))
		}
		if step == 2 {
			draft.Garments[0] = makeShoe(8, 2)
		}
		info, err = a.ModelPreviewSculpt(info.ID, shoes, true, true, draft)
		if err != nil {
			t.Fatal(err)
		}
		if info.Shoes != shoes {
			t.Fatal("shoe selector mismatch")
		}
	}
	dir := t.TempDir()
	save := filepath.Join(dir, "both.png")
	if _, err = a.ModelSaveSculpt(info.ID, save); err != nil {
		t.Fatal(err)
	}
	saved, err := readEditorCard(save)
	if err != nil {
		t.Fatal(err)
	}
	after, err := readSculpt(saved, 0)
	if err != nil {
		t.Fatal(err)
	}
	ids := garmentIDs(after.segments[0])
	if ids[7] != picks[1].ID || ids[8] != picks[2].ID {
		t.Fatal(ids)
	}
	for i := 1; i < len(before.coordinate.items); i++ {
		if !bytes.Equal(before.coordinate.items[i].binary(), after.coordinate.items[i].binary()) {
			t.Fatal("another outfit changed", i)
		}
	}
	if len(draft.Slots) > 0 {
		added := draft.Slots[0]
		if len(after.slots) <= added.Index || after.slots[added.Index].ID != added.ID {
			t.Fatal("accessory not saved")
		}
	}
	outfit := filepath.Join(dir, "outfit.png")
	if _, err = a.ModelExportCoordinate(info.ID, outfit, original.preview, nil); err != nil {
		t.Fatal(err)
	}
	donor, err := readModelCoordinate(outfit, info.Game)
	if err != nil {
		t.Fatal(err)
	}
	for _, card := range []*editorCard{saved, donor.card} {
		rows, err := garmentRecords(card)
		if err != nil {
			t.Fatal(err)
		}
		for _, e := range draft.Garments {
			prop := "ChaFileClothes.Clothes" + garmentNames[e.Index]
			if card == saved {
				prop = "outfit0." + prop
			}
			hits := 0
			for _, v := range rows {
				row := editorUnwrap(v)
				if row.at("Property").text() != prop {
					continue
				}
				hits++
				if row.at("ModID").text() != e.GUID || row.at("Slot").key() != fmt.Sprint(e.ID) {
					t.Fatal("wrong shoe record", prop)
				}
			}
			if hits != 1 {
				t.Fatal("resolver entries", prop, hits)
			}
		}
	}
	for i, asset := range picks[1:] {
		loaded, err := a.ModelOpenWithShoes(save, 0, i)
		if err != nil {
			t.Fatal(err)
		}
		chosen := loaded.MaterialSlots[fmt.Sprintf("1/%d", i+7)]
		if chosen.Missing || !strings.EqualFold(chosen.GUID, asset.GUID) || chosen.ID != asset.ID {
			t.Fatal("reopened shoe", chosen, asset)
		}
		var packet struct {
			CharacterPreview struct {
				Parts []struct {
					Role, Name string
					Index      int
				}
			}
		}
		if err = json.Unmarshal(modelMetadata(a.model.packet), &packet); err != nil {
			t.Fatal(err)
		}
		found, added := false, false
		for _, part := range packet.CharacterPreview.Parts {
			if part.Role == "clothes" && (part.Index == 7 || part.Index == 8) {
				if part.Index != i+7 {
					t.Fatal("inactive shoe loaded", part)
				}
				t.Log("reader part", part)
				found = true
			}
			if len(draft.Slots) > 0 && part.Role == "accessory" && part.Index == draft.Slots[0].Index {
				added = true
			}
		}
		if !found || len(draft.Slots) > 0 && !added {
			t.Fatal("missing mesh after reload", found, added, loaded.Notes)
		}
		t.Log("reopened", i+7, asset.Name, asset.GUID, asset.ID)
	}
}
