package desktop

import (
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func pluginFixture(t *testing.T) (*App, string, string, string) {
	t.Helper()
	host, one, two := os.Getenv("ONION_TEST_PLUGIN_HOST"), os.Getenv("ONION_TEST_PLUGIN_ONE"), os.Getenv("ONION_TEST_PLUGIN_TWO")
	if host == "" || one == "" || two == "" {
		t.Skip("set the plugin host and two compiled DLL fixtures")
	}
	a, root, _ := upgradeFixture(t)
	a.plugins.host = host
	base := filepath.Join(root, "BepInEx")
	for _, name := range []string{"plugins", "patchers", "config"} {
		if err := os.MkdirAll(filepath.Join(base, name), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	return a, base, one, two
}
func pluginWriteFixture(t *testing.T, source, target string) {
	t.Helper()
	data, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, data, 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestPluginScanToggleArchiveInstallAndRestore(t *testing.T) {
	a, base, one, two := pluginFixture(t)
	start := filepath.Join(base, "plugins", "Fixture.dll")
	pluginWriteFixture(t, one, start)
	cfg := filepath.Join(base, "config", "com.test.fixture.cfg")
	upgradeText(t, cfg, "fixture settings")
	touch := filepath.Join(base, "LogOutput.log")
	upgradeText(t, touch, "[Info : BepInEx] Loading [Fixture Plugin 1.0.0]\n")
	scan, err := a.PluginScan("kk")
	if err != nil || len(scan.Records) != 1 || scan.Records[0].GUID != "com.test.fixture" || scan.Records[0].Load != "loaded" || len(scan.Records[0].Configs) != 1 {
		t.Fatalf("scan = %+v %v", scan, err)
	}
	change, err := a.PluginChange("kk", "disable", []string{scan.Records[0].ID}, false, false)
	if err != nil || change.Batch.Status != "completed" || len(change.Inventory.Records) != 1 || change.Inventory.Records[0].Enabled {
		t.Fatalf("disable = %+v %v", change, err)
	}
	change, err = a.PluginChange("kk", "enable", []string{change.Inventory.Records[0].ID}, false, false)
	if err != nil || change.Batch.Status != "completed" || !change.Inventory.Records[0].Enabled {
		t.Fatalf("enable = %+v %v", change, err)
	}
	plan, err := a.PluginPrepareInstall("kk", two)
	if err != nil || len(plan.Items) != 1 || plan.Items[0].Status != "upgrade" || plan.Items[0].Version != "2.0.0" {
		t.Fatalf("plan = %+v %v", plan, err)
	}
	installed, err := a.PluginApplyInstall(plan.ID, []string{plan.Items[0].ID}, true)
	if err != nil || installed.Batch.Status != "completed" || len(installed.Inventory.Records) != 1 || installed.Inventory.Records[0].Version != "2.0.0" {
		t.Fatalf("install = %+v %v", installed, err)
	}
	if _, err = os.Stat(start); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("previous DLL not replaced: %v", err)
	}
	restored, err := a.PluginRestore("kk", installed.Batch.ID)
	if err != nil || restored.Batch.Status != "restored" || len(restored.Inventory.Records) != 1 || restored.Inventory.Records[0].Version != "1.0.0" {
		t.Fatalf("install restore = %+v %v", restored, err)
	}
	archived, err := a.PluginChange("kk", "archive", []string{restored.Inventory.Records[0].ID}, true, true)
	if err != nil || archived.Batch.Status != "completed" || len(archived.Inventory.Records) != 0 || len(archived.Batch.Items) != 2 {
		t.Fatalf("archive = %+v %v", archived, err)
	}
	if _, err = os.Stat(cfg); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("CFG should be archived: %v", err)
	}
	restored, err = a.PluginRestore("kk", archived.Batch.ID)
	if err != nil || restored.Batch.Status != "restored" || len(restored.Inventory.Records) != 1 {
		t.Fatalf("archive restore = %+v %v", restored, err)
	}
	upgradeAssertFile(t, cfg, "fixture settings")
	history, err := a.PluginHistory("kk")
	if err != nil || len(history) != 4 {
		t.Fatalf("history = %+v %v", history, err)
	}
}

func TestPluginCardDependenciesExplicitAndInferred(t *testing.T) {
	a, base, one, _ := pluginFixture(t)
	pluginWriteFixture(t, one, filepath.Join(base, "plugins", "Fixture.dll"))
	if _, err := a.PluginScan("kk"); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "character.png")
	makeEditorFixture(t, file)
	card, err := readEditorCard(file)
	if err != nil {
		t.Fatal(err)
	}
	kkex := card.block("KKEx")
	list := mpEditorMap()
	list.set("info", mpEditorValue("com.test.fixture com.test.missing"))
	kkex.data = mpEditorMap()
	kkex.data.set("PluginListTool", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), list}})
	kkex.data.set("com.test.inferred", mpEditorMap())
	kkex.changed = true
	raw, err := card.build(nil)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(file, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	result, err := a.PluginCheckCards("kk", []string{file, file})
	if err != nil || len(result.Rows) != 3 || len(result.Warnings) != 0 {
		t.Fatalf("rows=%+v %v", result, err)
	}
	status := map[string]string{}
	for _, row := range result.Rows {
		status[row.GUID] = row.Kind + "/" + row.Status
		if len(row.Cards) != 1 {
			t.Fatal("queue not deduplicated")
		}
	}
	if status["com.test.fixture"] != "explicit/installed" || status["com.test.missing"] != "explicit/missing" || status["com.test.inferred"] != "inferred/missing" {
		t.Fatalf("statuses=%v", status)
	}
}

