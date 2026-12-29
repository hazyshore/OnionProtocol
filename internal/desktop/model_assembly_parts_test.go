package desktop

import (
	"bytes"
	"encoding/binary"
	"image/color"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCoordinatePNGScope(t *testing.T) {
	chunk := func(v *editorMP) []byte {
		data := v.append(nil)
		return append(binary.LittleEndian.AppendUint32(nil, uint32(len(data))), data...)
	}
	clothes, acc := mpEditorMap(), mpEditorMap()
	list := &editorMP{kind: 'a'}
	for i := range garmentNames {
		item := mpEditorMap()
		item.set("id", mpEditorValue(i+1))
		list.items = append(list.items, item)
	}
	clothes.set("parts", list)
	slots := &editorMP{kind: 'a'}
	for i := 0; i < 20; i++ {
		item, _ := (ModelSlotEdit{Type: 120}).part(nil)
		slots.items = append(slots.items, item)
	}
	acc.set("parts", slots)
	custom := bytes.Repeat(chunk(mpEditorMap()), 3)
	raw := append(chunk(clothes), chunk(acc)...)
	root := &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(raw), mpEditorValue(raw)}}
	c := &editorCard{game: "kk", blocks: []*editorBlock{{name: "Custom", raw: custom}, {name: "Coordinate", raw: root.append(nil)}}}
	info, err := sculptResolverInfo(c)
	if err != nil {
		t.Fatal(err)
	}
	for _, prop := range []string{"outfit0.ChaFileClothes.ClothesTop", "outfit1.ChaFileClothes.ClothesTop", "ChaFileHair.HairBack"} {
		info.items = append(info.items, mpEditorValue(sculptModRow("test", prop, 1, 105).append(nil)))
	}
	c.block("KKEx").data.set("Unrelated", mpEditorValue("private"))
	cover := makeEditorPNG(t, 32, 48, color.RGBA{A: 255})
	output, err := coordinatePNG(c, 1, strings.Repeat("衣", 48), cover)
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(output, []byte("private")) || !bytes.HasPrefix(output, cover) {
		t.Fatal("exported unrelated data or lost cover")
	}
	coordinate, err := parseModelCoordinate(output, "kk")
	if err != nil {
		t.Fatal(err)
	}
	rows, err := garmentRecords(coordinate.card)
	if err != nil || len(rows) != 1 || editorUnwrap(rows[0]).at("Property").text() != "ChaFileClothes.ClothesTop" {
		t.Fatal("wrong resolver scope", err)
	}
	if !bytes.Equal(coordinate.payload, raw) {
		t.Fatal("coordinate changed")
	}
}

func TestPartTextureCopies(t *testing.T) {
	fields := mpEditorMap()
	dict := mpEditorMap()
	dict.pairs = []editorMPPair{{mpEditorValue(7), mpEditorValue([]byte("shared"))}, {mpEditorValue(8), mpEditorValue([]byte("face"))}}
	putGarmentTable(fields, "TextureDictionary", dict)
	list := &editorMP{kind: 'a'}
	for _, entry := range [][4]int{{2, 4, 3, 7}, {2, 4, 4, 8}, {4, 0, 0, 8}, {3, 1, 0, 7}} {
		row := mpEditorMap()
		for i, key := range []string{"ObjectType", "Slot", "CoordinateIndex", "TexID"} {
			row.set(key, mpEditorValue(entry[i]))
		}
		list.items = append(list.items, row)
	}
	putGarmentTable(fields, "MaterialTexturePropertyList", list)
	src := materialTransfer{compatFixture(editorMaterialID, fields), 3, map[partKey][]int{{2, 4}: {1, 9}, {3, 1}: {1}}}
	dst := &editorCard{}
	if err := transferMaterials(dst, 2, nil, []materialTransfer{src}); err != nil {
		t.Fatal(err)
	}
	out := previewPlugin(dst, editorMaterialID)
	rows := editorUnwrap(out.at("MaterialTexturePropertyList")).items
	if len(rows) != 3 || len(editorUnwrap(out.at("TextureDictionary")).pairs) != 1 {
		t.Fatal("copied unrelated image or missed a slot")
	}
	for i, slot := range []string{"1", "9", "1"} {
		if rows[i].at("Slot").key() != slot || rows[i].at("TexID").key() != "1" {
			t.Fatal("slot or texture collision")
		}
	}
	if rows[0].at("CoordinateIndex").key() != "2" || rows[2].at("CoordinateIndex").key() != "0" {
		t.Fatal("wrong material scope")
	}
}

