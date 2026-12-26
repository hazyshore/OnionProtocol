package desktop

import (
	"bytes"
	"encoding/binary"
	"math"
	"net/http/httptest"
	"testing"
)

func TestUnityPackRows(t *testing.T) {
	var packed []byte
	for _, width := range []int{1, 2, 17, 1795, 1796, 4096} {
		const height = 5
		stride := width * 4
		pixels := make([]byte, stride*height)
		pixels[stride] = 255
		pixels[stride*3-1] = 255
		pixels[stride*3+width/2*4] = 122
		for i := stride * 4; i < len(pixels); i++ {
			pixels[i] = byte(i)
		}
		packed = unityPackRows(packed, pixels, width, height)
		result := make([]byte, len(pixels))
		offset := 4 * height
		for y := 0; y < height; y++ {
			x := int(binary.LittleEndian.Uint16(packed[4*y:])) * 4
			n := int(binary.LittleEndian.Uint16(packed[4*y+2:])) * 4
			if x+n > stride {
				t.Fatalf("Row overflow %d at %d", width, y)
			}
			copy(result[y*stride+x:], packed[offset:offset+n])
			offset += n
		}
		if offset != len(packed) || !bytes.Equal(result, pixels) {
			t.Fatalf("Round trip at width %d", width)
		}
	}
}

func TestUnityFrameTrailers(t *testing.T) {
	// A valid request reaches the detached surface (410). Malformed frames
	// must be rejected before attempting to touch the mapping (400).
	app := &App{}
	const base = 48 + 1 + 10
	app.unity.active = &unitySession{id: "direct", layout: "{}", state: "ready", poseSize: base * 4}
	check := func(flags float32, floats int, bad bool, want int) {
		t.Helper()
		raw := make([]byte, floats*4)
		for _, i := range []int{0, 1} {
			binary.LittleEndian.PutUint32(raw[i*4:], math.Float32bits(32))
		}
		binary.LittleEndian.PutUint32(raw[47*4:], math.Float32bits(flags))
		if bad {
			binary.LittleEndian.PutUint32(raw[base*4:], math.Float32bits(float32(math.NaN())))
		}
		r := httptest.NewRequest("POST", "/model/unity?id=direct", bytes.NewReader(raw))
		w := httptest.NewRecorder()
		app.unityFrame(w, r)
		if w.Code != want {
			t.Fatalf("flags %g with %d floats got %d, want %d", flags, floats, w.Code, want)
		}
	}
	for flags := 0; flags < 64; flags++ {
		n := base
		for bit, extra := range []int{5, 5, 4, 14, 1, 3} {
			if flags&(1<<bit) != 0 {
				n += extra
			}
		}
		check(float32(flags), n, false, 410)
		check(float32(flags), n-1, false, 400)
		check(float32(flags), n+1, false, 400)
	}
	check(8, base+14, true, 400)
	check(16, base+1, true, 400)
	check(32, base, false, 400)
	check(32, base+3, true, 400)
	check(64, base, false, 400)
	check(8.5, base+14, false, 400)
}
