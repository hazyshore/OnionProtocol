package desktop

import (
	"bytes"
	"context"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestCardBrowser(t *testing.T) {
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, "子目录"), 0o700); err != nil {
		t.Fatal(err)
	}
	var preview bytes.Buffer
	if err := png.Encode(&preview, image.NewRGBA(image.Rect(0, 0, 252, 352))); err != nil {
		t.Fatal(err)
	}
	write := func(name, payload string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(root, name), append(bytes.Clone(preview.Bytes()), payload...), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("普通图片.png", "")
	write("子目录/样本.PNG", "【KoiKatuCharaSun】KoiKatuChara")
	write("服装.png", "【KoiKatuClothes】")
	write("场景.png", "\x051.2.3\x01\x00\x00\x00KoiKatuCharaSun")
	write("KK.png", "【KoiKatuCharaSP】")

	library := newLibrary(t.TempDir())
	library.open(root, true)
	status := waitForScan(t, library)
	page := library.browse("", "all", "name", 1)
	if status.Error != "" || status.Scanned != 5 || page.Total != 4 || page.Counts["scene"] != 1 || page.Counts["coordinate"] != 1 || page.Counts["kk"] != 1 || page.Counts["kks"] != 1 {
		t.Fatalf("unexpected initial scan: %+v, %+v", status, page.Counts)
	}
	page = library.browse("子目录 样本", "kks", "modified", 1)
	if page.Total != 1 || page.Cards[0].File != "子目录/样本.PNG" {
		t.Fatalf("unexpected search result: %+v", page)
	}
	card := page.Cards[0]
	serve := func(path string) *httptest.ResponseRecorder {
		t.Helper()
		response := httptest.NewRecorder()
		library.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
		return response
	}
	full := serve("/media/preview/" + card.ID)
	if full.Code != http.StatusOK || !bytes.Equal(full.Body.Bytes(), preview.Bytes()) {
		t.Fatal("preview should contain only the PNG, without the game payload")
	}
	thumb := serve("/media/thumb/" + card.ID)
	image, err := png.Decode(thumb.Body)
	if thumb.Code != http.StatusOK || err != nil || image.Bounds().Dx() != 192 || image.Bounds().Dy() > 272 {
		t.Fatalf("invalid thumbnail: HTTP %d, %v", thumb.Code, err)
	}
	if invalid := serve("/media/preview/unknown"); invalid.Code != http.StatusNotFound {
		t.Fatalf("unknown image returned HTTP %d", invalid.Code)
	}
	if err := os.Remove(filepath.Join(root, "服装.png")); err != nil {
		t.Fatal(err)
	}
	library.refresh()
	if status := waitForScan(t, library); status.Error != "" || status.Scanned != 4 || status.Reused != 4 || status.Found != 3 {
		t.Fatalf("unexpected incremental scan: %+v", status)
	}
	write("子目录/样本.PNG", "【KoiKatuChara】")
	if stale := serve("/media/preview/" + card.ID); stale.Code != http.StatusNotFound {
		t.Fatalf("changed file returned HTTP %d for old card", stale.Code)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := scanDirectory(ctx, root, nil, &ScanStatus{}, func() {}); err != context.Canceled {
		t.Fatalf("canceled scan returned %v", err)
	}
}

func waitForScan(t *testing.T, library *library) ScanStatus {
	t.Helper()
	deadline := time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		status := library.status()
		if !status.Running {
			return status
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("scan did not finish")
	return ScanStatus{}
}
