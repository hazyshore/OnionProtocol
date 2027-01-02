package desktop

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSettingsFirstGameAndCardRoots(t *testing.T) {
	home := t.TempDir()
	app := storageTestApp(home)
	app.ready = make(chan struct{})
	close(app.ready)
	if !app.SettingsNeedsGameSetup() {
		t.Fatal("new profile missing setup hint")
	}
	for _, game := range []string{"kk", "kks"} {
		key := game + "_root"
		if err := app.repository.setConfiguredPath(key, filepath.Join(home, game)); err != nil {
			t.Fatal(err)
		}
		if app.SettingsNeedsGameSetup() {
			t.Fatal("configured game incorrectly treated as first launch", game)
		}
		if err := app.repository.setConfiguredPath(key, ""); err != nil {
			t.Fatal(err)
		}
	}
	first, second := t.TempDir(), t.TempDir()
	t.Cleanup(func() { waitForScan(t, app.library) })
	add := func(want int, paths ...string) {
		t.Helper()
		if n, err := app.AddCardFolders(paths); err != nil || n != want {
			t.Fatalf("added %d, want %d: %v", n, want, err)
		}
	}
	add(1, first, first)
	if app.SettingsNeedsGameSetup() {
		t.Fatal("existing card library incorrectly treated as first launch")
	}
	add(1, first, second, filepath.Join(home, "missing"))
	add(0, first, second)
	if n, err := app.AddCardFolders([]string{filepath.Join(home, "missing")}); n != 0 || err == nil {
		t.Fatal("accepted a missing directory", n, err)
	}
	if got := app.Status().Roots; len(got) != 2 {
		t.Fatalf("unexpected roots: %v", got)
	}
}

