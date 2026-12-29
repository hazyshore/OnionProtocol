package desktop

import (
	"archive/zip"
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/text/encoding/japanese"
	"golang.org/x/text/encoding/unicode"
)

func TestPreviewModListEncodings(t *testing.T) {
	const list = "109\r\n0\r\nlist.bytes\r\nID,Name,MainAB,MainData\r\n45701,上着,chara/top.unity3d,coat\r\n"
	for name, enc := range map[string]func(string) (string, error){
		"UTF16LE":  unicode.UTF16(unicode.LittleEndian, unicode.UseBOM).NewEncoder().String,
		"UTF16BE":  unicode.UTF16(unicode.BigEndian, unicode.UseBOM).NewEncoder().String,
		"ShiftJIS": japanese.ShiftJIS.NewEncoder().String,
		"UTF8BOM":  func(s string) (string, error) { return "\ufeff" + s, nil },
	} {
		raw, err := enc(list)
		if err != nil {
			t.Fatal(err)
		}
		row := modelListRow([]byte(raw), 109, 45701)
		entries := map[completionListKey]bool{}
		completionCSVList([]byte(raw), "glove.csv", false, entries)
		if row["Name"] != "上着" || row["MainData"] != "coat" || !entries[completionListKey{109, 45701}] {
			t.Errorf("%s: %v %v", name, row, entries)
		}
	}
}

func TestPreviewSplitBundles(t *testing.T) {
	root := t.TempDir()
	makeMod := func(id, entry, data string) ModRow {
		file := filepath.Join(root, id+".zipmod")
		f, err := os.Create(file)
		if err != nil {
			t.Fatal(err)
		}
		z := zip.NewWriter(f)
		w, err := z.Create(entry)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = w.Write([]byte(data)); err != nil {
			t.Fatal(err)
		}
		if err = z.Close(); err != nil {
			t.Fatal(err)
		}
		if err = f.Close(); err != nil {
			t.Fatal(err)
		}
		return ModRow{GUID: id, Root: root, Path: file, Enabled: true}
	}
	list := makeMod("owner", "abdata/list/characustom/test.csv", "105\nID,MainAB,MainData\n8,chara/Look.unity3d,top\n")
	dep := makeMod("provider", "abdata/chara/look.unity3d", "fixture")
	dup := makeMod("other", "abdata/CHARA/look.unity3d", "other")
	piece := modelFields{"guid": "owner"}
	var req modelBundleRequest
	if modelZipLookup(list, 105, 8, piece, nil, &req) || req.row == nil {
		t.Fatal("missing deferred list row")
	}
	run := func(mods ...ModRow) modelFields {
		m := map[string]ModRow{list.Path: list}
		for _, mod := range mods {
			m[mod.Path] = mod
		}
		req.piece = modelFields{"guid": "owner"}
		resolvePreviewBundles(context.Background(), m, []modelBundleRequest{req}, nil, "")
		return req.piece
	}
	if p := run(dep); p["path"] != dep.Path || p["asset"] != "top" || p["guid"] != "owner" || p["bundle"] != "abdata/chara/look.unity3d" {
		t.Fatal(p)
	}
	if p := run(dep, dup); p["missingZipmod"] != true || p["path"] != nil {
		t.Fatal(p)
	}
	req.piece = modelFields{"guid": "owner"}
	resolvePreviewBundles(context.Background(), nil, []modelBundleRequest{req}, &previewCatalog{entries: map[string]ModRow{dep.GUID: dep}}, root)
	if req.piece["path"] != dep.Path {
		t.Fatal(req.piece)
	}
	if err := os.MkdirAll(filepath.Join(root, "abdata", "chara"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "abdata", "chara", "look.unity3d"), []byte("fixture"), 0600); err != nil {
		t.Fatal(err)
	}
	req.piece = modelFields{"guid": "owner"}
	resolvePreviewBundles(context.Background(), nil, []modelBundleRequest{req}, nil, root)
	if req.piece["path"] != list.Path || req.piece["asset"] != "top" {
		t.Fatal(req.piece)
	}
	dep.Enabled = false
	if p := run(dep); p["missingZipmod"] != true {
		t.Fatal(p)
	}
	for _, key := range []string{"abdata/../x.unity3d", "abdata/c:/x.unity3d", "abdata/./x.unity3d", "chara/look.unity3d"} {
		if previewBundleKey(key) != "" {
			t.Fatal(key)
		}
	}
}

func TestPreviewVersionOrder(t *testing.T) {
	for _, pair := range [][2]string{{"v2.10", "2.9"}, {"R1-2b", "v1.2a"}, {"1.01_1", "1.1"}, {"v2rc12", "2rc2"}, {"1.0b", "1.0"}} {
		if previewVersionCompare(pair[0], pair[1]) <= 0 || previewVersionCompare(pair[1], pair[0]) >= 0 {
			t.Fatal(pair)
		}
	}
	if previewVersionCompare("r1.0.0", "V1") != 0 {
		t.Fatal("version padding")
	}
}

