package desktop

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func TestPreviewModReportForSelectedParts(t *testing.T) {
	missing := func(role string, index int, guid string) modelFields {
		return modelFields{"role": role, "index": index, "guid": guid, "missingZipmod": true}
	}
	top := modelFields{"role": "clothes", "index": 0, "path": "private.zipmod", "guid": "found", "asset": "p_top",
		"patternReferences": modelFields{"0": modelFields{"guid": "pattern", "missingZipmod": true}}}
	dummy := missing("hair", 0, "unused")
	dummy["asset"] = "p_dummy"
	ch := modelFields{"status": modelFields{"shoesType": 0}, "pieces": []modelFields{
		top, missing("clothesPart", 0, "unused-part"), missing("clothes", 7, "inside"), missing("clothes", 8, "outside"),
		missing("accessory", 0, " ABC "), missing("accessory", 2, "abc"), dummy,
	}}
	before, err := modelWorkerRequest(ch)
	if err != nil {
		t.Fatal(err)
	}
	report := previewModReport{}
	report.add("abc", "面部贴图")
	report.collect(ch)
	report.collect(ch)
	want := previewModReport{"abc": {"面部贴图", "饰品 1", "饰品 3"}, "inside": {"室内鞋"}, "pattern": {"上衣图案"}}
	if !reflect.DeepEqual(report, want) {
		t.Fatalf("selected pieces: %v", report)
	}
	after, err := modelWorkerRequest(ch)
	if err != nil || string(before) != string(after) {
		t.Fatal("changed packet cache key")
	}
	delete(top, "path")
	ch["status"] = modelFields{"shoesType": 1}
	report = previewModReport{}
	report.collect(ch)
	if len(report["outside"]) != 1 || len(report["inside"]) != 0 || len(report["unused-part"]) != 1 {
		t.Fatalf("switched pieces: %v", report)
	}
}

func TestPreviewResolvedModsStayQuiet(t *testing.T) {
	report := previewModReport{}
	report.collect(modelFields{"pieces": []modelFields{
		{"role": "hair", "index": 1, "guid": "example", "asset": "p_hair", "path": "external.zipmod"},
		{"role": "clothes", "index": 0, "patternReferences": modelFields{"0": modelFields{"guid": "found"}}},
		{"role": "accessory", "index": 4, "warning": "not a missing mod"},
	}})
	if len(report) != 0 {
		t.Fatal(report)
	}
}

func TestModelCoreReadsOriginalPaths(t *testing.T) {
	base := t.TempDir()
	game := filepath.Join(base, "game")
	source := filepath.Join(game, "abdata", "chara", "hair.unity3d")
	if err := os.MkdirAll(filepath.Dir(source), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(source, []byte("mesh"), 0600); err != nil {
		t.Fatal(err)
	}
	archive := filepath.Join(base, "archive.zipmod")
	if err := os.WriteFile(archive, []byte("package"), 0600); err != nil {
		t.Fatal(err)
	}
	st, err := os.Stat(archive)
	if err != nil {
		t.Fatal(err)
	}
	original := modelFields{"path": archive, "size": st.Size(), "modified": st.ModTime().UnixNano()}
	parts := modelFields{"pieces": []modelFields{original, original}}
	app := &App{repository: &modRepository{profile: base}}
	selected, resolved := app.modelExternalParts(context.Background(), parts)
	if selected != nil || len(resolved) != 0 {
		t.Fatal("resolved archive should retain its original location")
	}
	request, err := modelWorkerRequest(modelFields{"mode": "character", "root": game, "character": parts})
	if err != nil {
		t.Fatal(err)
	}
	var data struct {
		Root      string
		Character struct{ Pieces []struct{ Path string } }
	}
	if err = json.Unmarshal(request, &data); err != nil || data.Root != game || len(data.Character.Pieces) != 2 {
		t.Fatal("invalid character request", err)
	}
	for _, p := range data.Character.Pieces {
		if p.Path != archive {
			t.Fatalf("unexpected archive path %q", p.Path)
		}
	}
	for path, want := range map[string]string{archive: "package", source: "mesh"} {
		if data, err := os.ReadFile(path); err != nil || string(data) != want {
			t.Fatal(path, err)
		}
	}
	if _, err = os.Stat(filepath.Join(game, "mods")); !os.IsNotExist(err) {
		t.Fatal("game installation changed")
	}
}

func TestModelHairTargetsRejectConflicts(t *testing.T) {
	edits := []modelEdit{
		{Object: 2, Slot: 1, Kind: "shader", Name: "hair_m_acs_311"},
		{Object: 2, Slot: 1, Kind: "color", Name: "hair_m_acs_311"},
		{Object: 2, Slot: 2, Kind: "shader", Name: "hair_m_acs_311"},
		{Object: 2, Slot: 2, Kind: "color", Name: "hair_m_acs_310"},
		{Object: 2, Slot: 3, Kind: "shader", Name: "hair_m_acs_3ab"},
	}
	targets := modelHairTargets(edits)
	if targets[1] != "p_acs_head_hair_311" || targets[2] != "" || targets[3] != "" {
		t.Fatal(targets)
	}
	raw := []byte("122\n0\n0\nID,MainData,Parent\n19,p_acs_head_hair_309,a_n_head\n21,p_acs_head_hair_311,a_n_head\n")
	row := modelSelectRow(raw, 122, 19, func(candidate map[string]string) bool { return candidate["MainData"] == targets[1] })
	if row["ID"] != "21" || modelListRow(raw, 122, 19)["ID"] != "19" {
		t.Fatal(row)
	}
}

func TestModelOverlayEyes(t *testing.T) {
	path := filepath.Join(t.TempDir(), "test.png")
	_, texture := makeEditorFixture(t, path)
	card, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	fields, lookup, eyes := mpEditorMap(), mpEditorMap(), mpEditorMap()
	eyes.set("8", mpEditorValue(5))
	eyes.set("10", mpEditorValue(7))
	lookup.set("2", eyes)
	fields.set("Lookup", mpEditorValue(lookup.append(nil)))
	fields.set("_TextureID_5", mpEditorValue(texture))
	fields.set("_TextureID_7", mpEditorValue(texture))
	card.block("KKEx").data.set("KSOX", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(2), fields}})
	var set modelMaterialSet
	set.addOverlays(card, 0)
	if set.overlays["EyeOverL"] != "ks-_TextureID_5" || set.overlays["EyeOverR"] != "ks-_TextureID_7" {
		t.Fatal("single KSOX table should be shared", set.overlays)
	}
	lookup.set("1", mpEditorMap())
	fields.set("Lookup", mpEditorValue(lookup.append(nil)))
	set = modelMaterialSet{}
	set.addOverlays(card, 0)
	if len(set.overlays) > 0 {
		t.Fatal("wrong coordinate")
	}
	set.addOverlays(card, 2)
	if set.overlays["EyeOverL"] != "ks-_TextureID_5" || set.overlays["EyeOverR"] != "ks-_TextureID_7" || len(set.textures) != 2 {
		t.Fatal(set.overlays)
	}
}
