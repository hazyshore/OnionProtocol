package desktop

import (
	"bytes"
	"image"
	"image/png"
	"testing"
)

func TestMaterialUVExportLimits(t *testing.T) {
	var encoded bytes.Buffer
	if err := png.Encode(&encoded, image.NewGray(image.Rect(0, 0, 4096, 4096))); err != nil {
		t.Fatal(err)
	}
	data := encoded.Bytes()
	if err := validMaterialUV(data); err != nil {
		t.Fatal(err)
	}
	if editorValidImage(data, true) == nil {
		t.Fatal("UV export should not raise the editor's pixel limit")
	}
	if err := validMaterialTexture(data); err != nil {
		t.Fatal("4K material texture rejected", err)
	}
	if validMaterialTexture(append(bytes.Clone(data), 0)) == nil {
		t.Fatal("card payload accepted as a material")
	}
	if validMaterialUV(data[:len(data)-1]) == nil || validMaterialUV(append(data, 0)) == nil {
		t.Fatal("accepted incomplete PNG or trailing payload")
	}
	data[len(data)/2] ^= 1
	if validMaterialUV(data) == nil {
		t.Fatal("accepted damaged PNG")
	}
}

func TestMaterialUVRejectsStaleSession(t *testing.T) {
	app := &App{}
	app.model.id = "current"
	if saved, err := app.ModelExportMaterialUV("previous", nil); saved || err == nil || err.Error() != "预览已切换，请重新选择贴图" {
		t.Fatalf("unexpected result %t, %v", saved, err)
	}
}
