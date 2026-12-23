package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestModelSliderUnlocker(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "BepInEx", "plugins", "KKS_BepisPlugins")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "KKS_SliderUnlocker.dll"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	inv := PluginInventory{Game: "kks"}
	if !modelSliderUnlocker(root, "kks", inv) || modelSliderUnlocker(root, "kk", PluginInventory{}) {
		t.Fatal("game-specific fallback")
	}
	inv.Scanned = true
	inv.Records = []PluginRecord{{GUID: "com.bepis.bepinex.sliderunlocker"}}
	if modelSliderUnlocker(root, "kks", inv) {
		t.Fatal("inactive plugin")
	}
	inv.Records[0].Enabled = true
	if !modelSliderUnlocker(root, "kks", inv) {
		t.Fatal("active plugin")
	}
	inv.Records[0].ProcessMismatch = true
	if modelSliderUnlocker(root, "kks", inv) {
		t.Fatal("wrong process")
	}
}

func TestSurfaceChoicesRespectAccessorySlotsAndNamedEmptyEyes(t *testing.T) {
	parts := []modelFields{
		{"role": "accessory", "index": 20, "categoryNo": 122, "fields": modelFields{"color": [][]float64{{1, 1, 1, 1}}}},
		{"role": "accessory", "index": 2, "categoryNo": 122, "fields": modelFields{"color": []any{[]any{0.25, 0.5, 0.75, 1}}}},
	}
	refs := []modelFields{
		{"categoryNo": 408, "property": "ChaFileFace.Pupil1", "reference": map[string]string{"EyeTex": "cw_t_hitomi_hi_none"}},
		{"categoryNo": 408, "property": "ChaFileFace.Pupil2", "reference": map[string]string{"EyeTex": "cw_t_hitomi_012"}},
		{"categoryNo": 410, "property": "ChaFileFace.hlUpId", "reference": map[string]string{"EyeTex": "none"}},
	}
	colors, empty := modelSurfaceChoices(modelFields{"pieces": parts, "faceReferences": refs})
	if len(colors) != 2 || colors[20][0] != 1 || colors[2][2] != .75 || !empty["L"] || empty["R"] {
		t.Fatal(colors, empty)
	}
}

func previewHairFixture(rows *editorMP) *editorCard {
	fields, root := mpEditorMap(), mpEditorMap()
	fields.set("HairAccessories", mpEditorValue(rows.append(nil)))
	root.set(modelHairAccessoryID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	return &editorCard{game: "kk", blocks: []*editorBlock{{name: "KKEx", data: root}}}
}

func TestModelHairAccessoryCoordinateScope(t *testing.T) {
	slot, slots, rows := mpEditorMap(), mpEditorMap(), mpEditorMap()
	slot.set("ColorMatch", mpEditorValue(true))
	slot.set("HairGloss", mpEditorValue(false))
	slot.set("OutlineColor", &editorMP{kind: 'a', items: []*editorMP{
		mpEditorValue(float32(.25)), mpEditorValue(float32(.5)), mpEditorValue(float32(.75)), mpEditorValue(1),
	}})
	slot.set("AccessoryColor", &editorMP{kind: 'a', items: []*editorMP{
		mpEditorValue(float32(.5)), mpEditorValue(float32(.75)), mpEditorValue(float32(.25)), mpEditorValue(1),
	}})
	slots.set("5", slot)
	slots.set("-1", slot)
	slots.set("1024", slot)
	rows.set("2", slots)
	c := previewHairFixture(rows)
	if len(modelHairAccessories(c, 0)) != 0 {
		t.Fatal("settings crossed coordinates")
	}
	for _, data := range []map[int]modelHairAccessory{modelHairAccessories(c, 2), modelHairAccessories(previewHairFixture(slots), -1)} {
		v := data[5]
		if len(data) != 1 || !v.Match || v.Gloss == nil || *v.Gloss || len(v.Outline) != 4 || v.Outline[1] != .5 || len(v.Color) != 4 || v.Color[2] != .25 {
			t.Fatal(data)
		}
	}
	if len(modelHairAccessories(&editorCard{}, 0)) != 0 {
		t.Fatal("missing card data")
	}
}

func TestModelPluginInventoryIsInformational(t *testing.T) {
	c := previewHairFixture(mpEditorMap())
	trial := &modelCoordinate{card: previewHairFixture(mpEditorMap())}
	inv := PluginInventory{Scanned: true, Game: "kk", Records: []PluginRecord{
		{Enabled: true, ExtData: []string{modelHairAccessoryID}},
		{Enabled: false, ExtData: []string{modelHairAccessoryID}},
	}}
	got := modelPluginEntries(c, trial, inv)
	if len(got) != 2 || got[0].Local != "已启用" || got[0].Coordinate || !got[1].Coordinate {
		t.Fatal(got)
	}
	inv.Scanned = false
	if modelPluginEntries(c, nil, inv)[0].Local != "未扫描" {
		t.Fatal("no scan")
	}
	inv.Scanned = true
	inv.Records = nil
	if modelPluginEntries(c, nil, inv)[0].Local != "未匹配" {
		t.Fatal("not matched")
	}
}