func TestSoftwareSettingsReachExistingConsumers(t *testing.T) {
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	profile := filepath.Join(root, "V3")
	legacyFile := filepath.Join(root, "OnionProtocol_config.json")
	legacyIndex := filepath.Join(root, "V2 index")
	archiveOutput := filepath.Join(root, "V2 extracted")
	legacy := map[string]any{"language": "ja-JP", "out_unpack": archiveOutput,
		"koi_paths": map[string]any{"resource_browser_scan_workers": 5, "zipmod_index_dir": legacyIndex}}
	if err := replaceJSON(legacyFile, legacy); err != nil {
		t.Fatal(err)
	}
	before, _ := os.ReadFile(legacyFile)
	mods := map[string]json.RawMessage{"zipmod_index_dir": json.RawMessage(rawModJSON(legacyIndex))}
	repo := newModRepository(profile, filepath.Join(root, "fallback"), mods)
	app := &App{repository: repo, library: newLibrary(filepath.Join(root, "browser")),
		archive:  archiveState{file: filepath.Join(profile, "archive.json"), legacy: []string{legacyFile}},
		software: softwareState{file: filepath.Join(profile, "software-settings.json"), legacy: []string{legacyFile}, startLanguage: "ja-JP"}}
	t.Cleanup(func() {
		if repo.db != nil {
			_ = repo.db.Close()
		}
	})
	loaded, err := app.SettingsRead()
	if err != nil || loaded.Language != "ja-JP" || loaded.Workers[0] != 5 || loaded.Paths["out_unpack"] != archiveOutput || loaded.IndexActive != legacyIndex {
		t.Fatalf("V2 settings were not imported: %+v, %v", loaded, err)
	}
	set := func(key, path string) {
		t.Helper()
		if _, err := app.SettingsSetPath(key, path); err != nil {
			t.Fatal(err)
		}
	}
	game := filepath.Join(root, "KK")
	if err := os.MkdirAll(filepath.Join(game, "UserData", "chara", "female"), 0o700); err != nil {
		t.Fatal(err)
	}
	for _, folder := range []string{"mods", "abdata", "BepInEx"} {
		if err := os.Mkdir(filepath.Join(game, folder), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(game, "Koikatu.exe"), nil, 0o600); err != nil {
		t.Fatal(err)
	}
	set("kk_root", game)
	if got := app.upgradeGame("kk"); got.Root != game || got.Mods != filepath.Join(game, "mods") {
		t.Fatalf("upgrade paths: %+v", got)
	}
	if got := app.CompletionCardSources()[0].Path; got != filepath.Join(game, "UserData", "chara", "female") {
		t.Fatalf("card paths: %q", got)
	}
	if _, err := app.SettingsSetPath("mod_repository", filepath.Join(game, "mods")); err == nil {
		t.Fatal("game Mods accepted as external repository")
	}
	if _, err := app.SettingsSetPath("kks_root", game); err == nil {
		t.Fatal("KK folder accepted as KKS")
	}
	set("kk_root", "")
	if got := repo.configuredPath("kk_female"); got != "" {
		t.Fatalf("clearing root left card path %q", got)
	}
	if _, err := os.Stat(filepath.Join(game, "Koikatu.exe")); err != nil {
		t.Fatal("configuration clear affected the game", err)
	}

	tool := filepath.Join(root, "7z.exe")
	if err := os.WriteFile(tool, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	set("sevenzip", tool)
	if got := app.upgradeHelper("7zip"); got != tool && aboutToolStatus("7-Zip", got, archiveSevenZipMinimum).Status != "ok" {
		t.Fatalf("runtime selected neither the configured tool nor a healthy fallback: %q", got)
	}
	if current, err := app.SettingsRead(); err != nil || current.Paths["sevenzip"] != tool || !current.ManualTools["sevenzip"] {
		t.Fatalf("fallback modified the configured tool: %+v, %v", current.Paths, err)
	}
	set("sevenzip", "")
	newOutput := filepath.Join(root, "V3 extracted")
	set("out_unpack", newOutput)
	if err := app.SettingsSetUnpackSource(true); err != nil {
		t.Fatal(err)
	}
	if actual, err := app.ArchiveGetSettings(); err != nil || actual.Unpack != newOutput || !actual.Source {
		t.Fatalf("archive reads another config: %+v, %v", actual, err)
	}
	set(sceneExtractDirKey, root)
	if path, err := app.chooseSceneExtractDirectory(filepath.Join(game, "card.png")); err != nil || path != root {
		t.Fatalf("scene output: %q, %v", path, err)
	}
	newIndex := filepath.Join(root, "new index")
	set("zipmod_index_dir", newIndex)
	if filepath.Dir(repo.indexFile()) != newIndex {
		t.Fatal("active database did not switch immediately")
	}
	if restarted := newModRepository(profile, filepath.Join(root, "fallback"), mods); filepath.Dir(restarted.database) != newIndex {
		t.Fatal("new index directory did not take effect after reopening")
	}
	cache := filepath.Join(root, "separate cache")
	set("resource_browser_cache_dir", cache)
	if err := app.SettingsSetWorkers("scan", 2); err != nil {
		t.Fatal(err)
	}
	if err := app.SettingsSetWorkers("card", 1); err != nil {
		t.Fatal(err)
	}
	if repo.ruleSettings("unused").Workers != 1 || app.library.workers != 2 {
		t.Fatal("worker limits ignored")
	}
	cards := filepath.Join(root, "cards")
	if err := os.Mkdir(cards, 0o700); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, cards)("sample.png", "KoiKatuChara")
	app.library.open(cards, true)
	if scan := waitForScan(t, app.library); scan.Found != 1 || scan.Error != "" || scan.Warning != "" {
		t.Fatalf("parallel scan using configured cache: %+v", scan)
	}
	if _, err := os.Stat(filepath.Join(cache, "card-index-v3.sqlite3")); err != nil {
		t.Fatalf("index was not stored in configured directory: %v", err)
	}
	if err := app.SettingsSetLanguage("en-US"); err != nil {
		t.Fatal(err)
	}
	loaded, err = app.SettingsRead()
	if err != nil || loaded.Language != "en-US" || loaded.ActiveLanguage != "ja-JP" {
		t.Fatalf("pending language: %+v, %v", loaded, err)
	}
	if after, _ := os.ReadFile(legacyFile); !bytes.Equal(after, before) {
		t.Fatal("V2 configuration was changed")
	}
}

func TestSoftwarePreferencesIgnoreOldTheme(t *testing.T) {
	file := filepath.Join(t.TempDir(), "software-settings.json")
	if err := os.WriteFile(file, []byte(`{"language":"ja-JP","theme":"custom.optheme","resource_browser_scan_workers":5}`), 0o600); err != nil {
		t.Fatal(err)
	}
	app := &App{software: softwareState{file: file}}
	if err := app.SettingsSetLanguage("en-US"); err != nil {
		t.Fatal(err)
	}
	var saved map[string]json.RawMessage
	if err := readJSON(file, &saved); err != nil {
		t.Fatal(err)
	}
	if _, ok := saved["theme"]; ok {
		t.Fatal("retired theme was saved again")
	}
	if string(saved["language"]) != `"en-US"` || string(saved["resource_browser_scan_workers"]) != "5" {
		t.Fatalf("other preferences were lost: %v", saved)
	}
}

func TestSoftwareNativeDialogLocale(t *testing.T) {
	a := &App{software: softwareState{startLanguage: "en-US"}}
	if text := a.uiText("选择卡片文件夹"); text == "" || text == "选择卡片文件夹" {
		t.Fatalf("native card chooser has no English title: %q", text)
	}
	title := a.uiTemplate("选择 {v0} 游戏目录", "KKS")
	if !strings.Contains(title, "KKS") || strings.Contains(title, "游戏目录") || strings.Contains(title, "{v0}") {
		t.Fatalf("native title did not preserve the game name in the localized text: %q", title)
	}
}

func TestSoftwareCloudChecksSavedMemberKey(t *testing.T) {
	service := httptest.NewTLSServer(http.HandlerFunc(func(out http.ResponseWriter, req *http.Request) {
		if req.Method != http.MethodPost || req.URL.Path != "/member/status" || req.Header.Get("Authorization") != "Bearer fixture-key" || req.Header.Get("X-Onion-Device") != "fixture-device" {
			t.Error("membership request did not match saved configuration")
			out.WriteHeader(http.StatusUnauthorized)
			return
		}
		_, _ = out.Write([]byte(`{"tier":"paid","quota_bytes_day":8192,"remaining_bytes_today":0,"bound_devices":1,"max_devices":2}`))
	}))
	defer service.Close()
	profile := t.TempDir()
	repo := newModRepository(profile, profile, map[string]json.RawMessage{"cloud_mirror": json.RawMessage(`{"device_hash":"fixture-device"}`)})
	app := &App{repository: repo}
	app.completion.cloudHTTP = service.Client()
	if config, err := app.CompletionSaveCloud(false, service.URL, "fixture-key", false); err != nil || !config.HasToken {
		t.Fatalf("save: %+v, %v", config, err)
	}
	raw, err := os.ReadFile(filepath.Join(profile, "completion-cloud.json"))
	if err != nil || strings.Contains(string(raw), "fixture-key") {
		t.Fatal("member Key was not protected", err)
	}
	status, err := app.SettingsCloudMember()
	if err != nil || status.Tier != "paid" || status.Remaining == nil || *status.Remaining != 0 {
		t.Fatalf("member status: %+v, %v", status, err)
	}
	if changed, err := app.CompletionSaveCloud(false, "https://other.invalid", "", false); err != nil || changed.HasToken {
		t.Fatalf("origin change left old key in place: %+v, %v", changed, err)
	}
}
