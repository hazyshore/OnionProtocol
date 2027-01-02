package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

func TestShareCleanupClassificationsAgainstV2(t *testing.T) {
	path := os.Getenv("ONION_TEST_SHARE_CLEANUP_PARITY")
	if path == "" {
		t.Skip("set ONION_TEST_SHARE_CLEANUP_PARITY to V2-generated cleanup samples")
	}
	raw, err := os.ReadFile(filepath.Join(path, "classify.json"))
	if err != nil {
		t.Fatal(err)
	}
	type classification struct {
		Source         string
		Kind           string
		Category       string
		Game           string
		Generation     string
		Target         string
		Status         string
		Author         string
		Classification string
	}
	var tests []struct {
		Options ShareOrganizeOptions
		Entries []classification
		Ignored int
	}
	if err = json.Unmarshal(raw, &tests); err != nil {
		t.Fatal(err)
	}
	app := &App{}
	for _, sample := range tests {
		sample.Options.Mode = "cleanup"
		sample.Options.Output = t.TempDir()
		view, err := app.SharePreviewOrganization(sample.Options)
		if err != nil {
			t.Fatal(err)
		}
		if view.Ignored != sample.Ignored {
			t.Errorf("%s ignored = V3 %d V2 %d", sample.Options.Grouping, view.Ignored, sample.Ignored)
		}
		got := map[string]classification{}
		for len(view.Entries) < view.Total {
			next, err := app.ShareOrganizationPage(view.ID, len(view.Entries))
			if err != nil {
				t.Fatal(err)
			}
			view.Entries = append(view.Entries, next...)
		}
		for _, entry := range view.Entries {
			file, err := filepath.Rel(view.Source, entry.Source)
			if err != nil {
				t.Fatal(err)
			}
			source := filepath.ToSlash(file)
			kind := entry.Kind
			if shareIsCard(kind) {
				kind = "card"
			}
			if kind == "garbage" {
				kind = "other"
			}
			class := entry.TimelineClass
			if class == "" && entry.Kind != "scene" {
				class = "static"
			}
			target := entry.relativeTarget
			if entry.Kind == "character" {
				// V2 placed characters directly under 角色卡. Compare the remaining path.
				dir := filepath.Dir(target)
				switch filepath.Base(dir) {
				case "男性", "女性", "性别未识别":
					target = filepath.Join(filepath.Dir(dir), filepath.Base(target))
				default:
					t.Errorf("missing character gender folder: %s", target)
				}
			}
			got[source] = classification{source, kind, entry.Category, entry.Game, entry.Generation, filepath.ToSlash(target), entry.Status, entry.Author, class}
		}
		for _, want := range sample.Entries {
			if item, ok := got[want.Source]; !ok || item != want {
				t.Errorf("%s %s\nV3 %+v\nV2 %+v", sample.Options.Grouping, want.Source, item, want)
			}
			delete(got, want.Source)
		}
		for _, entry := range got {
			t.Errorf("%s unexpected %+v", sample.Options.Grouping, entry)
		}
	}
}

