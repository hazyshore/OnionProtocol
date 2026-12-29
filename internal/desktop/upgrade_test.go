package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func upgradeFixture(t *testing.T) (*App, string, string) {
	t.Helper()
	repo, _, _, _ := modFixture(t)
	root := filepath.Join(t.TempDir(), "Game")
	mods := filepath.Join(root, "mods")
	if err := os.MkdirAll(mods, 0o700); err != nil {
		t.Fatal(err)
	}
	for key, value := range map[string]string{"kk_root": root, "kk_mods": mods} {
		if err := repo.setConfiguredPath(key, value); err != nil {
			t.Fatal(err)
		}
	}
	return &App{repository: repo}, root, mods
}

func upgradeText(t *testing.T, file, contents string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(file), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte(contents), 0o600); err != nil {
		t.Fatal(err)
	}
}

func upgradeFileURL(file string) string {
	return (&url.URL{Scheme: "file", Path: "/" + filepath.ToSlash(file)}).String()
}

func upgradeAssertFile(t *testing.T, path, want string) {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil || string(data) != want {
		t.Fatalf("%s = %q, want %q: %v", filepath.Base(path), data, want, err)
	}
}

func TestUpgradeArchiveCheckApplyRestoreAndCleanup(t *testing.T) {
	app, root, mods := upgradeFixture(t)
	folder := filepath.Join(mods, "Demo")
	update := filepath.Join(folder, "update.zipmod.disabled")
	fresh := filepath.Join(folder, "new.dat")
	extra := filepath.Join(folder, "extra.txt")
	ignored := filepath.Join(folder, "ignored.dat")
	upgradeText(t, update, "old")
	upgradeText(t, extra, "preserve me")
	upgradeText(t, ignored, "untouched")
	upgradeText(t, filepath.Join(mods, "ignorelist.txt"), "ignored.dat\n")
	revision := upgradeFixtureZip(t)
	source := filepath.Join(t.TempDir(), "update-source.zip")
	manifest := `<Updates><Version>5</Version><UpdateInfo Recursive="true" RemoveExtraClientFiles="true">
		<GUID>demo.pack</GUID><Name>Demo</Name><ClientPath>mods\Demo</ClientPath><ServerPath>Updates</ServerPath>
		<InstallByDefault>always</InstallByDefault><SupportedGames><GameType>Koikatsu</GameType></SupportedGames>
		</UpdateInfo></Updates>`
	writeFixtureMod(t, source, "<manifest><guid>test.source</guid></manifest>", map[string][]byte{
		"Updates.xml": []byte(manifest), "Updates/update.zipmod": revision, "Updates/new.dat": []byte("new file"), "Updates/ignored.dat": []byte("other revision"),
	})
	settings := app.UpgradeSettings()
	if len(settings.Games) != 2 || !settings.Games[0].Ready || !sameModPath(settings.Games[0].Root, upgradeLongPath(root)) {
		t.Fatalf("settings = %+v", settings)
	}
	if err := app.UpgradeSaveOptions("official", []string{upgradeFileURL(source)}); err != nil {
		t.Fatal(err)
	}
	plan, err := app.UpgradeCheck("kk", false)
	if err != nil || len(plan.Tasks) != 1 || plan.Source != "自定义清单" {
		t.Fatalf("plan = %+v %v", plan, err)
	}
	pack := plan.Tasks[0]
	var chosen []string
	for _, item := range pack.Items {
		if item.Path == "ignored.dat" {
			if item.Safe || item.Selected {
				t.Fatalf("ignorelist bypass = %+v", item)
			}
			continue
		}
		if item.Path == "update.zipmod" && (!sameModPath(item.Target, upgradeLongPath(update)) || item.Action != "update" || item.Method != "CRC32") {
			t.Fatalf("disabled file plan = %+v", item)
		}
		chosen = append(chosen, item.ID)
	}
	if len(chosen) != 3 {
		t.Fatalf("items = %+v", pack.Items)
	}
	if _, err := app.UpgradeApply(plan.ID, chosen, false); err == nil {
		t.Fatal("extra files accepted without confirmation")
	}
	upgradeAssertFile(t, update, "old")
	batch, err := app.UpgradeApply(plan.ID, chosen, true)
	if err != nil || batch.Status != "completed" || len(batch.Items) != 3 {
		t.Fatalf("batch = %+v %v", batch, err)
	}
	upgradeAssertFile(t, update, string(revision))
	upgradeAssertFile(t, fresh, "new file")
	upgradeAssertFile(t, ignored, "untouched")
	if _, err := os.Stat(extra); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("extra was not moved to a backup: %v", err)
	}
	for _, item := range batch.Items {
		if item.Action == "extra" {
			upgradeAssertFile(t, item.Backup, "preserve me")
		}
		if item.Action == "update" {
			upgradeAssertFile(t, item.Backup, "old")
		}
	}
	history, err := app.UpgradeHistory("kk")
	if err != nil || len(history) != 1 || history[0].ID != batch.ID {
		t.Fatalf("history = %+v %v", history, err)
	}
	restored, err := app.UpgradeManageBatch("kk", batch.ID, "restore")
	if err != nil || restored.Status != "restored" {
		t.Fatalf("restore = %+v %v", restored, err)
	}
	upgradeAssertFile(t, update, "old")
	upgradeAssertFile(t, extra, "preserve me")
	if _, err := os.Stat(fresh); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("new file was not reversed: %v", err)
	}
	if _, err := app.UpgradeManageBatch("kk", "../unrelated", "cleanup"); err == nil {
		t.Fatal("unsafe batch ID was accepted")
	}
	if _, err := app.UpgradeManageBatch("kk", batch.ID, "cleanup"); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Dir(batch.Manifest)); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("batch still exists: %v", err)
	}
	upgradeAssertFile(t, extra, "preserve me")
}

