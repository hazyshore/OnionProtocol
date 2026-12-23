package desktop

import (
	"math"
	"testing"
)

func TestPreviewGazePair(t *testing.T) {
	face := modelFields{"pupilX": .6, "pupilY": .34, "pupilWidth": .75, "pupilHeight": .9, "hlUpY": .25, "hlDownY": .7}
	meshes := make([]accessoryMesh, 2)
	rows := make([]previewEyeController, 2)
	for i, side := range []string{"L", "R"} {
		m := &meshes[i]
		m.PreviewPart.Role = "head"
		m.Name = "cf_Ohitomi_" + side + "02"
		m.RendererSource.File = "same"
		m.RendererSource.PathID = side
		rows[i] = previewEyeController{File: "same", Renderer: side, Side: i, Power: .001, Textures: map[string]bool{"_MainTex": false}}
	}
	pair := bindPreviewEyes(rows, meshes, face)
	if len(pair) != 2 || math.Abs(pair[0].Offset[0]+.28) > 1e-6 || pair[1].Offset[0] != -pair[0].Offset[0] || math.Abs(pair[1].Scale[0]-.3) > 1e-6 || math.Abs(pair[0].Highlight[0]-.05) > 1e-6 {
		t.Fatal(pair)
	}
	if bindPreviewEyes(append(rows, rows[1]), meshes, face) != nil {
		t.Fatal("duplicate controller")
	}
	meshes[1].RendererSource.File = "other"
	if bindPreviewEyes(rows, meshes, face) != nil {
		t.Fatal("cross-file pair")
	}
}
