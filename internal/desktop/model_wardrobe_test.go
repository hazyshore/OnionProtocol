package desktop

import (
	"bytes"
	"encoding/binary"
	"image/color"
	"os"
	"path/filepath"
	"testing"
)

func TestPreviewOutfitIndex(t *testing.T) {
	for _, tc := range []struct {
		game                   string
		requested, saved, want int
	}{
		{"kk", -2, 5, 0}, {"kk", -2, 0, 0}, {"kks", -2, 3, 3},
		{"kk", -1, 5, 5}, {"kks", -1, 7, 7},
		{"kk", 4, 5, 4}, {"kks", 0, 3, 0},
	} {
		if got := previewOutfitIndex(tc.game, tc.requested, tc.saved); got != tc.want {
			t.Errorf("%+v got %d", tc, got)
		}
	}
}

func TestModelOutfitNames(t *testing.T) {
	names, fields, ex := mpEditorMap(), mpEditorMap(), mpEditorMap()
	names.set("1", mpEditorValue("放学后"))
	names.set("7", mpEditorValue("冬季外套"))
	fields.set("CoordinateNames", mpEditorValue(names.append(nil)))
	ex.set("com.deathweasel.bepinex.moreoutfits", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	card := &editorCard{game: "kk", blocks: []*editorBlock{{name: "KKEx", data: ex}}}
	got := modelOutfitNames(card, 9)
	if got[0] != "学生服（校内）" || got[1] != "放学后" || got[6] != "睡衣" || got[7] != "冬季外套" || got[8] != "扩展方案 9" {
		t.Fatal(got)
	}
	card.game = "kks"
	if s := modelOutfitNames(card, 4); s[0] != "便服" || s[3] != "浴衣" {
		t.Fatal(s)
	}
}

func TestWardrobeCoordinate(t *testing.T) {
	dir := t.TempDir()
	png := makeEditorPNG(t, 20, 28, color.RGBA{A: 255})
	data := binary.LittleEndian.AppendUint32(bytes.Clone(png), 100)
	for _, value := range []string{"【KoiKatuClothes】", "0.0.0"} {
		data = append(data, byte(len(value)))
		data = append(data, value...)
	}
	data = append(data, 0)
	span := func(b, contents []byte) []byte {
		return append(binary.LittleEndian.AppendUint32(b, uint32(len(contents))), contents...)
	}
	var payload []byte
	for _, n := range []int{9, 20} {
		group := mpEditorMap()
		list := &editorMP{kind: 'a'}
		for i := 0; i < n; i++ {
			part := mpEditorMap()
			part.set("id", mpEditorValue(i+1))
			if n == 20 {
				part.set("type", mpEditorValue(120))
			}
			list.items = append(list.items, part)
		}
		group.set("parts", list)
		payload = span(payload, group.append(nil))
	}
	data = span(data, payload)
	data = append(data, []byte("\x04KKEx\x03\x00\x00\x00")...)
	data = span(data, mpEditorMap().append(nil))
	suit, err := parseModelCoordinate(data, "kk")
	if err != nil {
		t.Fatal(err)
	}
	if len(editorCoordinateSegment(suit.parts, 0).at("parts").items) != 9 || len(editorCoordinateSegment(suit.parts, 1).at("parts").items) != 20 {
		t.Fatal("incorrect garment layout")
	}
	for _, bad := range [][]byte{png, data[:len(data)-1], data[:len(png)+16]} {
		if _, err = parseModelCoordinate(bad, "kk"); err == nil {
			t.Fatal("accepted truncated outfit")
		}
	}
	if err = os.Mkdir(filepath.Join(dir, "folder"), 0700); err != nil {
		t.Fatal(err)
	}
	for file, src := range map[string][]byte{"other.png": png, "folder/衣服.PNG": data} {
		if err = os.WriteFile(filepath.Join(dir, file), src, 0600); err != nil {
			t.Fatal(err)
		}
	}
	var app App
	list, err := app.ModelWardrobe("kk", dir)
	if err != nil || len(list.Cards) != 1 || list.Cards[0].Folder != "folder" || list.Cards[0].Name != "衣服" || list.Skipped != 1 {
		t.Fatal(list, err)
	}
}

func TestTryOnFailedLoadPreservesPreview(t *testing.T) {
	a := &App{repository: &modRepository{profile: t.TempDir()}}
	a.model.session.helperDir = t.TempDir()
	if err := os.WriteFile(filepath.Join(a.modelRuntimeDir(), "character-core.version"), []byte("1"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(a.modelRuntimeDir(), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(a.modelRuntimeDir(), modelWorkerName), nil, 0600); err != nil {
		t.Fatal(err)
	}
	a.model.id = "old"
	a.model.packet = []byte("previous")
	if _, err := a.ModelTryOn(filepath.Join(t.TempDir(), "missing.png"), 0, 1, "invalid"); err == nil {
		t.Fatal("expected error")
	}
	if a.model.id != "old" || string(a.model.packet) != "previous" {
		t.Fatal("lost previous viewer")
	}
	a.ModelStop()
}
