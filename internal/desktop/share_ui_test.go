package desktop

import (
	"bytes"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

func TestShareQueueRecognizesCardsAndReadsThumbnails(t *testing.T) {
	root := t.TempDir()
	nested := filepath.Join(root, "卡片")
	if err := os.Mkdir(nested, 0o700); err != nil {
		t.Fatal(err)
	}
	top := indexTestWriter(t, root)
	top("普通图片.png", "")
	top("角色.png", "【KoiKatuCharaSun】")
	indexTestWriter(t, nested)("场景.PNG", "\x051.2.3\x00\x00\x00\x00")
	app := &App{}
	path := filepath.Join(root, "角色.png")
	cards := app.ShareInspectQueue([]string{path, root})
	if len(cards) != 2 || cards[0].Path != path || cards[0].Kind != "character" || cards[0].Game != "kks" || cards[1].Kind != "scene" {
		t.Fatalf("wrong share queue: %+v", cards)
	}
	thumb, err := app.ShareCardThumbnail(path)
	if err != nil {
		t.Fatal(err)
	}
	preview, err := png.Decode(bytes.NewReader(thumb))
	if err != nil || preview.Bounds().Dx() != 2 || preview.Bounds().Dy() != 3 {
		t.Fatalf("wrong decoded thumbnail: %v", err)
	}
	if selected, err := app.ShareFindImportSource([]string{path, nested}); err != nil || selected != nested {
		t.Fatalf("selected source = %q, %v", selected, err)
	}
}
