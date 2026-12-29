package desktop

import (
	"bytes"
	"testing"
)

func TestAssemblyResolverScopes(t *testing.T) {
	dst, src := &editorCard{}, &editorCard{}
	add := func(card *editorCard, guid, property string, kind int) {
		records, err := sculptResolverInfo(card)
		if err != nil {
			t.Fatal(err)
		}
		row := sculptModRow(guid, property, 7, kind)
		records.items = append(records.items, mpEditorValue(row.append(nil)))
	}
	add(dst, "old", "outfit2.ChaFileClothes.ClothesTop", 105)
	add(dst, "old-pattern", "outfit2.ChaFileClothes.ClothesTopPattern1", 430)
	add(dst, "outer", "outfit2.ChaFileClothes.ClothesShoesOuter", 112)
	add(dst, "inner", "outfit2.ChaFileClothes.ClothesShoesInner", 112)
	add(dst, "other", "outfit3.ChaFileClothes.ClothesTop", 105)
	add(dst, "converted", "outfit2.accessory3.ChaFileAccessory.PartsInfo.id", 105)
	add(src, "new", "ChaFileClothes.ClothesTop", 105)
	add(src, "pattern", "ChaFileClothes.ClothesTopPattern0", 430)
	add(src, "skip", "ChaFileClothes.ClothesBot", 106)
	edits := []ModelGarmentEdit{{Index: 0, Path: "suit.png"}, {Index: 8, GUID: "shoes", ID: 42}}
	if err := assembleResolver(dst, 2, edits, []garmentSource{{src, map[int]bool{0: true}}}); err != nil {
		t.Fatal(err)
	}
	rows, err := garmentRecords(dst)
	if err != nil || len(rows) != 6 {
		t.Fatal(err, len(rows))
	}
	for i, name := range []string{"inner", "other", "converted", "new", "pattern", "shoes"} {
		row := editorUnwrap(rows[i])
		if row.at("ModID").text() != name {
			t.Fatal(i, name)
		}
		if i == 3 && row.at("Property").text() != "outfit2.ChaFileClothes.ClothesTop" {
			t.Fatal("coordinate prefix lost")
		}
		if i == 5 && row.at("Property").text() != "outfit2.ChaFileClothes.ClothesShoesOuter" {
			t.Fatal("wrong shoe")
		}
	}
}

func TestAssemblyTextureIsolation(t *testing.T) {
	makeCard := func(value string, slot int) *editorCard {
		fields := mpEditorMap()
		dict := mpEditorMap()
		dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(4), mpEditorValue([]byte(value))})
		putGarmentTable(fields, "TextureDictionary", dict)
		rows := &editorMP{kind: 'a'}
		for _, pair := range [][2]int{{1, 2}, {1, 3}, {2, 2}, {4, 0}} {
			row := mpEditorMap()
			row.set("CoordinateIndex", mpEditorValue(pair[1]))
			row.set("ObjectType", mpEditorValue(pair[0]))
			row.set("Slot", mpEditorValue(slot))
			row.set("TexID", mpEditorValue(4))
			rows.items = append(rows.items, row)
		}
		putGarmentTable(fields, "MaterialTexturePropertyList", rows)
		return compatFixture(editorMaterialID, fields)
	}
	dst, src, other := makeCard("original", 0), makeCard("shirt", 0), makeCard("skirt", 1)
	sources := []garmentSource{{src, map[int]bool{0: true}}, {other, map[int]bool{1: true}}}
	selected := map[int]bool{0: true, 1: true}
	if assembleMaterials(dst, 1, selected, sources) == nil {
		t.Fatal("mixed coordinate input accepted")
	}
	for _, s := range sources {
		fields := previewPlugin(s.card, editorMaterialID)
		rows := editorUnwrap(fields.at("MaterialTexturePropertyList"))
		rows.items = rows.items[:1]
		putGarmentTable(fields, "MaterialTexturePropertyList", rows)
	}
	if err := assembleMaterials(dst, 2, selected, sources); err != nil {
		t.Fatal(err)
	}
	fields := previewPlugin(dst, editorMaterialID)
	rows := editorUnwrap(fields.at("MaterialTexturePropertyList"))
	dict := editorUnwrap(fields.at("TextureDictionary"))
	if len(rows.items) != 5 || len(dict.pairs) != 3 {
		t.Fatal("material loss")
	}
	for i, want := range []string{"original", "original", "original", "shirt", "skirt"} {
		row := rows.items[i]
		if !bytes.Equal(dict.at(row.at("TexID").key()).binary(), []byte(want)) {
			t.Fatal(i, want)
		}
		if i >= 3 && row.at("CoordinateIndex").key() != "2" {
			t.Fatal("wrong outfit")
		}
	}
}

func TestAssemblyOverlayScope(t *testing.T) {
	dst, src := mpEditorMap(), mpEditorMap()
	sets, old, fresh := mpEditorMap(), mpEditorMap(), mpEditorMap()
	old.set("ct_socks", mpEditorValue(12))
	old.set("BraMask", mpEditorValue(2))
	fresh.set("ct_socks", mpEditorValue(7))
	fresh.set("ct_top_parts_A", mpEditorValue(42))
	sets.pairs = append(sets.pairs, editorMPPair{mpEditorValue(3), old})
	putGarmentTable(dst, "Overlays", sets)
	putGarmentTable(src, "Overlays", fresh)
	slot := map[int]bool{0: true}
	card := compatFixture("KCOX", dst)
	if err := assembleOverlays(card, 3, slot, []garmentSource{{compatFixture("KCOX", src), slot}}); err != nil {
		t.Fatal(err)
	}
	table := outfitOverlayTable(card, 3, nil)
	if table.at("ct_socks").key() != "12" || table.at("BraMask") != nil || table.at("ct_top_parts_A").key() != "42" {
		t.Fatal("overlay scope")
	}
}
