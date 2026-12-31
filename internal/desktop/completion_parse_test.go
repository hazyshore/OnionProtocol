package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"testing"
)

// Compare the byte prefilter to the original Unicode regexp. A candidate may
// begin before the boundary and finish in the lookahead, but never vice versa.
func TestCompletionModIDScanParity(t *testing.T) {
	marker := regexp.MustCompile("(?i)ModID")
	var raw []byte
	for mask := 0; mask < 32; mask++ {
		id := []byte("MODID")
		for i := range id {
			if mask&(1<<i) != 0 {
				id[i] += 32
			}
		}
		raw = append(raw, 0xff, 0, 0x80, 'M')
		raw = append(raw, id...)
		raw = fmt.Appendf(raw, "\x01com.example.variant%d\x04sLoT\x00", mask)
	}
	raw = append(raw, []byte("ModID\x01com.example.tail\x04Slot\x00ModIDbad\x00MoD")...)
	for _, limit := range []int{0, 1, 4, 5, 8, len(raw) - 30, len(raw) - 9, len(raw)} {
		want, got := map[string]bool{}, map[string]bool{}
		for _, loc := range marker.FindAllIndex(raw, -1) {
			if loc[0] >= limit {
				break
			}
			if m := modIDRecord.FindSubmatch(raw[loc[0]:min(len(raw), loc[0]+modCardLookahead)]); len(m) > 0 {
				addModGUIDCandidate(want, string(m[1]), modTextScan)
			}
		}
		collectModIDRecords(raw, limit, got, false)
		if !maps.Equal(want, got) {
			t.Fatalf("length %d: got %v want %v", limit, got, want)
		}
		if limit == len(raw) && len(got) != 33 {
			t.Fatalf("unexpected reference matches: %d", len(got))
		}
	}
}

func TestCompletionCoordinateAcrossChunks(t *testing.T) {
	block := func(guid string) []byte {
		entry := mpEditorMap()
		entry.set("ModID", mpEditorValue(guid))
		uar := mpEditorMap()
		uar.set("info", &editorMP{kind: 'a', items: []*editorMP{entry}})
		root := mpEditorMap()
		root.set("com.bepis.sideloader.universalautoresolver", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), uar}})
		body := root.append(nil)
		buf := binary.LittleEndian.AppendUint32([]byte("KKEx"), 1)
		return append(binary.LittleEndian.AppendUint32(buf, uint32(len(body))), body...)
	}
	data := make([]byte, modCardChunkSize-2)
	copy(data, "ModID\x01com.test.fallback\x04Slot")
	data = append(data, block("com.test.first")...)
	data = append(data, block("com.test.second")...)
	data = append(data, []byte("ModID\x01com.test.noise\x04Slot")...)
	meta := &cardMetadata{Kind: "coordinate"}
	got, _, err := completionOpenDependencies(t.Context(), bytes.NewReader(data), int64(len(data)), meta)
	if err != nil || len(got) != 2 || got["com.test.first"].Source != "uar_modid" || got["com.test.second"].Source != "uar_modid" {
		t.Fatalf("%v %v", got, err)
	}
	raw := append(make([]byte, modCardChunkSize-2), []byte("mOdId\x01com.test.fallback\x04Slot")...)
	got, _, err = completionOpenDependencies(t.Context(), bytes.NewReader(raw), int64(len(raw)), meta)
	if err != nil || len(got) != 1 || got["com.test.fallback"].Source != "queue_modid" {
		t.Fatalf("%v %v", got, err)
	}
}

type completionReadCounter struct {
	io.ReaderAt
	calls int
}

func (c *completionReadCounter) ReadAt(b []byte, off int64) (int, error) {
	c.calls++
	return c.ReaderAt.ReadAt(b, off)
}

func TestCompletionKKExWindow(t *testing.T) {
	// A str32 length field straddles the second window boundary.
	const n = 16378
	data := binary.BigEndian.AppendUint16([]byte{0xdc}, n+1)
	data = append(data, make([]byte, n)...)
	data = append(data, 0xdb, 0, 0, 0, 1, 'x')
	c := &completionReadCounter{ReaderAt: bytes.NewReader(data)}
	r := completionMPReader{block: io.NewSectionReader(c, 0, int64(len(data)))}
	if err := r.walk(0, nil); err != nil || r.offset != int64(len(data)) || c.calls > 4 {
		t.Fatalf("walk: %v, offset %d, reads %d", err, r.offset, c.calls)
	}
	if err := r.walk(0, nil); err == nil {
		t.Fatal("accepted truncated header")
	}
}

func TestCompletionParallelOrderAndCancel(t *testing.T) {
	r, _, repo, dir := modFixture(t)
	app := &App{repository: r}
	completionFixtureMod(t, filepath.Join(repo, "a.zipmod"), "com.test.fixture")
	if _, err := r.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	rules := r.ruleSettings("unused")
	rules.Workers = 8
	r.prefs.Unused = &rules
	var cards []CompletionCard
	for i := range 28 {
		name := fmt.Sprintf("%d.png", i)
		path := filepath.Join(dir, name)
		if i%7 == 0 {
			if err := os.WriteFile(path, []byte("bad"), 0600); err != nil {
				t.Fatal(err)
			}
		} else {
			completionTestCard(t, path, []completionRequirement{{GUID: fmt.Sprintf("com.test.card%d", i)}}, nil)
		}
		cards = append(cards, CompletionCard{Path: path, Name: name, Game: "kk"})
	}
	cards = append(cards, CompletionCard{Path: cards[1].Path, Game: "kks"})
	checked, err := app.CompletionCheck(cards)
	if err != nil || len(checked.Rows) != 24 || len(checked.Warnings) != 4 {
		t.Fatalf("report: %d warnings %v err %v", len(checked.Rows), checked.Warnings, err)
	}
	for j, row := range checked.Rows {
		i := j + 1 + j/6
		if row.Game != "kk" || row.ID != fmt.Sprint(j+1) || row.GUID != fmt.Sprintf("com.test.card%d", i) {
			t.Fatalf("out of order %d: %+v", j, row)
		}
	}
	rules.Workers = 1
	again, err := app.CompletionCheck(cards)
	if err != nil || !slices.Equal(again.Warnings, checked.Warnings) || rawModJSON(again.Rows) != rawModJSON(checked.Rows) {
		t.Fatalf("different cached report: %v", err)
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	if partial, err := app.parseCompletionCards(ctx, db, cards); err == nil || partial != nil {
		t.Fatal("canceled job returned partial rows")
	}
}
