package desktop

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/binary"
	"hash/crc32"
	"image"
	"image/png"
	"math"
	"net/http/httptest"
	"testing"
	"time"

	"golang.org/x/sys/windows"
)

func TestCardFeedStaysNamedUntilReaderFinishes(t *testing.T) {
	id := rand.Text()
	view, release := newCardFeed(id)
	if view == nil {
		t.Fatal("cannot create feed")
	}
	defer release()
	name, _ := windows.UTF16PtrFromString("Local\\OnionCardTextures-" + id)
	h, err := windows.CreateFileMapping(windows.InvalidHandle, nil, windows.PAGE_READWRITE, 0, cardFeedBytes, name)
	if h != 0 {
		defer windows.CloseHandle(h)
	}
	if err != windows.ERROR_ALREADY_EXISTS {
		t.Fatalf("lost named mapping: %v", err)
	}
	var data bytes.Buffer
	if err := png.Encode(&data, image.NewRGBA(image.Rect(0, 0, 512, 512))); err != nil {
		t.Fatal(err)
	}
	publishCardTextures(view, modelMaterialSet{edits: []byte(`{"value":"KKUTS"}`), textures: map[string]modelTexture{
		"original": {data.Bytes(), "image/png"}, "invalid": {[]byte("bad"), "image/png"}, "jpeg": {data.Bytes(), "image/jpeg"},
	}})
	word := func(i int) int { return int(binary.LittleEndian.Uint32(view[i:])) }
	if word(0) != data.Len()+21 || word(8) != 3 || word(13) != data.Len() || word(17) != 1 || !bytes.Equal(view[21:word(0)], data.Bytes()) {
		t.Fatal("unexpected card texture feed")
	}
}

func TestCardFeedPrioritizesLargeMapsWithinBudget(t *testing.T) {
	// A valid PNG header suffices for the producer; Unity still validates
	// the whole file against the final scene before adopting a hint.
	makeHeader := func(side int) []byte {
		var b bytes.Buffer
		if err := png.Encode(&b, image.NewRGBA(image.Rect(0, 0, 1, 1))); err != nil {
			t.Fatal(err)
		}
		raw := b.Bytes()
		binary.BigEndian.PutUint32(raw[16:], uint32(side))
		binary.BigEndian.PutUint32(raw[20:], uint32(side))
		binary.BigEndian.PutUint32(raw[29:], crc32.ChecksumIEEE(raw[12:29]))
		return raw
	}
	small, large := makeHeader(2048), makeHeader(4096)
	set := modelMaterialSet{textures: map[string]modelTexture{"small": {small, "image/png"}, "large": {large, "image/png"}, "excess": {makeHeader(8192), "image/png"}}}
	view := make([]byte, largeCardFeedBytes)
	publishCardTextures(view[:cardFeedBytes], set)
	if int(binary.LittleEndian.Uint32(view)) != 12+len(small) || !bytes.Equal(view[12:12+len(small)], small) {
		t.Fatal("small feed should skip 4K maps")
	}
	publishCardTextures(view, set)
	if int(binary.LittleEndian.Uint32(view)) != 20+len(small)+len(large) || !bytes.Equal(view[12:12+len(large)], large) {
		t.Fatal("unexpected large feed ordering")
	}
}

