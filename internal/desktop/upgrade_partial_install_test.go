package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestUpgradeOneBadManifestInstallsIndependentMods(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	target := a.upgradeSelectedGame("kk")
	mods := filepath.Join(target.Root, "mods")
	source := t.TempDir()
	original := filepath.Join(mods, "Private", "renamed.zipmod")
	before := indexedUpgradeZip(t, original, "redirect", "1.0")
	extra := filepath.Join(mods, "Pack", "keep.txt")
	upgradeText(t, extra, "keep")
	badName := "broken.zipmod"
	badPath := filepath.Join(mods, "Pack", badName)
	fixed := indexedUpgradeZip(t, badPath, "repaired", "1.0")
	bad := indexedUpgradeZip(t, filepath.Join(source, badName), "", "")
	good := indexedUpgradeZip(t, filepath.Join(source, "valid.zipmod"), "valid", "1.0")
	replacement := indexedUpgradeZip(t, filepath.Join(source, "redirect.zipmod"), "redirect", "2.0")
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		switch r.URL.Path {
		case "/" + badName:
			w.Write(bad)
		case "/redirect.zipmod":
			w.Write(replacement)
		case "/valid.zipmod":
			w.Write(good)
		default:
			t.Errorf("unexpected request %s", r.URL.Path)
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	ctx := context.Background()
	idx, err := a.upgradeLocalMods(ctx, target, nil)
	if err != nil {
		t.Fatal(err)
	}
	legacy, err := newUpgradeBatch(target)
	if err != nil {
		t.Fatal(err)
	}
	originalStage := filepath.Join(legacy.Staging, "mods", "Pack", "valid.zipmod")
	upgradeText(t, originalStage, string(good))
	legacy.Status, legacy.Finished = "failed", modTimestamp()
	legacy.Items = []UpgradeBatchItem{{GUID: "pack", Status: "cached", Journal: "rolled_back", NewSHA: fmt.Sprintf("%x", sha256.Sum256(good)), NewSize: int64(len(good)), Target: filepath.Join(mods, "Pack", "valid.zipmod"), Staged: originalStage}}
	if err := saveUpgradeBatch(&legacy); err != nil {
		t.Fatal(err)
	}
	task := UpgradeTask{ID: "pack", Name: "Sideloader Modpack", Status: "ready"}
	var ids []string
	for _, name := range []string{badName, "valid.zipmod", "redirect.zipmod", "keep.txt"} {
		item := upgradeDownloadItem(filepath.Join(mods, "Pack"), server.URL, name)
		item.snapshot, err = upgradeFileState(ctx, item.Target, true)
		if err != nil {
			t.Fatal(err)
		}
		if item.snapshot.Exists {
			item.Action = "update"
		}
		if name == "keep.txt" {
			item.Action = "extra"
		} else {
			raw, err := os.ReadFile(filepath.Join(source, name))
			if err != nil {
				t.Fatal(err)
			}
			item.RemoteSize = int64(len(raw))
			item.remote.SHA = fmt.Sprintf("%x", sha256.Sum256(raw))
		}
		ids = append(ids, item.ID)
		task.Items = append(task.Items, item)
	}
	plan := UpgradePlan{ID: "partial", Root: target.Root, Game: "kk", local: idx, Tasks: []UpgradeTask{task}, prefs: upgradePreferences{DirectWorkers: 2, RetentionDays: 7}}
	plan.findCached(ctx, target)
	if !plan.Tasks[0].Items[1].Cached {
		t.Fatal("legacy cache not recognized")
	}
	a.upgrade.plan = &plan
	b, err := a.UpgradeApply(plan.ID, ids, true)
	if err != nil || b.Status != "partial" || len(b.Errors) != 1 || !strings.Contains(b.Errors[0], "GUID") || hits.Load() != 2 {
		t.Fatal(err, b, hits.Load())
	}
	if b.Items[0].Status != "failed" || !upgradeInstalled(&b.Items[1]) || !upgradeInstalled(&b.Items[2]) || b.Items[3].Status != "skipped" {
		t.Fatal(b.Items)
	}
	upgradeAssertFile(t, badPath, string(fixed))
	upgradeAssertFile(t, original, string(replacement))
	upgradeAssertFile(t, extra, "keep")
	upgradeAssertFile(t, b.Items[1].Target, string(good))
	for _, name := range []string{originalStage, b.Staging, filepath.Join(mods, "Pack", "redirect.zipmod")} {
		if _, err := os.Stat(name); !errors.Is(err, os.ErrNotExist) {
			t.Fatal("unexpected leftover", name, err)
		}
	}
	for i := 0; i < 2; i++ {
		p, err := a.UpgradeRetryPlan("kk")
		if err != nil || len(p.Tasks) != 1 || len(p.Tasks[0].Items) != 1 || p.Tasks[0].Items[0].ID != badName {
			t.Fatal(err, p)
		}
		retry, err := a.UpgradeApply(p.ID, []string{badName}, false)
		if err != nil || retry.Status != "failed" || hits.Load() != int32(3+i) {
			t.Fatal(err, retry, hits.Load())
		}
		if _, err := os.Stat(retry.Staging); !errors.Is(err, os.ErrNotExist) {
			t.Fatal("retry retained staging", err)
		}
	}
	if _, err := a.UpgradeManageBatch("kk", b.ID, "restore"); err != nil {
		t.Fatal(err)
	}
	upgradeAssertFile(t, badPath, string(fixed))
	upgradeAssertFile(t, original, string(before))
	upgradeAssertFile(t, extra, "keep")
	if _, err := os.Stat(b.Items[1].Target); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("new file not restored", err)
	}
}

