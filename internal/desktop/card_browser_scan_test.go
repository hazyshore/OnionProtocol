package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"fmt"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func browserCharacterPayload() []byte {
	return browserCharacterWithParameter("【KoiKatuCharaSun】", []byte("\x81\xa8fullname\xa7Test A1"))
}

func browserCharacterWithParameter(marker string, param []byte) []byte {
	// A length-prefixed character with one MessagePack Parameter block.
	index := append([]byte("\x81\xa7lstInfo\x91\x83\xa4name\xa9Parameter\xa3pos\x00\xa4size"), byte(len(param)))
	data := append([]byte{1, 0, 0, 0, byte(len(marker))}, marker...)
	data = append(data, "\x051.0.0"...)
	data = binary.LittleEndian.AppendUint32(data, 0)
	data = binary.LittleEndian.AppendUint32(data, uint32(len(index)))
	data = append(data, index...)
	data = binary.LittleEndian.AppendUint64(data, uint64(len(param)))
	return append(data, param...)
}

type browserProbeReader struct {
	*bytes.Reader
	read int
}

func (r *browserProbeReader) ReadAt(buf []byte, off int64) (int, error) {
	n, err := r.Reader.ReadAt(buf, off)
	r.read += n
	return n, err
}

func TestCardBrowserProbeBoundaries(t *testing.T) {
	var preview bytes.Buffer
	if err := png.Encode(&preview, image.NewRGBA(image.Rect(0, 0, 2, 3))); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name, payload, kind, game string
		fast                      bool
	}{
		{"early", "KoiKatuCharaSun", "character", "kks", true},
		{"scene", "\x051.2.3\x01\x00\x00\x00KoiKatuCharaSun", "scene", "", true},
		{"first marker", "KoiKatuClothes" + strings.Repeat(" ", 600) + "KoiKatuCharaSun", "coordinate", "", true},
		{"split suffix", strings.Repeat(" ", cardProbePrefix-len("KoiKatuCharaS")) + "KoiKatuCharaSun", "character", "kks", false},
		{"late", strings.Repeat(" ", cardProbeBytes-len("KoiKatuStudio")) + "KoiKatuStudio", "scene", "", false},
		{"beyond limit", strings.Repeat(" ", cardProbeBytes) + "KoiKatuChara", "", "", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			data := append(bytes.Clone(preview.Bytes()), tc.payload...)
			data = append(data, make([]byte, 1024)...)
			r := &browserProbeReader{Reader: bytes.NewReader(data)}
			meta, err := inspectOpenCard(r, r.Size(), cardProbeBytes)
			if err != nil || (tc.kind == "") != (meta == nil) {
				t.Fatalf("metadata = %+v, error = %v", meta, err)
			}
			if meta != nil && (meta.Kind != tc.kind || meta.Game != tc.game || meta.PNGBytes != int64(preview.Len())) {
				t.Fatalf("incorrect metadata: %+v", meta)
			}
			if tc.fast && r.read > preview.Len()+cardProbePrefix {
				t.Fatalf("standard card read %d bytes", r.read)
			}
		})
	}
}

func TestCardBrowserScanMetadata(t *testing.T) {
	root := t.TempDir()
	write := indexTestWriter(t, root)
	write("sample.png", string(browserCharacterPayload()))
	l := newLibrary(t.TempDir())
	l.open(root, false)
	waitForScan(t, l)
	if got := l.browse("test a1", "kks", "name", 1); got.Total != 1 {
		t.Fatal("character name is missing from search")
	}
	original := l.current.files["sample.png"]
	legacy := map[string]v2BrowserEntry{"sample.png": {
		Size: original.Bytes, Modified: original.Modified.UnixNano(), Kind: "character", Name: "V2", Nickname: "Alias",
	}}
	progress := ScanStatus{}
	files, err := scanBrowserDirectory(t.Context(), root, l.current.files, &progress, func() {}, nil, func(*browserScan) map[string]v2BrowserEntry { return legacy }, 2)
	got := files["sample.png"].Card
	if err != nil || progress.Reused != 1 || got == nil || got.Title != "V2" || got.Nickname != "Alias" || original.Card.Title != "Test A1" {
		t.Fatalf("legacy merge: %+v, %+v, %v", progress, got, err)
	}
}

func TestCardBrowserFirstPageIsTemporary(t *testing.T) {
	root := t.TempDir()
	write := indexTestWriter(t, root)
	write("sample.png", "KoiKatuChara")
	first, err := scanDirectory(t.Context(), root, nil, &ScanStatus{}, func() {})
	if err != nil {
		t.Fatal(err)
	}
	l := newLibrary(t.TempDir())
	l.managed, l.roots, l.rootCatalogs = true, []string{root}, map[string]*catalog{}
	l.state = ScanStatus{Root: root, Running: true}
	_, l.cancel = context.WithCancel(t.Context())
	id := l.scanID
	l.publishDraft(id, root, buildCatalog(root, first))
	page := l.browse("", "all", "name", 1)
	if page.Total != 1 || page.Revision == 0 || page.Folders[0].Root != root || l.status().Candidates != 1 || l.aboutLibrary().Cards != 0 {
		t.Fatalf("incorrect first page: %+v", page)
	}
	rec := httptest.NewRecorder()
	l.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/media/preview/"+page.Cards[0].ID, nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("preview returned %d", rec.Code)
	}
	l.cancelScan()
	l.publishDraft(id, root, buildCatalog(root, first))
	if l.status().Candidates != 0 || l.browse("", "all", "name", 1).Total != 0 || l.rootCatalogs[root] != nil {
		t.Fatal("canceled scan left a partial catalog")
	}
	if _, err := os.Stat(l.store.indexPath(root)); !os.IsNotExist(err) {
		t.Fatal("temporary page was persisted")
	}
	write("later.png", "KoiKatuClothes")
	l.refresh()
	if status := waitForScan(t, l); status.Found != 2 || status.Candidates != 0 || l.browse("", "all", "name", 1).Total != 2 {
		t.Fatalf("incomplete rescan: %+v", status)
	}
}

// Include discovery, title extraction, managed catalog publication, saving
// the index and the first page. Each iteration starts without a V3 index.
func BenchmarkCardBrowserFirstScan(b *testing.B) {
	const count = 512
	root, profile := b.TempDir(), b.TempDir()
	var preview bytes.Buffer
	if err := png.Encode(&preview, image.NewRGBA(image.Rect(0, 0, 252, 352))); err != nil {
		b.Fatal(err)
	}
	card := append(preview.Bytes(), browserCharacterPayload()...)
	card = append(card, make([]byte, (1<<20)-len(card))...)
	for i := range count {
		name := filepath.Join(root, fmt.Sprintf("Card-%04d.png", i))
		if err := os.WriteFile(name, card, 0600); err != nil {
			b.Fatal(err)
		}
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := range b.N {
		l := newLibrary(filepath.Join(profile, fmt.Sprint(i)))
		l.managed, l.roots, l.rootCatalogs = true, []string{root}, map[string]*catalog{}
		l.state = ScanStatus{Root: root, Running: true}
		ctx, cancel := context.WithCancel(context.Background())
		l.cancel = cancel
		l.scan(ctx, l.scanID, root, nil, l.store, l.workers)
		cancel()
		page := l.browse("", "all", "name", 1)
		if page.Total != count || l.state.Warning != "" || l.current.files["Card-0000.png"].Card.Title != "Test A1" {
			b.Fatalf("invalid scan: %+v", l.state)
		}
	}
}
