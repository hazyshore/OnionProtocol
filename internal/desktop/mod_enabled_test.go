package desktop

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestModEnabledSuffixes(t *testing.T) {
	for _, tc := range []struct {
		path, next string
		enabled    bool
	}{
		{"a.ZIPMOD", "a.zi_mod", true},
		{"b.zipmodzip", "b.zipmod", false},
		{"b.zipmod", "", false},
		{"c.txt", "", false},
		{"_UnusedArchive/kk/a.zipmod", "", true},
		{"_DuplicateArchive/kk/b.zi_mod", "", false},
		{"OnionProtocol_Backups/a.zipmod", "", true},
	} {
		if got := modToggleFile(ModRow{Relative: tc.path, File: filepath.Base(tc.path), Enabled: tc.enabled}); got != tc.next {
			t.Errorf("%s maps to %q, want %q", tc.path, got, tc.next)
		}
	}
}

func TestModEnabledRoundTrip(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	app := &App{repository: r}
	for _, tc := range []struct{ root, game, ext, disabled string }{
		{game, "kk", ".zipmod", ".zi_mod"}, {repo, "repository", ".zip", ".zi_"},
	} {
		stem := filepath.Join(tc.root, "作者", "test."+tc.game)
		path := stem + tc.ext
		writeAuthorFolderMod(t, path, "mod."+tc.game)
		original, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = r.build(context.Background()); err != nil {
			t.Fatal(err)
		}
		rows := func(enabled bool, expected, next string) ModRow {
			t.Helper()
			page, err := app.ModRepositoryBrowsePage(ModBrowseQuery{Search: "old.mod." + tc.game})
			if err != nil || len(page.Rows) != 2 {
				t.Fatalf("expected primary and alias: %+v, %v", page, err)
			}
			for _, row := range page.Rows {
				if row.Enabled != enabled || !sameModPath(row.Path, expected) || row.ToggleFile != filepath.Base(next) {
					t.Fatalf("unexpected index entry %+v", row)
				}
			}
			return page.Rows[1]
		}
		disabled := stem + tc.disabled
		row := rows(true, path, disabled)
		if got, err := app.ModRepositorySetEnabled(row.ID, path, false); err != nil || got != tc.game {
			t.Fatalf("disable: %s, %v", got, err)
		}
		if _, err := os.Stat(path); !os.IsNotExist(err) {
			t.Fatalf("original path still exists: %v", err)
		}
		row = rows(false, disabled, path)
		if _, err := app.ModRepositorySetEnabled(row.ID, path, true); err == nil {
			t.Fatal("accepted stale confirmation")
		}
		if _, err := app.ModRepositorySetEnabled(row.ID, disabled, true); err != nil {
			t.Fatal(err)
		}
		rows(true, path, disabled)
		if data, err := os.ReadFile(path); err != nil || !bytes.Equal(data, original) {
			t.Fatalf("changed file contents: %v", err)
		}
	}
}

func TestModEnabledGuardsAndRollback(t *testing.T) {
	r, game, _, _ := modFixture(t)
	app := &App{repository: r}
	path := filepath.Join(game, "a.zipmod")
	target := filepath.Join(game, "a.zi_mod")
	writeAuthorFolderMod(t, path, "clothes")
	if _, err := r.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	page, err := app.ModRepositoryBrowsePage(ModBrowseQuery{})
	if err != nil || len(page.Rows) == 0 {
		t.Fatal(err)
	}
	disable := func() error {
		_, err := app.ModRepositorySetEnabled(page.Rows[0].ID, path, false)
		return err
	}
	busy := errors.New("busy")
	r.checkGames = func() error { return busy }
	if err := disable(); !errors.Is(err, busy) {
		t.Fatalf("game check: %v", err)
	}
	r.checkGames = func() error { return nil }
	if err := os.WriteFile(target, []byte("keep"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := disable(); err == nil || !strings.Contains(err.Error(), "同名") {
		t.Fatalf("target conflict: %v", err)
	}
	if data, err := os.ReadFile(target); err != nil || string(data) != "keep" {
		t.Fatal("target changed")
	}
	if err := os.Remove(target); err != nil {
		t.Fatal(err)
	}
	if _, err := r.db.Exec("CREATE TRIGGER fail_write BEFORE INSERT ON zipmod_cache BEGIN SELECT RAISE(ABORT, 'test'); END"); err != nil {
		t.Fatal(err)
	}
	if err := disable(); err == nil || !strings.Contains(err.Error(), "已恢复原文件名") {
		t.Fatalf("rollback: %v", err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(target); !os.IsNotExist(err) {
		t.Fatal("rename not rolled back")
	}
	if row, err := r.find(context.Background(), page.Rows[0].ID); err != nil || row.Path != path || !row.Enabled {
		t.Fatalf("unexpected entry after rollback: %+v, %v", row, err)
	}
}

func TestModPlanReportsMissingFiles(t *testing.T) {
	r, game, _, _ := modFixture(t)
	ctx := context.Background()
	path := filepath.Join(game, "ForCharactersLoading", "missing.zipmod")
	writeAuthorFolderMod(t, path, "missing")
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	plan, err := r.makeAuthorPlan(ctx, ModRules{Compatibility: true})
	if err != nil || plan.Counts["index_error"] != 1 || !strings.Contains(plan.Items[0].Reason, "找不到文件") {
		t.Fatalf("missing file: %+v, %v", plan, err)
	}
	item := plan.Items[0]
	classifyUnused(&item, ModRules{}, nil, true)
	if item.Status != "index_error" || item.Reason != plan.Items[0].Reason {
		t.Fatalf("unused scan lost the reason: %+v", item)
	}
}