func TestPluginSignedCloudInstallAndSubmission(t *testing.T) {
	a, base, one, _ := pluginFixture(t)
	if _, err := a.PluginScan("kk"); err != nil {
		t.Fatal(err)
	}
	dll, err := os.ReadFile(one)
	if err != nil {
		t.Fatal(err)
	}
	const rel = "BepInEx/plugins/Cloud.dll"
	var artifact bytes.Buffer
	zipwriter := zip.NewWriter(&artifact)
	manifest := map[string]any{"schema": 1, "package_id": "fixture.pack", "release_id": "r1", "version": "1.0.0", "games": []string{"kk"}, "guids": []string{"com.test.fixture"}, "files": []pluginSignedFile{{Path: rel, Size: int64(len(dll)), SHA: fmt.Sprintf("%x", sha256.Sum256(dll)), Entry: true}}}
	for file, body := range map[string][]byte{"plugin-package.json": []byte(rawModJSON(manifest)), "payload/" + rel: dll} {
		w, err := zipwriter.Create(file)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = w.Write(body); err != nil {
			t.Fatal(err)
		}
	}
	if err = zipwriter.Close(); err != nil {
		t.Fatal(err)
	}
	var compressed bytes.Buffer
	gz := gzip.NewWriter(&compressed)
	release := PluginCloudRelease{ID: "r1", Version: "1.0.0", Status: "active", Channel: "stable", Games: []string{"kk"}, Owned: []string{rel}, GUIDs: []string{"com.test.fixture"}, Artifact: pluginCloudArtifact{ID: "fixture.zip", Size: int64(artifact.Len()), SHA: fmt.Sprintf("%x", sha256.Sum256(artifact.Bytes()))}}
	_ = json.NewEncoder(gz).Encode(PluginCatalog{Schema: 1, Kind: "onionprotocol_plugin_catalog", Complete: true, Packages: []PluginCloudPackage{{ID: "fixture.pack", Name: "Fixture", GUID: "com.test.fixture", Releases: []PluginCloudRelease{release}}}})
	if err = gz.Close(); err != nil {
		t.Fatal(err)
	}
	pub, priv, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	key, err := x509.MarshalPKIXPublicKey(pub)
	if err != nil {
		t.Fatal(err)
	}
	signed := []byte(rawModJSON(map[string]any{"generated_at": "2026-01-01T00:00:00Z", "catalog": map[string]any{"key": "catalog.gz", "sha256": fmt.Sprintf("%x", sha256.Sum256(compressed.Bytes())), "bytes": compressed.Len()}}))
	canonical, err := pluginCanonical(signed)
	if err != nil {
		t.Fatal(err)
	}
	pointer := pluginPointer{Schema: 1, Kind: "onionprotocol_plugin_index_pointer", Signed: signed, Signature: base64.StdEncoding.EncodeToString(ed25519.Sign(priv, canonical))}
	var posted atomic.Bool
	var tickets atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		send := func(v any) { _ = json.NewEncoder(w).Encode(v) }
		switch r.URL.Path {
		case "/latest.json":
			send(pointer)
		case "/catalog.gz":
			_, _ = w.Write(compressed.Bytes())
		case "/v1/plugins/ticket":
			tickets.Add(1)
			send(map[string]string{"ticket": "fixture-ticket"})
		case "/v1/plugins/download/fixture-ticket":
			send(map[string]string{"download_url": "https://" + r.Host + "/download"})
		case "/download":
			_, _ = w.Write(artifact.Bytes())
		case "/v1/device/status":
			send(map[string]any{"capabilities": map[string]bool{"submissions": true}})
		case "/v1/submissions/request":
			send(map[string]any{"submission_id": "fixture-review", "upload": map[string]any{"url": "https://" + r.Host + "/storage", "expires_at": time.Now().Add(time.Minute).Unix()}})
		case "/storage":
			body, err := io.ReadAll(r.Body)
			z, zerr := zip.NewReader(bytes.NewReader(body), int64(len(body)))
			if r.Method != "PUT" || err != nil || zerr != nil || len(z.File) != 2 || z.File[0].Name != "submission-manifest.json" {
				t.Error("invalid submitted package")
				w.WriteHeader(422)
				return
			}
			posted.Store(true)
		case "/v1/submissions/fixture-review/complete":
			send(map[string]any{"accepted": true, "submission_id": "fixture-review"})
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	a.plugins.client = server.Client()
	a.repository.legacy["plugin_cloud"] = json.RawMessage(rawModJSON(pluginCloudConfig{Index: server.URL + "/latest.json", API: server.URL + "/v1", Key: string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: key}))}))
	catalog, err := a.PluginCloudRefresh(true)
	if err != nil || len(catalog.Packages) != 1 || !catalog.Enabled {
		t.Fatalf("catalog=%+v %v", catalog, err)
	}
	plan, err := a.PluginCloudPrepare("kk", "fixture.pack", "r1")
	if err != nil || len(plan.Items) != 1 || plan.Items[0].GUID != "com.test.fixture" {
		t.Fatalf("cloud plan=%+v %v", plan, err)
	}
	if _, err := a.PluginApplyInstall(plan.ID, []string{plan.Items[0].ID}, false); err == nil {
		t.Fatal("unconfirmed cloud install accepted")
	}
	installed, err := a.PluginApplyInstall(plan.ID, []string{plan.Items[0].ID}, true)
	if err != nil || installed.Batch.Status != "completed" || len(installed.Inventory.Records) != 1 {
		t.Fatalf("cloud install=%+v %v", installed, err)
	}
	if choices := a.PluginCloudChoices("kk")["fixture.pack"]; choices.Version != "1.0.0" || len(choices.Versions) != 1 || !choices.Versions[0].Installed || choices.Versions[0].Action != "reinstall" {
		t.Fatalf("receipt version choices = %+v", choices)
	}
	cachedPlan, err := a.PluginCloudPrepare("kk", "fixture.pack", "r1")
	if err != nil || len(cachedPlan.Items) != 1 || cachedPlan.Items[0].Status != "same_hash" || tickets.Load() != 1 {
		t.Fatalf("cached reinstall preview=%+v, tickets=%d, err=%v", cachedPlan, tickets.Load(), err)
	}
	a.PluginDiscardInstall(cachedPlan.ID)
	restored, err := a.PluginCloudRestore("kk", "fixture.pack")
	if err != nil || restored.Batch.Status != "restored" || len(restored.Inventory.Records) != 0 {
		t.Fatalf("cloud restore=%+v %v", restored, err)
	}
	if _, err = os.Stat(filepath.Join(base, "plugins", "Cloud.dll")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("cloud restore did not remove installed DLL: %v", err)
	}
	ready, err := a.PluginSubmissionReady()
	if err != nil || !ready {
		t.Fatalf("submission capability=%v %v", ready, err)
	}
	folder := t.TempDir()
	pluginWriteFixture(t, one, filepath.Join(folder, "One.dll"))
	upgradeText(t, filepath.Join(folder, "private.cfg"), "must not be submitted")
	draft, err := a.PluginPrepareUpload("kk", folder)
	if err != nil || len(draft.Items) != 1 {
		t.Fatalf("draft=%+v %v", draft, err)
	}
	if _, err = a.PluginUpload(draft.ID, false); err == nil {
		t.Fatal("unconfirmed upload accepted")
	}
	result, err := a.PluginUpload(draft.ID, true)
	if err != nil || !posted.Load() || strings.Join(result.IDs, ",") != "fixture-review" {
		t.Fatalf("upload=%+v %v", result, err)
	}
	legacy := t.TempDir()
	upgradeText(t, filepath.Join(legacy, "latest.json"), rawModJSON(pointer))
	if err = os.WriteFile(filepath.Join(legacy, "catalog.json.gz"), compressed.Bytes(), 0o600); err != nil {
		t.Fatal(err)
	}
	a.repository.legacy["plugin_cloud"] = json.RawMessage(rawModJSON(pluginCloudConfig{Index: "https://127.0.0.1:1/latest.json", CacheDir: legacy, Key: string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: key}))}))
	cached, err := a.PluginCloudRefresh(true)
	if err != nil || !cached.Cached || len(cached.Packages) != 1 {
		t.Fatalf("legacy catalog fallback = %+v %v", cached, err)
	}
}

