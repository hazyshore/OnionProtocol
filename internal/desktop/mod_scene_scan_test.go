package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"io"
	"path/filepath"
	"testing"
)

// Make a real character block index, but allow the texture in the middle
// to be virtual so tests do not need to allocate a huge character.
func sceneResolverFixture(texture int) (head, tail []byte) {
	info := mpEditorMap()
	info.set("ModID", mpEditorValue("com.fixture.embedded"))
	uar := mpEditorMap()
	uar.set("info", &editorMP{kind: 'a', items: []*editorMP{info}})
	resolver := mpEditorMap()
	resolver.set("com.bepis.sideloader.universalautoresolver", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), uar}})
	tail = resolver.append(nil)[1:]
	kkex := binary.BigEndian.AppendUint32([]byte{0x82, 0xa3, 't', 'e', 'x', 0xc6}, uint32(texture))
	size := len(kkex) + texture + len(tail)
	block := mpEditorMap()
	block.set("name", mpEditorValue("KKEx"))
	block.set("pos", mpEditorValue(0))
	block.set("size", mpEditorValue(size))
	index := mpEditorMap()
	index.set("lstInfo", &editorMP{kind: 'a', items: []*editorMP{block}})
	rawIndex := index.append(nil)
	name := []byte("【KoiKatuCharaSun】")
	head = append([]byte{1, 0, 0, 0, byte(len(name))}, name...)
	head = append(head, "\x051.0.0"...)
	head = binary.LittleEndian.AppendUint32(head, 8)
	head = append(head, "\x89PNG\r\n\x1a\n"...)
	head = binary.LittleEndian.AppendUint32(head, uint32(len(rawIndex)))
	head = append(head, rawIndex...)
	head = binary.LittleEndian.AppendUint64(head, uint64(size))
	return append(head, kkex...), tail
}

type sparseScene struct {
	prefix, suffix []byte
	length, read   int64
}

func (s *sparseScene) ReadAt(p []byte, off int64) (int, error) {
	if off < 0 || off+int64(len(p)) > s.length {
		return 0, io.EOF
	}
	s.read += int64(len(p))
	clear(p)
	if off < int64(len(s.prefix)) {
		copy(p, s.prefix[off:])
	}
	pos := s.length - int64(len(s.suffix)) - off
	if pos < int64(len(p)) {
		copy(p[max(0, pos):], s.suffix[max(0, -pos):])
	}
	return len(p), nil
}

func TestCompletionSceneSkipsOversizedTexture(t *testing.T) {
	const size = 120 << 20
	head, tail := sceneResolverFixture(size)
	head = append([]byte("\x051.0.0\x01\x00\x00\x00ModID\x01com.fixture.before\x04Slot"), head...)
	tail = append(tail, "ModID\x01com.fixture.after\x04Slot"...)
	data := &sparseScene{prefix: head, suffix: tail, length: int64(len(head) + size + len(tail))}
	deps, _, err := completionOpenDependencies(t.Context(), data, data.length, &cardMetadata{Kind: "scene"})
	if err != nil || len(deps) != 3 || deps["com.fixture.before"].Source != "scene_modid" ||
		deps["com.fixture.after"].Source != "scene_modid" || deps["com.fixture.embedded"].Source != "scene_embedded_kkex" {
		t.Fatalf("dependencies = %+v, %v", deps, err)
	}
	if data.read > 2<<20 {
		t.Fatalf("read %d bytes including the skipped texture", data.read)
	}
}

func TestCompletionSceneAcrossWindows(t *testing.T) {
	head, tail := sceneResolverFixture(96 << 10)
	tex := make([]byte, 96<<10)
	copy(tex, "ModID\x01com.fixture.noise\x04Slot")
	card := append(append(head, tex...), tail...)
	for _, delta := range []int{-len(characterMarker), -5, -2, 0, 1, modCardLookahead - 1, modCardLookahead + 1} {
		data := make([]byte, sceneScanSize+delta)
		copy(data, "\x051.0.0\x02\x00\x00\x00")
		copy(data[100:], characterMarker) // unrelated marker, not a character
		before := []byte("mOdId\x01com.fixture.before\x04Slot")
		copy(data[len(data)-len(before):], before)
		data = append(data, card...)
		data = append(data, card...)
		data = append(data, "ModID\x01com.fixture.after\x04Slot"...)
		deps, _, err := completionOpenDependencies(t.Context(), bytes.NewReader(data), int64(len(data)), &cardMetadata{Kind: "scene"})
		if err != nil || len(deps) != 3 || deps["com.fixture.before"].Source != "scene_modid" || deps["com.fixture.after"].Source != "scene_modid" ||
			deps["com.fixture.embedded"].Source != "scene_embedded_kkex" {
			t.Fatalf("delta %d: %+v %v", delta, deps, err)
		}
		cards, err := discoverSceneCharacters(t.Context(), io.NewSectionReader(bytes.NewReader(data), 0, int64(len(data))))
		if err != nil || len(cards) != 2 || cards[0].Offset != int64(sceneScanSize+delta) || cards[1].Offset != cards[0].EndOffset {
			t.Fatalf("delta %d: expected two adjacent cards, got %d, %v", delta, len(cards), err)
		}
	}
}

func TestCompletionSceneBoundsAndCancellation(t *testing.T) {
	head, tail := sceneResolverFixture(128 << 10)
	data := append([]byte("\x051.0.0\x01\x00\x00\x00"), head...)
	// A valid outer layout must not excuse an inner blob extending past it.
	binary.BigEndian.PutUint32(data[len(data)-4:], 0xffffffff)
	data = append(data, make([]byte, 128<<10)...)
	data = append(data, tail...)
	read := func(ctx context.Context) error {
		return scanModSceneDependencies(ctx, io.NewSectionReader(bytes.NewReader(data), 0, int64(len(data))), map[string]bool{}, map[string]bool{})
	}
	if err := read(t.Context()); err == nil {
		t.Fatal("accepted out-of-range nested blob")
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if err := read(ctx); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

func TestCompletionSceneCacheRechecksChangedCard(t *testing.T) {
	r, _, _, dir := modFixture(t)
	app := &App{repository: r}
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	write := indexTestWriter(t, dir)
	write("scene.png", "\x051.0.0\x00\x00\x00\x00ModID\x01com.fixture.original\x04Slot")
	cards := []CompletionCard{{Path: filepath.Join(dir, "scene.png"), Kind: "scene", Game: "kks"}}
	parse := func() parsedCompletionCard {
		t.Helper()
		result, err := app.parseCompletionCards(t.Context(), db, cards)
		if err != nil || len(result) != 1 || result[0].warning != "" {
			t.Fatalf("parse: %+v, %v", result, err)
		}
		return result[0]
	}
	first := parse()
	if !first.fresh || first.requirements["com.fixture.original"].Source != "scene_modid" {
		t.Fatal("missing scene dependency on initial scan")
	}
	if err := writeCompletionCache(t.Context(), db, []completionCacheRecord{first.completionCacheRecord}); err != nil {
		t.Fatal(err)
	}
	if hit := parse(); hit.fresh || hit.game != "kks" || hit.requirements["com.fixture.original"].Source != "scene_modid" {
		t.Fatal("cached scene changed")
	}
	write("scene.png", "【KoiKatuClothes】ModID\x01com.fixture.replaced\x04Slot")
	if changed := parse(); !changed.fresh || changed.kind != "coordinate" || changed.requirements["com.fixture.replaced"].Source != "queue_modid" {
		t.Fatalf("trusted obsolete scene hint: %+v", changed)
	}
}
