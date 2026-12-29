package desktop

import (
	"bytes"
	"encoding/binary"
	"math"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestSkinPreviewFrameLimits(t *testing.T) {
	const base = 48 * 4
	frame := make([]byte, base+4*4+unitySkinFloats*4)
	put := func(i int, v float32) { binary.LittleEndian.PutUint32(frame[i*4:], math.Float32bits(v)) }
	put(0, 800)
	put(1, 600)
	put(47, 64+128)
	put(48, -15)
	put(51, .03)
	put(52, .5)
	put(64, 1)
	if w, _ := unityPoseDimensions(frame, base); w != 800 {
		t.Fatal("valid shoe and skin controls rejected")
	}
	for _, tc := range []struct {
		i int
		v float32
	}{{52, -.01}, {59, 1.1}, {64, .2}, {64, float32(math.NaN())}} {
		old := math.Float32frombits(binary.LittleEndian.Uint32(frame[tc.i*4:]))
		put(tc.i, tc.v)
		if w, _ := unityPoseDimensions(frame, base); w != 0 {
			t.Fatal("accepted invalid skin value", tc)
		}
		put(tc.i, old)
	}
}

func TestSkinScaleRequiresActiveSkinAndFollowsLighting(t *testing.T) {
	const base = 48
	for _, lighting := range []bool{false, true} {
		offset, flags := base+unitySkinFloats, 128|512
		if lighting {
			offset += unityLightingFloats
			flags |= 256
		}
		frame := make([]byte, (offset+unitySkinScaleFloats)*4)
		put := func(i int, value float32) {
			binary.LittleEndian.PutUint32(frame[i*4:], math.Float32bits(value))
		}
		put(0, 720)
		put(1, 800)
		put(47, float32(flags))
		put(offset, .5)
		put(offset+1, 2.5)
		if w, _ := unityPoseDimensions(frame, base*4); w != 720 {
			t.Fatal("valid scale pair rejected")
		}
		if w, _ := unityPoseDimensions(frame[:len(frame)-4], base*4); w != 0 {
			t.Fatal("accepted truncated scale pair")
		}
		for _, bad := range []float32{0, .49, 2.51, float32(math.NaN()), float32(math.Inf(1))} {
			put(offset+1, bad)
			if w, _ := unityPoseDimensions(frame, base*4); w != 0 {
				t.Fatal("invalid scale accepted", bad)
			}
		}
		put(47, 512)
		put(base, 1)
		put(base+1, 1)
		if w, _ := unityPoseDimensions(frame[:(base+2)*4], base*4); w != 0 {
			t.Fatal("scale without skin accepted")
		}
	}
}

func TestSkinPresetRejectsUnknownInputAndExpiredViewer(t *testing.T) {
	app := &App{}
	work := t.TempDir()
	s := &unitySession{id: "active", layout: "{}", state: "ready", work: work, surface: []byte{0}}
	app.unity.active = s
	for _, id := range []string{"active", "closed"} {
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/model/unity?id="+id+"&skin", bytes.NewReader([]byte("not a preset")))
		app.unityFrame(w, req)
		if id == "active" && w.Code != 400 || id == "closed" && w.Code != 410 {
			t.Fatal(w.Code)
		}
	}
	files, err := os.ReadDir(work)
	if err != nil || len(files) != 0 {
		t.Fatal(files, err)
	}
}

func TestLocalPreviewSkinMaps(t *testing.T) {
	path := os.Getenv("ONION_SKIN_ZIP")
	if path == "" {
		t.Skip("set ONION_SKIN_ZIP to test a local NurutekaSkin package")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	app := &App{}
	work := t.TempDir()
	s := &unitySession{id: "active", layout: "{}", state: "ready", work: work, surface: []byte{0}, retained: true}
	app.unity.active = s
	w := httptest.NewRecorder()
	app.unityFrame(w, httptest.NewRequest("POST", "/model/unity?id=active&skin", bytes.NewReader(data)))
	if w.Code != 204 {
		t.Fatal(w.Code, w.Body.String())
	}
	file := filepath.Join(work, "skin-maps.bin")
	buf, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	for _, size := range []uint32{1024, 1024, 512} {
		if len(buf) < 28 {
			t.Fatal("truncated skin maps")
		}
		n := int(binary.LittleEndian.Uint32(buf))
		if n > len(buf)-4 || binary.BigEndian.Uint32(buf[20:]) != size || binary.BigEndian.Uint32(buf[24:]) != size {
			t.Fatal("unexpected map dimensions")
		}
		buf = buf[n+4:]
	}
	if len(buf) != 0 {
		t.Fatal("unexpected extra content")
	}
	s.cleanWork()
	if _, err = os.Stat(file); !os.IsNotExist(err) {
		t.Fatal("map survived viewer shutdown")
	}
}
