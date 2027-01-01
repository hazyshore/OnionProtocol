package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
)

func TestUpgradeDestinationIsolation(t *testing.T) {
	a, root, mods := upgradeFixture(t)
	repo := a.repository.configuredPath("mod_repository")
	source := t.TempDir()
	upgradeText(t, filepath.Join(source, "Updates.xml"), `<Updates><UpdateInfo RemoveExtraClientFiles="true"><GUID>demo</GUID><Name>Demo</Name><ClientPath>mods/Demo</ClientPath><ServerPath>files</ServerPath></UpdateInfo><UpdateInfo><GUID>other</GUID><Name>Other</Name><ClientPath>UserData</ClientPath><ServerPath>files</ServerPath></UpdateInfo></Updates>`)
	file := filepath.Join(source, "files", "Hair.zipmod")
	writeFixtureMod(t, file, "<manifest><guid>hair.test</guid></manifest>", map[string][]byte{"data": []byte("new")})
	upgradeText(t, filepath.Join(repo, "Demo", "private.zipmod"), "unrelated")
	old := filepath.Join(repo, "Demo", "Hair.zipmod")
	upgradeText(t, old, "previous")
	if err := a.UpgradeSaveOptions("official", []string{upgradeFileURL(source)}); err != nil {
		t.Fatal(err)
	}
	if err := a.UpgradeSetDestination("card"); err == nil {
		t.Fatal("upgrade cannot select cards")
	}
	if err := a.UpgradeSetDestination(t.TempDir()); err == nil {
		t.Fatal("arbitrary output")
	}
	initial, err := a.UpgradeCheck("kk", true)
	if err != nil || len(initial.Tasks) != 1 || len(initial.Tasks[0].Items) != 1 {
		t.Fatal(err, initial)
	}
	if err = a.UpgradeSetDestination("repository"); err != nil {
		t.Fatal(err)
	}
	if _, err = a.UpgradeApply(initial.ID, []string{initial.Tasks[0].Items[0].ID}, false); err == nil {
		t.Fatal("stale game plan accepted")
	}
	if !sameModPath(a.upgradeGame("kk").Root, upgradeLongPath(root)) {
		t.Fatal("launcher root changed")
	}
	plan, err := a.UpgradeCheck("kk", true)
	if err != nil || len(plan.Tasks) != 1 || len(plan.Tasks[0].Items) != 1 || plan.SourceKey != "mod_repository" {
		t.Fatal(plan, err)
	}
	it := plan.Tasks[0].Items[0]
	if it.Action != "update" || !sameModPath(it.Target, upgradeLongPath(old)) {
		t.Fatal(it)
	}
	b, err := a.UpgradeApply(plan.ID, []string{it.ID}, false)
	if err != nil || b.Status != "completed" || len(b.Warnings) != 0 {
		t.Fatal(err, b.Status, b.Errors, b.Warnings)
	}
	upgradeAssertFile(t, filepath.Join(repo, "Demo", "private.zipmod"), "unrelated")
	for _, f := range []string{filepath.Join(mods, "Demo", "Hair.zipmod"), filepath.Join(repo, "mods", "Demo", "Hair.zipmod"), filepath.Join(root, "OnionProtocol_Backups"), filepath.Join(repo, "UserData", "Hair.zipmod")} {
		if _, err = os.Stat(f); !os.IsNotExist(err) {
			t.Fatal("wrote outside selected destination", f, err)
		}
	}
	rows, err := a.UpgradeHistoryFiles("kk", b.ID)
	if err != nil || len(rows) != 1 || !rows[0].Recycle || !rows[0].Restore {
		t.Fatal(rows, err)
	}
	db, err := a.repository.connection()
	if err != nil {
		t.Fatal(err)
	}
	scan, _, err := a.repository.scanSource(context.Background(), db, a.upgradeSelectedGame("kk").indexSource(), a.repository.report)
	if err != nil || len(scan.Index) != 1 || len(scan.Bad) != 1 {
		t.Fatal("backup included in index", len(scan.Index), scan.Bad, err)
	}
	if _, err = a.UpgradeManageBatch("kk", b.ID, "restore"); err != nil {
		t.Fatal(err)
	}
	upgradeAssertFile(t, old, "previous")
	if err = a.UpgradeSetDestination("game"); err != nil {
		t.Fatal(err)
	}
	if history, err := a.UpgradeHistory("kk"); err != nil || len(history) != 0 {
		t.Fatal(history, err)
	}
	custom := t.TempDir()
	if err = a.repository.setConfiguredPath("kk_mods", custom); err != nil {
		t.Fatal(err)
	}
	p, err := a.UpgradeCheck("kk", true)
	if err != nil || len(p.Tasks) != 1 || len(p.Tasks[0].Items) != 1 {
		t.Fatal(err, p)
	}
	b, err = a.UpgradeApply(p.ID, []string{p.Tasks[0].Items[0].ID}, false)
	if err != nil || b.Status != "completed" || !completionFileExists(filepath.Join(custom, "Demo", "Hair.zipmod")) {
		t.Fatal(err, b.Errors)
	}
}

