package desktop

import (
	"bytes"
	"encoding/binary"
)

// One encoder per ordered playback connection. Still frames, picks and HTTP
// fallback never participate in this history. The first frame and every
// size change use the original independent bottom-up row format.
const unityDeltaProtocol = "onion.rgba.v1"
const unityDeltaMarker uint32 = 0xffffffff // impossible width in a row header

type unityFrameDelta struct {
	previous []byte
	width    int
}

// Each span has a top-down pixel offset, a pixel count, then raw RGBA.
// Compare whole blocks instead of walking individual pixels. Coalesce
// adjacent dirty blocks so a moving character costs about one span per row.
func (d *unityFrameDelta) pack(dst, pixels []byte, width, height int) []byte {
	if d == nil || d.width != width || len(d.previous) != len(pixels) {
		if d != nil {
			d.width = width
			d.previous = append(d.previous[:0], pixels...)
		}
		return unityPackRows(dst, pixels, width, height)
	}
	dst = binary.LittleEndian.AppendUint32(dst[:0], unityDeltaMarker)
	stride := width * 4
	const block = 64
	for y := height - 1; y >= 0; y-- {
		pos := y * stride
		row := pixels[pos : pos+stride]
		base := d.previous[pos : pos+stride]
		if bytes.Equal(row, base) {
			continue
		}
		start := -1
		for x := 0; x < stride; {
			end := min(x+block, stride)
			if start < 0 && x+8*block <= stride && bytes.Equal(row[x:x+8*block], base[x:x+8*block]) {
				x += 8 * block
				continue
			}
			if !bytes.Equal(row[x:end], base[x:end]) {
				if start < 0 {
					start = x
				}
			} else if start >= 0 {
				dst = appendUnitySpan(dst, row, base, start, x, (height-1-y)*width)
				start = -1
			}
			x = end
		}
		if start >= 0 {
			dst = appendUnitySpan(dst, row, base, start, stride, (height-1-y)*width)
		}
	}
	return dst
}

func appendUnitySpan(dst, row, base []byte, start, end, offset int) []byte {
	// Particle edges often change only a few pixels in the first or last
	// block. Trim these cheaply and keep adjacent pixels in one copy.
	for end-start >= 32 && bytes.Equal(row[start:start+32], base[start:start+32]) {
		start += 32
	}
	for end-start >= 32 && bytes.Equal(row[end-32:end], base[end-32:end]) {
		end -= 32
	}
	for end-start >= 8 && binary.LittleEndian.Uint64(row[start:]) == binary.LittleEndian.Uint64(base[start:]) {
		start += 8
	}
	for end-start >= 8 && binary.LittleEndian.Uint64(row[end-8:]) == binary.LittleEndian.Uint64(base[end-8:]) {
		end -= 8
	}
	dst = binary.LittleEndian.AppendUint32(dst, uint32(offset+start/4))
	dst = binary.LittleEndian.AppendUint32(dst, uint32((end-start)/4))
	dst = append(dst, row[start:end]...)
	copy(base[start:end], row[start:end])
	return dst
}

func unityPackRows(dst, pixels []byte, width, height int) []byte {
	size := 4 * height
	if cap(dst) < size {
		dst = make([]byte, size, size+len(pixels)/5)
	}
	dst = dst[:size]
	stride := width * 4
	// Compare transparent margins in vectorized blocks. The scalar tail
	// preserves the wire format, including odd widths and empty rows.
	var zero [256]byte
	for y := 0; y < height; y++ {
		row := pixels[y*stride : (y+1)*stride]
		l, r := 0, stride
		for l+len(zero) <= r && bytes.Equal(row[l:l+len(zero)], zero[:]) {
			l += len(zero)
		}
		for r-len(zero) >= l && bytes.Equal(row[r-len(zero):r], zero[:]) {
			r -= len(zero)
		}
		for l+8 <= r && binary.LittleEndian.Uint64(row[l:]) == 0 {
			l += 8
		}
		for r-8 >= l && binary.LittleEndian.Uint64(row[r-8:]) == 0 {
			r -= 8
		}
		binary.LittleEndian.PutUint16(dst[4*y:], uint16(l/4))
		binary.LittleEndian.PutUint16(dst[4*y+2:], uint16((r-l)/4))
		dst = append(dst, row[l:r]...)
	}
	return dst
}