func TestPluginSwitchBundledDependencies(t *testing.T) {
	inv := PluginInventory{root: t.TempDir()}
	core := PluginDependency{GUID: "Core", Kind: "hard", Minimum: "2.0"}
	external := PluginDependency{GUID: "external", Kind: "soft"}
	listed := pluginCloudDependency{GUID: "EXTERNAL", Kind: "soft"}
	for _, tc := range []struct {
		name     string
		actual   []PluginDependency
		catalog  []pluginCloudDependency
		mismatch bool
		blocker  string
	}{
		{"external only catalog", []PluginDependency{core, external}, []pluginCloudDependency{listed}, false, ""},
		{"explicit internal dependency", []PluginDependency{core}, []pluginCloudDependency{{GUID: "core", Kind: "hard"}}, false, ""},
		{"internal soft dependency", []PluginDependency{{GUID: "core", Kind: "soft"}}, nil, false, ""},
		{"unknown internal kind", []PluginDependency{{GUID: "core", Kind: "unknown"}}, nil, true, ""},
		{"internal version too low", []PluginDependency{{GUID: "core", Kind: "hard", Minimum: "2.1"}}, nil, false, "依赖版本不足：core"},
		{"missing external provider", []PluginDependency{core, {GUID: "other", Kind: "hard"}}, []pluginCloudDependency{{GUID: "other", Kind: "hard"}}, false, "缺少硬依赖：other"},
		{"unlisted external dependency", []PluginDependency{core, external}, nil, true, ""},
		{"extension data is not a provider", []PluginDependency{{GUID: "save.data", Kind: "hard"}}, nil, true, ""},
		{"external type changed", []PluginDependency{{GUID: "external", Kind: "hard"}}, []pluginCloudDependency{listed}, true, ""},
		{"internal type changed", []PluginDependency{core}, []pluginCloudDependency{{GUID: "core", Kind: "soft"}}, true, ""},
		{"listed dependency absent", []PluginDependency{core}, []pluginCloudDependency{listed}, true, ""},
		{"unlisted self dependency", []PluginDependency{{GUID: "app", Kind: "hard"}}, nil, true, ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			candidates := []PluginRecord{
				{Declarations: []PluginDeclaration{{GUID: "app", Version: "1.0", Dependencies: tc.actual}}},
				{Declarations: []PluginDeclaration{{GUID: "CORE", Version: "2.0"}}, ExtData: []string{"save.data"}},
			}
			release := PluginCloudRelease{Package: "fixture.pack", Version: "1.0", GUIDs: []string{"app", "core"}, Dependencies: tc.catalog}
			var plan PluginInstallPlan
			err := new(App).preparePluginSwitch(context.Background(), inv, &plan, candidates, release)
			if tc.mismatch {
				if err == nil || !strings.Contains(err.Error(), "DLL 实际依赖") {
					t.Fatalf("expected dependency mismatch, got %v", err)
				}
				return
			}
			if err != nil || strings.Join(plan.Blockers, ",") != tc.blocker {
				t.Fatalf("blockers = %v, err = %v", plan.Blockers, err)
			}
		})
	}
}