func TestCompletionDownloadDestinations(t *testing.T) {
	r, game, repo, cards := modFixture(t)
	other, custom := t.TempDir(), t.TempDir()
	raw := upgradeFixtureZip(t)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) { w.Write(raw) }))
	defer server.Close()
	r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: "fixture", Device: "test"}))
	a := &App{repository: r}
	a.completion.cloudHTTP = server.Client()
	ids := []string{"1", "2", "3"}
	entry := completionCloudEntry{GUID: "fixture.valid", Filename: "Test.zipmod", SHA: fmt.Sprintf("%x", sha256.Sum256(raw)), Link: server.URL, Size: int64(len(raw))}
	for _, mode := range []string{"game", "repository", "card", "custom"} {
		a.completion.report = CompletionReport{ID: "test"}
		for i, dir := range []string{cards, cards, other} {
			card := filepath.Join(dir, ids[i]+".png")
			upgradeText(t, card, "test card")
			a.completion.report.Rows = append(a.completion.report.Rows, CompletionRow{ID: ids[i], Game: "kk", CardPath: card, GUID: entry.GUID, Local: "not_found", Cloud: "available", cloudCandidates: []completionCloudEntry{entry}})
		}
		options, err := a.CompletionPrepareDownloads("test", ids)
		if err != nil || len(options) != 3 {
			t.Fatal(options, err)
		}
		var paths map[string]string
		for _, o := range options {
			if o.Mode == mode {
				paths = o.Targets
			}
		}
		if mode == "custom" {
			paths = map[string]string{"1": custom, "2": custom, "3": custom}
			if _, err = a.CompletionDownloadTo("test", ids, nil, mode, paths); err == nil {
				t.Fatal("accepted a directory before native selection")
			}
			if _, err = a.setCompletionDownloadFolder("test", filepath.Join(custom, "missing")); err == nil {
				t.Fatal("accepted missing folder")
			}
			if _, err = a.setCompletionDownloadFolder("stale", custom); err == nil {
				t.Fatal("accepted stale report")
			}
			if _, err = a.setCompletionDownloadFolder("test", custom); err != nil {
				t.Fatal(err)
			}
		}
		if len(paths) != 3 {
			t.Fatal(paths)
		}
		original := paths["1"]
		paths["1"] = t.TempDir()
		if _, err = a.CompletionDownloadTo("test", ids, nil, mode, paths); err == nil {
			t.Fatal("forged path accepted")
		}
		paths["1"] = original
		result, err := a.CompletionDownloadTo("test", ids, nil, mode, paths)
		if err != nil || len(result.Warnings) != 0 {
			t.Fatal(mode, result.Warnings, err)
		}
		expected := map[string][]string{"game": {game}, "repository": {repo}, "card": {cards, other}, "custom": {custom}}[mode]
		if result.Count != len(expected) {
			t.Fatal(mode, result.Count, result.Warnings, result.CloudIssues)
		}
		for _, dir := range expected {
			upgradeAssertFile(t, filepath.Join(dir, "Test.zipmod"), string(raw))
		}
		if mode == "custom" {
			if a.completion.downloads[0].Source != "custom" || a.completion.report.customRoot != "" {
				t.Fatal("custom history or picker lifetime")
			}
		}
		for _, row := range result.Report.Rows {
			if mode == "custom" && (row.Local != "downloaded_to_custom" || row.copyable()) {
				t.Fatal("custom download treated as installed or indexed", row)
			}
			if row.DownloadDirectory != paths[row.ID] || mode == "card" && row.Local != "downloaded_to_card" {
				t.Fatal(mode, row)
			}
		}
	}
}

