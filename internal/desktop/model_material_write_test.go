package desktop

import (
	"bytes"
	"encoding/json"
	"image/color"
	"os"
	"path/filepath"
	"testing"
)

func TestMaterialSaveScopedCopy(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "in.png")
	out := filepath.Join(dir, "out.png")
	orig, tex := makeEditorFixture(t, path)
	card, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	app := &App{}
	app.model.id = "test"
	app.model.sourcePath = path
	app.model.sourceToken = card.token
	app.model.outfit = 2
	queue := 2450
	upload := makeEditorPNG(t, 8, 8, color.RGBA{50, 180, 140, 255})
	changes := []ModelMaterialChange{
		{Kind: "float", Object: 1, Slot: 0, Name: "coat", Property: "_ShadowExtend", Value: []float64{.4}, Original: []float64{.6}},
		{Kind: "color", Object: 3, Slot: 1, Name: "hair (Instance)", Property: "Color", Value: []float64{.5, 0, 0, 1}, Original: []float64{1, 1, 1, 1}},
		{Kind: "shader", Object: 1, Slot: 0, Name: "coat", Shader: "Standard", ShaderOriginal: "old", Queue: &queue, QueueOriginal: -1},
		{Kind: "texture", Object: 1, Slot: 0, Name: "coat", Property: "MainTex", PNG: upload, Scale: []float64{2, 3}, ScaleOriginal: []float64{1, 1}},
	}
	if _, err = app.ModelSaveMaterials("stale", out, changes); err == nil {
		t.Fatal("stale session")
	}
	if _, err = app.ModelSaveMaterials("test", path, changes); err == nil {
		t.Fatal("overwrote source")
	}
	result, err := app.ModelSaveMaterials("test", out, changes)
	if err != nil || !result.Verified {
		t.Fatal(result, err)
	}
	if now, _ := os.ReadFile(path); !bytes.Equal(now, orig) {
		t.Fatal("source changed")
	}
	copy, err := readEditorCard(out)
	if err != nil {
		t.Fatal(err)
	}
	fields, err := materialFieldsForWrite(copy)
	if err != nil {
		t.Fatal(err)
	}
	dict := editorUnwrap(fields.at("TextureDictionary"))
	if !bytes.Equal(dict.at("17").binary(), tex) || !bytes.Equal(dict.at("18").binary(), upload) {
		t.Fatal("texture IDs")
	}
	if !bytes.Equal(copy.block("KKEx").data.at("plugin.unrelated").binary(), []byte("opaque plugin data")) {
		t.Fatal("lost plugin")
	}
	for outfit, want := range map[int]int{0: 1, 2: 4} {
		s, _ := modelMaterials(copy, outfit)
		var rows []modelEdit
		if err = json.Unmarshal(s.edits, &rows); err != nil || len(rows) != want {
			t.Fatalf("outfit %d: %s %v", outfit, s.edits, err)
		}
		if outfit == 2 && (!bytes.Equal(s.textures["18"].data, upload) || rows[0].Value != "Standard" || *rows[0].Queue != queue) {
			t.Fatal(string(s.edits))
		}
	}
	changes[0].Value = []float64{.7}
	changes[0].Original = []float64{.4}
	if err = applyMaterialChanges(copy, 2, changes[:1]); err != nil {
		t.Fatal(err)
	}
	list := editorUnwrap(fields.at("MaterialFloatPropertyList"))
	if len(list.items) != 1 || list.items[0].at("Value").key() != "0.7" || list.items[0].at("ValueOriginal").key() != "0.6" {
		t.Fatal("did not preserve original")
	}
	if err = os.WriteFile(path, append(orig, 42), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = app.ModelSaveMaterials("test", filepath.Join(dir, "stale.png"), changes); err == nil {
		t.Fatal("file changed")
	}
}

