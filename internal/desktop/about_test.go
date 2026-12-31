package desktop

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestAboutLibraryUsesCompletedIndexes(t *testing.T) {
	profile, root := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, root)
	write("card.png", "KoiKatuChara")
	write("image.png", "")
	app := &App{library: newLibrary(profile), repository: newModRepository(profile, profile, nil)}
	app.library.open(root, true)
	waitForScan(t, app.library)
	first := app.AboutLibraryStatus()
	card, err := os.Stat(filepath.Join(root, "card.png"))
	if err != nil {
		t.Fatal(err)
	}
	if first.Cards != 1 || first.Bytes != card.Size() || first.Scan == nil || first.Scan.Added != 1 || first.Scan.Completed == 0 {
		t.Fatalf("unexpected library summary: %+v", first)
	}
	if _, err := os.Stat(app.repository.database); !os.IsNotExist(err) {
		t.Fatalf("reading status created a Mod index: %v", err)
	}
	child := filepath.Join(root, "sub")
	if err := os.Mkdir(child, 0o700); err != nil {
		t.Fatal(err)
	}
	write("sub/second.png", "KoiKatuClothes")
	app.library.refresh()
	waitForScan(t, app.library)
	app.library = newLibrary(profile)
	app.library.restore("")
	restored := app.AboutLibraryStatus()
	if restored.Cards != 2 || restored.Scan == nil || restored.Scan.Added != 1 || restored.ScanRoot != first.ScanRoot || restored.Scanning {
		t.Fatalf("wrong scan after restoring index: %+v", restored)
	}
	if err := app.library.addBrowserRoots([]string{root, child}); err != nil {
		t.Fatal(err)
	}
	waitForScan(t, app.library)
	db, err := app.repository.connection()
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err := db.Exec("INSERT INTO zipmod_global_index(source_key,guid,primary_guid,updated_at,payload) VALUES('source','mod','mod',1,'{}')"); err != nil {
		t.Fatal(err)
	}
	combined := app.AboutLibraryStatus()
	if combined.Cards != 2 || combined.Bytes != restored.Bytes || combined.ModCount == nil || *combined.ModCount != 1 {
		t.Fatalf("wrong combined totals: %+v", combined)
	}
}

