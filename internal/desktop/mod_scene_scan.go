package desktop

import (
	"bytes"
	"context"
	"errors"
	"io"
	"sync"
)

// Studio embeds character cards after a four-byte product ID and a one-byte
// string length. Look past the ModID lookahead so even a character starting
// at the end of a chunk can bound the last Studio record.
const sceneCardPrefix = 5
const sceneScanSize = 1 << 20

var sceneScanBuffers = sync.Pool{New: func() any {
	buf := make([]byte, sceneScanSize+modCardLookahead+sceneCardPrefix+len(characterMarker))
	return &buf
}}

// Role headers, block indexes and resolver payloads often fit inside the scan
// window. Serve these reads in memory without moving the Studio scan cursor.
type sceneScanWindow struct {
	payload *io.SectionReader
	start   int64
	data    []byte
}

func (w *sceneScanWindow) ReadAt(p []byte, off int64) (int, error) {
	pos := off - w.start
	if pos >= 0 && pos <= int64(len(w.data)-len(p)) {
		return copy(p, w.data[pos:]), nil
	}
	return w.payload.ReadAt(p, off)
}

func scanModSceneDependencies(ctx context.Context, payload *io.SectionReader, studio, embedded map[string]bool) error {
	return visitModScenePartsWith(ctx, payload, studio, func(data any) { collectModExtSave(data, embedded) },
		func(p *io.SectionReader, start int64, inside bool) (any, int64, error) {
			return readModCharacterBlockWith(p, start, inside, "KKEx", readSceneResolverKKEx)
		})
}

// Large KKEx maps can exceed the single-blob allocation limit because they
// contain textures. Walk their headers, decoding only Sideloader resolver data.
// Keep the usual size, depth and container limits for every decoded record.
func readSceneResolverKKEx(block *io.SectionReader) (any, error) {
	if block.Size() <= 64<<10 {
		raw, err := readModCardRange(block, 0, block.Size())
		if err != nil {
			return nil, err
		}
		return mpDecodeBorrowed(raw)
	}
	r := completionMPReader{block: block}
	kind, n, err := r.header()
	if err != nil || kind != 'm' {
		return nil, errCompletionKKEx
	}
	plugins := map[string]any{}
	for range n {
		key, err := r.key(1)
		if err != nil {
			return nil, err
		}
		start := r.offset
		if err := r.walk(1, nil); err != nil {
			return nil, err
		}
		if !isModResolverKey(key) {
			continue
		}
		data, err := readModCardRange(block, start, r.offset-start)
		if err != nil {
			return nil, err
		}
		plugin, err := mpDecodeBorrowed(data)
		if err != nil {
			return nil, err
		}
		plugins[key] = plugin
	}
	if r.offset != block.Size() {
		return nil, errCompletionKKEx
	}
	return plugins, nil
}

// Scan Studio records and discover embedded cards in one pass. Never look
// for raw ModID text inside an embedded character, including across windows.
// Other consumers (plugin inventory and the scene viewer) need only the cards.
func visitModScenePartsWith(ctx context.Context, payload *io.SectionReader, studio map[string]bool, embedded func(any),
	read func(*io.SectionReader, int64, bool) (any, int64, error)) error {
	buf := sceneScanBuffers.Get().(*[]byte)
	defer sceneScanBuffers.Put(buf)
	window := sceneScanWindow{payload: payload}
	source := io.NewSectionReader(&window, 0, payload.Size())
	if payload.Size() == 0 {
		return errors.New("无法读取场景卡头")
	}
	for off := int64(0); off < payload.Size(); {
		if err := ctx.Err(); err != nil {
			return err
		}
		chunk := (*buf)[:min(int64(len(*buf)), payload.Size()-off)]
		if _, err := payload.ReadAt(chunk, off); err != nil {
			return err
		}
		if off == 0 && sceneVersion(chunk[:min(64, len(chunk))]) == "" {
			return errors.New("无法读取场景卡头")
		}
		window.start, window.data = off, chunk
		length := min(sceneScanSize, len(chunk))
		from := 0
		next := off + int64(length)
		for search := sceneCardPrefix; search < len(chunk); {
			i := bytes.Index(chunk[search:], characterMarker)
			if i < 0 {
				break
			}
			if err := ctx.Err(); err != nil {
				return err
			}
			start := search + i - sceneCardPrefix
			search += i + len(characterMarker)
			card, end, err := read(source, off+int64(start), true)
			if err != nil {
				if end > 0 {
					return err
				}
				continue
			}
			if studio != nil && start > from {
				collectModIDRecords(chunk[from:start], start-from, studio, false)
			}
			embedded(card)
			if end >= next {
				// The character may extend hundreds of MiB beyond the buffer.
				next = end
				from = length
				break
			}
			from = int(end - off)
			search = from + sceneCardPrefix
		}
		if studio != nil && from < length {
			collectModIDRecords(chunk[from:], length-from, studio, false)
		}
		off = next
	}
	return ctx.Err()
}