func TestShareMovesOnlyVerifiedNormalizedMods(t *testing.T) {
	source := filepath.Join(t.TempDir(), "source")
	if err := os.Mkdir(source, 0o700); err != nil {
		t.Fatal(err)
	}
	manifest := []byte("<manifest><guid>com.test.mod</guid><name>Source fixture</name></manifest>")
	wrapped := filepath.Join(source, "wrapped.zip")
	for _, variant := range []struct {
		path   string
		abdata bool
	}{{wrapped, true}, {filepath.Join(source, "incomplete.zip"), false}} {
		err := shareZip(variant.path, func(z *zip.Writer) error {
			if err := shareZipFile(z, "wrapper/manifest.xml", bytes.NewReader(manifest)); err != nil {
				return err
			}
			if variant.abdata {
				return shareZipFile(z, "wrapper/abdata/raw.unity3d", strings.NewReader("unity"))
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	unpacked := filepath.Join(source, "raw")
	if err := os.MkdirAll(filepath.Join(unpacked, "abdata"), 0o700); err != nil {
		t.Fatal(err)
	}
	for name, data := range map[string][]byte{"manifest.xml": manifest, "abdata/file.unity3d": []byte("raw"), "README.txt": []byte("readme kept")} {
		if err := os.WriteFile(filepath.Join(unpacked, filepath.FromSlash(name)), data, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	app := storageTestApp(t.TempDir())
	plan, err := app.SharePreviewOrganization(ShareOrganizeOptions{Mode: "cleanup", Source: source, Output: t.TempDir(), Recursive: true, Normalize: true, Move: true, Strict: true})
	if err != nil || plan.Ready != 2 || len(plan.Entries) != 3 {
		t.Fatalf("plan = %+v, %v", plan, err)
	}
	result, err := app.ShareApplyPlan(plan.ID)
	if err != nil || result.Moved != 2 || result.Packed != 1 || result.Restructured != 1 || result.Errors != 0 || result.Review != 1 {
		t.Fatalf("move = %+v, %v", result, err)
	}
	for _, name := range []string{"wrapped.zip", "raw"} {
		if _, err = os.Stat(filepath.Join(source, name)); !os.IsNotExist(err) {
			t.Fatalf("original still exists: %s", name)
		}
	}
	if _, err = os.Stat(filepath.Join(source, "incomplete.zip")); err != nil {
		t.Fatal("incomplete original was removed")
	}
	if _, err := os.Stat(filepath.Join(result.Output, "Mod", "incomplete.zipmod")); !os.IsNotExist(err) {
		t.Fatal("incomplete archive was written as a Mod")
	}
	reader, err := zip.OpenReader(filepath.Join(result.Output, "Mod", "raw.zipmod"))
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	readme, err := reader.Open("README.txt")
	if err != nil {
		t.Fatal(err)
	}
	defer readme.Close()
	b, err := io.ReadAll(readme)
	if err != nil || string(b) != "readme kept" {
		t.Fatalf("packed extra file = %s, %v", b, err)
	}
	journal := shareMoveJournal(filepath.Dir(result.Manifest))
	if len(journal) != 2 {
		t.Fatalf("move journal = %+v", journal)
	}
}

func TestShareSceneStructuralTimelineAndAutomaticPlayback(t *testing.T) {
	inspect := func(payload []byte) shareSceneClass {
		return classifyShareScenePayload(context.Background(), io.NewSectionReader(bytes.NewReader(payload), 0, int64(len(payload))))
	}
	header := []byte("\x051.0.0\x00\x00\x00\x00")
	build := func(extra string) []byte { return append(bytes.Clone(header), []byte(extra)...) }
	cases := []struct {
		payload  []byte
		want     string
		timeline bool
		sources  []string
	}{
		{build("timeline sceneInfo <root duration=\"5\"><interpolableGroup><interpolable id=\"camera\"/></interpolableGroup></root>"), "动态", true, nil},
		{build("timeline sceneInfo <root duration=\"0\"><interpolable></root>"), "静态", false, nil},
		{build("<interpolable> stray <VMDPlaySaveData VMDAnimEnabled=\"False\"/>"), "静态", false, nil},
		{build("<VMDPlaySaveData Camera.VMDFilename=\"test.vmd\"/>"), "动态姿势", false, []string{"vmd"}},
	}
	route := []byte("\x051.0.3")
	route = binary.LittleEndian.AppendUint32(route, 1)
	route = binary.LittleEndian.AppendUint32(route, 100)
	route = binary.LittleEndian.AppendUint32(route, 4)
	route = append(route, make([]byte, 45)...)
	route = append(route, 5, 'r', 'o', 'u', 't', 'e')
	route = append(route, make([]byte, 8)...)
	route = append(route, 1, 0, 0)
	cases = append(cases, struct {
		payload  []byte
		want     string
		timeline bool
		sources  []string
	}{route, "动态姿势", false, []string{"active_route"}})
	for _, tc := range cases {
		if got := inspect(tc.payload); got.bucket != tc.want || got.timeline != tc.timeline || !slices.Equal(got.sources, tc.sources) {
			t.Errorf("scene = %+v, expected %s / %v", got, tc.want, tc.sources)
		}
	}
}

func TestShareLedgerUsesNewestAliasSnapshot(t *testing.T) {
	selected := emptyShareLedger()
	previous := ShareLedgerOwner{HolderID: "hld_previous", LibraryID: "lib_previous", SnapshotTime: time.Now().Add(-time.Hour).Format(time.RFC3339)}
	previous.Key = shareLedgerOwnerKey(previous.HolderID, previous.LibraryID)
	option := ShareLedgerOwner{HolderID: "hld_new", LibraryID: "lib_new", Name: "新版", SnapshotTime: time.Now().Format(time.RFC3339), HolderAliases: []string{previous.HolderID}, LibraryAliases: []string{previous.LibraryID}}
	option.Key = shareLedgerOwnerKey(option.HolderID, option.LibraryID)
	makeLedger := func(owner ShareLedgerOwner, guid string) shareLedger {
		result := emptyShareLedger()
		owner.ModCount = 1
		result.owners[owner.Key] = owner
		result.rows[guid] = &ShareLedgerRow{GUID: guid, ownerKeys: map[string]bool{owner.Key: true}, aliases: map[string]bool{"com.test.alias": true}}
		return result
	}
	selected.merge(makeLedger(previous, "com.test.old"))
	selected.merge(makeLedger(option, "com.test.new"))
	selected.merge(makeLedger(previous, "com.test.old"))
	if len(selected.rows) != 1 || selected.rows["com.test.new"] == nil || len(selected.owners) != 1 {
		t.Fatalf("stale snapshot survived: %+v", selected)
	}
	path := filepath.Join(t.TempDir(), "ledger.opledger")
	if err := writeShareLedger(path, selected); err != nil {
		t.Fatal(err)
	}
	reopened, err := readShareLedgers([]string{path})
	if err != nil {
		t.Fatal(err)
	}
	if got := reopened.owners[option.Key]; !slices.Equal(got.HolderAliases, option.HolderAliases) || !slices.Equal(got.LibraryAliases, option.LibraryAliases) || got.SnapshotTime != option.SnapshotTime {
		t.Fatalf("lost alias metadata: %+v", got)
	}
}

func TestShareMixedGamesImportRespectsGroupAndSharedModPaths(t *testing.T) {
	repo, kkMods, _, cards := modFixture(t)
	kksMods := filepath.Join(filepath.Dir(kkMods), "KKS Mods")
	kksCards := filepath.Join(filepath.Dir(kkMods), "KKS Cards")
	for _, path := range []string{kksMods, kksCards} {
		if err := os.Mkdir(path, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	repo.legacy["kk_female"] = json.RawMessage(rawModJSON(cards))
	repo.legacy["kks_female"] = json.RawMessage(rawModJSON(kksCards))
	repo.legacy["kks_mods"] = json.RawMessage(rawModJSON(kksMods))
	source := filepath.Join(t.TempDir(), "source")
	for _, directory := range []string{"GroupA/card", "GroupB/card", "Mods", "GroupA/mods", "GroupB/mods", "KKS/Mods", "Misc"} {
		if err := os.MkdirAll(filepath.Join(source, filepath.FromSlash(directory)), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	indexTestWriter(t, source)("GroupA/card/KK.png", "【KoiKatuChara】")
	indexTestWriter(t, source)("GroupB/card/KKS.png", "【KoiKatuCharaSun】")
	for _, name := range []string{"Mods/shared.zipmod", "GroupA/mods/kk.zipmod", "GroupB/mods/kks.zipmod", "KKS/Mods/scoped.zipmod", "Misc/automatic.zip"} {
		writeFixtureMod(t, filepath.Join(source, filepath.FromSlash(name)),
			"<manifest><guid>com.test.import</guid><name>Import</name></manifest>", map[string][]byte{"abdata/test.unity3d": []byte("mod")})
	}
	if err := os.WriteFile(filepath.Join(source, "Misc", "ignore.zip"), []byte("not a zip"), 0o600); err != nil {
		t.Fatal(err)
	}
	app := &App{repository: repo}
	plan, err := app.SharePreviewImport(ShareImportOptions{Source: source, GameMode: true, Cards: true, Mods: true})
	if err != nil || plan.Ready != 9 || plan.Mods != 5 {
		t.Fatalf("mixed game preview = %+v, %v", plan, err)
	}
	if result, err := app.ShareApplyPlan(plan.ID); err != nil || result.Mods != 7 || result.Cards != 2 {
		t.Fatalf("mixed import = %+v, %v", result, err)
	}
	for directory, expect := range map[string][]string{kkMods: {"shared.zipmod", "kk.zipmod", "automatic.zip"}, kksMods: {"shared.zipmod", "kks.zipmod", "scoped.zipmod", "automatic.zip"}} {
		files, err := os.ReadDir(directory)
		if err != nil {
			t.Fatal(err)
		}
		var names []string
		for _, file := range files {
			names = append(names, file.Name())
		}
		slices.Sort(expect)
		if !slices.Equal(names, expect) {
			t.Fatalf("%s had %v, expected %v", directory, names, expect)
		}
	}
}

func TestShareUsesV2PreferencesAndFallbackDependencyScan(t *testing.T) {
	repo, game, _, cards := modFixture(t)
	repo.legacy["share_organize_recent_paths"] = json.RawMessage(rawModJSON(map[string][]string{"queue_source": {cards, cards}}))
	repo.legacy["share_organize_options"] = json.RawMessage(rawModJSON(map[string]any{"mode": "cleanup", "cleanup": map[string]string{"author_rules": "Alice"}}))
	app := &App{repository: repo}
	prefs, err := app.ShareGetPreferences()
	if err != nil || len(prefs.Recent["queue_source"]) != 1 || !bytes.Contains(prefs.Organize, []byte("Alice")) {
		t.Fatalf("legacy prefs = %+v, %v", prefs, err)
	}
	prefs.Organize = json.RawMessage("{\"mode\":\"queue\"}")
	if err = app.ShareSavePreferences(prefs); err != nil {
		t.Fatal(err)
	}
	reopened, err := app.ShareGetPreferences()
	if err != nil || !bytes.Contains(reopened.Organize, []byte("queue")) {
		t.Fatalf("preferences = %+v, %v", reopened, err)
	}
	indexTestWriter(t, cards)("outfit.png", "【KoiKatuClothes】ModID\x01!com.test.fallback\x04Slot")
	writeFixtureMod(t, filepath.Join(game, "Fallback.zipmod"), "<manifest><guid>com.test.fallback</guid><name>Fallback</name></manifest>",
		map[string][]byte{"abdata/test.unity3d": []byte("fixture")})
	result, err := app.ShareBuildPackage([]string{filepath.Join(cards, "outfit.png")}, filepath.Join(t.TempDir(), "package.zip"), SharePackageOptions{Installed: true})
	if err != nil || result.Mods != 1 {
		t.Fatalf("fallback package = %+v, %v", result, err)
	}
	db, err := repo.connection()
	if err != nil {
		t.Fatal(err)
	}
	var count int
	if err = db.QueryRow("SELECT COUNT(*) FROM zipmod_global_index").Scan(&count); err != nil || count != 0 {
		t.Fatalf("fallback scan changed global index: %d, %v", count, err)
	}
}
