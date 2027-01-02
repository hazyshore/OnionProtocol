package desktop

import (
	"bytes"
	"image/color"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLocalMEPreviewAndEmbed(t *testing.T) {
	for _, game := range []string{"kk", "kks"} {
		t.Run(game, func(t *testing.T) {
			root := t.TempDir()
			write := func(path string, b []byte) {
				t.Helper()
				if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, b, 0600); err != nil {
					t.Fatal(err)
				}
			}
			path := filepath.Join(root, "in.png")
			_, base := makeEditorFixture(t, path)
			card, err := readEditorCard(path)
			if err != nil {
				t.Fatal(err)
			}
			if game == "kks" {
				card.header = "【KoiKatuCharaSun】"
			}
			fields, err := materialFieldsForWrite(card)
			if err != nil {
				t.Fatal(err)
			}
			card.block("KKEx").data.at(editorMaterialID).items[0] = mpEditorValue(2)
			const hair = "00000000000000AB"
			const coat = "9876543210ABCDEF"
			dict := mpEditorMap()
			dict.pairs = []editorMPPair{{mpEditorValue(3), mpEditorValue(strings.ToLower(hair))}, {mpEditorValue(30), mpEditorValue(coat)}}
			putGarmentTable(fields, localMEKey, dict)
			rows := &editorMP{kind: 'a'}
			for i, id := range []int{3, 30} {
				row := mpEditorMap()
				for k, v := range map[string]any{"TexID": id, "ObjectType": 2, "Slot": 4, "MaterialName": "hair", "Property": "MainTex", "CoordinateIndex": i} {
					row.set(k, mpEditorValue(v))
				}
				rows.items = append(rows.items, row)
			}
			putGarmentTable(fields, "MaterialTexturePropertyList", rows)
			original, err := card.build(nil)
			if err != nil {
				t.Fatal(err)
			}
			write(path, original)
			card, err = readEditorCard(path)
			if err != nil || card.game != game {
				t.Fatal(err)
			}
			dir := filepath.Join(root, "UserData", "MaterialEditor", "_LocalTextures")
			if game == "kks" {
				dir = filepath.Join(t.TempDir(), "自定义 ME")
				write(filepath.Join(root, "BepInEx", "config", editorMaterialID+".cfg"), []byte("\ufeff[Textures]\r\nLocal Texture Path Override = \""+dir+"\"\r\n"))
			}
			transparent := makeEditorPNG(t, 5, 7, color.RGBA{})
			write(filepath.Join(dir, "ME_LocalTex_"+hair+".png"), append(bytes.Clone(transparent), 42))
			lib := &localME{root: root}
			set, notes := selectModelMaterials(card, 0, 0, nil, lib)
			if !bytes.Equal(set.textures["3"].data, transparent) || len(notes) != 0 || len(set.textures) != 1 {
				t.Fatal(notes, set.textures)
			}
			if lib.report == nil || lib.report.Directory != dir || lib.report.Total != 2 || len(lib.report.Missing) != 1 || lib.report.Missing[0].File != "ME_LocalTex_"+coat+".*" || lib.report.Missing[0].Material != "hair · MainTex" {
				t.Fatal(lib.report)
			}
			if len(editorUnwrap(previewPlugin(card, editorMaterialID).at("TextureDictionary")).pairs) != 1 {
				t.Fatal("preview mutated the card")
			}
			app := &App{}
			app.model.id, app.model.sourcePath, app.model.sourceToken, app.model.root = "active", path, card.token, root
			output := filepath.Join(root, "out.png")
			if _, err = app.ModelEmbedLocalTextures("active", output); err == nil || !strings.Contains(err.Error(), coat) {
				t.Fatal("missing texture in other outfit", err)
			}
			if _, err = os.Stat(output); !os.IsNotExist(err) {
				t.Fatal("incomplete output", err)
			}
			write(filepath.Join(dir, "ME_LocalTex_"+coat+".png"), base)
			if _, err = app.ModelEmbedLocalTextures("old", output); err == nil {
				t.Fatal("stale preview")
			}
			if _, err = app.ModelEmbedLocalTextures("active", path); err == nil {
				t.Fatal("overwriting original")
			}
			res, err := app.ModelEmbedLocalTextures("active", output)
			if err != nil || !res.Verified {
				t.Fatal(res, err)
			}
			if b, err := os.ReadFile(path); err != nil || !bytes.Equal(original, b) {
				t.Fatal("source modified", err)
			}
			if _, err = app.ModelEmbedLocalTextures("active", output); err == nil {
				t.Fatal("overwriting existing output")
			}
			saved, err := readEditorCard(output)
			if err != nil || saved.game != game {
				t.Fatal(err)
			}
			v, f := editorPluginData(saved.block("KKEx").data.at(editorMaterialID))
			if editorVersion(v) != "2" || f.at(localMEKey) != nil || !bytes.Equal(f.at("MaterialTexturePropertyList").binary(), rows.append(nil)) {
				t.Fatal("metadata changed")
			}
			if !bytes.Equal(editorUnwrap(f.at("TextureDictionary")).at("17").binary(), base) {
				t.Fatal("lost embedded texture")
			}
			for i, want := range [][]byte{transparent, base} {
				set, notes = modelMaterials(saved, i)
				if len(notes) != 0 || !bytes.Equal(set.textures[[]string{"3", "30"}[i]].data, want) {
					t.Fatal("offline", i, notes)
				}
			}
		})
	}
}

