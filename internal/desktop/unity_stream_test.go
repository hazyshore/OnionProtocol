//go:build unityprobe

package desktop

import (
	"io"
	"os"
	"path/filepath"
	"testing"
)

// Runs only on a configured machine, using copies with the same filename.
func TestUnityReopenLocal(t *testing.T) {
	a, b := os.Getenv("ONION_CACHE_A"), os.Getenv("ONION_CACHE_B")
	if a == "" || b == "" {
		t.Skip("local independent reader test")
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "same.png")
	copyCard := func(src string) {
		t.Helper()
		input, err := os.Open(src)
		if err != nil {
			t.Fatal(err)
		}
		defer input.Close()
		output, err := os.Create(path)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = io.Copy(output, input); err != nil {
			output.Close()
			t.Fatal(err)
		}
		if err = output.Close(); err != nil {
			t.Fatal(err)
		}
	}
	user, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	base := filepath.Join(user, "OnionProtocol")
	open := func(wantHit bool) string {
		t.Helper()
		app := &App{repository: newModRepository(filepath.Join(base, "V3"), filepath.Join(base, "cache"), legacyModConfig(base))}
		defer app.ModelStop()
		cache := &unityCache{dir: filepath.Join(dir, "packets")}
		app.model.session.persistent = cache
		info, err := app.ModelOpen(path, 0)
		if err != nil {
			t.Fatal(err)
		}
		if err = cache.commit(); err != nil {
			t.Fatal(err)
		}
		t.Logf("%s hit=%v", info.Title, cache.hit)
		if cache.hit != wantHit {
			t.Fatal("unexpected packet reuse")
		}
		return info.Title
	}
	copyCard(a)
	first := open(false)
	if first != open(true) {
		t.Fatal("reopen changed character")
	}
	copyCard(b)
	if first == open(false) {
		t.Fatal("replaced file still returned the old character")
	}
}

func TestUnityPersistentCache(t *testing.T) {
	dir := t.TempDir()
	scope, key := [32]byte{1}, [32]byte{9}
	c := unityCache{dir: dir}
	data := []byte("{\"ok\":true,\"test\":1}")
	c.pending(scope, key, data)
	if c.lookup(scope, key) != nil {
		t.Fatal("pending entry escaped before conversion")
	}
	if err := c.commit(); err != nil {
		t.Fatal(err)
	}
	if string(c.lookup(scope, key)) != string(data) {
		t.Fatal("missed valid entry")
	}
	if c.lookup(key, scope) != nil || c.lookup(scope, scope) != nil || c.lookup(key, key) != nil {
		t.Fatal("stale packet")
	}
	file := filepath.Join(dir, unityKey(scope, key))
	raw, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	raw[len(raw)-2] = '2'
	if err = os.WriteFile(file, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if c.lookup(scope, key) != nil {
		t.Fatal("accepted tampered packet")
	}
	if err = os.WriteFile(filepath.Join(dir, "other.packet"), []byte("not ours"), 0600); err != nil {
		t.Fatal(err)
	}
	for i := byte(0); i < 7; i++ {
		c.pending(scope, [32]byte{i}, data)
		if err = c.commit(); err != nil {
			t.Fatal(err)
		}
	}
	entries, err := os.ReadDir(dir)
	if err != nil || len(entries) != 5 {
		t.Fatalf("expected four entries plus a user file, got %v", entries)
	}
	if _, err = os.Stat(filepath.Join(dir, "other.packet")); err != nil {
		t.Fatal(err)
	}
}

func TestUnityStreamInvalidCard(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "request.json"), []byte("{\"cards\":[\"invalid.png\"]}"), 0600); err != nil {
		t.Fatal(err)
	}
	if StreamPreviewBatch(dir) == nil {
		t.Fatal("bad input accepted")
	}
	if _, err := os.Stat(filepath.Join(dir, "failed.txt")); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(dir, "card1.ready")); !os.IsNotExist(err) {
		t.Fatal("published incomplete scene")
	}
}