func TestMaterialNewPluginAndInvalidLists(t *testing.T) {
	c := &editorCard{}
	patch := []ModelMaterialChange{{Kind: "float", Object: 4, Name: "new", Property: "Rim", Value: []float64{1}, Original: []float64{0}}}
	if err := applyMaterialChanges(c, 0, patch); err != nil {
		t.Fatal(err)
	}
	set, _ := modelMaterials(c, 0)
	if !bytes.Contains(set.edits, []byte("Rim")) {
		t.Fatal(string(set.edits))
	}
	fields, _ := materialFieldsForWrite(c)
	plugin := c.block("KKEx").data.at(editorMaterialID)
	plugin.items[0] = mpEditorValue(0)
	if err := applyMaterialChanges(c, 0, patch); err != nil || editorVersion(plugin.items[0]) != "0" {
		t.Fatal("failed to preserve v0", err)
	}
	plugin.items[0] = mpEditorValue(42)
	if err := applyMaterialChanges(c, 0, patch); err == nil {
		t.Fatal("unknown version overwritten")
	}
	plugin.items[0] = mpEditorValue(1)
	fields.set("MaterialFloatPropertyList", mpEditorValue([]byte{0xc1}))
	if err := applyMaterialChanges(c, 0, patch); err == nil {
		t.Fatal("corrupt list overwritten")
	}
}

func TestMEObjectAndMaterialRecords(t *testing.T) {
	card := &editorCard{}
	renderer := ModelMaterialChange{Kind: "renderer", Object: 2, Slot: 19, Name: "object (Instance)", Property: "0", Value: []float64{0}, Original: []float64{1}}
	changes := []ModelMaterialChange{
		renderer,
		{Kind: "renderer", Object: 2, Slot: 19, Name: "object", Property: "1", Value: []float64{2}, Original: []float64{1}},
		{Kind: "keyword", Object: 2, Slot: 19, Name: "paint", Property: "_OUTLINE_ON", Value: []float64{1}, Original: []float64{0}},
		{Kind: "copy", Object: 2, Slot: 19, Name: "paint", Target: "paint.MECopy1"},
		{Kind: "rename", Object: 2, Slot: 19, Renderer: "object", Name: "ribbon", Target: "trim"},
		{Kind: "float", Object: 2, Slot: 19, Name: "ribbon", Property: "_BumpScale", Value: []float64{.25}, Original: []float64{1}},
	}
	if err := applyMaterialChanges(card, 3, changes); err != nil {
		t.Fatal(err)
	}
	m, _ := modelMaterials(card, 3)
	var edits []modelEdit
	if err := json.Unmarshal(m.edits, &edits); err != nil || len(edits) != 8 {
		t.Fatal(err, string(m.edits))
	}
	for _, e := range edits {
		switch e.Kind {
		case "renderer":
			if e.Name != "object" || e.Property == "0" && e.Value != float64(0) {
				t.Fatal(e)
			}
		case "keyword":
			if e.Value != true || e.Property != "OUTLINE_ON" {
				t.Fatal(e)
			}
		case "rename":
			if e.Renderer != "object" || e.Value != "trim" {
				t.Fatal(e)
			}
		case "copy":
			if e.Value != "paint.MECopy1" {
				t.Fatal(e)
			}
		}
	}
	if other, _ := modelMaterials(card, 0); len(other.edits) != 0 {
		t.Fatal("changed other coordinate")
	}
	renderer.Value = []float64{1}
	renderer.Original = []float64{0}
	if err := applyMaterialChanges(card, 3, []ModelMaterialChange{renderer}); err != nil {
		t.Fatal(err)
	}
	fields, _ := materialFieldsForWrite(card)
	rows := editorUnwrap(fields.at("RendererPropertyList")).items
	if len(rows) != 2 || rows[0].at("Value").text() != "1" || rows[0].at("ValueOriginal").text() != "1" {
		t.Fatal("failed to restore renderer")
	}
	if _, ok := rows[0].at("Property").integer(); !ok {
		t.Fatal("renderer property must be an enum")
	}
	for _, bad := range []ModelMaterialChange{
		{Kind: "renderer", Object: 2, Name: "obj", Property: "5", Value: []float64{1}, Original: []float64{0}},
		{Kind: "renderer", Object: 2, Name: "obj", Property: "0", Value: []float64{2}, Original: []float64{0}},
		{Kind: "keyword", Object: 4, Name: "skin", Property: "bad name", Value: []float64{1}, Original: []float64{0}},
		{Kind: "rename", Object: 4, Name: "skin", Target: "test"},
		{Kind: "copy", Object: 4, Name: "skin", Target: "skin"},
	} {
		if applyMaterialChanges(&editorCard{}, 0, []ModelMaterialChange{bad}) == nil {
			t.Fatal(bad)
		}
	}
}