func TestUpgradeClearStagingProtectsBackupsAndRecovery(t *testing.T) {
	a, root, mods := upgradeFixture(t)
	target := a.upgradeGame("kk")
	installed := filepath.Join(mods, "current.zipmod")
	upgradeText(t, installed, "installed")
	var ids []string
	var batches []UpgradeBatch
	for i, status := range []string{"failed", "cancelled", "partial", "pending", "partial", "failed"} {
		b, err := newUpgradeBatch(target)
		if err != nil {
			t.Fatal(err)
		}
		b.Status, b.Finished = status, modTimestamp()
		upgradeText(t, filepath.Join(b.Staging, "mods", "item"), "temporary")
		upgradeText(t, filepath.Join(filepath.Dir(b.Manifest), "backup", "item"), "original")
		if i == 4 {
			b.Items = []UpgradeBatchItem{{Journal: "verified", Action: "new", NewSHA: strings.Repeat("a", 64)}}
		}
		if i == 5 {
			b.Staging = filepath.Join(root, "mods")
		}
		if err := saveUpgradeBatch(&b); err != nil {
			t.Fatal(err)
		}
		ids = append(ids, b.ID)
		batches = append(batches, b)
	}
	history, err := a.UpgradeHistory("kk")
	if err != nil {
		t.Fatal(err)
	}
	eligible := 0
	for _, b := range history {
		if b.HasStaging {
			eligible++
		}
	}
	if eligible != 3 {
		t.Fatal("wrong cleanup count", eligible)
	}
	if n, err := a.UpgradeClearStaging("kk", ids); err != nil || n != 3 {
		t.Fatal(n, err)
	}
	if _, err := a.UpgradeClearStaging("kk", []string{"../mods"}); err == nil {
		t.Fatal("unsafe id")
	}
	upgradeAssertFile(t, installed, "installed")
	for i, b := range batches {
		dir := filepath.Dir(b.Manifest)
		upgradeAssertFile(t, filepath.Join(dir, "backup", "item"), "original")
		if _, err := loadUpgradeBatch(target, b.ID); err != nil {
			t.Fatal(err)
		}
		staged := filepath.Join(dir, "staging", "mods", "item")
		if i < 3 {
			if _, err := os.Stat(staged); !errors.Is(err, os.ErrNotExist) {
				t.Fatal("cache retained", err)
			}
		} else {
			upgradeAssertFile(t, staged, "temporary")
		}
	}
}
