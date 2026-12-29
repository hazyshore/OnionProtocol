package desktop

import (
	"context"
	"encoding/binary"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
	"unsafe"
)

func TestUnityReuseKey(t *testing.T) {
	base, work, root := t.TempDir(), t.TempDir(), t.TempDir()
	bep := filepath.Join(root, "BepInEx")
	write := func(path, data string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
	}
	player := filepath.Join(base, "native", "Player")
	write(filepath.Join(player, "OnionPreview.exe"), "player")
	write(filepath.Join(player, "OnionPreview_Data", "Managed", "Onion.Preview.dll"), "player logic")
	dll := filepath.Join(bep, "plugins", "sample.dll")
	write(dll, "one")
	choices := UnityPluginChoices{Enabled: []string{"api"}}
	key := func() string { return unityReuseKey(base, root, "kk", bep, work, choices, nil) }
	before := key()
	write(filepath.Join(work, "request.json"), "another card")
	if before == "" || before != key() {
		t.Fatal("a new card changed the player configuration")
	}
	check := func() {
		t.Helper()
		next := key()
		if next == "" || next == before {
			t.Fatal("configuration change missed")
		}
		before = next
	}
	choices.Trusted = []string{"new approval"}
	check()
	choices.Enabled = append(choices.Enabled, "material")
	check()
	write(dll, "new version")
	check()
	for _, file := range []string{"local-plugins.json", "grade.rgb", "az.json"} {
		write(filepath.Join(work, file), "one")
		check()
		write(filepath.Join(work, file), "two")
		check()
	}
	for _, other := range []string{unityReuseKey(base, root, "kks", bep, work, choices, nil), unityReuseKey(base, root+"2", "kk", bep, work, choices, nil)} {
		if other == before {
			t.Fatal("player reused across installations")
		}
	}
}

func TestUnityParkAndStop(t *testing.T) {
	a := &App{}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	s := &unitySession{id: "active", cancel: cancel}
	a.unity.active = s
	a.ModelUnityPark("obsolete")
	if ctx.Err() != nil || s.park.Load() {
		t.Fatal("obsolete handoff")
	}
	a.ModelUnityPark(s.id)
	if ctx.Err() == nil || !s.park.Load() || a.unity.active != nil {
		t.Fatal("still active after handoff")
	}
	pool := &a.unity.pool
	_, generation := pool.take()
	pool.clear()
	if pool.put(&unityPlayer{}, generation) {
		t.Fatal("stop allowed a late player to be parked")
	}
}

func TestUnityResumeHandshake(t *testing.T) {
	if modelMemoryPressure() {
		t.Skip("reuse deliberately disabled under memory pressure")
	}
	s := &unitySession{id: "new", work: t.TempDir()}
	prior := &unitySession{surface: make([]byte, 1024)}
	p := &unityPlayer{key: "compatible", finished: make(chan struct{}), scenes: 1}
	released := false
	prior.detachPlayer(p, func() { released = true })
	if prior.surface != nil || p.resume(context.Background(), s, "changed") {
		t.Fatal("old surface or mismatched player retained")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	p.signal(-3)
	received := make(chan string, 1)
	control := p.control
	go func() {
		for atomic.LoadInt32((*int32)(unsafe.Pointer(&control[0]))) != -4 {
			select {
			case <-ctx.Done():
				return
			case <-time.After(time.Millisecond):
			}
		}
		n := binary.LittleEndian.Uint32(control[4:])
		received <- string(control[16 : 16+n])
		_ = os.WriteFile(filepath.Join(s.work, "attached"), []byte("1"), 0600)
	}()
	if !p.resume(ctx, s, p.key) || !released || p.control != nil || p.scenes != 2 {
		t.Fatal("failed handoff")
	}
	if got := <-received; got != s.id+"\x00"+s.work {
		t.Fatalf("bad target %q", got)
	}
}

func TestUnityParkedPlayerExited(t *testing.T) {
	p := &unityPlayer{key: "old", control: make([]byte, 128), finished: make(chan struct{})}
	close(p.finished)
	if p.resume(context.Background(), &unitySession{id: "next"}, p.key) {
		t.Fatal("accepted exited player")
	}
}
