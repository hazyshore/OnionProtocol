package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"image"
	"image/png"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func ppcamFixture(t *testing.T, at int) *editorCard {
	t.Helper()
	mask := image.NewGray(image.Rect(0, 0, 4, 4))
	mask.Pix[5] = 255
	var encoded bytes.Buffer
	if err := png.Encode(&encoded, mask); err != nil {
		t.Fatal(err)
	}
	fields := mpEditorMap()
	row := &editorMP{kind: 'a', items: make([]*editorMP, 8)}
	row.items[at] = mpEditorValue(1)
	dict := mpEditorMap()
	dict.pairs = []editorMPPair{{mpEditorValue(1), mpEditorValue(encoded.Bytes())}}
	putGarmentTable(fields, "BodyMaskList", row)
	putGarmentTable(fields, "TextureDictionary", dict)
	return compatFixture(ppcamID, fields)
}

func TestPPCAMTopIsolation(t *testing.T) {
	src := ppcamFixture(t, 0)
	dst := &editorCard{game: "kk"}
	donor := []garmentSource{{src, map[int]bool{0: true}}}
	for _, i := range []int{0, 3} {
		if err := assembleTopMask(dst, i, donor); err != nil {
			t.Fatal(err)
		}
	}
	s := modelMaterialSet{}
	covers := map[string]string{}
	if !s.topBodyMask(dst, 3, nil, covers) || covers["BodyMask"] != ppcamTexture {
		t.Fatal(covers)
	}
	im, err := png.Decode(bytes.NewReader(s.textures[ppcamTexture].data))
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 16; i++ {
		red, _, _, _ := im.At(i%4, i/4).RGBA()
		if (red == 0) != (i == 5) {
			t.Fatal("wrong mask polarity or orientation", i)
		}
	}
	if s.topBodyMask(dst, 3, &modelCoordinate{card: src}, covers) {
		t.Fatal("overwrote existing mask")
	}
	if s.topBodyMask(dst, 2, nil, map[string]string{}) || s.topBodyMask(dst, 3, &modelCoordinate{card: ppcamFixture(t, 1)}, map[string]string{}) {
		t.Fatal("mask leaked between slots")
	}
	if err := assembleTopMask(dst, 3, nil); err != nil {
		t.Fatal(err)
	}
	if s.topBodyMask(dst, 3, nil, map[string]string{}) || !s.topBodyMask(dst, 0, nil, map[string]string{}) {
		t.Fatal("clearing one outfit changed another")
	}
	out := &editorCard{}
	if err := exportPPCAM(dst, 0, out); err != nil {
		t.Fatal(err)
	}
	original, _ := readPPCAM(src, -1)
	saved, err := readPPCAM(out, -1)
	if err != nil || !bytes.Equal(saved.top(), original.top()) {
		t.Fatal("authored PNG changed", err)
	}
	if s := ppcamVisibility([]byte("invalid")); s != nil {
		t.Fatal("bad mask")
	}
}