func TestPluginCloudVersionChoicesRetainInstalledHiddenAndBeta(t *testing.T) {
	release := func(id, version, channel, status string) PluginCloudRelease {
		return PluginCloudRelease{ID: id, Version: version, Channel: channel, Status: status, Games: []string{"kk"}}
	}
	pkg := PluginCloudPackage{Releases: []PluginCloudRelease{
		release("new", "1.10.0", "stable", "active"),
		release("old", "1.2.0", "stable", "deprecated"),
		release("installed", "2.0.0-beta.1", "beta", "hidden"),
		release("withdrawn", "5.0", "stable", "withdrawn"),
		release("hidden", "4.0", "stable", "hidden"),
		release("blocked", "0.9", "legacy", "security_blocked"),
	}}
	got := pluginCloudSelection(pkg, "kk", "2.0.0-beta.1", "installed")
	want := []PluginCloudChoice{{"installed", "reinstall", true}, {"new", "downgrade", false}, {"old", "downgrade", false}, {"blocked", "downgrade", false}}
	if !slices.Equal(got.Versions, want) || len(pluginCloudSelection(pkg, "kks", "", "").Versions) != 0 {
		t.Fatalf("version choices = %+v", got)
	}
}

func TestPluginRestoreV2ArchiveBatch(t *testing.T) {
	a, gameRoot, _ := upgradeFixture(t)
	base := filepath.Join(gameRoot, "BepInEx")
	old := filepath.Join(base, "config", "example.cfg")
	batchID := "20261126-103015-61a7f9ae"
	manifest := filepath.Join(gameRoot, "OnionProtocol_Backups", "Plugins", batchID, "batch.json")
	backup := filepath.Join(filepath.Dir(manifest), "files", "config", "example.cfg")
	const contents = "V2 configuration"
	upgradeText(t, backup, contents)
	if err := os.MkdirAll(filepath.Dir(old), 0o700); err != nil {
		t.Fatal(err)
	}
	document := map[string]any{
		"batch_id": batchID, "operation": "archive", "game": "kk", "game_root": gameRoot, "bepinex_path": base,
		"created_at": 1795689015.0, "status": "completed", "manifest_path": manifest,
		"items": []map[string]any{{
			"source_path": old, "target_path": "", "backup_path": backup, "status": "completed",
			"sha256_before": fmt.Sprintf("%x", sha256.Sum256([]byte(contents))), "sha256_after": "",
		}},
	}
	upgradeText(t, manifest, rawModJSON(document))
	history, err := a.PluginHistory("kk")
	if err != nil || len(history) != 1 || history[0].ID != batchID {
		t.Fatalf("V2 history = %+v, err %v", history, err)
	}
	restored, err := a.PluginRestore("kk", batchID)
	if err != nil || restored.Batch.Status != "restored" {
		t.Fatalf("V2 restore = %+v, err %v", restored.Batch, err)
	}
	upgradeAssertFile(t, old, contents)
}

