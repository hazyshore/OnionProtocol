package desktop

import (
	"bytes"
	"encoding/binary"
	"math/rand/v2"
	"testing"
)

// Decode independently in display order, just like ImageData in the WebView.
func decodeTestFrame(t *testing.T, dst, packet []byte, w, h int) {
	t.Helper()
	if binary.LittleEndian.Uint32(packet) != unityDeltaMarker {
		clear(dst)
		data := packet[4*h:]
		for row := 0; row < h; row++ {
			x := int(binary.LittleEndian.Uint16(packet[4*row:]))
			n := int(binary.LittleEndian.Uint16(packet[4*row+2:]))
			if x+n > w || len(data) < 4*n {
				t.Fatal("invalid row")
			}
			copy(dst[4*((h-1-row)*w+x):], data[:4*n])
			data = data[4*n:]
		}
		if len(data) != 0 {
			t.Fatal("trailing row data")
		}
		return
	}
	last := 0
	for data := packet[4:]; len(data) > 0; {
		if len(data) < 8 {
			t.Fatal("short span")
		}
		x := int(binary.LittleEndian.Uint32(data)) * 4
		n := int(binary.LittleEndian.Uint32(data[4:])) * 4
		if x < last || n == 0 || n > len(data)-8 || x+n > len(dst) {
			t.Fatal("invalid span", x, n)
		}
		copy(dst[x:x+n], data[8:8+n])
		last = x + n
		data = data[8+n:]
	}
}

func TestUnityDeltaLossless(t *testing.T) {
	r := rand.New(rand.NewPCG(47, 91))
	var d unityFrameDelta
	var packet []byte
	for _, size := range [][2]int{{1, 1}, {2, 3}, {3, 2}, {31, 17}, {32, 17}, {33, 17}, {255, 6}, {256, 7}, {257, 29}, {1406, 32}, {4096, 33}, {4096, 17}} {
		w, h := size[0], size[1]
		pixels := make([]byte, w*h*4)
		dst := make([]byte, len(pixels))
		for frame := 0; frame < 30; frame++ {
			switch frame {
			case 0, 7, 15:
				for i := range pixels {
					pixels[i] = byte(r.Uint32())
				}
			case 1, 9: // no changes
			case 8:
				clear(pixels)
			default:
				for i := 0; i < 31; i++ {
					pixels[r.IntN(len(pixels))] = byte(r.Uint32())
				}
				pixels[len(pixels)-1] ^= 128
			}
			packet = d.pack(packet, pixels, w, h)
			if frame == 0 && binary.LittleEndian.Uint32(packet) == unityDeltaMarker {
				t.Fatal("missing reset on size change", size)
			}
			if (frame == 1 || frame == 9) && len(packet) != 4 {
				t.Fatal("unchanged frame payload", len(packet))
			}
			decodeTestFrame(t, dst, packet, w, h)
			for y := 0; y < h; y++ {
				i, j := 4*w*y, 4*w*(h-1-y)
				if !bytes.Equal(pixels[i:i+4*w], dst[j:j+4*w]) {
					t.Fatalf("%dx%d frame %d row %d", w, h, frame, y)
				}
			}
		}
	}
}

func TestUnityDeltaSparseMotion(t *testing.T) {
	var d unityFrameDelta
	const w, h = 1406, 960
	pixels := bytes.Repeat([]byte{12, 45, 67, 23}, w*h)
	d.pack(nil, pixels, w, h)
	for y := 0; y < h; y++ {
		pixels[(y*w+43)*4]++
		pixels[(y*w+1299)*4]++
	}
	var legacy *unityFrameDelta
	raw := legacy.pack(nil, pixels, w, h)
	small := d.pack(nil, pixels, w, h)
	if len(small) >= len(raw)/10 {
		t.Fatalf("expected sparse traffic reduction: %d vs %d", len(small), len(raw))
	}
}

// Exercise the same size and motion every run, independent of the installed
// game. The byte metric includes the span headers and excludes the keyframe.
func BenchmarkUnityFrameTransfer(b *testing.B) {
	const w, h = 1406, 960
	one := bytes.Repeat([]byte{40, 80, 120, 32}, w*h)
	two := bytes.Clone(one)
	for y := 0; y < h; y++ {
		for _, x := range []int{(y * 47) % w, w / 2, (y * 113) % w} {
			two[(y*w+x)*4+3]++
		}
	}
	for _, tc := range []struct {
		name    string
		encoder *unityFrameDelta
	}{{"rows", nil}, {"delta", new(unityFrameDelta)}} {
		b.Run(tc.name, func(b *testing.B) {
			images := [2][]byte{one, two}
			encoder := tc.encoder
			buf := encoder.pack(nil, two, w, h)
			b.ReportAllocs()
			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				buf = encoder.pack(buf, images[i%2], w, h)
			}
			b.ReportMetric(float64(len(buf)), "bytes/frame")
		})
	}
}