func TestUnitySwitchWaitsForDetachedPlayer(t *testing.T) {
	app := &App{}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	first := &unitySession{id: "first", cancel: cancel, done: make(chan struct{})}
	app.unity.active, app.unity.last = first, first.done
	app.ModelUnityStop("stale")
	if ctx.Err() != nil || app.unity.active != first {
		t.Fatal("stale stop cancelled current player")
	}
	app.ModelUnityStop(first.id)
	if ctx.Err() == nil || app.unity.active != nil {
		t.Fatal("player not detached")
	}
	// A second request can be cancelled before its player ever starts.
	next := &unitySession{previous: app.unity.last, done: make(chan struct{})}
	go next.finish()
	select {
	case <-next.done:
		t.Fatal("lost the previous player's shutdown barrier")
	case <-time.After(20 * time.Millisecond):
	}
	first.finish()
	select {
	case <-next.done:
	case <-time.After(time.Second):
		t.Fatal("switch still blocked after player exit")
	}
}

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
	for flags := 0; flags < 512; flags++ {
		n := base
		for bit, extra := range []int{5, 5, 4, 14, 1, 3, 4, unitySkinFloats, unityLightingFloats} {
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
	check(64, base+4, true, 400)
	check(128, base+4, false, 400)
	check(128, base+unitySkinFloats, true, 400)
	check(256, base, false, 400)
	check(256, base+unityLightingFloats, true, 400)
	check(512, base, false, 400)
	for _, mode := range []int{1, 2, 3} {
		check(float32(mode<<11|8), base+14, false, 410)
		check(float32(mode<<11|8), base+13, false, 400)
	}
	check(8192, base, false, 400)
	check(8.5, base+14, false, 400)
}

func TestUnityFilterTrailer(t *testing.T) {
	const base = 48
	raw := make([]byte, (base+14+2)*4)
	put := func(i int, v float32) { binary.LittleEndian.PutUint32(raw[4*i:], math.Float32bits(v)) }
	put(0, 64)
	put(1, 64)
	put(47, 8|8192)
	for _, tc := range []struct {
		rev, mix float32
		ok       bool
	}{
		{1, 0, true}, {2, 1, true}, {0, .5, false}, {.5, 1, false}, {1, 1.1, false}, {1, -.1, false}, {1, float32(math.NaN()), false},
	} {
		put(base+14, tc.rev)
		put(base+15, tc.mix)
		w, _ := unityPoseDimensions(raw, base*4)
		if (w == 64) != tc.ok {
			t.Fatal(tc, w)
		}
	}
}

func TestUnitySoftGlowTrailer(t *testing.T) {
	// A filter pair and advanced lighting can be active at the same time.
	const start = 48 + 14 + unityLightingFloats + 2
	raw := make([]byte, (start+unitySoftGlowFloats)*4)
	put := func(i int, v float32) { binary.LittleEndian.PutUint32(raw[4*i:], math.Float32bits(v)) }
	put(0, 128)
	put(1, 64)
	put(47, 8|256|8192|16384)
	put(start-2, 1)
	for i := 0; i < unitySoftGlowFloats; i++ {
		put(start+i, .5)
	}
	check := func(data []byte, want int) {
		t.Helper()
		if width, _ := unityPoseDimensions(data, 48*4); width != want {
			t.Fatalf("width %d want %d", width, want)
		}
	}
	check(raw, 128)
	check(raw[:len(raw)-4], 0)
	for i := 0; i < unitySoftGlowFloats; i++ {
		for _, bad := range []float32{-.1, 1.1, float32(math.NaN())} {
			put(start+i, bad)
			check(raw, 0)
		}
		put(start+i, 1)
	}
	check(raw, 128)
	put(47, 16384)
	check(raw[:(48+unitySoftGlowFloats)*4], 0)
}

func TestUnityParticleTrailer(t *testing.T) {
	const start = 48 + 14 + unityLightingFloats + 2 + unitySoftGlowFloats
	raw := make([]byte, (start+unityParticleFloats)*4)
	put := func(i int, v float32) { binary.LittleEndian.PutUint32(raw[4*i:], math.Float32bits(v)) }
	put(0, 128)
	put(1, 64)
	put(47, 8|256|8192|16384|32768)
	put(48+14+unityLightingFloats, 1)
	settings := [unityParticleFloats]float32{.47, .55, .68, .95, 90, -.41, 31, 3, 1, .5, .1, .4, -20, .5, 1, .2, .3, .6, 3}
	for i, v := range settings {
		put(start+i, v)
	}
	check := func(data []byte, want int) {
		t.Helper()
		if width, _ := unityPoseDimensions(data, 48*4); width != want {
			t.Fatalf("width %d want %d", width, want)
		}
	}
	check(raw, 128)
	put(47, 8|256|8192|16384|32768|131072)
	check(raw, 128)
	put(47, 131072)
	check(raw[:48*4], 0)
	put(47, 8|256|8192|16384|32768|131072)
	check(raw[:len(raw)-4], 0)
	for i, bad := range [unityParticleFloats]float32{1.1, -1, 1.1, -1, -1e8, float32(math.Inf(-1)), float32(math.NaN()), 0, -1, -1, -1, -1, 1e8, -1, -1, -1, -1, -1, .5} {
		put(start+i, bad)
		check(raw, 0)
		put(start+i, settings[i])
	}
	put(47, 32768)
	check(raw[:(48+unityParticleFloats)*4], 0)
}

func TestUnityPhotoTrailer(t *testing.T) {
	const start = 48 + 14 + unityLightingFloats + 2 + unitySoftGlowFloats + unityParticleFloats
	raw := make([]byte, (start+unityPhotoFloats+unityUVHeader+1)*4)
	put := func(i int, v float32) { binary.LittleEndian.PutUint32(raw[i*4:], math.Float32bits(v)) }
	flags := float32(8 | 256 | 8192 | 16384 | 32768 | 65536 | 1024)
	put(0, 256)
	put(1, 256)
	put(47, flags)
	put(48+14+unityLightingFloats, 1)
	put(start-unityParticleFloats+7, 4)
	put(start+10, 1)
	put(start+12, 4)
	put(start+25, 300)
	put(start+26, 3)
	uv := start + unityPhotoFloats
	put(uv+8, 1)
	put(uv+9, 1)
	put(uv+10, 1)
	put(uv+11, 4096)
	check := func(body []byte, want int) {
		t.Helper()
		if w, _ := unityPoseDimensions(body, 48*4); w != want {
			t.Fatalf("width %d want %d", w, want)
		}
	}
	check(raw, 256)
	check(raw[:len(raw)-4], 0)
	for _, bad := range []struct {
		i int
		v float32
	}{{10, .5}, {12, 5}, {12, 3}, {12, 2.2}, {22, -1}, {23, 1.01}, {24, float32(math.NaN())}, {25, -.1}, {26, -1}, {26, 0}, {26, 1.4}} {
		offset := start + bad.i
		old := math.Float32frombits(binary.LittleEndian.Uint32(raw[offset*4:]))
		put(offset, bad.v)
		check(raw, 0)
		put(offset, old)
	}
	put(start+12, 2)
	put(start+26, 0)
	check(raw, 256)
	put(47, 65536)
	check(raw[:(48+unityPhotoFloats)*4], 0)
}

func TestUnityUVMarkerTrailer(t *testing.T) {
	const start = 48 + unitySkinFloats + unityLightingFloats + unitySkinScaleFloats
	raw := make([]byte, (start+unityUVHeader+2)*4)
	put := func(i int, value float32) { binary.LittleEndian.PutUint32(raw[4*i:], math.Float32bits(value)) }
	put(0, 960)
	put(1, 720)
	put(47, 128+256+512+1024)
	put(start-2, 1)
	put(start-1, 1)
	header := []float32{.5, .25, -.5, 1, 1, 0, 1, 0, 1, .5, 2, 4096, 4097}
	for i, v := range header {
		put(start+i, v)
	}
	if w, h := unityPoseDimensions(raw, 48*4); w != 960 || h != 720 {
		t.Fatal("valid marker with skin scales rejected")
	}
	for _, tc := range []struct {
		i int
		v float32
	}{{0, -1}, {1, 1.2}, {2, float32(math.NaN())}, {6, .5}, {8, 0}, {10, 257}, {10, 1}, {11, 0}, {12, 4096.5}} {
		put(start+tc.i, tc.v)
		if w, _ := unityPoseDimensions(raw, 48*4); w != 0 {
			t.Fatalf("accepted invalid marker field %d = %v", tc.i, tc.v)
		}
		put(start+tc.i, header[tc.i])
	}
	if w, _ := unityPoseDimensions(raw[:len(raw)-4], 48*4); w != 0 {
		t.Fatal("accepted truncated slot list")
	}
}

func TestUnityAdvancedLightingTrailer(t *testing.T) {
	const start = 48 + unitySkinFloats
	raw := make([]byte, (start+unityLightingFloats)*4)
	put := func(i int, value float32) { binary.LittleEndian.PutUint32(raw[4*i:], math.Float32bits(value)) }
	put(0, 640)
	put(1, 480)
	put(47, 128+256)
	put(start-1, 1)
	for i, v := range []float32{.52, .4, .42, .35, .4, .42, .36, 1} {
		put(start+i, v)
	}
	if w, h := unityPoseDimensions(raw, 48*4); w != 640 || h != 480 {
		t.Fatal("combined preview controls rejected")
	}
	for i := 0; i < unityLightingFloats; i++ {
		for _, invalid := range []float32{-.01, 1.01, float32(math.NaN()), float32(math.Inf(1))} {
			put(start+i, invalid)
			if w, _ := unityPoseDimensions(raw, 48*4); w != 0 {
				t.Fatal("invalid lighting parameter", i, invalid)
			}
		}
		put(start+i, 0)
	}
	put(start+unityLightingFloats-1, .5)
	if w, _ := unityPoseDimensions(raw, 48*4); w != 0 {
		t.Fatal("invalid sample quality accepted")
	}
}

func TestUnityShoePoseLimits(t *testing.T) {
	const base = 48 * 4
	frame := make([]byte, base+16)
	put := func(i int, value float32) {
		binary.LittleEndian.PutUint32(frame[i*4:], math.Float32bits(value))
	}
	put(0, 320)
	put(1, 200)
	put(47, 64)
	for _, p := range [][4]float32{{25, 10, -30, .04}, {90, -90, 90, -.1}, {0, 0, 0, .5},
		{91, 0, 0, 0}, {0, -91, 0, 0}, {0, 0, 91, 0}, {0, 0, 0, -.11}, {0, 0, 0, .51}} {
		for i, v := range p {
			put(48+i, v)
		}
		w, _ := unityPoseDimensions(frame, base)
		if (w > 0) != (p[0] <= 90 && p[1] >= -90 && p[2] <= 90 && p[3] >= -.1 && p[3] <= .5) {
			t.Errorf("unexpected result for shoe pose %v: %d", p, w)
		}
	}
}
