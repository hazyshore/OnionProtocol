package desktop

import (
	"bytes"
	"image"
	"image/png"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestPreviewBackgroundScope(t *testing.T) {
	var a App
	a.model.id = "current"
	a.model.root = t.TempDir()
	var photo bytes.Buffer
	if err := png.Encode(&photo, image.NewRGBA(image.Rect(0, 0, 4, 2))); err != nil {
		t.Fatal(err)
	}
	for name, data := range map[string][]byte{
		"UserData/bg/a.PNG":          photo.Bytes(),
		"UserData/bg/b.jpg":          []byte("bad"),
		"UserData/bg/c.txt":          []byte("private"),
		"UserData/other.png":         photo.Bytes(),
		"abdata/adv/bg/00.unity3d":   []byte("sample"),
		"abdata/adv/bg/else.unity3d": []byte("other"),
	} {
		path := filepath.Join(a.model.root, name)
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	for _, test := range []struct{ query, mime, content string }{
		{"current", "application/json", "{\"adv\":[\"00.unity3d\"],\"bg\":[\"a.PNG\",\"b.jpg\"]}\n"},
		{"current&kind=bg&name=a.PNG", "image/png", photo.String()},
		{"current&kind=adv&name=00.unity3d", "application/octet-stream", "sample"},
		{"stale&kind=bg&name=a.PNG", "", ""},
		{"current&kind=adv&name=else.unity3d", "", ""},
		{"current&kind=bg&name=b.jpg", "", ""},
		{"current&kind=bg&name=..%2Fother.png", "", ""},
		{"current&kind=bg&name=..%5Cother.png", "", ""},
		{"current&kind=bg&name=c.txt", "", ""},
		{"current&kind=other&name=a.PNG", "", ""},
	} {
		w := httptest.NewRecorder()
		a.modelData(w, httptest.NewRequest("GET", "/model/data?asset=background&id="+test.query, nil))
		if test.mime == "" {
			if w.Code != 404 {
				t.Fatalf("accepted %s", test.query)
			}
		} else if w.Code != 200 || w.Header().Get("Content-Type") != test.mime || w.Body.String() != test.content {
			t.Fatalf("wrong result for %s, status %d", test.query, w.Code)
		}
	}
}
