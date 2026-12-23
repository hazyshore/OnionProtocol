package desktop

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestModelSessionLRU(t *testing.T) {
	var s modelSession
	for _, i := range []byte{1, 2, 3, 1, 4} {
		s.remember([32]byte{i}, []byte{i})
	}
	if len(s.entries) != 3 || s.entries[0].packet[0] != 4 || s.entries[1].packet[0] != 1 || s.entries[2].packet[0] != 3 {
		t.Fatal("unexpected eviction")
	}
	s.clear()
	if s.entries != nil {
		t.Fatal("retained after clear")
	}
}

func TestModelSessionChanges(t *testing.T) {
	if modelMemoryPressure() {
		t.Skip("cache deliberately disabled under memory pressure")
	}
	root := t.TempDir()
	index := filepath.Join(root, "mods.sqlite")
	app := &App{repository: &modRepository{profile: root, database: index}}
	app.model.session.helperDir = filepath.Join(root,"reader")
	defer app.ModelStop()
	cfg := modelFields{"game": "KK", "id": "sha-a", "coordinate": 0, "status": modelFields{"shoesType": 0}}
	calls := 0
	request := func() {
		t.Helper()
		_, err := app.sessionPacket(context.Background(), root, cfg, func(string) {}, func() ([]byte, error) { calls++; return []byte("ok"), nil })
		if err != nil {
			t.Fatal(err)
		}
	}
	check := func(n int) {
		t.Helper()
		request()
		request()
		if calls != n {
			t.Fatalf("got %d reads, expected %d", calls, n)
		}
	}
	check(1)
	cfg["id"] = "sha-b"
	check(2)
	cfg["coordinate"] = 1
	check(3)
	cfg["status"].(modelFields)["shoesType"] = 1
	check(4)
	cfg["boneModifiers"] = []int{2}
	check(5)
	cfg["pieces"] = []modelFields{{"path": "suit.zipmod", "modified": int64(99)}}
	check(6)
	cfg["pieces"].([]modelFields)[0]["modified"] = int64(100)
	check(7)
	for i, p := range []string{index, index + "-wal", filepath.Join(root, "abdata", "chara", "suit.unity3d"), filepath.Join(app.modelRuntimeDir(), modelWorkerName)} {
		if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte("v2"), 0600); err != nil {
			t.Fatal(err)
		}
		check(8 + i)
	}
	app.ModelStop()
	if len(app.model.session.entries) > 0 {
		t.Fatal("stop left cached packets")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := app.sessionPacket(ctx, root, cfg, nil, nil); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	check(12)
}
