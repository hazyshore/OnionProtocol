package desktop

import (
	"crypto/sha1"
	"fmt"
	"testing"
)

func compatFixture(id string, fields *editorMP) *editorCard {
	root := mpEditorMap()
	root.set(id, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	return &editorCard{game: "kk", blocks: []*editorBlock{{name: "KKEx", data: root}}}
}

func TestModelUniformAccessories(t *testing.T) {
	for _, id := range []int{105, 112, 200, 201, 202, 210, 211, 212} {
		if !previewAccessoryType(id) || !previewClothesAccessory(id) {
			t.Fatalf("missing converted clothing category %d", id)
		}
	}
	for _, id := range []int{120, 199, 203, 209, 213} {
		if previewAccessoryType(id) {
			t.Fatalf("unexpected category %d", id)
		}
	}
}

func TestModelMoreAccessoryXML(t *testing.T) {
	f := mpEditorMap()
	f.set("additionalAccessories", mpEditorValue(`<additionalAccessories><accessorySet type="2"><accessory type="120"/><accessory type="123" id="16" parentKey="a_n_head" addMove00x="-1.5" color2b="0.35" noShake="true"/></accessorySet></additionalAccessories>`))
	card := compatFixture("moreAccessories", f)
	if len(moreAccessoryParts(card, 0)) > 0 {
		t.Fatal("wrong coordinate")
	}
	got := moreAccessoryParts(card, 2)
	if len(got) != 1 || got[0].index != 21 || got[0].kind != 123 || got[0].id != 16 {
		t.Fatal(got)
	}
	a := got[0].fields
	move := a["addMove"].([]any)[2].([][]float64)
	if move[0][0] != -1.5 || move[2][1] != 1 || a["color"].([][]float64)[2][2] != .35 || a["noShake"] != true {
		t.Fatal(a)
	}
	f.set("additionalAccessories", mpEditorValue("<bad>"))
	if len(moreAccessoryParts(card, 0)) != 0 {
		t.Fatal("corrupt data")
	}
}

func TestModelRigParentData(t *testing.T) {
	f, sets, slots := mpEditorMap(), mpEditorMap(), mpEditorMap()
	slots.set("20", mpEditorValue(fmt.Sprintf("%x", sha1.Sum([]byte("leafjointroot")))))
	slots.set("4", mpEditorValue("missing"))
	sets.set("2", slots)
	f.set("accParents", mpEditorValue(sets.append(nil)))
	c := compatFixture("AAAAAAAAAAAA_Data", f)
	ch := modelFields{"pieces": []modelFields{{"role": "accessory", "index": 21}}}
	compat := readModelCompatibility(c, 2, nil, ch)
	compat.resolveParents([]modelRigNode{{"root", -1}, {"joint", 0}, {"leaf", 1}})
	if compat.ParentCount != 2 || len(compat.Parents) != 1 || compat.Parents[20] != "leaf" || compat.Extra != 1 {
		t.Fatal(compat)
	}
	inv := PluginInventory{Game: "kk", Scanned: true, Records: []PluginRecord{{GUID: "starstorm.aaaaaaaaaaaa", Enabled: true}}}
	entries := modelPluginEntries(c, nil, inv)
	if len(entries) != 1 || entries[0].Local != "已启用" {
		t.Fatal(entries)
	}
}

func TestModelDBDE(t *testing.T) {
	array := func(entries ...*editorMP) *editorMP { return &editorMP{kind: 'a', items: entries} }
	packed := func(x *editorMP) *editorMP { return mpEditorValue(x.append(nil)) }
	f, values := mpEditorMap(), mpEditorMap()
	values.set("2", mpEditorValue(float32(.5)))
	values.set("4", mpEditorValue(float32(.75)))
	row := array(packed(mpEditorMap()), packed(values), nil, nil, nil, packed(mpEditorValue(1)), packed(mpEditorValue(false)), packed(mpEditorValue(float32(.3))))
	pair := array(array(mpEditorValue(21), mpEditorValue("N_move/hair")), packed(row))
	f.set("AccessoryEdits3", packed(array(pair)))
	card := compatFixture("org.njaecha.plugins.dbde", f)
	if len(readDynamicEdits(card, 0)) > 0 {
		t.Fatal("leaked to another coordinate")
	}
	got := readDynamicEdits(card, 3)
	if len(got) != 1 || got[0].Slot != 21 || got[0].Active == nil || *got[0].Active || got[0].Values[3] != .5 || got[0].Values[2] != .75 || got[0].Axis != 1 || got[0].Weight == nil {
		t.Fatal(got)
	}
}

func TestModelPluginDefaultsAndMetadata(t *testing.T) {
	f := mpEditorMap()
	f.set("pluginVersion", mpEditorValue("6.3.3"))
	card := compatFixture("KK_PregnancyPlus", f)
	ch := modelFields{"pieces": []modelFields{}}
	if readModelCompatibility(card, 0, nil, ch).Shape != nil {
		t.Fatal("version-only data changed shape")
	}
	f.set("inflationSize", mpEditorValue(float32(5)))
	for _, id := range []string{"KK_PregnancyPlus", "KKS_PregnancyPlus"} {
		shape := readModelCompatibility(compatFixture(id, f), 0, nil, ch).Shape
		if shape["size"] != float64(5) || shape["enabled"] != false {
			t.Fatalf("%s missing switch must keep the preset opt-in: %v", id, shape)
		}
	}
	for _, enabled := range []bool{false, true} {
		f.set("GameplayEnabled", mpEditorValue(enabled))
		for _, id := range []string{"KK_PregnancyPlus", "KKS_PregnancyPlus"} {
			got := readModelCompatibility(compatFixture(id, f), 0, nil, ch)
			if (got.Shape != nil) != enabled || enabled && got.Shape["enabled"] != true {
				t.Fatalf("%s ignored enabled=%v", id, enabled)
			}
		}
	}
	f = mpEditorMap()
	f.set("BreathingEnabled", mpEditorValue(false))
	f.set("BreathingBPM", mpEditorValue(15))
	ik := readModelCompatibility(compatFixture("orange.spork.advikplugin", f), 0, nil, ch).IK
	if ik["BreathingEnabled"] != false || ik["BreathingBPM"] != float64(15) {
		t.Fatal(ik)
	}
	authors := &editorMP{kind: 'a', items: []*editorMP{mpEditorValue("Anonymous")}}
	f = mpEditorMap()
	f.set("Authors", mpEditorValue(authors.append(nil)))
	if got := previewRecordDetail(compatFixture("marco.authordata", f), "marco.authordata"); got != "作者 · Anonymous" {
		t.Fatal(got)
	}
}