func TestPluginEnvironmentDuplicateAndFileIntegrity(t *testing.T) {
	base := t.TempDir()
	file := filepath.Join(base, "plugins", "fixture.txt")
	upgradeText(t, file, "unchanged")
	hash := fmt.Sprintf("%x", sha256.Sum256([]byte("unchanged")))
	records := []PluginRecord{
		{Relative: "plugins/requirement.dll", Enabled: true, Declarations: []PluginDeclaration{{GUID: "plugin.required", Version: "0.9"}}},
		{Relative: "plugins/copy.dl_", Declarations: []PluginDeclaration{{GUID: "plugin.required", Version: "1.0"}}},
		{Relative: "plugins/other.dll", Enabled: true, Declarations: []PluginDeclaration{{GUID: "plugin.required", Version: "1.0"}}},
	}
	inv := PluginInventory{Game: "kk", Scanned: true, BepInEx: base, Records: records}
	profile := PluginEnvironmentProfile{
		ID: "fixture", Version: "1", Game: "kk",
		Components: []PluginEnvironmentComponent{
			{Name: "Required", Importance: "core", GUIDs: []string{"plugin.required"}, Versions: map[string]string{"plugin.required": "1.0"}},
			{Name: "Absent", GUIDs: []string{"plugin.absent"}},
			{Name: "Damaged", Files: []PluginEnvironmentFile{{"BepInEx/plugins/fixture.txt", strings.Repeat("f", 64), 9}}},
		},
		Optional: []PluginEnvironmentFile{{"BepInEx/plugins/fixture.txt", hash, 9}},
	}
	report, err := evaluatePluginEnvironment(context.Background(), inv, profile)
	if err != nil || len(report.Items) != 3 || report.Items[0].Status != "duplicate_guid" || len(report.Items[0].Duplicate) != 2 ||
		!report.Items[0].Duplicate[1].Enabled || report.Items[1].Status != "missing" || report.Items[2].Status != "damaged" || report.OptionalPresent != 1 {
		t.Fatalf("environment = %+v, err %v", report, err)
	}
	inv.Records[2].Enabled = false
	report, err = evaluatePluginEnvironment(context.Background(), inv, profile)
	if err != nil || report.Items[0].Status != "version_mismatch" || len(report.Items[0].Duplicate) != 0 {
		t.Fatalf("disabled copies should not supply the active version or cause conflicts: %+v, %v", report, err)
	}
}

