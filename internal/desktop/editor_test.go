package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func makeEditorPNG(t *testing.T, width, height int, fill color.RGBA) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, width, height))
	for y := 0; y < height; y++ {
		for x := 0; x < width; x++ {
			img.SetRGBA(x, y, fill)
		}
	}
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func makeEditorFixture(t *testing.T, path string) ([]byte, []byte) {
	t.Helper()
	preview := makeEditorPNG(t, 20, 28, color.RGBA{100, 120, 140, 255})
	texture := makeEditorPNG(t, 4, 3, color.RGBA{255, 0, 0, 255})
	index := mpEditorMap()
	index.set("lstInfo", &editorMP{kind: 'a'})
	c := &editorCard{preview: preview, face: preview, product: 320, header: "【KoiKatuChara】", version: "0.0.5", game: "kk", index: index, tail: []byte("test tail")}
	param := mpEditorMap()
	for key, value := range map[string]any{"version": "0.0.5", "familyName": "林", "firstname": "初", "nickname": "示例", "personality": 0, "bloodType": 1, "birthMonth": 6, "birthDay": 8, "comment": "原备注", "opaque": []byte{0, 92, 255}} {
		param.set(key, mpEditorValue(value))
	}
	answers := mpEditorMap()
	answers.set("animal", mpEditorValue(false))
	param.set("awnser", answers)
	attrs := mpEditorMap()
	attrs.set("friendly", mpEditorValue(true))
	param.set("attribute", attrs)
	c.add("Parameter", "0.0.5", param)

	face := mpEditorMap()
	face.set("version", mpEditorValue("0.0.0"))
	face.set("headId", mpEditorValue(1))
	face.set("shapeValueFace", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), mpEditorValue(2)}})
	faceRaw := face.append(nil)
	custom := binary.LittleEndian.AppendUint32(nil, uint32(len(faceRaw)))
	custom = append(custom, faceRaw...)
	c.blocks = append(c.blocks, &editorBlock{name: "Custom", version: "0.0.0", index: mpEditorMap(), raw: custom})
	c.blocks[1].index.set("name", mpEditorValue("Custom"))
	c.blocks[1].index.set("version", mpEditorValue("0.0.0"))

	kkex := mpEditorMap()
	tex := mpEditorMap()
	tex.pairs = append(tex.pairs, editorMPPair{mpEditorValue(17), mpEditorValue(texture)})
	material := mpEditorMap()
	material.set("TextureDictionary", mpEditorValue(tex.append(nil)))
	usage := mpEditorMap()
	usage.set("TexID", mpEditorValue(17))
	usage.set("MaterialName", mpEditorValue("Hair"))
	usage.set("Property", mpEditorValue("NormalMap"))
	list := &editorMP{kind: 'a', items: []*editorMP{usage}}
	material.set("MaterialTexturePropertyList", mpEditorValue(list.append(nil)))
	kkex.set(editorMaterialID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), material}})
	ksox := mpEditorMap()
	ksox.set("FaceOver", mpEditorValue(makeEditorPNG(t, 3, 3, color.RGBA{10, 40, 220, 255})))
	kkex.set("KSOX", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), ksox}})
	kkex.set("plugin.unrelated", mpEditorValue([]byte("opaque plugin data")))
	c.add("KKEx", "3", kkex)
	data, err := c.build(nil)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
	return data, texture
}

