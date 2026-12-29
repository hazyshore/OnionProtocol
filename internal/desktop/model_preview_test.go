package desktop

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"testing"
)

func TestModelMetadataKeepsEnvelopeValidation(t *testing.T) {
	bulk := bytes.Repeat([]byte("A"), 65536)
	packet := []byte(`{"ok":true,"textures":[{"image":"iVBORw0KGgo` + string(bulk) + `"}],"geometryPacket":{"deflate":"` + string(bulk) + `"},"warnings":["a"]}`)
	reduced := modelMetadata(packet)
	if len(reduced) > 180 || !json.Valid(reduced) || !bytes.Contains(reduced, []byte(`"warnings":["a"]`)) {
		t.Fatal("metadata damaged")
	}
	for _, bad := range [][]byte{bytes.Replace(packet, bulk, append(bulk, 0), 1), bytes.Replace(packet, bulk, append(bulk, '\\', '?'), 1), packet[:len(packet)-1]} {
		if _, err := validateModelPacket(bad); err == nil {
			t.Fatal("accepted malformed packet")
		}
	}
}

func TestUnityHeaderPacketPreservesTextureAccess(t *testing.T) {
	raw := append([]byte("\x89PNG\r\n\x1a\n"), bytes.Repeat([]byte{55}, 8192)...)
	b64 := base64.StdEncoding.EncodeToString(raw)
	packet := []byte(`{"textures":[{"image":"` + b64 + `"},{"image":"tiny"},{"image":"` + b64 + `"}]}`)
	a := new(App)
	a.model.id = "test"
	a.model.packet = packet
	read := func(query string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		a.modelData(w, httptest.NewRequest("GET", "/model/data?id=test"+query, nil))
		return w
	}
	var reduced struct {
		Textures []struct {
			Image        string
			PacketOffset int
		}
	}
	if err := json.Unmarshal(read("&headers=1").Body.Bytes(), &reduced); err != nil {
		t.Fatal(err)
	}
	if len(reduced.Textures) != 3 || reduced.Textures[1].Image != "tiny" || !bytes.Equal(read("").Body.Bytes(), packet) {
		t.Fatal("incorrect packet projection")
	}
	for _, i := range []int{0, 2} {
		row := reduced.Textures[i]
		if row.Image != b64[:32] || !bytes.Equal(read("&asset=packetTexture&offset="+strconv.Itoa(row.PacketOffset)).Body.Bytes(), raw) {
			t.Fatal("texture changed")
		}
	}
	for _, offset := range []string{"-1", "5", "1000000000", "bad"} {
		if read("&asset=packetTexture&offset="+offset).Code != 404 {
			t.Fatal("unvalidated texture offset")
		}
	}
	a.model.id = "next"
	if read("&asset=packetTexture&offset="+strconv.Itoa(reduced.Textures[0].PacketOffset)).Code != 404 {
		t.Fatal("stale texture")
	}
}

func TestModelRejectsInvalidInput(t *testing.T) {
	path := filepath.Join(t.TempDir(), "incomplete.png")
	makeEditorFixture(t, path)
	card, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = modelCharacter(card, 0); err == nil {
		t.Fatal("incomplete card accepted")
	}
	a := new(App)
	a.model.session.helperDir = t.TempDir()
	if err = os.WriteFile(filepath.Join(a.modelRuntimeDir(), modelWorkerName), nil, 0600); err != nil {
		t.Fatal(err)
	}
	if a.ModelRuntimeReady() {
		t.Fatal("helper without protocol version was accepted")
	}
}

func TestModelSession(t *testing.T) {
	a := new(App)
	a.model.id = "current"
	a.model.packet = []byte("model")
	a.model.states = map[string]bool{"pose": true}
	for id, code := range map[string]int{"current": 200, "old": 404, "": 404} {
		w := httptest.NewRecorder()
		a.modelData(w, httptest.NewRequest("GET", "/model/data?id="+id, nil))
		if w.Code != code || code == 200 && w.Body.String() != "model" {
			t.Fatal(w)
		}
	}
	if _, err := a.ModelMotion("old", "pose"); err == nil {
		t.Fatal("accepted stale model")
	}
	if _, err := a.ModelMotion("current", "not-in-catalog"); err == nil {
		t.Fatal("accepted unknown motion")
	}
	a.ModelStop()
	if a.model.packet != nil || a.model.states != nil {
		t.Fatal("model was retained")
	}
}