func TestPluginV2CardDependenciesReadOnly(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_PLUGIN_V2_CARD_RESULTS")
	if fixture == "" {
		t.Skip("V2 card dependency results unavailable")
	}
	var cases []struct {
		Path               string
		Explicit, Inferred []string
	}
	if err := readJSON(fixture, &cases); err != nil || len(cases) == 0 {
		t.Fatalf("V2 card dependency results: %v", err)
	}
	for i, c := range cases {
		file, err := shareSingleFile(c.Path)
		if err != nil {
			t.Fatal(err)
		}
		meta, err := shareCardMeta(file)
		if err != nil || meta == nil {
			t.Fatalf("card %d: missing metadata, %v", i, err)
		}
		explicit, inferred, err := pluginCardDependencies(context.Background(), file, meta)
		gotExplicit := slices.Sorted(maps.Keys(explicit))
		gotInferred := slices.Sorted(maps.Keys(inferred))
		if err != nil || !slices.Equal(gotExplicit, c.Explicit) || !slices.Equal(gotInferred, c.Inferred) {
			t.Errorf("card %d (%s): explicit %v vs %v, inferred %v vs %v, err %v", i, meta.Kind, gotExplicit, c.Explicit, gotInferred, c.Inferred, err)
		}
	}
	t.Logf("compared %d cards with V2", len(cases))
}

func TestPluginLegacyDPAPIIdentity(t *testing.T) {
	file := filepath.Join(t.TempDir(), "device_identity.json")
	id, err := newPluginIdentity("fixture-device", "fixture-hash")
	if err != nil {
		t.Fatal(err)
	}
	if err = savePluginIdentity(file, id); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(file)
	if err != nil || bytes.Contains(raw, []byte("BEGIN PRIVATE KEY")) {
		t.Fatalf("private key was not protected: %v", err)
	}
	reused, err := pluginReadIdentity(file)
	if err != nil || reused.Device != "fixture-device" {
		t.Fatalf("legacy identity is not readable: %v", err)
	}
	headers := map[string]string{}
	body := []byte(`{"test":true}`)
	reused.sign(headers, "POST", "plugins/ticket", body, false)
	text := strings.Join([]string{"POST", "/v1/plugins/ticket", headers["X-Onion-Content-SHA256"], headers["X-Onion-Timestamp"], headers["X-Onion-Nonce"], "fixture-device"}, "\n")
	sig, err := base64.StdEncoding.DecodeString(headers["X-Onion-Signature"])
	if err != nil || !ed25519.Verify(id.key.Public().(ed25519.PublicKey), []byte(text), sig) {
		t.Fatal("V2-compatible signature failed")
	}
}

func TestPluginPublishedCatalogReadOnly(t *testing.T) {
	if os.Getenv("ONION_TEST_PLUGIN_PUBLIC_CATALOG") == "" {
		t.Skip("set ONION_TEST_PLUGIN_PUBLIC_CATALOG for read-only public catalog verification")
	}
	a, _, _ := upgradeFixture(t)
	catalog, err := a.PluginCloudRefresh(true)
	if err != nil {
		t.Fatal(err)
	}
	total := 0
	for _, pkg := range catalog.Packages {
		total += len(pkg.Releases)
	}
	t.Logf("verified public signed catalog: %d packages, %d releases", len(catalog.Packages), total)
}

func TestPluginExistingV2CatalogReadOnly(t *testing.T) {
	dir := os.Getenv("ONION_TEST_PLUGIN_V2_CACHE")
	if dir == "" {
		t.Skip("provide the existing V2 cache for read-only verification")
	}
	a, _, _ := upgradeFixture(t)
	catalog, _ := a.pluginReadV2Catalog(pluginCloudConfig{CacheDir: dir}, pluginPublicPEM)
	if catalog == nil {
		pointer, err := os.ReadFile(filepath.Join(dir, "latest.json"))
		if err != nil {
			t.Fatal(err)
		}
		p, err := pluginVerifyPointer(pointer, pluginPublicPEM)
		if err != nil {
			t.Fatal(err)
		}
		body, err := os.ReadFile(filepath.Join(dir, "catalog.json.gz"))
		if err != nil {
			t.Fatal(err)
		}
		_, err = pluginDecodeCatalog(body, p)
		t.Fatalf("existing V2 catalog did not pass validation: %v", err)
	}
	total := 0
	for _, pkg := range catalog.Packages {
		total += len(pkg.Releases)
	}
	t.Logf("verified existing V2 cache: %d plugin packages, %d releases", len(catalog.Packages), total)
}