func TestAboutUsesArchiveToolAndExecutableVersion(t *testing.T) {
	binary := testSevenZipPath()
	if binary == "" {
		t.Skip("bundled 7-Zip is unavailable")
	}
	app := &App{archive: archiveState{tool: binary}}
	actual := app.AboutInformation().Tools["sevenzip"]
	if actual.Path != binary || actual.Version == "" || actual.Status != "ok" {
		t.Fatalf("invalid version from bundled 7-Zip: %+v", actual)
	}
	if old := aboutToolStatus("7-Zip", binary, "99.0"); old.Status != "old" {
		t.Fatalf("expected a warning below the minimum version: %+v", old)
	}
	if unknown := aboutToolStatus("7-Zip", filepath.Join(t.TempDir(), "7z.exe"), "25.00"); unknown.Status != "unknown" {
		t.Fatalf("versionless executable status: %+v", unknown)
	}
	versionless := filepath.Join(t.TempDir(), "7z.exe")
	if err := os.WriteFile(versionless, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if effective := chooseCompressionTool("7z.exe", "7-Zip", archiveSevenZipMinimum, versionless, []string{binary}); effective == versionless || !compressionToolHealthy(compressionToolVersion(effective), archiveSevenZipMinimum) {
		t.Fatalf("automatic fallback did not select a healthy tool: %q", effective)
	}
	if effective := chooseCompressionTool("7z.exe", "7-Zip", "99.00", versionless, []string{binary}); effective != versionless {
		t.Fatalf("fallback replaced the selected tool with another unsupported version: %q", effective)
	}
}

func TestAboutUpdateChecksV3FallbackAndPersistsSkip(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		switch r.URL.Path {
		case "/legacy":
			_, _ = io.WriteString(w, `{"version":"2.3.4-alpha","download_url":"https://example.invalid/v2.exe"}`)
		case "/v3":
			_, _ = io.WriteString(w, `{"channels":{"dev":{"version":"3.0.1-alpha.2","display_version":"3.0.1 Alpha 2","release_date":"2026-11-27","title":{"zh-CN":"示例更新","en-US":"Update fixture"},"notes":{"en-US":["A fixture note"]},"download_url":"file:///C:/fixture.exe","page_url":"https://example.invalid/releases/v3","sha256":"`+strings.Repeat("a", 64)+`"}}}`)
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	file := filepath.Join(t.TempDir(), "update-check.json")
	config := aboutUpdateConfig{ManifestURL: server.URL + "/legacy", FallbackURLs: []string{server.URL + "/v3"}}
	if err := replaceJSON(file, config); err != nil {
		t.Fatal(err)
	}
	app := &App{about: aboutState{file: file, client: server.Client()}, software: softwareState{startLanguage: "en-US"}}
	if initial := app.AboutUpdateStatus(); initial.Status != "current" {
		t.Fatalf("initial status: %+v", initial)
	}
	result := app.AboutCheckUpdate()
	if requests.Load() != 2 || result.Status != "available" || !result.CanSkip || !result.CanDownload ||
		result.url != "https://example.invalid/releases/v3" || result.Title != "Update fixture" || len(result.Notes) != 1 || result.SHA256 == "" {
		t.Fatalf("manifest result: %+v", result)
	}
	if resultJSON, err := json.Marshal(result); err != nil || strings.Contains(string(resultJSON), "example.invalid") {
		t.Fatalf("update result exposed an action URL: %s, %v", resultJSON, err)
	}
	if _, err := app.AboutSkipUpdate("3.1.0"); err == nil {
		t.Fatal("stale update selection was accepted")
	}
	if ignored, err := app.AboutSkipUpdate(result.Version); err != nil || ignored.Status != "ignored" || !ignored.CanSkip {
		t.Fatalf("skip result: %+v, %v", ignored, err)
	}
	if ignored, err := app.AboutSkipUpdate(result.Version); err != nil || ignored.Status != "ignored" {
		t.Fatalf("repeating an ignored version should preserve the same state: %+v, %v", ignored, err)
	}
	restarted := &App{about: aboutState{file: file, client: server.Client()}}
	if ignored := restarted.AboutCheckUpdate(); ignored.Status != "ignored" || !ignored.CanSkip || !ignored.CanDownload {
		t.Fatalf("ignore did not survive restart: %+v", ignored)
	}
}

func TestAboutUpdateDisabledRequiredAndOldFeed(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if r.URL.Path == "/old-feed" {
			_, _ = io.WriteString(w, `{"version":"2.3.4-alpha","download_url":"https://example.invalid/v2"}`)
			return
		}
		_, _ = io.WriteString(w, `{"version":"3.0.1","required":true,"download_url":"https://example.invalid/v3"}`)
	}))
	defer server.Close()
	file := filepath.Join(t.TempDir(), "update-check.json")
	app := &App{about: aboutState{file: file, client: server.Client(), manualOnly: true}}
	if got := app.checkAboutUpdate(true); got.Status != "current" || !got.GitHub || got.Mode != "manual" || requests.Load() != 0 {
		t.Fatalf("temporary executables should default to manual GitHub checks: %+v", got)
	}
	disabled := false
	config := aboutUpdateConfig{ManifestURL: server.URL, Enabled: &disabled}
	if err := replaceJSON(file, config); err != nil {
		t.Fatal(err)
	}
	if got := app.AboutCheckUpdate(); got.Status != "disabled" || requests.Load() != 0 {
		t.Fatalf("disabled app checked a URL: %+v", got)
	}
	config.Enabled, config.AutoCheck, config.SkippedVersion = nil, &disabled, "3.0.1"
	if err := replaceJSON(file, config); err != nil {
		t.Fatal(err)
	}
	if got := app.checkAboutUpdate(true); got.Status != "current" || requests.Load() != 0 {
		t.Fatalf("automatic checking did not respect configuration: %+v", got)
	}
	if got := app.AboutCheckUpdate(); got.Status != "available" || !got.Mandatory || got.CanSkip {
		t.Fatalf("required update result: %+v", got)
	}
	if _, err := app.AboutSkipUpdate("3.0.1"); err == nil {
		t.Fatal("required update was skipped")
	}
	config.ManifestURL = server.URL + "/old-feed"
	if err := replaceJSON(file, config); err != nil {
		t.Fatal(err)
	}
	if got := app.AboutCheckUpdate(); got.Status != "error" || got.CanDownload || !strings.Contains(got.Error, "V3 更新源") {
		t.Fatalf("old feed produced an update action: %+v", got)
	}
}

func TestAboutVersionOrdersDevelopmentAndReleaseBuilds(t *testing.T) {
	for _, pair := range [][2]string{{"V3.0.0 Alpha 2", "3.0.0-dev"}, {"3.0.0-alpha.10", "3.0.0-alpha.9"},
		{"3.0.0-beta.1", "3.0.0-alpha.10"}, {"3.0.0", "3.0.0-rc1"}, {"3.0.1", "3.0"}} {
		newer, a := parseAboutVersion(pair[0])
		older, b := parseAboutVersion(pair[1])
		if !a || !b || compareAboutVersion(newer, older) <= 0 {
			t.Errorf("version ordering: %q should be newer than %q", pair[0], pair[1])
		}
	}
}
