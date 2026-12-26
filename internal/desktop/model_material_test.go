package desktop

import (
	"bytes"
	"encoding/json"
	"net/http/httptest"
	"path/filepath"
	"testing"
)

func TestPreviewHeadTargets(t *testing.T) {
	got := previewHeadTargets([]modelEdit{
		{Object: 1, Kind: "texture", Name: "shirt"},
		{Object: 3, Kind: "renderer", Name: "fringe"},
		{Object: 4, Kind: "color", Name: "iris (Instance)"},
		{Object: 4, Kind: "texture", Name: "iris"},
		{Object: 4, Kind: "renderer", Name: "lid"},
		{Object: 4, Kind: "rename", Name: "line", Renderer: "lid"},
	})
	want := [][2]string{{"", "iris"}, {"lid", ""}, {"lid", "line"}}
	if len(got) != len(want) {
		t.Fatal(got)
	}
	for i, v := range want {
		if got[i] != v {
			t.Fatal(got)
		}
	}
}

func TestModelMaterialEdits(t *testing.T) {
	path := filepath.Join(t.TempDir(), "material.png")
	_, texture := makeEditorFixture(t, path)
	card, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	_, fields := editorPluginData(card.block("KKEx").data.at(editorMaterialID))
	row := mpEditorMap()
	for key, v := range map[string]any{"ObjectType": 2, "CoordinateIndex": 1, "Slot": 3, "MaterialName": "Ribbon", "TexID": 17, "Property": "MainTex"} {
		row.set(key, mpEditorValue(v))
	}
	row.set("Scale", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue("2.5"), mpEditorValue("0.5")}})
	list := &editorMP{kind: 'a', items: []*editorMP{row}}
	fields.set("MaterialTexturePropertyList", mpEditorValue(list.append(nil)))
	set, _ := modelMaterials(card, 0)
	if len(set.edits) != 0 || len(set.textures) != 0 {
		t.Fatal("leaked another outfit")
	}
	set, notes := modelMaterials(card, 1)
	if len(notes) != 0 || !bytes.Equal(set.textures["17"].data, texture) {
		t.Fatalf("missing texture %v", notes)
	}
	var edits []modelEdit
	if err = json.Unmarshal(set.edits, &edits); err != nil || len(edits) != 1 || edits[0].Texture != "17" || edits[0].Scale[0] != 2.5 {
		t.Fatal(err, edits)
	}
	var a App
	a.model.id = "test"
	a.model.materials = set
	for _, tc := range []struct {
		id, asset string
		code      int
	}{
		{"test", "texture&texture=17", 200}, {"stale", "texture&texture=17", 404},
		{"test", "texture&texture=2", 404}, {"test", "edits", 200}, {"stale", "edits", 404},
	} {
		w := httptest.NewRecorder()
		a.modelData(w, httptest.NewRequest("GET", "/model/data?id="+tc.id+"&asset="+tc.asset, nil))
		if w.Code != tc.code {
			t.Fatal(tc, w.Code)
		}
		if w.Code == 200 && tc.asset != "edits" && (w.Header().Get("Content-Type") != "image/png" || !bytes.Equal(w.Body.Bytes(), texture)) {
			t.Fatal("invalid texture response")
		}
	}
	a.ModelStop()
	if a.model.materials.edits != nil || a.model.materials.textures != nil {
		t.Fatal("retained material data")
	}
}

func TestModelMaterialNumbersAndScope(t *testing.T) {
	row := mpEditorMap()
	for key, v := range map[string]any{"ObjectType": 4, "CoordinateIndex": 0, "Slot": 0, "MaterialName": "Eyes", "Property": "alpha", "Value": "0.75", "ShaderName": "KKUTS", "RenderQueue": 2450} {
		row.set(key, mpEditorValue(v))
	}
	if e, ok := readModelEdit(row, "float", 5); !ok || e.Value != .75 {
		t.Fatal(e)
	}
	if e, ok := readModelEdit(row, "shader", 5); !ok || e.Value != "KKUTS" || e.Queue == nil || *e.Queue != 2450 {
		t.Fatal(e)
	}
	for _, input := range []string{"NaN", "Infinity", "3e100", "no"} {
		row.set("Value", mpEditorValue(input))
		if _, ok := readModelEdit(row, "float", 0); ok {
			t.Fatal(input)
		}
	}
	if modelListRow([]byte("124\n0\n0\nID,MainData\n01,collar\n"), 124, 1)["MainData"] != "collar" {
		t.Fatal("zero-padded slot")
	}
}

func TestFitPreviewQueues(t *testing.T) {
	values := []int{0, 20, 2450, 8000, 10000, 8000, 2121212, 5000, -1, 1000}
	edits := make([]modelEdit, len(values))
	for i := range values {
		edits[i].Queue = &values[i]
	}
	if len(fitPreviewQueues(edits)) != 1 {
		t.Fatal("conversion was not reported")
	}
	for i, want := range []int{1000, 1001, 2450, 4998, 4999, 4998, 5000, 4997, -1, 1002} {
		if *edits[i].Queue != want {
			t.Fatal(i, *edits[i].Queue, want)
		}
	}
	if values[0] != 0 || values[6] != 2121212 || len(fitPreviewQueues(edits)) != 0 {
		t.Fatal("source mutated or conversion not idempotent")
	}
}
