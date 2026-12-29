package desktop

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"testing"
)

func TestTrialRemapsAccessoryMaterials(t *testing.T) {
	src := mpEditorMap()
	rows := &editorMP{kind: 'a'}
	for _, key := range [][3]int{{2, 0, 0}, {2, 21, 0}, {2, 0, 1}, {3, 0, 0}, {2, 29, 0}} {
		row := mpEditorMap()
		row.set("ObjectType", mpEditorValue(key[0]))
		row.set("Slot", mpEditorValue(key[1]))
		row.set("CoordinateIndex", mpEditorValue(key[2]))
		rows.items = append(rows.items, row)
	}
	putGarmentTable(src, "MaterialColorPropertyList", rows)
	c := compatFixture(editorMaterialID, src)
	if err := mergeScopedMaterials(c, 0, nil, nil, map[int]int{0: 21, 29: 29}); err != nil {
		t.Fatal(err)
	}
	got := editorUnwrap(src.at("MaterialColorPropertyList")).items
	if len(got) != 4 {
		t.Fatal("wrong record count", len(got))
	}
	for i, want := range []int{21, 0, 0, 29} {
		if slot, _ := got[i].at("Slot").integer(); slot != want {
			t.Fatal(i, slot, want)
		}
	}
}

func TestLocalTrialEdit(t *testing.T) {
	path, suit := os.Getenv("ONION_EDIT_TRIAL_CARD"), os.Getenv("ONION_EDIT_TRIAL_SUIT")
	if path == "" || suit == "" {
		t.Skip("requires local character and coordinate")
	}
	home, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	home = filepath.Join(home, "OnionProtocol")
	a := &App{repository: newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), legacyModConfig(home))}
	a.model.session.helperDir = os.Getenv("ONION_TEST_CHARACTER_CORE")
	defer a.ModelStop()
	dir := t.TempDir()
	source, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	before, _ := readSculpt(source, 0)
	copyPath := filepath.Join(dir, "trial.png")
	raw, err := os.ReadFile(suit)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(copyPath, raw, 0600); err != nil {
		t.Fatal(err)
	}
	info, err := a.ModelTryOn(path, 0, 1, copyPath)
	if err != nil {
		t.Fatal(err)
	}
	if !info.EditableTrial || info.Sculpt == nil || info.TrialName != "trial" {
		t.Fatal("not editable", info.Notes)
	}
	slots := info.Sculpt["slots"].([]ModelSlotEdit)
	t.Log("trial slots", len(slots), "hair map", a.model.sculpt.trial.kept)
	dest := filepath.Join(dir, "direct.png")
	if _, err = a.ModelSaveSculpt(info.ID, dest); err != nil {
		t.Fatal("direct save", err)
	}
	check := func(file string) *sculptCard {
		c, e := readEditorCard(file)
		if e != nil {
			t.Fatal(e)
		}
		r, e := readSculpt(c, 0)
		if e != nil {
			t.Fatal(e)
		}
		if !slices.Equal(garmentIDs(r.segments[0]), info.Sculpt["garments"].([]int)) {
			t.Fatal("outfit lost")
		}
		for i, s := range slots {
			if s.Type == 120 {
				continue
			}
			if i >= len(r.slots) || r.slots[i].ID != s.ID || r.slots[i].Type != s.Type {
				t.Fatal("slot mismatch", i)
			}
		}
		for i, v := range before.coordinate.items {
			if i != 0 && !bytes.Equal(v.binary(), r.coordinate.items[i].binary()) {
				t.Fatal("unrelated outfit", i)
			}
		}
		return r
	}
	check(dest)
	saved, err := readEditorCard(dest)
	if err != nil {
		t.Fatal(err)
	}
	trial, err := readModelCoordinate(suit, source.game)
	if err != nil {
		t.Fatal(err)
	}
	trial.slots = a.model.sculpt.trial.kept
	checkBones := func(index int, ext *modelCoordinate) {
		expected, err := modelWearingBones(source, index, ext)
		if err != nil {
			t.Fatal(err)
		}
		actual, err := modelBoneModifiers(saved, index)
		if err != nil {
			t.Fatal(err)
		}
		for _, entry := range expected {
			if !slices.ContainsFunc(actual, func(other modelFields) bool { return reflect.DeepEqual(entry, other) }) {
				t.Fatal("missing bone", index, entry)
			}
		}
	}
	checkBones(0, trial)
	checkBones(1, nil)
	fitA, fitB := fitFixture(), fitFixture()
	applyOutfitFit(source, 0, trial, fitA, true)
	applyOutfitFit(saved, 0, nil, fitB, true)
	if !reflect.DeepEqual(fitA, fitB) {
		t.Fatal("fit lost")
	}
	if len(slots) <= 29 || slots[29].ID != 151544 {
		t.Fatal("expected sample fox ear in slot 30")
	}
	change := ModelMaterialChange{Kind: "color", Object: 2, Slot: 29, Name: "acs_m_mimi_fox", Property: "_Color", Value: []float64{.1, .2, .3, 1}, Original: []float64{1, 1, 1, 1}}
	saveColor := func(id, file string) {
		if _, err := a.ModelSaveMaterials(id, file, []ModelMaterialChange{change}); err != nil {
			t.Fatal(err)
		}
		c, err := readEditorCard(file)
		if err != nil {
			t.Fatal(err)
		}
		set, _ := modelMaterials(c, 0)
		var edits []modelEdit
		if err = json.Unmarshal(set.edits, &edits); err != nil {
			t.Fatal(err)
		}
		if !slices.ContainsFunc(edits, func(e modelEdit) bool {
			return e.Kind == "color" && e.Name == change.Name && e.Slot == 29 && e.Object == 2
		}) {
			t.Fatal("missing fox ear material")
		}
	}
	saveColor(info.ID, filepath.Join(dir, "color.png"))
	s := slots[29]
	s.Move[0][0] += .12
	current, err := a.ModelPreviewSculpt(info.ID, 1, true, true, ModelSculptDraft{Shapes: []ModelShapeEdit{{"face", 0, .43}}, Slots: []ModelSlotEdit{s}})
	if err != nil {
		t.Fatal("edit", err)
	}
	if !current.EditableTrial || current.TrialName != info.TrialName || !slices.Contains(current.TrialHair, 29) {
		t.Fatal("trial mode lost")
	}
	t.Log("after apply", current.Compatibility.Coverage, current.Notes)
	changed := filepath.Join(dir, "changed.png")
	saveColor(current.ID, changed)
	result := check(changed)
	if delta := result.slots[29].Move[0][0] - s.Move[0][0]; delta < -1e-4 || delta > 1e-4 {
		t.Fatal("move lost")
	}
	if _, err := a.ModelExportCoordinate(current.ID, filepath.Join(dir, "outfit.png"), source.preview, nil); err != nil {
		t.Fatal("export", err)
	}
	if err = os.WriteFile(copyPath, append(raw, 0), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = a.ModelSaveSculpt(current.ID, filepath.Join(dir, "stale.png")); err == nil {
		t.Fatal("stale coordinate accepted")
	}
	restored, err := a.ModelOpen(path, 0)
	if err != nil || restored.EditableTrial || restored.TrialName != "" || a.model.sculpt != nil {
		t.Fatal("restore", err)
	}
	original, err := readEditorCard(path)
	if err != nil || original.token != source.token {
		t.Fatal("original changed")
	}
}
