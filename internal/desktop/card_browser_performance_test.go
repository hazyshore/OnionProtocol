package desktop

import (
	"bytes"
	"fmt"
	"os"
	"reflect"
	"testing"
	"time"
)

func TestBrowserFastIndexMatchesJSON(t *testing.T) {
	store := indexStore{dir: t.TempDir()}
	root := t.TempDir()
	files := make(map[string]indexedFile)
	// JSON decodes the zero offset as UTC, even when the local zone has a different name.
	for i := range browserBinaryMin {
		file := indexedFile{Modified: time.Unix(1710000000, int64(i)*100).UTC(), Bytes: 1<<34 + int64(i)}
		if i%5 != 0 {
			file.Card = &cardMetadata{Kind: "character", Game: "kks", Gender: "female", Version: "1.0.1", Width: 252, Height: 352, PNGBytes: 54833, Title: "角色 🧅", Nickname: "A & B"}
		}
		files[fmt.Sprintf("文件夹/%04d.png", i)] = file
	}
	snapshot := indexSnapshot{Version: indexVersion, Root: root, Files: files, Folders: []string{"文件夹", "空目录"}, Scan: &cardScanSummary{Completed: 12345, ElapsedMS: 200, Added: 7}}
	path := store.indexPath(root)
	jsonPath, fastPath, err := stageBrowserIndex(path, snapshot)
	if err != nil || fastPath == "" {
		t.Fatalf("staging index: %v", err)
	}
	if err := os.Rename(jsonPath, path); err != nil {
		t.Fatal(err)
	}
	bin := browserBinaryPath(path)
	if err := os.Rename(fastPath, bin); err != nil {
		t.Fatal(err)
	}
	source, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(bin)
	if err != nil {
		t.Fatal(err)
	}
	got, ok := readBrowserBinary(path, source)
	if !ok || !reflect.DeepEqual(got, snapshot) {
		t.Fatal("binary index changed the snapshot")
	}
	checkFallback := func(want indexSnapshot) {
		t.Helper()
		got, err := store.loadBrowserSnapshot(root)
		if err != nil || !reflect.DeepEqual(got, want) {
			t.Fatalf("failed to restore JSON fallback: %v", err)
		}
	}
	corrupt := bytes.Clone(data)
	corrupt[len(data)/2] ^= 1
	for _, bad := range [][]byte{corrupt, data[:10], data[:len(data)-1]} {
		if err := os.WriteFile(bin, bad, 0600); err != nil {
			t.Fatal(err)
		}
		if _, ok := readBrowserBinary(path, source); ok {
			t.Fatal("corrupt index was accepted")
		}
		checkFallback(snapshot)
	}
	// A newer JSON index with the same byte length must win.
	if err := os.WriteFile(bin, data, 0600); err != nil {
		t.Fatal(err)
	}
	snapshot.Scan.Added = 8
	if err := replaceJSON(path, snapshot); err != nil {
		t.Fatal(err)
	}
	checkFallback(snapshot)
	warmBrowserBinary(path, snapshot, source)
	if current, err := os.ReadFile(bin); err != nil || !bytes.Equal(data, current) {
		t.Fatal("warming replaced an existing index")
	}
	if err := os.Remove(bin); err != nil {
		t.Fatal(err)
	}
	if _, err := store.readBrowserSnapshot(root, true); err != nil {
		t.Fatal(err)
	}
	updated, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(3 * time.Second)
	for {
		if got, ok := readBrowserBinary(path, updated); ok && reflect.DeepEqual(got, snapshot) {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("existing JSON was not promoted")
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func TestBrowserEarlyBatchAndFinalScan(t *testing.T) {
	root := t.TempDir()
	write := indexTestWriter(t, root)
	const total = 300
	for i := range total {
		write(fmt.Sprintf("Card%03d.png", i), string(browserCharacterPayload()))
	}
	var first *catalog
	var changed string
	var progress ScanStatus
	files, err := scanBrowserWithPreview(t.Context(), root, nil, &progress, func() {}, nil, func(q *browserScan) map[string]v2BrowserEntry {
		if first == nil || len(first.byName) != browserFirstBatch || len(q.jobs) != total {
			t.Fatal("missing initial batch or incomplete enumeration")
		}
		changed = first.byName[0].File
		write(changed, "KoiKatuClothes")
		return nil
	}, func(batch *browserScan) { first = batch.catalog(root, nil) }, 4)
	if err != nil || progress.Scanned != total || progress.Skipped != 1 || progress.Found != total-1 || len(files) != total-1 {
		t.Fatalf("bad results: %+v %v", progress, err)
	}
	if _, ok := files[changed]; ok {
		t.Fatal("changed preview was saved")
	}
	for _, card := range first.byName {
		if card.Kind != "character" || card.Game != "kks" || card.pngBytes == 0 {
			t.Fatal("unverified preview")
		}
	}
	for _, file := range files {
		if file.Card == nil || file.Card.Title != "Test A1" {
			t.Fatal("lost character metadata")
		}
	}
}
