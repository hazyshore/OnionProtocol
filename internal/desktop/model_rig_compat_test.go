package desktop

import (
	"archive/zip"
	"bytes"
	"image"
	"image/color"
	"image/png"
	"path/filepath"
	"strings"
	"testing"
)

func TestFullBraMask(t *testing.T) {
	img := image.NewNRGBA(image.Rect(0, 0, 8, 8))
	for i := 0; i < len(img.Pix); i += 4 {
		img.Pix[i+1], img.Pix[i+3] = 255, 255
	}
	check := func(want bool) {
		var b bytes.Buffer
		if err := png.Encode(&b, img); err != nil {
			t.Fatal(err)
		}
		if fullBraMask(b.Bytes()) != want {
			t.Fatalf("unexpected mask coverage, wanted %v", want)
		}
	}
	check(true)
	img.SetNRGBA(7, 7, color.NRGBA{R: 255, A: 255})
	check(false)
	img.SetNRGBA(7, 7, color.NRGBA{})
	check(false)
}

func TestOutfitMaskOwners(t *testing.T) {
	row := map[string]string{"MainTex": "fabric", "ColorMaskTex": "dye"}
	for _, kind := range previewMaskNames {
		row["Over"+kind] = "mask"
		row["Over"+kind+"AB"] = "bundle"
	}
	cases := []struct {
		role        string
		index       int
		body, inner bool
	}{
		{"clothesPart", 2, false, false}, // decoration before the shirt
		{"clothesPart", 1, false, true},
		{"clothesPart", 0, true, false},
		{"clothes", 0, true, false},
		{"clothes", 2, false, false},
	}
	var pieces []modelFields
	for _, c := range cases {
		pieces = append(pieces, modelFields{"role": c.role, "index": c.index, "runtimeTextures": row})
	}
	got := scopeOutfitMasks(modelFields{"pieces": pieces})["pieces"].([]modelFields)
	for i, c := range cases {
		fields := got[i]["runtimeTextures"].(map[string]string)
		for _, kind := range previewMaskNames {
			want := c.body
			if kind == "InnerMask" {
				want = c.inner
			}
			if (fields["Over"+kind] != "") != want || (fields["Over"+kind+"AB"] != "") != want {
				t.Errorf("%s %d %s: %v", c.role, c.index, kind, fields)
			}
		}
		if fields["MainTex"] != "fabric" || fields["ColorMaskTex"] != "dye" || len(pieces[i]["runtimeTextures"].(map[string]string)) != 8 {
			t.Fatal("changed an unrelated texture or shared source row", fields)
		}
	}
}

func TestRigLegacyAndCoordinateModifiers(t *testing.T) {
	arr := func(items ...*editorMP) *editorMP { return &editorMP{kind: 'a', items: items} }
	vec := func(n float32) *editorMP { return arr(mpEditorValue(n), mpEditorValue(n), mpEditorValue(n)) }
	values := func(n float32) *editorMP { return arr(vec(1), mpEditorValue(n), vec(0), vec(0)) }
	fixture := func(version int, blob any) *editorCard {
		f := mpEditorMap()
		f.set("boneData", mpEditorValue(blob))
		root := mpEditorMap()
		root.set("KKABMPlugin.ABMData", arr(mpEditorValue(version), f))
		return &editorCard{game: "kk", blocks: []*editorBlock{{name: "KKEx", data: root}}}
	}
	data := arr(
		arr(mpEditorValue("head"), arr(values(1.25))),
		arr(mpEditorValue("arm"), arr(values(.5)), mpEditorValue(0)),
		arr(mpEditorValue("leg"), arr(values(.75), values(1.5)), mpEditorValue(1)),
		arr(mpEditorValue("head"), arr(values(2)), mpEditorValue(10)),
		arr(mpEditorValue("bad"), arr(values(2)), mpEditorValue(-1)),
	)
	c := fixture(2, data.append(nil))
	rows, err := modelBoneModifiers(c, 1)
	if err != nil || len(rows) != 4 || rows[3]["location"] != 10 || rows[3]["length"] != 2.0 || rows[0]["length"] != 1.25 || rows[1]["location"] != 1 || rows[2]["length"] != 1.5 {
		t.Fatal(rows, err)
	}
	dict := mpEditorMap()
	dict.set("arm", values(.25))
	rows, err = modelWearingBones(c, 1, &modelCoordinate{card: fixture(2, dict.append(nil))})
	if err != nil || len(rows) != 2 || rows[1]["length"] != .25 {
		t.Fatal(rows, err)
	}
	extra := arr(arr(mpEditorValue("neck"), arr(values(.75)), mpEditorValue(1)))
	rows, err = modelWearingBones(c, 1, &modelCoordinate{card: fixture(3, extra.append(nil))})
	if err != nil || len(rows) != 3 || rows[2]["bone"] != "neck" {
		t.Fatal(rows, err)
	}
	other := arr(arr(mpEditorValue("head"), arr(values(1.75)), mpEditorValue(37)))
	rows, err = modelWearingBones(c, 1, &modelCoordinate{card: fixture(3, other.append(nil))})
	if err != nil || len(rows) != 3 || rows[0]["length"] != 1.25 || rows[2]["location"] != 37 || rows[2]["length"] != 1.75 {
		t.Fatal("accessory replaced body bone", rows, err)
	}
	rows, err = modelBoneModifiers(fixture(1, "1,foo__0,0,1,1,1,1.25 1,foo__1,0,2,1,1,1.5 1,bar,0,NaN,1,1"), 1)
	if err != nil || len(rows) != 1 || rows[0]["bone"] != "foo" || rows[0]["length"] != 1.5 {
		t.Fatal(rows, err)
	}
}