// Optional real-card regression. Outputs remain in the test temp directory.
func TestAssemblyLocalParts(t *testing.T) {
	base, donor, suit := os.Getenv("ONION_PART_BASE"), os.Getenv("ONION_PART_CHARACTER"), os.Getenv("ONION_PART_SUIT")
	if base == "" || donor == "" || suit == "" {
		t.Skip("local card samples")
	}
	c, err := readEditorCard(base)
	if err != nil {
		t.Fatal(err)
	}
	old, err := readSculpt(c, 0)
	if err != nil {
		t.Fatal(err)
	}
	var app App
	app.model.id = "test"
	app.model.sourceToken = c.token
	app.model.sourcePath = base
	app.model.unityInfo.Game = c.game
	d := ModelSculptDraft{Shapes: []ModelShapeEdit{{"face", 0, .44}}}
	for n, file := range []string{donor, suit} {
		m, err := app.ModelPartSource("test", file, 0)
		if err != nil {
			t.Fatal(err)
		}
		ref := ModelPartSource{file, m["token"].(string), m["outfit"].(int), 0}
		if n == 0 {
			ids := m["hair"].([]int)
			if len(ids) != 4 {
				t.Fatal("hair")
			}
			for i, id := range ids {
				source := ref
				source.Index = i
				d.Hair = append(d.Hair, ModelHairEdit{Index: i, ID: id, Import: &source})
			}
		}
		for _, s := range m["slots"].([]ModelSlotEdit) {
			if !previewAccessoryType(s.Type) {
				continue
			}
			ref.Index = s.Index
			s.Index = 18 + n
			s.Source = -1
			s.Import = &ref
			s.Parent = "a_n_head"
			d.Slots = append(d.Slots, s)
			break
		}
	}
	if len(d.Slots) != 2 {
		t.Fatal("expected an accessory on each source")
	}
	extra := d.Slots[1]
	extra.Index = 23
	d.Slots = append(d.Slots, extra)
	app.model.sculpt = &sculptRequest{token: c.token, draft: d}
	dir := t.TempDir()
	path := filepath.Join(dir, "new.png")
	if _, err = app.ModelSaveSculpt("test", path); err != nil {
		t.Fatal(err)
	}
	reloaded, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	r, err := readSculpt(reloaded, 0)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(old.coordinate.items[1].binary(), r.coordinate.items[1].binary()) {
		t.Fatal("other outfit changed")
	}
	ids := hairIDs(r.custom[2])
	for i, x := range d.Hair {
		if ids[i] != x.ID {
			t.Fatal("hair ID")
		}
	}
	for _, s := range d.Slots {
		if len(r.slots) <= s.Index || r.slots[s.Index].Parent != s.Parent || r.slots[s.Index].ID != s.ID {
			t.Fatal("imported accessory lost", s.Index)
		}
	}
	cover := makeEditorPNG(t, 42, 56, color.RGBA{A: 255})
	dest := filepath.Join(dir, strings.Repeat("衣", 44)+".png")
	if _, err = app.ModelExportCoordinate("test", dest, cover, nil); err != nil {
		t.Fatal(err)
	}
	if _, err = app.ModelExportCoordinate("test", dest, cover, nil); err == nil {
		t.Fatal("overwrote existing file")
	}
	out, err := readModelCoordinate(dest, c.game)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(cover, readPrefix(t, dest, len(cover))) {
		t.Fatal("wrong cover")
	}
	refs, err := garmentRecords(out.card)
	if err != nil {
		t.Fatal(err)
	}
	for _, raw := range refs {
		key := editorUnwrap(raw).at("Property").text()
		if strings.HasPrefix(key, "outfit") || strings.HasPrefix(key, "ChaFileHair.") {
			t.Fatal("wrong resolver namespace", key)
		}
	}
	restored, err := app.ModelPartSource("test", dest, 0)
	if err != nil {
		t.Fatal(err)
	}
	parts := restored["slots"].([]ModelSlotEdit)
	if len(parts) < 24 || parts[23].ID != extra.ID {
		t.Fatal("extended slots lost")
	}
	t.Log(c.game, "hair", ids, "slots", len(parts), "resolver rows", len(refs))
	d.Hair[0].Import.Token = "changed"
	if _, err = app.ModelSaveSculpt("test", filepath.Join(dir, "stale.png")); err == nil {
		t.Fatal("accepted stale donor")
	}
}
func readPrefix(t *testing.T, path string, size int) []byte {
	b, err := os.ReadFile(path)
	if err != nil || len(b) < size {
		t.Fatal(path, err)
	}
	return b[:size]
}

func TestAssemblyItemIcons(t *testing.T) {
	root := t.TempDir()
	file := filepath.Join(root, "Hair.zipmod")
	image := makeEditorPNG(t, 24, 24, color.RGBA{B: 255, A: 255})
	writeFixtureMod(t, file, "<manifest><guid>parts.test</guid></manifest>", map[string][]byte{
		"abdata/list/characustom/hair.csv": []byte("102\n1\n1\nID,Name,MainAB,MainData,ThumbAB,ThumbTex\n41,Fringe,chara/parts.unity3d,hair_41,chara/thumb.unity3d,fringe\n"),
		"abdata/chara/thumb/fringe.png":    image,
		"abdata/chara/hidden.png":          image,
	})
	row := ModRow{GUID: "parts.test", Root: root, Path: file}
	parts := catalogAssets(row, "hair")
	if len(parts) != 1 || parts[0].Texture != "fringe" || parts[0].Type != 102 || len(catalogAssets(row, "accessory")) > 0 {
		t.Fatal(parts)
	}
	icon, err := partThumbnail(row, parts[0].Texture)
	if err != nil || !bytes.Equal(icon, image) {
		t.Fatal("wrong icon", err)
	}
	if _, err := partThumbnail(row, "hidden"); err == nil {
		t.Fatal("read outside thumbnail directory")
	}
}