// Optional source-pipeline check. Uses the existing reader and temporary
// scene files only. No desktop window or Unity player is launched.
func TestLocalPPCAMTop(t *testing.T) {
	path, suit := os.Getenv("ONION_PPCAM_CARD"), os.Getenv("ONION_PPCAM_SUIT")
	if path == "" || suit == "" {
		t.Skip("requires a local KK card and a PPCAM top")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	home := filepath.Join(cache, "OnionProtocol")
	app := &App{repository: newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), legacyModConfig(home))}
	app.model.session.helperDir = os.Getenv("ONION_TEST_CHARACTER_CORE")
	defer app.ModelStop()
	info, err := app.ModelTryOn(path, 0, 1, suit)
	if err != nil {
		t.Fatal(err)
	}
	if info.Compatibility.Coverage["BodyMask"] != ppcamTexture {
		t.Fatal(info.Notes, info.Compatibility.Coverage)
	}
	dir := t.TempDir()
	if err = app.exportUnityData(info.ID, dir, "", 0, time.Now(), map[string]any{"coverage": true}); err != nil {
		t.Fatal(err)
	}
	script, err := filepath.Abs("../../tools/unity_preview/prepare.mjs")
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command("node", script, dir, "--live", "--hierarchy")
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatal(err, string(b))
	}
	data, err := os.ReadFile(filepath.Join(dir, "scene.json"))
	if err != nil {
		t.Fatal(err)
	}
	var scene struct {
		Materials []struct {
			Name             string
			Mask, GarmentBit int
			Channels         []float64
		}
		Textures []struct{ Offset, Size int }
		Rig      []struct{ Name string }
		Driven   []struct{ Index, Driver int }
		Meshes   []struct {
			Name                    string
			Count, UV, Skin, Weight int
			Bones                   []int
		}
	}
	if err = json.Unmarshal(data, &scene); err != nil {
		t.Fatal(err)
	}
	drivers := map[int]int{}
	for _, d := range scene.Driven {
		drivers[d.Index] = d.Driver
	}
	found := false
	for _, mat := range scene.Materials {
		if mat.Name != "cf_m_body" {
			continue
		}
		found = true
		if mat.Mask < 0 || mat.GarmentBit != 1 || mat.Channels[0] != 1 {
			t.Fatal(mat)
		}
		tex := scene.Textures[mat.Mask]
		payload, err := os.ReadFile(filepath.Join(dir, "scene.bin"))
		if err != nil || !bytes.Equal(payload[tex.Offset:tex.Offset+tex.Size], app.model.materials.textures[ppcamTexture].data) {
			t.Fatal("wrong Unity coverage map", err)
		}
		t.Log("Unity scene", mat.Name, "mask", mat.Mask, "garment bit", mat.GarmentBit, "channels", mat.Channels)
		visibility, err := png.Decode(bytes.NewReader(payload[tex.Offset : tex.Offset+tex.Size]))
		if err != nil {
			t.Fatal(err)
		}
		value := func(off int) float64 { return float64(math.Float32frombits(binary.LittleEndian.Uint32(payload[off:]))) }
		for _, mesh := range scene.Meshes {
			if mesh.Name != "o_body_a" || mesh.UV < 0 || mesh.Skin < 0 || mesh.Weight < 0 {
				continue
			}
			total, masked, other := 0, 0, 0
			for i := 0; i < mesh.Count; i++ {
				u, v := value(mesh.UV+8*i), value(mesh.UV+8*i+4)
				red, _, _, _ := visibility.At(int(u*float64(visibility.Bounds().Dx())), int((1-v)*float64(visibility.Bounds().Dy()))).RGBA()
				strongest, owner := 0.0, ""
				for k := 0; k < 4; k++ {
					off := 16*i + 4*k
					w := value(mesh.Weight + off)
					if w > strongest {
						strongest = w
						j := mesh.Bones[int(value(mesh.Skin+off))]
						if driver, ok := drivers[j]; ok {
							j = driver
						}
						if j < len(scene.Rig) {
							owner = scene.Rig[j].Name
						}
					}
				}
				if strings.Contains(owner, "_bust") || strings.Contains(owner, "_bnip") {
					total++
					if red < 32768 {
						masked++
					}
				} else if red < 32768 {
					other++
				}
			}
			t.Log("chest vertices covered", masked, "of", total, "adjacent vertices", other, "total vertices", mesh.Count)
			if total == 0 || masked == 0 {
				t.Fatal("upper-body mask does not reach the chest")
			}
		}
	}
	if !found {
		t.Fatal("no body surface")
	}
	c, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	budget := int64(editorMaxCardBytes)
	src, err := loadCoordinateSource(suit, c.game, &budget)
	if err != nil {
		t.Fatal(err)
	}
	before, _ := readPPCAM(src.card, -1)
	base, err := readSculpt(c, 0)
	if err != nil {
		t.Fatal(err)
	}
	id := garmentIDs(editorCoordinateSegment(src.parts, 0))[0]
	req := sculptRequest{token: c.token, draft: ModelSculptDraft{Garments: []ModelGarmentEdit{{Index: 0, Path: suit, Token: src.card.token, ID: id}}}}
	if err = req.apply(c, 0); err != nil {
		t.Fatal(err)
	}
	dest := filepath.Join(dir, "assembled.png")
	if _, err = editorCommit(c, nil, dest, false, nil); err != nil {
		t.Fatal(err)
	}
	assembled, err := readEditorCard(dest)
	if err != nil {
		t.Fatal(err)
	}
	r, err := readSculpt(assembled, 0)
	if err != nil || !bytes.Equal(base.custom[1].raw, r.custom[1].raw) {
		t.Fatal("body changed", err)
	}
	exported, err := coordinatePNG(assembled, 0, "test", c.preview)
	if err != nil {
		t.Fatal(err)
	}
	reloaded, err := parseModelCoordinate(exported, c.game)
	if err != nil {
		t.Fatal(err)
	}
	after, err := readPPCAM(reloaded.card, -1)
	if err != nil || len(before.top()) == 0 || !bytes.Equal(before.top(), after.top()) {
		t.Fatal("lost PPCAM mask", err)
	}
	t.Log("preserved body data and original mask", len(after.top()))
}
