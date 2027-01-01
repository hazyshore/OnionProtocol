package desktop

import (
	"context"
	"encoding/binary"
	"math"
	"net/http"
	"sync/atomic"
	"testing"
	"time"
	"unsafe"

	"github.com/gorilla/websocket"
	"golang.org/x/sys/windows"
)

func TestUnityStream(t *testing.T) {
	s := &unitySession{id: t.Name()}
	release, err := s.openSurface()
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	const size = 48 * 4
	address := s.startFrameStream(ctx, size)
	if address == "" {
		t.Fatal("missing loopback stream")
	}
	dial := func(url, origin string, want int) *websocket.Conn {
		t.Helper()
		c, resp, err := websocket.DefaultDialer.Dial(url, http.Header{"Origin": {origin}})
		if resp == nil || resp.StatusCode != want {
			t.Fatalf("unexpected handshake %v: %v", resp, err)
		}
		if c != nil {
			t.Cleanup(func() { c.Close() })
		}
		return c
	}
	const origin = "http://wails.localhost"
	dial(address+"x", origin, 404)
	dial(address, "https://example.invalid", 403)
	conn := dial(address, origin, 101)
	dial(address, origin, 404)
	conn.SetReadDeadline(time.Now().Add(3 * time.Second))
	flag := (*int32)(unsafe.Pointer(&s.surface[0]))
	pose := make([]byte, size)
	for i := range 2 {
		binary.LittleEndian.PutUint32(pose[i*4:], math.Float32bits(2))
	}
	for _, v := range []byte{42, 99} {
		if err := conn.WriteMessage(websocket.BinaryMessage, pose); err != nil {
			t.Fatal(err)
		}
		if result, err := windows.WaitForSingleObject(s.wake, 1500); err != nil || result != windows.WAIT_OBJECT_0 || atomic.LoadInt32(flag) != 1 {
			t.Fatalf("player did not receive pose: %v %v", result, err)
		}
		clear(s.surface[16:32])
		s.surface[16] = v
		atomic.StoreInt32(flag, 2)
		windows.SetEvent(s.reply)
		kind, packed, err := conn.ReadMessage()
		if err != nil || kind != websocket.BinaryMessage || len(packed) != 16 || packed[8] != v || atomic.LoadInt32(flag) != 0 {
			t.Fatalf("bad frame %v: %v", packed, err)
		}
	}
	cancel()
	if _, _, err := conn.ReadMessage(); err == nil {
		t.Fatal("connection survived viewer disposal")
	}
}

func TestUnityPlaybackSlots(t *testing.T) {
	t.Run("legacy", func(t *testing.T) { checkPlaybackSlots(t, false) })
	t.Run("delta", func(t *testing.T) { checkPlaybackSlots(t, true) })
}

func checkPlaybackSlots(t *testing.T, delta bool) {
	s := &unitySession{id: t.Name()}
	release, err := s.openSurface()
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	const size = 48 * 4
	binary.LittleEndian.PutUint32(s.surface[12:], 2)
	address := s.startFrameStream(ctx, size)
	dialer := *websocket.DefaultDialer
	if delta {
		dialer.Subprotocols = []string{unityDeltaProtocol}
	}
	conn, _, err := dialer.Dial(address, http.Header{"Origin": {"http://wails.localhost"}})
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if (conn.Subprotocol() == unityDeltaProtocol) != delta {
		t.Fatal("protocol mismatch", conn.Subprotocol())
	}
	conn.SetReadDeadline(time.Now().Add(5 * time.Second))
	slot := func(i int) []byte { return s.surface[(1+i%2)*unitySurfaceBytes : (2+i%2)*unitySurfaceBytes] }
	flag := func(i int) *int32 { return (*int32)(unsafe.Pointer(&slot(i)[0])) }
	pose := make([]byte, size)
	binary.LittleEndian.PutUint32(pose, math.Float32bits(2))
	binary.LittleEndian.PutUint32(pose[4:], math.Float32bits(2))
	for i := range 3 {
		pose[8] = byte(i + 1)
		if err := conn.WriteMessage(websocket.BinaryMessage, pose); err != nil {
			t.Fatal(err)
		}
	}
	// Both slots can be submitted before either returns. The third pose
	// must wait for the first frame to be packed before it reuses slot 0.
	for i := range 3 {
		deadline := time.Now().Add(2 * time.Second)
		for atomic.LoadInt32(flag(i)) != 1 || i == 0 && atomic.LoadInt32(flag(1)) != 1 {
			if time.Now().After(deadline) {
				t.Fatal("pose did not arrive", i)
			}
			time.Sleep(time.Millisecond)
		}
		if got := slot(i)[24]; got != byte(i+1) {
			t.Fatalf("wrong pose %d at %d", got, i)
		}
		clear(slot(i)[16:32])
		slot(i)[16] = byte(i + 10)
		atomic.StoreInt32(flag(i), 2)
		windows.SetEvent(s.reply)
	}
	display := make([]byte, 16)
	for i := range 3 {
		kind, b, err := conn.ReadMessage()
		if err != nil || kind != websocket.BinaryMessage || len(b) < 4 {
			t.Fatalf("frame %d: %v %v", i, b, err)
		}
		if (binary.LittleEndian.Uint32(b) == unityDeltaMarker) != (delta && i > 0) {
			t.Fatalf("unexpected format for frame %d: %v", i, b)
		}
		decodeTestFrame(t, display, b, 2, 2)
		if display[8] != byte(i+10) {
			t.Fatalf("reordered frame %d: %v", i, display)
		}
	}
	if atomic.LoadInt32((*int32)(unsafe.Pointer(&s.surface[0]))) != 0 {
		t.Fatal("control slot changed")
	}
	if err := conn.WriteMessage(websocket.BinaryMessage, pose[:size-4]); err != nil {
		t.Fatal(err)
	}
	if _, _, err := conn.ReadMessage(); err == nil {
		t.Fatal("accepted partial pose")
	}
}