func TestLocalMEInvalidSources(t *testing.T) {
	root := t.TempDir()
	cfg := filepath.Join(root, "BepInEx", "config", editorMaterialID+".cfg")
	if err := os.MkdirAll(filepath.Dir(cfg), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(cfg, []byte("[Textures]\nLocal Texture Path Override = custom\n"), 0600); err != nil {
		t.Fatal(err)
	}
	folder := localMEFolder(root)
	if folder != filepath.Join(root, "custom") {
		t.Fatal(folder)
	}
	if err := os.MkdirAll(folder, 0700); err != nil {
		t.Fatal(err)
	}
	hash := "1234567890ABCDEF"
	raw := makeEditorPNG(t, 2, 2, color.RGBA{A: 255})
	path := filepath.Join(folder, "ME_LocalTex_"+hash)
	for _, tt := range []struct {
		name, key string
		data      []byte
	}{
		{"path", "../1234567890ABC", raw}, {"truncated", hash, raw[:30]}, {"ambiguous", hash, raw},
	} {
		t.Run(tt.name, func(t *testing.T) {
			if err := os.WriteFile(path+".png", tt.data, 0600); err != nil {
				t.Fatal(err)
			}
			if tt.name == "ambiguous" {
				if err := os.WriteFile(path+".jpg", raw, 0600); err != nil {
					t.Fatal(err)
				}
			}
			fields := mpEditorMap()
			d := mpEditorMap()
			d.pairs = append(d.pairs, editorMPPair{mpEditorValue(4), mpEditorValue(tt.key)})
			putGarmentTable(fields, localMEKey, d)
			lib := &localME{root: root}
			got, err := lib.resolve(fields, nil, map[string]bool{"4": true}, false)
			if err != nil || len(got.pairs) != 0 || len(lib.report.Missing) != 1 {
				t.Fatal("invalid texture accepted", err, lib.report)
			}
		})
	}
}

func TestLocalMETextureWritesAndTransfers(t *testing.T) {
	root := t.TempDir()
	dir := localMEFolder(root)
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	makeCard := func(hash string) *editorCard {
		c := &editorCard{meRoot: root}
		f, err := materialFieldsForWrite(c)
		if err != nil {
			t.Fatal(err)
		}
		dict := mpEditorMap()
		dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(7), mpEditorValue(hash)})
		putGarmentTable(f, localMEKey, dict)
		row := mpEditorMap()
		for k, v := range map[string]any{"ObjectType": 2, "CoordinateIndex": 0, "Slot": 3, "MaterialName": "hair", "TexID": 7, "Property": "MainTex"} {
			row.set(k, mpEditorValue(v))
		}
		putGarmentTable(f, "MaterialTexturePropertyList", &editorMP{kind: 'a', items: []*editorMP{row}})
		return c
	}
	const first = "0000000000000011"
	const second = "0000000000000022"
	a := makeEditorPNG(t, 2, 2, color.RGBA{A: 255})
	b := makeEditorPNG(t, 2, 2, color.RGBA{R: 100, A: 128})
	change := []ModelMaterialChange{{Kind: "texture", Object: 2, Slot: 5, Name: "hat", Property: "MainTex", PNG: b}}
	if err := applyMaterialChanges(makeCard(first), 0, change); err == nil {
		t.Fatal("missing external texture silently shadowed")
	}
	for k, v := range map[string][]byte{first: a, second: b} {
		if err := os.WriteFile(filepath.Join(dir, "ME_LocalTex_"+k+".png"), v, 0600); err != nil {
			t.Fatal(err)
		}
	}
	check := func(c *editorCard) {
		t.Helper()
		f := previewPlugin(c, editorMaterialID)
		set, notes := modelMaterials(c, 0)
		if f.at(localMEKey) != nil || len(notes) != 0 || !bytes.Equal(set.textures["7"].data, a) || !bytes.Equal(set.textures["8"].data, b) {
			t.Fatal("overlapping or inaccessible texture IDs", notes)
		}
	}
	c := makeCard(first)
	if err := applyMaterialChanges(c, 0, change); err != nil {
		t.Fatal(err)
	}
	check(c)
	c = makeCard(first)
	donor := makeCard(second)
	lib := &localME{root: root}
	body, _ := selectModelMaterials(c, 0, 1, map[int]int{3: 4}, lib)
	suit, _ := selectModelMaterials(donor, 0, 2, nil, lib)
	if !bytes.Equal(body.textures["7"].data, a) || !bytes.Equal(suit.textures["suit-7"].data, b) {
		t.Fatal("trial IDs leaked")
	}
	if err := transferMaterials(c, 0, nil, []materialTransfer{{donor, 0, map[partKey][]int{{2, 3}: {5}}}}); err != nil {
		t.Fatal(err)
	}
	check(c)
}
