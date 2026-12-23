package desktop

import (
	"bytes"
	"encoding/json"
	"image"
	"image/jpeg"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

func TestModelReportLimitsAndWrite(t *testing.T) {
	const src = `{"schema":"onion.preview.v1","game":"kk","rows":[{"label":"眼睛遮罩"}]}`
	data, err := formatModelDiagnostics(src)
	if err != nil || !json.Valid(data) {
		t.Fatal(err)
	}
	dir := t.TempDir()
	if err = writeModelDiagnostics(filepath.Join(dir, "report"), data); err != nil {
		t.Fatal(err)
	}
	out, err := os.ReadFile(filepath.Join(dir, "report.json"))
	if err != nil || !bytes.Equal(out, data) {
		t.Fatal(err)
	}
	if writeModelDiagnostics(filepath.Join(dir, "test.png"), data) == nil {
		t.Fatal("must reject other extensions")
	}
	for _, raw := range []string{"", "{}", src + src, string(make([]byte, 2<<20+1))} {
		if _, err := formatModelDiagnostics(raw); err == nil {
			t.Fatal("accepted invalid report")
		}
	}
}
func TestModelWorkerUnicodeRoundTrip(t *testing.T) {
	val := map[string]string{"file": "D:\\衣装\\髪型 💡.zipmod", "msg": "未找到 Mod · \\测试\n"}
	b, err := modelWorkerRequest(val)
	if err != nil {
		t.Fatal(err)
	}
	for _, v := range b {
		if v >= 128 {
			t.Fatal("non ASCII byte in canonical cache key")
		}
	}
	var got map[string]string
	if json.Unmarshal(b, &got) != nil || got["file"] != val["file"] || got["msg"] != val["msg"] {
		t.Fatal(string(b))
	}
}
func TestUnityStageOnlyConvertsPhotoTextures(t *testing.T) {
	var b bytes.Buffer
	if err := jpeg.Encode(&b, image.NewRGBA(image.Rect(0, 0, 6, 4)), nil); err != nil {
		t.Fatal(err)
	}
	raw := bytes.Clone(b.Bytes())
	data, err := unityTextureBytes(modelTexture{b.Bytes(), "image/jpeg"})
	if err != nil || !bytes.Equal(raw, b.Bytes()) {
		t.Fatal(err)
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width != 6 || cfg.Height != 4 {
		t.Fatal("invalid conversion")
	}
	pass, err := unityTextureBytes(modelTexture{data, "image/png"})
	if err != nil || !bytes.Equal(pass, data) {
		t.Fatal("PNG chunks must be retained")
	}
	if _, err = unityTextureBytes(modelTexture{[]byte("invalid"), "image/webp"}); err == nil {
		t.Fatal("invalid webp accepted")
	}
}
func TestHiddenHeadRequiresResolvedReplacement(t *testing.T) {
	p := modelFields{"role": "head", "guid": "deathweasel.nohead", "categoryNo": 100, "slot": 1, "asset": "p_cf_head_00"}
	if previewHidesHead([]modelFields{p}) {
		t.Fatal("unresolved replacement")
	}
	p["path"] = "NoHead.zipmod"
	if !previewHidesHead([]modelFields{p}) {
		t.Fatal("valid empty head")
	}
	p["guid"] = "other"
	if previewHidesHead([]modelFields{p}) {
		t.Fatal("missing head cannot be waived")
	}
}
func TestPreviewPartLimitKeepsStructuralAttachments(t *testing.T) {
	src := modelFields{"pieces": []modelFields{
		{"role": "head"}, {"role": "accessory", "index": 3}, {"role": "accessory", "index": 6}, {"role": "accessory", "index": 7, "hairToAccessory": true}, {"role": "clothes"}, {"role": "accessory", "index": 9, "clothesToAccessory": true},
	}}
	out, omitted := boundedPreview(src, 5)
	p := out["pieces"].([]modelFields)
	if omitted != 1 || len(p) != 5 || p[2]["index"] != 7 || p[4]["index"] != 9 || len(src["pieces"].([]modelFields)) != 6 {
		t.Fatal(p)
	}
	if _, omitted = boundedPreview(src, 2); omitted != 0 {
		t.Fatal("structural items must never be truncated")
	}
}