func TestModelLocalPreview(t *testing.T) {
	path := os.Getenv("ONION_TEST_MODEL_CARD")
	if path == "" {
		t.Skip("set ONION_TEST_MODEL_CARD for local integration test")
	}
	cache, _ := os.UserCacheDir()
	profile := filepath.Join(cache, "OnionProtocol")
	a := &App{repository: newModRepository(filepath.Join(profile, "V3"), filepath.Join(profile, "cache"), legacyModConfig(profile))}
	defer a.ModelStop()
	if dir := os.Getenv("ONION_TEST_CHARACTER_CORE"); dir != "" {
		a.model.session.helperDir = dir
	}
	if os.Getenv("ONION_TEST_MODEL_KKS") == "1" {
		original, err := readEditorCard(path)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = original.convert("kks"); err != nil {
			t.Fatal(err)
		}
		data, err := original.build(nil)
		if err != nil {
			t.Fatal(err)
		}
		path = filepath.Join(t.TempDir(), "converted.png")
		if err = os.WriteFile(path, data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	info, err := a.ModelOpen(path, 0)
	if err != nil {
		t.Fatal(err)
	}
	t.Log(info.Game, info.Outfits, len(a.model.packet), len(a.model.states), info.Notes)
	if len(a.model.states) == 0 {
		t.Fatal("missing game motions")
	}

	state := "Stand_06_00"
	if !a.model.states[state] {
		t.Fatal("missing test pose")
	}
	result, err := a.ModelMotion(info.ID, state)
	if err != nil || !json.Valid([]byte(result)) {
		t.Fatal(state, err)
	}
	t.Log(state, len(result))

	if os.Getenv("ONION_TEST_MODEL_CHANGE") == "1" {
		next, err := a.ModelOpen(path, 1)
		if err != nil || next.ID == info.ID {
			t.Fatal("outfit change failed", err)
		}
		if _, err = a.ModelMotion(info.ID, state); err == nil {
			t.Fatal("previous model still active")
		}
	}
}

func TestModelListRow(t *testing.T) {
	raw := []byte("\xef\xbb\xbf101\r\n0\r\nfile.bytes\r\nID,Name,MainAB,MainData\r\n12,\"hair, short\",chara/short.unity3d,p_short\r\n")
	row := modelListRow(raw, 101, 12)
	if row["MainAB"] != "chara/short.unity3d" || row["MainData"] != "p_short" || row["Name"] != "hair, short" {
		t.Fatal(row)
	}
	if modelListRow(raw, 102, 12) != nil || modelListRow(raw, 101, 11) != nil {
		t.Fatal("unrelated item selected")
	}
}

func TestModelCompositePalette(t *testing.T) {
	colors := []any{"inner", "jacket", "trim", "bow"}
	fields := modelFields{"colorInfo": colors}
	for _, category := range []int{202, 212} {
		got := modelClothesColors(category, fields)
		if len(got) != 3 || got[0] != "bow" {
			t.Fatalf("category %d: %v", category, got)
		}
	}
	if modelClothesColors(211, fields)[0] != "inner" || colors[0] != "inner" {
		t.Fatal("modified parent palette")
	}
	if got := modelClothesColors(202, modelFields{"colorInfo": colors[:2]}); len(got) != 2 {
		t.Fatal(got)
	}
}

func TestModelEmblemTables(t *testing.T) {
	for _, tc := range []struct {
		game         string
		id           int
		bundle, name string
	}{
		{"kk", 9, "mt_emblem_00.unity3d", "emblem_08"},
		{"kk", 30, "mt_emblem_08.unity3d", "emblem_27"},
		{"kks", 30, "mt_emblem_00.unity3d", "emblem_27"},
		{"kks", 301, "mt_emblem_30.unity3d", "emblem_52"},
		{"kk", 301, "", ""}, {"kk", 0, "", ""},
	} {
		file, name := modelEmblem(tc.game, tc.id)
		if file != tc.bundle || name != tc.name {
			t.Fatal(tc, file, name)
		}
	}
}

func TestModelAssetIsolation(t *testing.T) {
	a := new(App)
	a.model.root = t.TempDir()
	a.model.id = "example"
	a.model.portrait = []byte("portrait")
	a.model.emblemBundle = "mt_emblem_00.unity3d"
	dir := filepath.Join(a.model.root, "abdata", "chara")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, a.model.emblemBundle), []byte("bundle"), 0600); err != nil {
		t.Fatal(err)
	}
	for asset, body := range map[string]string{"portrait": "portrait", "emblem": "bundle", "unknown": ""} {
		for _, id := range []string{"example", "expired"} {
			w := httptest.NewRecorder()
			a.modelData(w, httptest.NewRequest("GET", "/model/data?id="+id+"&asset="+asset, nil))
			if id != "example" || body == "" {
				if w.Code != 404 {
					t.Fatal(asset, id, w.Code)
				}
			} else if w.Code != 200 || w.Body.String() != body || w.Header().Get("Cache-Control") != "no-store" {
				t.Fatal(asset, id, w.Code)
			}
		}
	}
	a.ModelStop()
	if a.model.emblemBundle != "" || len(a.model.portrait) > 0 {
		t.Fatal("previous assets retained")
	}
}
