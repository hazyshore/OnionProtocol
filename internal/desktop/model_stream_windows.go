package desktop

import (
	"context"
	"crypto/rand"
	"io"
	"net"
	"net/http"
	"sync/atomic"
	"time"
	"unsafe"

	"github.com/gorilla/websocket"
	"golang.org/x/sys/windows"
)

func (s *unitySession) playbackSlotsReady() bool {
	s.frame.RLock()
	defer s.frame.RUnlock()
	return len(s.surface) == unityMappingBytes && atomic.LoadInt32((*int32)(unsafe.Pointer(&s.surface[12]))) == 2
}

// Wails' resource handler copies every response through the UI thread. Keep
// the large binary frames on a private loopback connection for this viewer.
// All controls, including draft uploads, stay on the original app channel.
func (s *unitySession) startFrameStream(ctx context.Context, size int) string {
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return ""
	}
	host := listener.Addr().String()
	path := "/" + rand.Text()
	var connected atomic.Bool
	// Slot order belongs to the player, even if the UI reconnects.
	nextSlot := unitySurfaceBytes
	upgrade := websocket.Upgrader{
		Subprotocols:     []string{unityDeltaProtocol},
		CheckOrigin:      func(r *http.Request) bool { return r.Header.Get("Origin") == "http://wails.localhost" },
		HandshakeTimeout: 2 * time.Second,
		WriteBufferSize:  64 << 10,
	}
	server := &http.Server{ReadHeaderTimeout: 2 * time.Second, IdleTimeout: 5 * time.Second, MaxHeaderBytes: 8192}
	server.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != host || r.URL.RequestURI() != path || !connected.CompareAndSwap(false, true) {
			http.NotFound(w, r)
			return
		}
		defer connected.Store(false)
		conn, err := upgrade.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		if tcp, ok := conn.UnderlyingConn().(*net.TCPConn); ok {
			_ = tcp.SetWriteBuffer(4 << 20)
		}
		stop := context.AfterFunc(ctx, func() { conn.Close() })
		defer stop()
		dual := s.playbackSlotsReady()
		var jobs chan playbackJob
		var drained chan struct{}
		var slots chan int
		if dual {
			jobs = make(chan playbackJob, 2)
			drained = make(chan struct{})
			slots = make(chan int, 2)
			slots <- nextSlot
			slots <- unityMappingBytes - nextSlot
			go func() {
				defer close(drained)
				defer conn.Close()
				var packed []byte
				var delta *unityFrameDelta
				if conn.Subprotocol() == unityDeltaProtocol {
					delta = &unityFrameDelta{}
				}
				for job := range jobs {
					packed = s.collectPlayback(ctx, job, packed, delta)
					if packed == nil {
						return
					}
					// Packed rows are now independent of the mapping. Let Unity
					// reuse this slot while the socket writes the previous frame.
					slots <- job.offset
					conn.SetWriteDeadline(time.Now().Add(2 * time.Second))
					if conn.WriteMessage(websocket.BinaryMessage, packed) != nil {
						return
					}
				}
			}()
			defer func() { close(jobs); <-drained }()
		}
		// Reuse the same buffer for every pose. One spare byte makes ReadFull
		// consume the message boundary even with all trailers present.
		pose := make([]byte, size+unityTrailerBytes+1)
		conn.SetReadLimit(int64(len(pose) - 1))
		for {
			kind, reader, err := conn.NextReader()
			if err != nil || kind != websocket.BinaryMessage {
				return
			}
			n, readErr := io.ReadFull(reader, pose)
			if readErr != io.ErrUnexpectedEOF {
				return
			}
			if dual {
				w, h := unityPoseDimensions(pose[:n], size)
				var offset int
				select {
				case offset = <-slots:
				case <-ctx.Done():
					return
				case <-drained:
					return
				}
				job := playbackJob{offset, w, h}
				if w == 0 || !s.submitPlayback(job, pose[:n]) {
					return
				}
				nextSlot = unityMappingBytes - offset
				jobs <- job
				continue
			}
			status := s.renderPose(pose[:n], size, func(frame []byte) {
				conn.SetWriteDeadline(time.Now().Add(2 * time.Second))
				err = conn.WriteMessage(websocket.BinaryMessage, frame)
			})
			if err != nil || status != http.StatusOK {
				return
			}
		}
	})
	context.AfterFunc(ctx, func() { server.Close() })
	go server.Serve(listener)
	return "ws://" + host + path
}

// One producer and one ordered consumer. RLock protects the mapping lifetime,
// not the pixels. Only the owner indicated by each slot's flag may touch them.
type playbackJob struct{ offset, width, height int }

func (s *unitySession) submitPlayback(job playbackJob, raw []byte) bool {
	s.frame.RLock()
	defer s.frame.RUnlock()
	if s.surface == nil {
		return false
	}
	flag := (*int32)(unsafe.Pointer(&s.surface[job.offset]))
	if atomic.LoadInt32(flag) != 0 {
		return false
	}
	copy(s.surface[job.offset+16:], raw)
	atomic.StoreInt32(flag, 1)
	return windows.SetEvent(s.wake) == nil
}

func (s *unitySession) collectPlayback(ctx context.Context, job playbackJob, packed []byte, delta *unityFrameDelta) []byte {
	s.frame.RLock()
	defer s.frame.RUnlock()
	if s.surface == nil {
		return nil
	}
	flag := (*int32)(unsafe.Pointer(&s.surface[job.offset]))
	deadline := time.Now().Add(5 * time.Second)
	for atomic.LoadInt32(flag) != 2 {
		if ctx.Err() != nil || time.Now().After(deadline) {
			return nil
		}
		if _, err := windows.WaitForSingleObject(s.reply, 20); err != nil {
			return nil
		}
	}
	start := job.offset + 16
	packed = delta.pack(packed, s.surface[start:start+job.width*job.height*4], job.width, job.height)
	atomic.StoreInt32(flag, 0)
	return packed
}
