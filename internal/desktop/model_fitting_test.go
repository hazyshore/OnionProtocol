package desktop

import (
	"bytes"
	"encoding/binary"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func fittingProbe(version string) []byte {
	b := binary.LittleEndian.AppendUint32(nil, 100)
	for _, v := range []string{"【KoiKatuClothes】", "0.0.0", strings.Repeat("服", 50)} {
		b = binary.AppendUvarint(b, uint64(len(v)))
		b = append(b, v...)
	}
	fields := mpEditorMap()
	fields.set("version", mpEditorValue(version))
	payload := fields.append(nil)
	b = binary.LittleEndian.AppendUint32(b, uint32(len(payload)+4))
	b = binary.LittleEndian.AppendUint32(b, uint32(len(payload)))
	return append(b, payload...)
}

func TestFittingEdition(t *testing.T) {
	dir := t.TempDir()
	wardrobe := filepath.Join(dir, "wardrobe")
	app := &App{repository: &modRepository{prefs: modPreferences{Paths: map[string]string{"kks_coordinate": wardrobe}}}}
	for _, tc := range []struct{ file, version, want string }{
		{"d.png", "0.0.1", "kk"}, {"d.png", "0.0.2", "kks"}, {"wardrobe/nested/d.png", "0.0.1", "kks"}, {"wardrobe2/d.png", "0.0.1", "kk"},
	} {
		if got := app.fittingEdition(filepath.Join(dir, tc.file), fittingProbe(tc.version)); got != tc.want {
			t.Errorf("%+v got %s", tc, got)
		}
	}
	for _, prefix := range [][]byte{nil, {1, 2, 3}, fittingProbe("0.0.2")[:50]} {
		if got := app.fittingEdition(filepath.Join(dir, "bad.png"), prefix); got != "kk" {
			t.Fatal(got)
		}
	}
}

func TestFittingCharacter(t *testing.T) {
	dir := t.TempDir()
	root := makeRepairGame(t, dir, "kk")
	app := &App{repository: &modRepository{profile: t.TempDir(), prefs: modPreferences{Paths: map[string]string{"kk_root": root}}}}
	file := filepath.Join(dir, "character.png")
	makeEditorFixture(t, file)
	if _, err := app.ModelFittingCharacter(file); err == nil {
		t.Fatal("accepted character as coordinate")
	}
	card, err := readEditorCard(file)
	if err != nil {
		t.Fatal(err)
	}
	outfit := filepath.Join(dir, "wardrobe.png")
	if err = os.WriteFile(outfit, append(bytes.Clone(card.preview), fittingProbe("0.0.2")...), 0600); err != nil {
		t.Fatal(err)
	}
	if path, e := app.ModelFittingCharacter(outfit); e != nil || path != "" {
		t.Fatal("missing preset should offer manual selection", path, e)
	}
	card.add("Coordinate", "0.0.0", &editorMP{kind: 'a'})
	data, err := card.build(nil)
	if err != nil {
		t.Fatal(err)
	}
	b := []byte("UnityFS\x00header\x12\x00\x00\x00ill_Default_Female\x00\x00")
	b = append(binary.LittleEndian.AppendUint32(b, uint32(len(data))), data...)
	if fittingPreset(b[:len(b)-1], "kk") != nil || fittingPreset(b, "kks") != nil || fittingPreset(data, "kk") != nil {
		t.Fatal("invalid preset accepted")
	}
	preset := filepath.Join(root, "abdata", "custom", "presets_f_00.unity3d")
	if err = os.MkdirAll(filepath.Dir(preset), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(preset, append(b, 1, 2, 3), 0600); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		path, err := app.ModelFittingCharacter(outfit)
		if err != nil || path == "" {
			t.Fatal("KK fallback failed", err)
		}
		got, err := os.ReadFile(path)
		if err != nil || !bytes.Equal(got, data) {
			t.Fatal("wrong preset data", err)
		}
		if i == 0 {
			if err = os.WriteFile(path, make([]byte, len(data)), 0600); err != nil {
				t.Fatal(err)
			}
		}
	}
}
