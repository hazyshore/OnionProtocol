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
)

func TestRestoreAndRefreshCardIndex(t *testing.T) {
	profile, root := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, root)
	write("保留.png", "KoiKatuChara")
	write("修改.png", "KoiKatuChara")
	write("改名前.png", "KoiKatuClothes")
	write("删除.png", "KoiKatuCharaSun")
	write("普通.png", "")
	first := newLibrary(profile)
	first.open(root, true)
	if status := waitForScan(t, first); status.Found != 4 || status.Error != "" || status.Warning != "" {
		t.Fatalf("initial index was not saved: %+v", status)
	}
	kept := first.browse("保留", "all", "name", 1).Cards[0]

	if err := os.Rename(filepath.Join(root, "改名前.png"), filepath.Join(root, "改名后.png")); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(root, "删除.png")); err != nil {
		t.Fatal(err)
	}
	write("修改.png", "KoiKatuCharaSun")
	write("新增.png", "KoiKatuStudio")

	reopened := newLibrary(profile)
	reopened.restore("")
	if status := reopened.status(); status.Root != root || !status.Cached || status.Running || status.Scanned != 0 || status.Found != 4 {
		t.Fatalf("restart should use the saved index immediately: %+v", status)
	}
	if old := reopened.browse("删除", "all", "name", 1); old.Total != 1 {
		t.Fatal("the disk was rescanned on restart")
	}
	if card := reopened.browse("保留", "all", "name", 1).Cards[0]; card.ID != kept.ID || card.pngBytes != kept.pngBytes {
		t.Fatalf("preview metadata changed on restart: %+v", card)
	}
	preview := httptest.NewRecorder()
	reopened.ServeHTTP(preview, httptest.NewRequest(http.MethodGet, "/media/preview/"+kept.ID, nil))
	if preview.Code != http.StatusOK {
		t.Fatalf("restored preview returned HTTP %d", preview.Code)
	}

	reopened.refresh()
	if status := waitForScan(t, reopened); status.Scanned != 5 || status.Found != 4 || status.Reused != 2 || status.Cached || status.Error != "" || status.Warning != "" {
		t.Fatalf("wrong incremental scan result: %+v", status)
	}
	reopened = newLibrary(profile)
	reopened.restore("")
	for query, expected := range map[string]int{"改名后": 1, "新增": 1, "改名前": 0, "删除": 0, "普通": 0} {
		if page := reopened.browse(query, "all", "name", 1); page.Total != expected {
			t.Errorf("query %q returned %d results, want %d", query, page.Total, expected)
		}
	}
	if modified := reopened.browse("修改", "kks", "name", 1); modified.Total != 1 {
		t.Fatalf("updated classification was not saved: %+v", modified)
	}
}

func TestKeepCompletedIndexAfterCanceledOrFailedScan(t *testing.T) {
	profile, parent := t.TempDir(), t.TempDir()
	root := filepath.Join(parent, "cards")
	if err := os.Mkdir(root, 0o700); err != nil {
		t.Fatal(err)
	}
	write := indexTestWriter(t, root)
	write("第一次.png", "KoiKatuChara")
	library := newLibrary(profile)
	library.open(root, true)
	waitForScan(t, library)
	indexPath := library.store.indexPath(root)
	baseline, err := os.ReadFile(indexPath)
	if err != nil {
		t.Fatal(err)
	}

	// Reproduce a worker completing after its scan was canceled, including disk staging.
	write("新增.png", "KoiKatuClothes")
	ctx, cancel := context.WithCancel(context.Background())
	library.mu.Lock()
	retiredID := library.scanID + 1
	library.scanID, library.cancel, library.state.Running = retiredID, cancel, true
	library.mu.Unlock()
	library.cancelScan()
	if ctx.Err() != context.Canceled || !library.status().Canceled {
		t.Fatal("scan was not canceled")
	}
	library.scan(context.Background(), retiredID, root, nil, library.store, library.workers)
	if result := library.browse("", "all", "name", 1); result.Total != 1 {
		t.Fatalf("obsolete scan replaced the visible index: %+v", result)
	}
	if current, err := os.ReadFile(indexPath); err != nil || !bytes.Equal(current, baseline) {
		t.Fatalf("canceled scan replaced the saved index: %v", err)
	}

	if err := os.Rename(root, filepath.Join(parent, "offline")); err != nil {
		t.Fatal(err)
	}
	library = newLibrary(profile)
	library.restore("")
	if status := library.status(); !status.Cached || status.Found != 1 {
		t.Fatalf("unavailable root should still restore the saved list: %+v", status)
	}
	library.refresh()
	if status := waitForScan(t, library); status.Error == "" || status.Found != 1 {
		t.Fatalf("failed scan discarded the previous index: %+v", status)
	}
	if current, err := os.ReadFile(indexPath); err != nil || !bytes.Equal(current, baseline) {
		t.Fatalf("failed scan replaced the saved index: %v", err)
	}
}

func TestRebuildUnreadableCardIndex(t *testing.T) {
	profile, root := t.TempDir(), t.TempDir()
	indexTestWriter(t, root)("样本.png", "KoiKatuChara")
	first := newLibrary(profile)
	first.open(root, true)
	waitForScan(t, first)
	if err := os.WriteFile(first.store.indexPath(root), []byte(`{"version":1,`), 0o600); err != nil {
		t.Fatal(err)
	}
	second := newLibrary(profile)
	second.restore("")
	if status := waitForScan(t, second); status.Scanned != 1 || status.Found != 1 || status.Error != "" || status.Warning != "" {
		t.Fatalf("invalid index did not recover: %+v", status)
	}
	third := newLibrary(profile)
	third.restore("")
	if status := third.status(); !status.Cached || status.Found != 1 {
		t.Fatalf("rebuilt index was not usable on the next start: %+v", status)
	}
}

func indexTestWriter(t *testing.T, root string) func(string, string) {
	t.Helper()
	var preview bytes.Buffer
	if err := png.Encode(&preview, image.NewRGBA(image.Rect(0, 0, 2, 3))); err != nil {
		t.Fatal(err)
	}
	return func(name, payload string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(root, name), append(bytes.Clone(preview.Bytes()), payload...), 0o600); err != nil {
			t.Fatal(err)
		}
	}
}