func TestUpgradeChecksOfficialXMLAndRefusesUnverifiedPack(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	old := filepath.Join(mods, "old.dat")
	upgradeText(t, old, "current")
	const verified = "validated payload"
	const malformed = "different payload"
	sha := fmt.Sprintf("%x", sha256.Sum256([]byte(verified)))
	var reads atomic.Int64
	app.repository.legacy["mod_update_mirror_index_url"] = json.RawMessage(`"https://obsolete.invalid/latest.json"`)
	app.upgrade.http = &http.Client{Transport: upgradeSourceTransport(func(r *http.Request) (*http.Response, error) {
		var body string
		switch r.URL.String() {
		case upgradeOfficialSources:
			body = "https://rknzcyr.vainyvq/Hcqngrf.xml"
		case "https://example.invalid/Updates.xml":
			reads.Add(1)
			body = `<Updates><UpdateInfo><GUID>pack</GUID><Name>Example</Name><ClientPath>mods</ClientPath><ServerPath>files</ServerPath></UpdateInfo></Updates>`
		case "https://example.invalid/files/":
			body = fmt.Sprintf(`<table><tr><td><a href="old.dat">old.dat</a></td><td class="indexcolsize">%d</td></tr><tr><td><a href="new.dat">new.dat</a></td><td class="indexcolsize">%d</td></tr></table>`, len(verified), len(malformed))
		case "https://example.invalid/files/old.dat":
			body = verified
		case "https://example.invalid/files/new.dat":
			body = malformed
		default:
			t.Errorf("unexpected request to %s", r.URL.Host)
			return nil, errors.New("unexpected URL")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	app.repository.legacy["mod_upgrade"] = json.RawMessage(`{"use_aria2":false}`)
	for _, force := range []bool{false, false, true} {
		plan, err := app.UpgradeCheck("kk", force)
		if err != nil || len(plan.Tasks) != 1 || len(plan.Tasks[0].Items) != 2 || plan.Source != "官方清单" || plan.catalogSHA == "" {
			t.Fatalf("official plan = %+v %v", plan, err)
		}
	}
	if reads.Load() != 2 {
		t.Fatal("cache or force refresh failed", reads.Load())
	}
	for i := range app.upgrade.plan.Tasks[0].Items {
		app.upgrade.plan.Tasks[0].Items[i].remote.SHA = sha
	}
	plan := app.upgrade.plan
	batch, err := app.UpgradeApply(plan.ID, []string{plan.Tasks[0].Items[0].ID, plan.Tasks[0].Items[1].ID}, false)
	if err != nil || batch.Status != "failed" || !strings.Contains(strings.Join(batch.Errors, " "), "SHA-256") {
		t.Fatalf("bad file was not rejected: %+v %v", batch, err)
	}
	upgradeAssertFile(t, old, "current")
	if _, err := os.Stat(filepath.Join(mods, "new.dat")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("unverified file installed: %v", err)
	}
}

func TestUpgradeOfficialManifestWithBetterRepackNode(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	const payload = "release files"
	const manifest = `<Updates><Version>5</Version><UpdateInfo><GUID>direct.pack</GUID><Name>Demo</Name>
		<ClientPath>mods/Demo</ClientPath><ServerPath>assets</ServerPath><InstallByDefault>always</InstallByDefault></UpdateInfo></Updates>`
	var official, mirror atomic.Int64
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/official/Updates.xml":
			_, _ = w.Write([]byte(manifest))
		case "/official/assets/":
			fmt.Fprintf(w, `<table><tr><td><a href="release.dat">release.dat</a></td><td class="indexcolsize">%d</td></tr></table>`, len(payload))
		case "/betterrepack.ndjson":
			dir := "https://" + r.Host + "/mirror/Demo/"
			_ = json.NewEncoder(w).Encode(map[string]any{"directory_url": dir, "entries": []map[string]any{
				{"href": dir + "release.dat", "size": len(payload), "type": "file"},
			}})
		case "/official/assets/release.dat":
			official.Add(1)
			_, _ = w.Write([]byte(payload))
		case "/mirror/Demo/release.dat":
			mirror.Add(1)
			_, _ = w.Write([]byte(payload))
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	app.upgrade.http = server.Client()
	app.repository.legacy["mod_upgrade"] = json.RawMessage(rawModJSON(map[string]any{"betterrepack_mirror_url": server.URL + "/betterrepack.ndjson"}))
	if err := app.UpgradeSaveOptions("betterrepack", []string{server.URL + "/official"}); err != nil {
		t.Fatal(err)
	}
	plan, err := app.UpgradeCheck("kk", true)
	if err != nil || len(plan.Tasks) != 1 || len(plan.Tasks[0].Items) != 1 {
		t.Fatalf("official plan = %+v %v", plan, err)
	}
	item := plan.Tasks[0].Items[0]
	if item.remote.URL != server.URL+"/mirror/Demo/release.dat" || item.remote.fallback != server.URL+"/official/assets/release.dat" {
		t.Fatalf("download node not selected: %+v", item)
	}
	batch, err := app.UpgradeApply(plan.ID, []string{item.ID}, false)
	if err != nil || batch.Status != "completed" {
		t.Fatalf("batch = %+v %v", batch, err)
	}
	upgradeAssertFile(t, filepath.Join(mods, "Demo", "release.dat"), payload)
	if mirror.Load() != 1 || official.Load() != 0 {
		t.Fatalf("GETs: mirror=%d official=%d", mirror.Load(), official.Load())
	}
}

func TestUpgradeResumeAndRestoreConflict(t *testing.T) {
	app, root, mods := upgradeFixture(t)
	target := app.upgradeGame("kk")
	batch, err := newUpgradeBatch(target)
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(mods, "resume.dat")
	staged := filepath.Join(batch.Staging, "mods", "resume.dat")
	backup := filepath.Join(filepath.Dir(batch.Manifest), "backup", "mods", "resume.dat")
	upgradeText(t, file, "original")
	upgradeText(t, staged, "installed")
	batch.GUIDs = append(batch.GUIDs, "resumed.pack")
	batch.Items = append(batch.Items, UpgradeBatchItem{Path: "resume.dat", Target: file, Backup: backup, Staged: staged, OldSHA: fmt.Sprintf("%x", sha256.Sum256([]byte("original"))), NewSHA: fmt.Sprintf("%x", sha256.Sum256([]byte("installed"))), GameRel: "mods/resume.dat", Action: "update", Journal: "verified", GUID: "resumed.pack"})
	if err = saveUpgradeBatch(&batch); err != nil {
		t.Fatal(err)
	}
	history, err := app.UpgradeHistory("kk")
	if err != nil || len(history) != 1 || !history[0].Recoverable {
		t.Fatalf("history = %+v %v", history, err)
	}
	finished, err := app.UpgradeManageBatch("kk", batch.ID, "resume")
	if err != nil || finished.Status != "completed" {
		t.Fatalf("resume = %+v %v", finished, err)
	}
	upgradeAssertFile(t, file, "installed")
	upgradeAssertFile(t, backup, "original")
	upgradeText(t, file, "player modification")
	result, err := app.UpgradeManageBatch("kk", finished.ID, "restore")
	if err != nil || result.Status != "partial" || result.Items[0].Status != "restore_conflict" {
		t.Fatalf("restore result = %+v %v", result, err)
	}
	upgradeAssertFile(t, file, "player modification")
	if _, err := upgradeTarget(root, "../escape", false); err == nil {
		t.Fatal("unsafe path accepted")
	}
}

func TestUpgradeUsesRedactedInheritedSources(t *testing.T) {
	app, _, _ := upgradeFixture(t)
	raw := "ftp://fixture-user:fixture-secret@example.test/updates?token=fixture-query"
	app.repository.legacy["mod_upgrade"] = json.RawMessage(rawModJSON(map[string]any{"sources": []string{raw}}))
	settings := app.UpgradeSettings()
	if !slices.Equal(settings.Sources, []string{"ftp://example.test/updates"}) {
		t.Fatalf("redacted options = %+v", settings)
	}
	if err := app.UpgradeSaveOptions("official", settings.Sources); err != nil {
		t.Fatal(err)
	}
	saved, err := os.ReadFile(filepath.Join(app.repository.profile, "mod-upgrade.json"))
	if err != nil || bytes.Contains(saved, []byte("fixture-")) {
		t.Fatalf("settings duplicated credentials: %v", err)
	}
	if opts := app.upgradePrefs(); !slices.Equal(opts.Sources, []string{raw}) {
		t.Fatal("inherited source credentials unavailable")
	}
}

func TestUpgradePauseAndCancel(t *testing.T) {
	transfer := &upgradeTransfer{}
	transfer.pause(true)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	wait := make(chan error, 1)
	go func() { wait <- transfer.wait(ctx) }()
	select {
	case err := <-wait:
		t.Fatalf("pause did not block: %v", err)
	case <-time.After(20 * time.Millisecond):
	}
	cancel()
	if err := <-wait; !errors.Is(err, context.Canceled) {
		t.Fatalf("cancelled pause = %v", err)
	}
}

func TestUpgradeLiveOfficialCatalog(t *testing.T) {
	if os.Getenv("ONION_TEST_PUBLISHED_UPGRADE_CATALOG") == "" {
		t.Skip("set ONION_TEST_PUBLISHED_UPGRADE_CATALOG to check live KKManager manifests without installing files")
	}
	app, _, _ := upgradeFixture(t)
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	for _, game := range []string{"kk", "kks"} {
		root := t.TempDir()
		target := UpgradeGame{Game: game, Root: root, Mods: filepath.Join(root, "mods"), Ready: true}
		plan, err := app.upgradeCheck(ctx, target, upgradePreferences{Node: "official"}, false)
		if err != nil {
			t.Fatalf("%s official plan: %v", game, err)
		}
		ready := 0
		for _, task := range plan.Tasks {
			if task.Status == "ready" && len(task.Items) > 0 {
				ready++
			}
		}
		if ready == 0 || plan.Source != "官方清单" {
			t.Fatalf("%s official plan contains no downloadable Modpacks", game)
		}
		t.Logf("%s official plan: %d usable Modpacks out of %d applicable", game, ready, len(plan.Tasks))
	}
}