func TestEditorReadsPartialCardWithoutAllowingWrites(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "truncated.png")
	data, _ := makeEditorFixture(t, path)
	data = data[:len(data)-len("test tail")-1]
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	app := &App{}
	view, err := app.EditorRead(path)
	if err != nil {
		t.Fatal(err)
	}
	if view.ReadOnlyReason != errEditorTruncated.Error() || view.Title != "林 初" || view.ReadableKKEx || !strings.Contains(view.Report, view.ReadOnlyReason) {
		t.Fatalf("partial view: title=%q reason=%q readable KKEx=%t", view.Title, view.ReadOnlyReason, view.ReadableKKEx)
	}
	if _, err := app.EditorInspect(path, view.Token, "json", ""); err != nil {
		t.Fatal(err)
	}
	request := EditorWriteRequest{Path: path, Token: view.Token}
	target := filepath.Join(dir, "new.png")
	if _, err = app.EditorPreviewDiff(request); !errors.Is(err, errEditorTruncated) {
		t.Fatalf("diff: %v", err)
	}
	if _, err = app.EditorSave(request, target, false); !errors.Is(err, errEditorTruncated) {
		t.Fatalf("save: %v", err)
	}
	if _, err = app.EditorSave(request, "", true); !errors.Is(err, errEditorTruncated) {
		t.Fatalf("overwrite: %v", err)
	}
	if _, err = app.EditorConvert(path, view.Token, "kks"); !errors.Is(err, errEditorTruncated) {
		t.Fatalf("convert: %v", err)
	}
	if got, err := os.ReadFile(path); err != nil || !bytes.Equal(got, data) {
		t.Fatal("the truncated source changed")
	}
	if files, err := os.ReadDir(dir); err != nil || len(files) != 1 {
		t.Fatalf("blocked operations produced output: %v, %v", files, err)
	}
}

func TestEditorPreservesLargeHeadIDAndExposesSunshineCharacteristics(t *testing.T) {
	const headID = 10000120
	face := mpEditorMap()
	face.set("headId", mpEditorValue(headID))
	faceRaw := face.append(nil)
	custom := binary.LittleEndian.AppendUint32(nil, uint32(len(faceRaw)))
	custom = append(custom, faceRaw...)
	param := mpEditorMap()
	attrs := mpEditorMap()
	attrs.set("info", mpEditorValue(true))
	param.set("attribute", attrs)
	c := editorCard{header: "【KoiKatuCharaSun】", game: "kks", blocks: []*editorBlock{
		{name: "Custom", raw: custom}, {name: "Parameter", data: param},
	}}
	details, faceText := c.details()
	if c.detailValues().Head != headID || !strings.Contains(details, "10000120") || !strings.Contains(faceText, "Head ID：10000120") {
		t.Fatalf("head ID changed in the editor: %s / %s", details, faceText)
	}
	if !c.fields().Attributes["info"] {
		t.Fatal("the existing Sunshine characteristic is missing")
	}
	changes, err := c.edit(EditorFields{Attributes: map[string]bool{"info": false, "lonely": true}})
	if err != nil || len(changes) != 1 || attrs.at("info").truth() || attrs.at("lonely") != nil {
		t.Fatalf("characteristic changes = %+v, %v", changes, err)
	}
}

func TestEditorReadsLargeBinaryWithoutRaisingSharedLimit(t *testing.T) {
	const size = cardMPMaxBlob + 1
	raw := make([]byte, size+5)
	raw[0] = 0xc6
	binary.BigEndian.PutUint32(raw[1:5], size)
	shared := cardMPDecoder{b: raw}
	if _, err := shared.value(0); err == nil {
		t.Fatal("the shared decoder accepted data beyond its limit")
	}
	value, err := decodeEditorMP(raw)
	if err != nil {
		t.Fatal(err)
	}
	blob := value.binary()
	if len(blob) != size || &blob[0] != &raw[5] {
		t.Fatal("the editor did not keep the bounded original bytes")
	}
}

