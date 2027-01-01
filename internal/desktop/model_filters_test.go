package desktop

import (
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestStudioFilterArchive(t *testing.T) {
	root := t.TempDir()
	file := filepath.Join(root, "studio.zipmod")
	writeFixtureMod(t, file, "<manifest><guid>studio</guid></manifest>", map[string][]byte{
		"abdata/studio/info/example/Filter_01.csv": []byte("id,name,bundle,asset\n1,\"Example, A\",Studio/LUT/Color.unity3d,Lut01\n2,Missing,absent.unity3d,X\n3,Escape,../Color.unity3d,X"),
		"abdata/studio/lut/color.unity3d":          []byte("LUT"),
		"abdata/studio/lut/other.unity3d":          []byte("unrelated"),
		"abdata/../color.unity3d":                  []byte("outside"),
	})
	mod := ModRow{GUID: "studio", Path: file, Root: root, Enabled: true}
	rows, _ := readStudioFilters(mod, "")
	if len(rows) != 1 || rows[0].Name != "Example, A" || rows[0].Asset != "Lut01" {
		t.Fatalf("unexpected rows %+v", rows)
	}
	_, raw := readStudioFilters(mod, rows[0].Bundle)
	if string(raw) != "LUT" {
		t.Fatal("declared filter not found")
	}
	for _, name := range []string{"abdata/../color.unity3d", "abdata/studio/lut/other.unity3d"} {
		if _, raw := readStudioFilters(mod, name); raw != nil {
			t.Fatal("read undeclared filter", name)
		}
	}
}
func TestStudioFilterSession(t *testing.T) {
	var app App
	app.model.id = "active"
	root := t.TempDir()
	app.model.root = root
	dir := filepath.Join(root, "abdata", "studio", "filter")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "00.unity3d"), []byte("studio"), 0600); err != nil {
		t.Fatal(err)
	}
	for _, game := range []string{"kk", "kks"} {
		app.model.unityInfo.Game = game
		for _, id := range []string{"active", "expired"} {
			w := httptest.NewRecorder()
			app.modelData(w, httptest.NewRequest("GET", "/model/data?asset=filters&studio&id="+id, nil))
			if (w.Body.String() == "studio") != (id == "active") {
				t.Fatal(game, id, w.Code)
			}
		}
	}
}
