package desktop

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"image"
	"image/png"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestMakerSnapshotIdentity(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "maker", "library")
	if err := os.MkdirAll(root, 0700); err != nil {
		t.Fatal(err)
	}
	var buf bytes.Buffer
	if err := png.Encode(&buf, image.NewRGBA(image.Rect(0, 0, 710, 900))); err != nil {
		t.Fatal(err)
	}
	token := strings.Repeat("3", 64)
	file := filepath.Join(root, token)
	if err := os.WriteFile(file+".png", buf.Bytes(), 0600); err != nil {
		t.Fatal(err)
	}
	record := fmt.Sprintf(`{"card":"%s","image":"%x","outfit":0,"surfaces":[{"renderer":"hair","queue":3040}]}`, token, sha256.Sum256(buf.Bytes()))
	for i, data := range []string{record, strings.Replace(record, token, strings.Repeat("4", 64), 1), strings.Replace(record, "outfit\":0", "outfit\":2", 1), "{}"} {
		if err := os.WriteFile(file+".json", []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
		pic, rows := readMakerReference(base, token)
		if i == 0 && (len(rows) != 1 || rows[0].Queue != 3040 || !bytes.Equal(pic, buf.Bytes())) {
			t.Fatal("missing original")
		}
		if i != 0 && (rows != nil || pic != nil) {
			t.Fatal("accepted unrelated reference")
		}
	}
}