func TestEditorReadWriteAndBackup(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "角色.png")
	data, _ := makeEditorFixture(t, file)
	app := &App{}
	view, err := app.EditorRead(file)
	if err != nil || view.Title != "林 初" || view.Fields.Answers["animal"] || len(view.Plugins) != 3 || !strings.Contains(view.Face, "shapeValueFace 数量：2") {
		t.Fatalf("view=%+v, err=%v", view, err)
	}
	if len(view.Blocks) != 3 || !slices.ContainsFunc(view.Blocks, func(block EditorBlockOverview) bool {
		return block.Name == "KKEx" && block.Version == "3" && block.RawSize > 0 && block.ItemCount == len(view.Plugins)
	}) {
		t.Fatalf("block overview = %+v", view.Blocks)
	}
	name := "悠"
	request := EditorWriteRequest{Path: file, Token: view.Token, Fields: EditorFields{Firstname: &name, Answers: map[string]bool{"animal": true, "unknown": true}}}
	diff, err := app.EditorPreviewDiff(request)
	if err != nil || len(diff) != 2 {
		t.Fatalf("diff = %+v, %v", diff, err)
	}
	target := filepath.Join(dir, "另存.png")
	result, err := app.EditorSave(request, target, false)
	if err != nil || !result.Verified || result.Backup != "" {
		t.Fatalf("save = %+v, %v", result, err)
	}
	copy, err := app.EditorRead(target)
	if err != nil || copy.Title != "林 悠" || !copy.Fields.Answers["animal"] || len(copy.Fields.Answers) != 1 {
		t.Fatalf("saved view=%+v, %v", copy, err)
	}
	if original, err := os.ReadFile(file); err != nil || !bytes.Equal(original, data) {
		t.Fatal("saving a new card changed the original")
	}
	output, err := app.EditorSave(request, "", true)
	if err != nil || output.Backup == "" || !output.Verified {
		t.Fatalf("overwrite = %+v, %v", output, err)
	}
	if backup, err := os.ReadFile(output.Backup); err != nil || !bytes.Equal(backup, data) {
		t.Fatal("backup differs from the original")
	}
	if _, err = app.EditorSave(request, "", true); err == nil {
		t.Fatal("accepted stale token")
	}
	before, err := readEditorCard(file)
	if err != nil {
		t.Fatal(err)
	}
	image := makeEditorPNG(t, 16, 22, color.RGBA{20, 80, 240, 255})
	if _, err = app.EditorSave(EditorWriteRequest{Path: file, Token: before.token, Preview: image}, "", true); err != nil {
		t.Fatal(err)
	}
	after, err := readEditorCard(file)
	if err != nil || after.width != 16 || after.height != 22 {
		t.Fatalf("preview = %+v / %v", after, err)
	}
	for _, block := range before.blocks {
		other := after.block(block.name)
		if other == nil || !bytes.Equal(other.raw, block.raw) {
			t.Fatalf("replacing preview altered %s", block.name)
		}
	}
	if !bytes.Equal(after.tail, before.tail) || !bytes.Equal(after.face, before.face) || !bytes.Equal(after.indexRaw, before.indexRaw) {
		t.Fatal("preview replacement changed non-PNG data")
	}
}

func TestEditorConversionAndTextureOperations(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "source.png")
	_, oldTexture := makeEditorFixture(t, file)
	app := &App{}
	view, err := app.EditorRead(file)
	if err != nil {
		t.Fatal(err)
	}
	var ids []string
	for _, image := range view.Textures {
		if image.Replaceable {
			ids = append(ids, image.ID)
		}
		if image.ID == "material:17" && (image.Usage != 1 || !slices.Equal(image.Properties, []string{"NormalMap"}) || !slices.Equal(image.Materials, []string{"Hair"})) {
			t.Fatalf("MaterialEditor usage missing: %+v", image)
		}
	}
	if !slices.Contains(ids, "material:17") || !slices.Contains(ids, "ksox:FaceOver") {
		t.Fatalf("writable textures: %v", ids)
	}
	if texture, err := app.EditorTextureBytes(file, view.Token, "material:17"); err != nil || !bytes.Equal(texture, oldTexture) {
		t.Fatalf("original texture: %v", err)
	}
	nextTexture := makeEditorPNG(t, 2, 2, color.RGBA{0, 200, 0, 255})
	target := filepath.Join(dir, "edited.png")
	if _, err := app.EditorSave(EditorWriteRequest{Path: file, Token: view.Token, Textures: []EditorTextureEdit{{ID: "material:17", Data: nextTexture}}}, target, false); err != nil {
		t.Fatal(err)
	}
	updated, err := app.EditorRead(target)
	if err != nil {
		t.Fatal(err)
	}
	if image, err := app.EditorTextureBytes(target, updated.Token, "material:17"); err != nil || !bytes.Equal(image, nextTexture) {
		t.Fatalf("changed texture: %v", err)
	}
	if count, err := app.EditorExportTextures(target, updated.Token, dir, []string{"material:17", "ksox:FaceOver"}); err != nil || count != 2 {
		t.Fatalf("export %d, %v", count, err)
	}
	jsonFile := filepath.Join(dir, "card.json")
	if err = app.EditorExport(target, updated.Token, "json", jsonFile); err != nil {
		t.Fatal(err)
	}
	if raw, err := os.ReadFile(jsonFile); err != nil || !json.Valid(raw) {
		t.Fatalf("invalid inspection JSON: %v", err)
	}
	if _, err = app.EditorConvert(target, updated.Token, "kks"); err != nil {
		t.Fatal(err)
	}
	converted, err := readEditorCard(target)
	if err != nil || converted.game != "kks" || converted.version != "0.0.6" || converted.block("About") == nil || converted.block("Parameter").data.at("interest") == nil {
		t.Fatalf("KK → KKS failed: %v", err)
	}
	if _, err = app.EditorConvert(target, converted.token, "kk"); err != nil {
		t.Fatal(err)
	}
	converted, err = readEditorCard(target)
	if err != nil || converted.game != "kk" || converted.block("About") != nil || converted.block("Parameter").data.at("interest") != nil {
		t.Fatalf("KKS → KK failed: %v", err)
	}
	result, err := app.EditorBatchConvert([]string{file, target}, dir, "kks")
	if err != nil || result.Converted != 2 || len(result.Failed) != 0 {
		t.Fatalf("batch = %+v, %v", result, err)
	}
}

