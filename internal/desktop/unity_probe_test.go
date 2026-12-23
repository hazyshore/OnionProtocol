//go:build unityprobe

package desktop

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// Compare the same clothed character in both games without modifying a source card.
func TestUnityKKSFixture(t *testing.T) {
	out := os.Getenv("ONION_KKS_FIXTURE")
	if out == "" {
		t.Skip("local fixture only")
	}
	card, err := readEditorCard(os.Getenv("ONION_TEST_MODEL_CARD"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = card.convert("kks"); err != nil {
		t.Fatal(err)
	}
	raw, err := card.build(nil)
	if err != nil {
		t.Fatal(err)
	}
	tmp := filepath.Join(t.TempDir(), "comparison.png")
	if err = os.WriteFile(tmp, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err = ExportPreviewFixtures([]string{tmp}, []string{out}, 0); err != nil {
		t.Fatal(err)
	}
}

func TestReaderLab(t *testing.T) {
	dir := os.Getenv("ONION_READER_LAB")
	if dir == "" {
		t.Skip("requires local game and sample cards")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	base := filepath.Join(cache, "OnionProtocol")
	app := &App{repository: newModRepository(filepath.Join(base, "V3"), filepath.Join(base, "cache"), legacyModConfig(base))}
	defer app.ModelStop()
	root := app.repository.configuredPath("kk_root")
	female := filepath.Join(root, "UserData", "chara", "female")
	cards := []string{filepath.Join(female, "LOCAL_Koikatu_F_20260813232918796_春野 千佳.png"), filepath.Join(female, "Koikatu_F_20260508234940641_DeepSeek.png"), filepath.Join(female, "anna-Female.png")}
	if err = os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if os.Getenv("ONION_FAULTS") != "" {
		checkReaderRecovery(t, app, cards)
		return
	}
	if os.Getenv("ONION_PIPE_TEST") != "" {
		c, err := readEditorCard(cards[0])
		if err != nil {
			t.Fatal(err)
		}
		character, _, err := modelCharacter(c, 0)
		if err != nil {
			t.Fatal(err)
		}
		character["status"] = modelFields{"shoesType": 1}
		data, err := json.Marshal(modelFields{"mode": "character", "root": root, "character": character})
		if err != nil {
			t.Fatal(err)
		}
		ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
		defer cancel()
		worker := app.modelRuntimeDir()
		cmd := upgradeHiddenCommand(ctx, filepath.Join(worker, modelWorkerName), "--character")
		cmd.Dir = worker
		in, err := cmd.StdinPipe()
		if err != nil {
			t.Fatal(err)
		}
		out, err := cmd.StdoutPipe()
		if err != nil {
			t.Fatal(err)
		}
		if err = cmd.Start(); err != nil {
			t.Fatal(err)
		}
		defer func() { in.Close(); cancel(); cmd.Wait() }()
		sc := bufio.NewScanner(out)
		sc.Buffer(nil, 256<<20)
		for i := 0; i < 3; i++ {
			start := time.Now()
			if _, err = in.Write(append(data, '\n')); err != nil {
				t.Fatal(err)
			}
			for {
				if !sc.Scan() {
					t.Fatal("no reply", sc.Err())
				}
				var reply struct{ OK bool }
				if json.Unmarshal(sc.Bytes(), &reply) == nil && reply.OK {
					break
				}
			}
			t.Logf("request %d: %v, %d bytes", i, time.Since(start), len(sc.Bytes()))
			if err = os.WriteFile(filepath.Join(dir, []string{"first", "next", "last"}[i]+".json"), sc.Bytes(), 0600); err != nil {
				t.Fatal(err)
			}
		}
		return
	}
	var rows []map[string]any
	baseline := os.Getenv("ONION_RESTART") != ""
	for _, i := range []int{0, 1, 2, 0, 1, 2, 0, 1, 2} {
		if baseline {
			app.ModelStop()
		}
		start := time.Now()
		last := start
		row := map[string]any{"index": i}
		app.model.observe = func(s string) { now := time.Now(); row[s] = now.Sub(last).Milliseconds(); last = now }
		_, err := app.ModelOpen(cards[i], 0)
		if err != nil {
			t.Fatal(err)
		}
		row["ms"] = time.Since(start).Milliseconds()
		row["bytes"] = len(app.model.packet)
		row["cap"] = cap(app.model.packet)
		if !baseline && len(rows) >= 3 && row["packetHit"] == nil {
			t.Errorf("expected a cached packet for %d", i)
		}
		if len(rows) < 3 && os.Getenv("ONION_DUMP") != "" {
			if err = os.WriteFile(filepath.Join(dir, []string{"chika", "deep", "victoria"}[i]+".json"), app.model.packet, 0600); err != nil {
				t.Fatal(err)
			}
		}
		rows = append(rows, row)
		t.Log(row)
		raw, _ := json.MarshalIndent(rows, "", " ")
		if err = os.WriteFile(filepath.Join(dir, "reader.json"), raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
}

func checkReaderRecovery(t *testing.T, app *App, cards []string) {
	path := filepath.Join(t.TempDir(), "same.png")
	write := func(raw []byte) {
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	copyCard := func(i int) {
		data, err := os.ReadFile(cards[i])
		if err != nil {
			t.Fatal(err)
		}
		write(data)
	}
	open := func(outfit int) ModelInfo {
		info, err := app.ModelOpen(path, outfit)
		if err != nil {
			t.Fatal(err)
		}
		return info
	}
	copyCard(0)
	before := open(0)
	write([]byte("damaged"))
	if _, err := app.ModelOpen(path, 0); err == nil || app.model.id != before.ID {
		t.Fatal("corrupt card replaced live data")
	}
	t.Log("corrupt card rejected")
	copyCard(0)
	s := &app.model.session
	s.Lock()
	if s.worker == nil {
		s.Unlock()
		t.Fatal("worker missing")
	}
	err := s.worker.cmd.Process.Kill()
	s.Unlock()
	if err != nil {
		t.Fatal(err)
	}
	retry := false
	app.model.observe = func(stage string) {
		if stage == "retry" {
			retry = true
		}
	}
	after := open(1)
	if !retry || after.Outfit != 1 || after.ID == before.ID {
		t.Fatal("retry did not recover")
	}
	t.Log("worker exit recovered; changed outfit")
	copyCard(1)
	replaced := open(0)
	if replaced.Title == before.Title || replaced.ID == before.ID {
		t.Fatal("stale card")
	}
	t.Log("same filename replacement refreshed")
	copyCard(0)
	start := make(chan struct{}, 1)
	result := make(chan error, 1)
	app.model.observe = func(stage string) {
		if stage == "newWorker" {
			start <- struct{}{}
		}
	}
	go func() { _, err := app.ModelOpen(path, 2); result <- err }()
	select {
	case <-start:
	case <-time.After(15 * time.Second):
		t.Fatal("worker not started")
	}
	time.Sleep(150 * time.Millisecond)
	app.ModelStop()
	if err := <-result; !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	if app.model.id != "" || s.worker != nil || len(s.entries) != 0 {
		t.Fatal("state leaked after stop")
	}
	app.model.observe = nil
	if info := open(0); info.Title != before.Title {
		t.Fatal("could not restart")
	}
	t.Log("cancellation released worker/cache and fresh load succeeded")
	time.Sleep(modelIdle + time.Second)
	s.Lock()
	defer s.Unlock()
	if s.worker != nil || s.idle != nil || len(s.entries) != 1 {
		t.Fatal("worker not retired independently of cache")
	}
	t.Log("idle worker closed, last packet retained")
}