func TestOutfitMaskScope(t *testing.T) {
	_, png := makeEditorFixture(t, filepath.Join(t.TempDir(), "fixture.png"))
	table := mpEditorMap()
	table.set("BodyMask", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(png), mpEditorValue(false)}})
	table.set("BraMask", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue([]byte("not a png"))}})
	sets := mpEditorMap()
	sets.set("4", table)
	fields := mpEditorMap()
	fields.set("Overlays", mpEditorValue(sets.append(nil)))
	card := compatFixture("KCOX", fields)
	var set modelMaterialSet
	if len(set.outfitMasks(outfitOverlayTable(card, 0, nil))) != 0 {
		t.Fatal("leaked into other outfit")
	}
	got := set.outfitMasks(outfitOverlayTable(card, 4, nil))
	if len(got) != 1 || got["BodyMask"] != "coverage-BodyMask" {
		t.Fatal(got)
	}
	foreign := mpEditorMap()
	foreign.set("Overlays", mpEditorValue(table.append(nil)))
	if len(set.outfitMasks(outfitOverlayTable(card, 0, &modelCoordinate{card: compatFixture("KCOX", foreign)}))) != 1 {
		t.Fatal("coordinate mask missing")
	}
}

func TestGarmentLayerSlots(t *testing.T) {
	_, png := makeEditorFixture(t, filepath.Join(t.TempDir(), "fixture.png"))
	table := mpEditorMap()
	row := &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(png), mpEditorValue(true), mpEditorValue(1)}}
	for _, k := range []string{"ct_clothesTop", "ct_top_parts_C", "Colormask_ct_bra", "BodyMask"} {
		table.set(k, row)
	}
	table.set("ct_gloves", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue([]byte("invalid"))}})
	var set modelMaterialSet
	got := set.garmentLayers(table)
	if len(got) != 2 || !got["clothes/0"].Linear || !got["clothesPart/2"].Override || len(set.textures) != 2 {
		t.Fatal(got)
	}
	table.set("ct_gloves", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(nil), mpEditorValue(true)}})
	table.set("ct_bra", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(nil), mpEditorValue(false)}})
	table.set("ct_shorts", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue([]byte("invalid")), mpEditorValue(true)}})
	got = set.garmentLayers(table)
	if len(got) != 3 || got["clothes/4"] != (outfitLayer{Override: true}) || len(set.textures) != 2 {
		t.Fatal(got)
	}
}

func TestGarmentBodyMaskManifest(t *testing.T) {
	const row = `<mask><category>110</category><id>91</id><abPath>Chara/Mask.unity3d</abPath><abBodyMaskName>Ring_mab</abBodyMaskName></mask>`
	archive := func(xml string) *zip.Reader {
		t.Helper()
		var buf bytes.Buffer
		w := zip.NewWriter(&buf)
		out, err := w.Create("manifest.xml")
		if err != nil {
			t.Fatal(err)
		}
		if _, err = out.Write([]byte("<manifest><ChaAlphaMask>" + xml + "</ChaAlphaMask></manifest>")); err != nil {
			t.Fatal(err)
		}
		if err = w.Close(); err != nil {
			t.Fatal(err)
		}
		z, err := zip.NewReader(bytes.NewReader(buf.Bytes()), int64(buf.Len()))
		if err != nil {
			t.Fatal(err)
		}
		return z
	}
	z := archive(row)
	if m := garmentBodyMaskFor(z, 110, 91); m == nil || m.Asset != "Ring_mab" || m.Bundle != "abdata/chara/mask.unity3d" {
		t.Fatal(m)
	}
	if garmentBodyMaskFor(z, 111, 91) != nil || garmentBodyMaskFor(z, 110, 92) != nil {
		t.Fatal("wrong category or slot")
	}
	for _, bad := range []string{row + row, strings.Replace(row, "Chara/", "../", 1), strings.Replace(row, "Ring_mab", "../Ring_mab", 1), row[:12]} {
		if garmentBodyMaskFor(archive(bad), 110, 91) != nil {
			t.Fatal(bad)
		}
	}
}