func TestCompletionPartialDownloadReuse(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	raw := upgradeFixtureZip(t)
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		requests.Add(1)
		w.Write(raw)
	}))
	defer server.Close()
	r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: "fixture", Device: "test"}))
	entry := completionCloudEntry{GUID: "fixture.valid", Filename: "Test.zipmod", SHA: fmt.Sprintf("%x", sha256.Sum256(raw)), Link: server.URL, Size: int64(len(raw))}
	other := entry
	other.SHA = fmt.Sprintf("%064d", 1)
	row := func(id string) CompletionRow {
		return CompletionRow{ID: id, Game: "kk", GUID: entry.GUID, Slot: id, Local: "not_found", Cloud: "multiple",
			Candidates: []CompletionCandidate{{ID: entry.SHA}, {ID: other.SHA}}, cloudCandidates: []completionCloudEntry{entry, other}}
	}
	a := &App{repository: r}
	a.completion.cloudHTTP = server.Client()
	a.completion.report = CompletionReport{ID: "test", Rows: []CompletionRow{row("1"), row("2"), row("3"), row("4")}}
	run := func(id, mode, dir string) CompletionResult {
		t.Helper()
		result, err := a.CompletionDownloadTo("test", []string{id}, map[string][]string{id: {entry.SHA}}, mode, map[string]string{id: dir})
		if err != nil || len(result.Warnings) != 0 || len(result.CloudIssues) != 0 {
			t.Fatal(err, result.Warnings, result.CloudIssues)
		}
		return result
	}
	// A name collision leaves the actual download under a numbered filename.
	original := filepath.Join(game, entry.Filename)
	upgradeText(t, original, "unrelated")
	path := filepath.Join(game, "Test (1).zipmod")
	first := run("1", "game", game)
	if first.Count != 1 || first.Report.Rows[0].ModPath != path || first.Report.Rows[1].Cloud != "multiple" {
		t.Fatal("unexpected first batch", first)
	}
	a.completion.downloads = nil // Reload the saved history from disk.
	second := run("2", "game", game)
	if second.Count != 0 || second.Reused != 1 || requests.Load() != 1 || len(a.completion.downloads) != 1 ||
		len(second.SavedFolders) != 0 || second.Report.Rows[1].ModPath != path || second.Report.Rows[1].Local != "downloaded" {
		t.Fatal("expected reuse without another request or history record", second, requests.Load())
	}
	// Identical content in another destination still needs its own copy.
	third := run("3", "repository", repo)
	if third.Count != 1 || third.Reused != 0 || requests.Load() != 2 || third.Report.Rows[2].Local != "downloaded_to_repository" {
		t.Fatal("wrong destination", third)
	}
	// Neither the history nor a matching size proves the file is still intact.
	changed := append([]byte(nil), raw...)
	changed[0] ^= 1
	upgradeText(t, path, string(changed))
	last := run("4", "game", game)
	if last.Count != 1 || last.Reused != 0 || requests.Load() != 3 {
		t.Fatal("reused modified file", last)
	}
	upgradeAssertFile(t, original, "unrelated")
	upgradeAssertFile(t, path, string(changed))
	upgradeAssertFile(t, filepath.Join(game, "Test (2).zipmod"), string(raw))
}

func TestCompletionExistingFileWithoutHistory(t *testing.T) {
	dir := t.TempDir()
	raw := upgradeFixtureZip(t)
	entry := completionCloudEntry{Filename: "Test.zipmod", SHA: fmt.Sprintf("%x", sha256.Sum256(raw))}
	path := filepath.Join(dir, entry.Filename)
	upgradeText(t, path, string(raw))
	find := func(guid string) string {
		name, _ := completionFindExisting(context.Background(), dir, guid, entry, nil)
		return name
	}
	if find("fixture.valid") != path || find("wrong.guid") != "" {
		t.Fatal("expected a matching manifest and SHA")
	}
	if err := os.Rename(path, path+".disabled"); err != nil {
		t.Fatal(err)
	}
	if find("fixture.valid") != "" {
		t.Fatal("reused disabled file")
	}
}

func TestDownloadRequiresExplicitFallback(t *testing.T) {
	a := storageTestApp(t.TempDir())
	cardDir, mods := t.TempDir(), t.TempDir()
	card := filepath.Join(cardDir, "card.png")
	storageTestWrite(t, card, "card")
	row := CompletionRow{ID: "a", Game: "kk", CardPath: card, Local: "not_found", GUID: "missing", cloudCandidates: []completionCloudEntry{{}}}
	if _, err := completionDownloadDestination(a.repository, row); err == nil {
		t.Fatal("implicitly used the card folder")
	}
	other := row
	other.Game, other.ID = "kks", "b"
	a.repository.prefs.Paths["kk_mods"] = mods
	a.completion.report = CompletionReport{ID: "test", Rows: []CompletionRow{row, other}}
	ids := []string{"a", "b"}
	opts, err := a.CompletionPrepareDownloads("test", ids)
	if err != nil || len(opts) != 3 || opts[0].Reason == "" || opts[1].Reason == "" || opts[2].Reason != "" || !sameModPath(upgradeLongPath(opts[2].Targets["a"]), upgradeLongPath(cardDir)) {
		t.Fatal(opts, err)
	}
	if _, err = completionDestination(a.repository, row, t.TempDir()); err == nil {
		t.Fatal("arbitrary folder accepted")
	}
	row.DownloadDirectory = mods
	a.repository.prefs.Paths["kk_mods"] = ""
	a.repository.prefs.Paths["mod_repository"] = t.TempDir()
	if _, err = completionDownloadDestination(a.repository, row); err == nil {
		t.Fatal("changed the destination after confirmation")
	}
	if err = os.Remove(card); err != nil {
		t.Fatal(err)
	}
	if _, err = completionDestination(a.repository, row, "card"); err == nil {
		t.Fatal("accepted a missing card")
	}
}
