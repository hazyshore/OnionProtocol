package desktop

import (
	"math"
	"testing"
)

func fitFixture() modelFields {
	sliders := make([]any, 16)
	for i := range sliders {
		sliders[i] = .6
	}
	return modelFields{"sex": 1, "body": modelFields{"shapeValueBody": sliders, "bustSoftness": .6, "bustWeight": .7},
		"pieces": []modelFields{{"role": "clothes", "index": 0}, {"role": "clothes", "index": 2}}}
}
func fitSaved(advanced bool, size float32) *editorMP {
	row := mpEditorMap()
	row.set("EnablePushup", mpEditorValue(true))
	row.set("UseAdvanced", mpEditorValue(advanced))
	for _, k := range fitFields {
		row.set(k, mpEditorValue(size))
	}
	for k, n := range map[string]float32{"Firmness": .9, "Lift": .7, "PushTogether": .75, "Squeeze": .7, "CenterNipples": .4} {
		row.set(k, mpEditorValue(n))
	}
	row.set("FlattenNipples", mpEditorValue(true))
	return row
}
func fitCard(top, inner *editorMP) *editorCard {
	f := mpEditorMap()
	for k, v := range map[string]*editorMP{"Top": top, "Bra": inner} {
		if v == nil {
			continue
		}
		sets := mpEditorMap()
		sets.set("2", v)
		f.set("Pushup_"+k+"Data", mpEditorValue(sets.append(nil)))
	}
	return compatFixture(pushupID, f)
}
func TestPreviewFitCoordinateIsolation(t *testing.T) {
	c := fitCard(fitSaved(true, .4), fitSaved(true, .7))
	ch := fitFixture()
	base := ch["body"].(modelFields)
	if applyOutfitFit(c, 0, nil, ch, true) != nil {
		t.Fatal("wrong coordinate")
	}
	if f := applyOutfitFit(c, 2, nil, ch, false); f == nil || f.Applied {
		t.Fatal("disabled")
	}
	if f := applyOutfitFit(c, 2, nil, ch, true); f == nil || !f.Advanced || !f.Applied {
		t.Fatal(f)
	}
	got := ch["body"].(modelFields)["shapeValueBody"].([]any)
	if got[4] != float64(float32(.4)) || got[14] != .6 || base["shapeValueBody"].([]any)[4] != .6 || base["bustWeight"] != .7 {
		t.Fatal("top priority or base mutation", got)
	}
	other := fitFixture()
	other["pieces"].([]modelFields)[0]["missingZipmod"] = true
	f := applyOutfitFit(c, 2, nil, other, true)
	if f == nil || f.Source != "内搭" || !f.Applied {
		t.Fatal(f)
	}
	broken := fitSaved(true, .8)
	broken.set("Size", mpEditorValue(float32(math.NaN())))
	if applyOutfitFit(fitCard(broken, nil), 2, nil, fitFixture(), true).Applied {
		t.Fatal("invalid slider")
	}
}
func TestPreviewFitBasicAndExternal(t *testing.T) {
	top := fitSaved(false, .3)
	inner := fitSaved(false, .3)
	inner.set("Lift", mpEditorValue(float32(.94)))
	c := fitCard(top, inner)
	ch := fitFixture()
	f := applyOutfitFit(c, 2, nil, ch, true)
	if f == nil || !f.Applied || f.Advanced {
		t.Fatal(f)
	}
	sliders := ch["body"].(modelFields)["shapeValueBody"].([]any)
	for idx, want := range map[int]float64{4: .63, 5: .94, 6: .25, 7: .25, 8: .56, 9: .3, 10: .6, 11: 0, 12: .6, 13: 0} {
		if math.Abs(sliders[idx].(float64)-want) > .00001 {
			t.Fatal(idx, sliders)
		}
	}
	fields := mpEditorMap()
	fields.set("PushupCoordinate_TopData", mpEditorValue(fitSaved(true, .2).append(nil)))
	trial := &modelCoordinate{card: compatFixture(pushupID, fields)}
	ch = fitFixture()
	f = applyOutfitFit(c, 2, trial, ch, true)
	if f == nil || f.Advanced || !f.Applied || f.Source != "上衣" {
		t.Fatal(f)
	}
	if applyOutfitFit(c, 2, &modelCoordinate{card: compatFixture(pushupID, mpEditorMap())}, fitFixture(), true) != nil {
		t.Fatal("leaked to trial")
	}
}
func TestAccessoryPhysicsSavedValues(t *testing.T) {
	row := mpEditorMap()
	row.set("Slot", mpEditorValue(22))
	row.set("CoordinateIndex", mpEditorValue(3))
	row.set("BoneName", mpEditorValue("side"))
	row.set("FreezeAxis", mpEditorValue(0))
	row.set("Weight", mpEditorValue(float32(0)))
	row.set("Stiffness", mpEditorValue(float32(.75)))
	row.set("DampingOriginal", mpEditorValue(float32(.4)))
	row.set("Inertia", mpEditorValue(float32(math.NaN())))
	list := &editorMP{kind: 'a', items: []*editorMP{row}}
	fields := mpEditorMap()
	fields.set("AccessoryDynamicBoneData", mpEditorValue(list.append(nil)))
	c := compatFixture(accessoryPhysicsID, fields)
	if len(readAccessoryPhysics(c, 0)) != 0 || len(readAccessoryPhysics(c, -1)) != 1 {
		t.Fatal("outfit filter")
	}
	c.game = "kks"
	if edits := readModelCompatibility(c, 3, nil, modelFields{"pieces": []modelFields{}}).AccessoryPhysics; len(edits) != 1 {
		t.Fatal("missing KKS Dynamic Bone Editor record")
	}
	a := readAccessoryPhysics(c, 3)
	if len(a) != 1 || a[0].Axis == nil || *a[0].Axis != 0 || a[0].Weight == nil || *a[0].Weight != 0 || len(a[0].Values) != 1 || a[0].Values[2] != .75 {
		t.Fatal(a)
	}
}
