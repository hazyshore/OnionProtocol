package desktop

import (
	"encoding/binary"
	"errors"
	"io"
	"strings"
)

// A large KKEx block can contain textures unrelated to completion. Walk
// MessagePack headers without reading their payloads and decode only UAR and
// MaterialShaderList, as V2 does.
func completionReadKKEx(block *io.SectionReader) (any, error) {
	if block.Size() <= 8<<20 {
		raw, err := readModCardRange(block, 0, block.Size())
		if err != nil {
			return nil, err
		}
		if value, err := mpDecodeBorrowed(raw); err == nil {
			return value, nil
		}
	}
	r := completionMPReader{block: block}
	kind, count, err := r.header()
	if err != nil || kind != 'm' {
		return nil, errCompletionKKEx
	}
	result := map[string]any{}
	for range count {
		key, err := r.key(1)
		if err != nil {
			return nil, err
		}
		switch name := strings.ToLower(strings.TrimSpace(key)); {
		case name == editorMaterialID:
			var shaderBytes []byte
			if err := r.walk(1, func(key string, kind byte, offset, size int64) error {
				if key == "MaterialShaderList" && kind == 'b' && shaderBytes == nil {
					buf, err := readModCardRange(block, offset, size)
					shaderBytes = buf
					return err
				}
				return nil
			}); err != nil {
				return nil, err
			}
			result[editorMaterialID] = map[string]any{"MaterialShaderList": shaderBytes}
		case isModResolverKey(name) || name == "com.bepis.bepinex.sideloader" || strings.Contains(name, "universalautoresolver"):
			start := r.offset
			if err := r.walk(1, nil); err != nil {
				return nil, err
			}
			if r.offset-start <= cardMPMaxBlob {
				raw, err := readModCardRange(block, start, r.offset-start)
				if err != nil {
					return nil, err
				}
				if plugin, err := mpDecodeBorrowed(raw); err == nil {
					result[name] = plugin
				}
			}
		default:
			if err := r.walk(1, nil); err != nil {
				return nil, err
			}
		}
	}
	return result, nil
}

var errCompletionKKEx = errors.New("无法解析 KKEx MessagePack")

type completionMPReader struct {
	block         *io.SectionReader
	offset, nodes int64
	window        [8192]byte
	windowStart   int64
	windowSize    int
}

func (r *completionMPReader) take(p []byte) error {
	// Parse neighboring headers from a single read. Large skipped blobs only
	// move the cursor; the next header refills the window at its own offset.
	if len(p) > len(r.window) || int64(len(p)) > r.block.Size()-r.offset {
		return errCompletionKKEx
	}
	start := int(r.offset - r.windowStart)
	if start+len(p) > r.windowSize {
		n := min(int64(len(r.window)), r.block.Size()-r.offset)
		if _, err := r.block.ReadAt(r.window[:n], r.offset); err != nil {
			return err
		}
		r.windowStart, r.windowSize, start = r.offset, int(n), 0
	}
	copy(p, r.window[start:start+len(p)])
	r.offset += int64(len(p))
	return nil
}

func (r *completionMPReader) skip(size int64) error {
	if size < 0 || size > r.block.Size()-r.offset {
		return errCompletionKKEx
	}
	r.offset += size
	return nil
}

func (r *completionMPReader) header() (byte, int64, error) {
	r.nodes++
	if r.nodes > 2_000_000 {
		return 0, 0, errCompletionKKEx
	}
	var scratch [4]byte
	if err := r.take(scratch[:1]); err != nil {
		return 0, 0, err
	}
	tag := scratch[0]
	switch {
	case tag <= 0x7f || tag >= 0xe0 || tag == 0xc0 || tag == 0xc2 || tag == 0xc3:
		return 'p', 0, nil
	case tag >= 0xa0 && tag <= 0xbf:
		return 's', int64(tag & 31), nil
	case tag >= 0x90 && tag <= 0x9f:
		return 'a', int64(tag & 15), nil
	case tag >= 0x80 && tag <= 0x8f:
		return 'm', int64(tag & 15), nil
	}
	switch tag {
	case 0xca, 0xce, 0xd2:
		return 'p', 4, nil
	case 0xcb, 0xcf, 0xd3:
		return 'p', 8, nil
	case 0xcc, 0xd0:
		return 'p', 1, nil
	case 0xcd, 0xd1:
		return 'p', 2, nil
	case 0xd4, 0xd5, 0xd6, 0xd7, 0xd8:
		return 'p', 1 + 1<<uint(tag-0xd4), nil
	}
	var kind byte
	var width int
	switch tag {
	case 0xc4, 0xc5, 0xc6:
		kind, width = 'b', 1<<uint(tag-0xc4)
	case 0xc7, 0xc8, 0xc9:
		kind, width = 'x', 1<<uint(tag-0xc7)
	case 0xd9, 0xda, 0xdb:
		kind, width = 's', 1<<uint(tag-0xd9)
	case 0xdc, 0xdd:
		kind, width = 'a', 2<<uint(tag-0xdc)
	case 0xde, 0xdf:
		kind, width = 'm', 2<<uint(tag-0xde)
	default:
		return 0, 0, errCompletionKKEx
	}
	clear(scratch[:])
	if err := r.take(scratch[4-width:]); err != nil {
		return 0, 0, err
	}
	size := int64(binary.BigEndian.Uint32(scratch[:]))
	if kind == 'x' {
		size++
	}
	if (kind == 'a' || kind == 'm') && size > cardMPMaxContainer {
		return 0, 0, errCompletionKKEx
	}
	return kind, size, nil
}

func (r *completionMPReader) key(depth int) (string, error) {
	kind, size, err := r.header()
	if err != nil {
		return "", err
	}
	if kind == 's' && size <= 256 {
		var raw [256]byte
		err := r.take(raw[:size])
		return string(raw[:size]), err
	}
	return "", r.body(kind, size, depth, nil)
}

type completionMPVisit func(key string, kind byte, offset, size int64) error

func (r *completionMPReader) walk(depth int, visit completionMPVisit) error {
	kind, size, err := r.header()
	if err != nil {
		return err
	}
	return r.body(kind, size, depth, visit)
}

func (r *completionMPReader) body(kind byte, size int64, depth int, visit completionMPVisit) error {
	if depth > cardMPMaxDepth {
		return errCompletionKKEx
	}
	switch kind {
	case 'a':
		for range size {
			if err := r.walk(depth+1, visit); err != nil {
				return err
			}
		}
	case 'm':
		for range size {
			key, err := r.key(depth + 1)
			if err != nil {
				return err
			}
			kind, size, err := r.header()
			if err != nil {
				return err
			}
			if visit != nil && key != "" {
				if err := visit(key, kind, r.offset, size); err != nil {
					return err
				}
			}
			if err := r.body(kind, size, depth+1, visit); err != nil {
				return err
			}
		}
	default:
		return r.skip(size)
	}
	return nil
}