func TestAccessorySourceUsesSavedCoordinateAndSlot(t *testing.T) {
	makeRule := func(coord, slot, cat, id int) *editorMP {
		r := mpEditorMap()
		for k, v := range map[string]any{"Coordinate": coord, "Slot": slot, "SrcGUID": "Case.Mod", "SrcCategoryNo": cat, "SrcItemID": id} {
			r.set(k, mpEditorValue(v))
		}
		return r
	}
	fields := mpEditorMap()
	fields.set("WhateverTheFuckRules", mpEditorValue((&editorMP{kind: 'a', items: []*editorMP{
		makeRule(0, 3, 105, 21), makeRule(1, 3, 212, 55), makeRule(1, -1, 109, 22),
		makeRule(1, 2, 100, 22), makeRule(1, 7, 121, -1), makeRule(1, previewSlotLimit, 105, 2),
	}}).append(nil)))
	card := compatFixture("madevil.kk.wtf", fields)
	card.game = "kk"
	rules := previewReplacementRules(card, modelFields{"coordinate": 1})
	if len(rules) != 1 || rules[3] != (accessoryReplacement{"case.mod", 212, 55}) {
		t.Fatal(rules)
	}
	old := modelFields{"index": 3, "asset": "holder", "path": "old.zipmod", "fields": modelFields{"id": 1, "type": 125, "parentKey": "a_n_back"}}
	part := replacementAccessory(old, rules[3])
	if part["slot"] != 55 || part["categoryNo"] != 212 || part["path"] != nil || part["asset"] != nil || part["clothesToAccessory"] != true {
		t.Fatal(part)
	}
	if part["native"].(modelFields)["parentKey"] != "a_n_back" || old["fields"].(modelFields)["id"] != 1 {
		t.Fatal("placement or original was changed")
	}
	card.game = "kks"
	if r := previewReplacementRules(card, modelFields{"coordinate": 0}); r[3].id != 21 {
		t.Fatal("KKS still uses the shared KK rule namespace")
	}
}

func TestMaterialSlotsKeepIdentityWithoutLocalPaths(t *testing.T) {
	pieces := []modelFields{{"role": "head", "slot": 10, "index": 0}, {"role": "clothes", "slot": 202, "index": 0},
		{"role": "clothesPart", "slot": 21, "index": 0}, {"role": "accessory", "index": 31, "guid": "demo.missing", "slot": 5, "missingZipmod": true, "path": "private"}}
	slots := materialSlotIndex(modelFields{"pieces": pieces})
	if len(slots) != 3 || slots["1/0"].ID != 202 || !slots["2/31"].Missing || slots["2/31"].GUID != "demo.missing" {
		t.Fatal(slots)
	}
}

func TestPreviewKKGroups(t *testing.T) {
	root := t.TempDir()
	entry := func(file, version string) modManifest {
		return modManifest{Path: filepath.Join(root, file), Root: root, GUID: "hair", Version: version, Game: "Koikatu", Enabled: true}
	}
	old := entry("longest-old.zipmod", "1.1")
	primary := entry("a.zipmod", "1.2")
	active := entry("ab.zipmod", "v1.2.0")
	disabled := entry("lost.zipmod.disabled", "3")
	disabled.Enabled = false
	other := entry("other.zipmod", "4")
	other.Game = "Koikatsu Sunshine"
	scan := modScanSource{Source: ModSource{Root: root}, Index: map[string]modManifest{"hair": old, "old-name": old}, Duplicates: []modManifest{disabled, other, primary, active}}
	selected := selectPreviewMods(scan)
	for _, id := range []string{"hair", "old-name"} {
		if selected[id].Path != active.Path {
			t.Fatal(id, selected[id])
		}
	}
	for i, m := range []modManifest{active, primary, old} {
		if err := os.WriteFile(m.Path, []byte("fixture"), 0600); err != nil {
			t.Fatal(err)
		}
		when := time.Unix(1000000000+int64(i)*60, 0)
		if err := os.Chtimes(m.Path, when, when); err != nil {
			t.Fatal(err)
		}
	}
	primary.Version = ""
	if preferredKKMod([]modManifest{old, primary, active}).Path != old.Path {
		t.Fatal("unversioned group should compare timestamps")
	}
}

func TestModelPropertyOperations(t *testing.T) {
	row := mpEditorMap()
	for k, v := range map[string]any{"ObjectType": 2, "Slot": 3, "MaterialName": "m", "Renderer": "mesh", "Value": "layer"} {
		row.set(k, mpEditorValue(v))
	}
	if e, ok := readModelEdit(row, "rename", 0); !ok || e.Renderer != "mesh" || e.Value != "layer" {
		t.Fatal(e)
	}
	row.set("Value", mpEditorValue(false))
	row.set("Property", mpEditorValue("OUTLINE_ON"))
	if e, ok := readModelEdit(row, "keyword", 0); !ok || e.Value != false {
		t.Fatal(e)
	}
	if _, ok := readModelEdit(row, "keyword", 1); ok {
		t.Fatal("cross-outfit edit")
	}
	row.set("Property", mpEditorValue("bad token"))
	if _, ok := readModelEdit(row, "keyword", 0); ok {
		t.Fatal("invalid keyword")
	}
}