func TestEditorReadsRealV2Cards(t *testing.T) {
	dataset := os.Getenv("ONION_TEST_V2_CARD_PARITY")
	if dataset == "" {
		t.Skip("set ONION_TEST_V2_CARD_PARITY to use local V2 card fixtures")
	}
	raw, err := os.ReadFile(dataset)
	if err != nil {
		t.Fatal(err)
	}
	var fixtures []struct {
		Path string
		Kind string
	}
	if err = json.Unmarshal(raw, &fixtures); err != nil {
		t.Fatal(err)
	}
	count := 0
	for _, fixture := range fixtures {
		if fixture.Kind != "character" || strings.Contains(fixture.Path, "v3-native-qa") {
			continue
		}
		card, err := readEditorCard(fixture.Path)
		if err != nil {
			t.Errorf("read %s: %v", filepath.Base(fixture.Path), err)
			continue
		}
		if count == 0 {
			newName := "验证用"
			out := filepath.Join(t.TempDir(), "copy.png")
			app := &App{}
			result, err := app.EditorSave(EditorWriteRequest{Path: card.path, Token: card.token, Fields: EditorFields{Nickname: &newName}}, out, false)
			if err != nil || !result.Verified {
				t.Fatalf("real card write to a temporary file: %+v, %v", result, err)
			}
			if copy, err := readEditorCard(out); err != nil || *copy.fields().Nickname != newName {
				t.Fatalf("read temporary copy: %v", err)
			}
		}
		count++
	}
	if count == 0 {
		t.Fatal("No real character cards in fixture data")
	}
	t.Logf("Read %d real V2 character cards", count)
}

func TestEditorV2FileInteroperability(t *testing.T) {
	root := os.Getenv("ONION_TEST_EDITOR_INTEROP")
	if root == "" {
		t.Skip("set ONION_TEST_EDITOR_INTEROP for bidirectional verification")
	}
	source := filepath.Join(root, "v2-character.png")
	app := &App{}
	view, err := app.EditorRead(source)
	if err != nil || view.Title != "林 悠" {
		t.Fatalf("V2 source: %v", err)
	}
	text := "读取验证"
	if _, err := app.EditorSave(EditorWriteRequest{Path: source, Token: view.Token, Fields: EditorFields{Nickname: &text}}, filepath.Join(root, "v3-edited.png"), false); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(root, "v3-converted.png")
	original, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, original, 0o600); err != nil {
		t.Fatal(err)
	}
	if result, err := app.EditorConvert(target, view.Token, "kks"); err != nil || !result.Verified || result.Backup == "" {
		t.Fatalf("convert: %+v, %v", result, err)
	}
}
