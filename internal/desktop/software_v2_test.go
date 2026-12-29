package desktop

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"sync/atomic"
	"testing"
)

func TestSoftwareSettingsAgainstV2(t *testing.T) {
	reference := os.Getenv("ONION_TEST_V2_SETTINGS")
	if reference == "" {
		t.Skip("V2 settings reference is not configured")
	}
	var fixture struct {
		Game, Incomplete, Repository, Index, Cache, FolderCache string
		GamePaths                                               map[string]string
		PathChecks                                              []bool
		ValidEntries                                            int
		Scenarios                                               []struct {
			Available, Extra int64
			Count, Actual    int
		}
	}
	if err := readJSON(reference, &fixture); err != nil {
		t.Fatal(err)
	}
	base := t.TempDir()
	profile := filepath.Join(base, "preferences")
	defaultIndex := filepath.Join(base, "initial-index")
	repo := newModRepository(profile, defaultIndex, nil)
	app := &App{repository: repo, archive: archiveState{file: filepath.Join(profile, "archive.json")},
		software: softwareState{file: filepath.Join(profile, "software-settings.json")}}
	t.Cleanup(func() {
		if repo.db != nil {
			_ = repo.db.Close()
		}
	})
	checks := []bool{
		app.checkSoftwareGameRoot("kk", fixture.Game) == nil,
		app.checkSoftwareGameRoot("kk", fixture.Incomplete) == nil,
		app.checkSoftwareGameRoot("kks", fixture.Game) == nil,
		app.checkSoftwareRepository("mod_repository", filepath.Join(fixture.Game, "mods")) == nil,
		app.checkSoftwareRepository("mod_repository", fixture.Repository) == nil,
	}
	if !slices.Equal(checks, fixture.PathChecks) {
		t.Fatalf("V2 path checks %v, V3 %v", fixture.PathChecks, checks)
	}
	if _, err := app.SettingsSetPath("kk_root", fixture.Game); err != nil {
		t.Fatal(err)
	}
	for key, expected := range fixture.GamePaths {
		if got := repo.configuredPath(key); got != expected {
			t.Fatalf("%s was %q, V2 derives %q", key, got, expected)
		}
	}
	if _, err := app.SettingsSetPath("zipmod_index_dir", fixture.Index); err != nil {
		t.Fatal(err)
	}
	sources, err := app.ModRepositorySources()
	if err != nil {
		t.Fatal(err)
	}
	index := slices.IndexFunc(sources, func(source ModSource) bool { return source.Key == "mod_repository" })
	if index < 0 || sources[index].Root != fixture.Repository || sources[index].Valid != fixture.ValidEntries {
		t.Fatalf("failed to load V2-built index in the current session: %+v", sources)
	}
	badIndex := filepath.Join(base, "invalid-index")
	if err := os.MkdirAll(badIndex, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(badIndex, "koi_zipmod_cache.sqlite3"), []byte("invalid SQLite file"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := app.SettingsSetPath("zipmod_index_dir", badIndex); err == nil || filepath.Dir(repo.indexFile()) != fixture.Index {
		t.Fatal("a failed switch replaced the active index")
	}
	if _, err := app.SettingsSetPath("zipmod_index_dir", ""); err != nil || filepath.Dir(repo.indexFile()) != defaultIndex {
		t.Fatalf("could not reset the index directory: %v", err)
	}
	store := indexStore{dir: base, perFolder: true, cacheDir: fixture.Cache}
	if path := filepath.Dir(store.indexPath(fixture.Game)); !sameModPath(path, fixture.FolderCache) {
		t.Fatalf("V3 cache directory %q differs from V2 %q", path, fixture.FolderCache)
	}
	store.cacheDir = ""
	if !sameModPath(filepath.Dir(store.indexPath(fixture.Game)), filepath.Join(base, "cache", "resource_browser_folders", filepath.Base(fixture.FolderCache))) {
		t.Fatal("default card cache is outside the application profile")
	}
	for _, fixture := range fixture.Scenarios {
		if got := modSceneWorkers(12, 12, 10, fixture.Count, 24<<30, fixture.Available, fixture.Extra); got != fixture.Actual {
			t.Errorf("runtime limit %+v differs from V2: %d", fixture, got)
		}
	}
}

func TestSoftwareCloudMatchesV2MemberRetriesAndAdvancedPreference(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if requests.Add(1) < 3 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte(`{"error":"device_limit_exceeded"}`))
	}))
	defer server.Close()
	profile := t.TempDir()
	app := &App{repository: newModRepository(profile, profile, map[string]json.RawMessage{
		"cloud_mirror": json.RawMessage(`{"device_hash":"fixture-device","advanced_visible":true}`),
	})}
	app.completion.cloudHTTP = server.Client()
	if !app.CompletionCloudSettings().Advanced {
		t.Fatal("V2 advanced visibility did not load")
	}
	settings, err := app.SettingsSaveCloud(true, server.URL, "fixture", false, false)
	if err != nil || settings.Advanced || app.CompletionCloudSettings().Advanced || !settings.HasToken || app.SettingsRevealCloudKey() != "fixture" {
		t.Fatalf("cloud settings: %+v, %v", settings, err)
	}
	result, err := app.SettingsCloudMember()
	if err != nil || result.Failure != "device_limit" || result.Attempts != 3 || requests.Load() != 3 {
		t.Fatalf("classified member result: %+v, %v, calls %d", result, err, requests.Load())
	}
}
