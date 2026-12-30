package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"image/color"
	"io"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func modFixture(t *testing.T) (*modRepository, string, string, string) {
	t.Helper()
	base := t.TempDir()
	game, repo, cards := filepath.Join(base, "Game Mods"), filepath.Join(base, "测试 Mod 仓库"), filepath.Join(base, "Cards")
	for _, path := range []string{game, repo, cards} {
		if err := os.Mkdir(path, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	cfg := map[string]json.RawMessage{"kk_mods": json.RawMessage(rawModJSON(game)), "mod_repository": json.RawMessage(rawModJSON(repo)), "kk_female": json.RawMessage(rawModJSON(cards))}
	r := newModRepository(filepath.Join(base, "profile"), filepath.Join(base, "cache"), cfg)
	r.checkGames = func() error { return nil }
	t.Cleanup(func() {
		if r.db != nil {
			_ = r.db.Close()
		}
	})
	return r, game, repo, cards
}

func writeFixtureMod(t *testing.T, path, manifest string, contents map[string][]byte) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	file, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	archive := zip.NewWriter(file)
	contents["manifest.xml"] = []byte(manifest)
	for name, content := range contents {
		writer, err := archive.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = writer.Write(content); err != nil {
			t.Fatal(err)
		}
	}
	if err := archive.Close(); err != nil {
		t.Fatal(err)
	}
	if err := file.Close(); err != nil {
		t.Fatal(err)
	}
}

func TestNativeModIndexSearchExportAndClear(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	ctx := context.Background()
	writeFixtureMod(t, filepath.Join(game, "Sakura.zipmod"), `<manifest><guid>com.example.sakura</guid><name>Sakura</name><author>Test</author><game>KKS</game><migrationInfo guidOld="com.example.old" guidNew="com.example.sakura" /></manifest>`, map[string][]byte{"abdata/chara/body.unity3d": []byte("bundle")})
	writeFixtureMod(t, filepath.Join(repo, "Legacy.zipmod"), `<manifest><guid>com.test.legacy</guid><name>Legacy</name></manifest>`, map[string][]byte{"abdata/studio/info/01/itemlist_00.csv": []byte("header\n1,invalid\n")})
	if count, err := r.build(ctx); err != nil || count != 3 {
		t.Fatalf("build = %d %v", count, err)
	}
	page, err := r.preview(ctx, "com.example.old", false)
	if err != nil || page.Total != 2 || len(page.Rows) != 2 {
		t.Fatalf("alias search = %+v %v", page, err)
	}
	summary, err := r.reviewSummary(ctx)
	if err != nil || len(summary) != 2 || summary[0].Mismatches != 1 || summary[1].Severe != 1 ||
		len(summary[0].Issues) != 0 || len(summary[1].Issues) != 0 {
		t.Fatalf("compatibility summary = %+v %v", summary, err)
	}
	review, err := r.review(ctx)
	if err != nil || len(review.Reports) != 2 || review.Reports[0].Mismatches != 1 || review.Reports[1].Severe != 1 {
		t.Fatalf("review = %+v %v", review, err)
	}
	for _, issue := range review.Reports[0].Issues {
		if issue.Code == "game_mismatch" && (issue.Name != "Sakura" || issue.Author != "Test" || issue.Relative != "Sakura.zipmod" ||
			!sameModPath(issue.Path, filepath.Join(game, "Sakura.zipmod"))) {
			t.Fatalf("compatibility issue is missing the table fields or reveal target: %+v", issue)
		}
	}
	manifest := filepath.Join(filepath.Dir(game), "missing.json")
	if err := os.WriteFile(manifest, []byte(`{"items":[{"guid":"com.example.old","game":"KK"},{"guid":"unknown","game":"KK"}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(filepath.Dir(game), "export.zip")
	exported, err := r.exportList(ctx, manifest, target)
	if err != nil || exported.Count != 1 || exported.Missing != 1 {
		t.Fatalf("export = %+v %v", exported, err)
	}
	zip, err := zip.OpenReader(target)
	if err != nil {
		t.Fatal(err)
	}
	defer zip.Close()
	if data, err := zip.Open("mods/Sakura.zipmod"); err != nil {
		t.Fatal(err)
	} else {
		_, _ = io.Copy(io.Discard, data)
		_ = data.Close()
	}
	if n, err := r.clearIndex(ctx); err != nil || n == 0 {
		t.Fatalf("clear = %d %v", n, err)
	}
	if _, err := os.Stat(filepath.Join(game, "Sakura.zipmod")); err != nil {
		t.Fatal(err)
	}
	if page, err := r.preview(ctx, "", true); err != nil || page.Total != 0 {
		t.Fatalf("cleared preview = %+v %v", page, err)
	}
}

func TestNativeModOrganizationAndArchiveRoundTrip(t *testing.T) {
	r, game, repo, cards := modFixture(t)
	ctx := context.Background()
	archiveMod := filepath.Join(game, "Clothes.zipmod")
	writeFixtureMod(t, archiveMod, `<manifest><guid>com.test.clothes</guid><name>Clothes</name><author>Author</author></manifest>`, map[string][]byte{"abdata/chara/clothes.unity3d": []byte("bundle")})
	writeFixtureMod(t, filepath.Join(repo, "Shop.zipmod"), `<manifest><guid>com.test.shop</guid><name>Shop</name><author>Builder</author></manifest>`, map[string][]byte{"abdata/map/shop.unity3d": []byte("bundle")})
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	rules := ModRules{Sideloader: true, Compatibility: true}
	plan, err := r.makeAuthorPlan(ctx, ModRules{Sideloader: true, Compatibility: true, Protected: []ModRule{{Source: "kk_mods", Path: "Clothes.zipmod"}}})
	if err != nil || plan.Counts["movable"] != 1 || plan.Counts["protected"] != 1 {
		t.Fatalf("author plan = %+v %v", plan, err)
	}
	if changed, err := r.applyPlan(ctx, plan.ID, nil); err != nil || changed.Count != 1 {
		t.Fatalf("apply = %+v %v", changed, err)
	}
	if _, err := os.Stat(filepath.Join(repo, "OnionProtocol Modpack", "Maps", "Builder", "Shop.zipmod")); err != nil {
		t.Fatal(err)
	}
	card := filepath.Join(cards, "card.png")
	// A legacy cache is insufficient for archiving. Use a complete card
	// with a real dependency absent from the cached list.
	completionTestCard(t, card, []completionRequirement{{GUID: "amxs", Category: "100", Slot: "67422321", Property: "ChaFileFace.headId"}}, nil)
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec(`CREATE TABLE unused_mod_card_dependencies(path_key TEXT,file_size INT,mtime_ns INT,parse_status TEXT,requirements_json TEXT,parser_version INT)`); err != nil {
		t.Fatal(err)
	}
	stat, err := os.Stat(card)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec(`INSERT INTO unused_mod_card_dependencies VALUES(?,?,?,?,?,?)`, normalizedModKey(card), stat.Size(), stat.ModTime().UnixNano(), "ok", "[]", 1); err != nil {
		t.Fatal(err)
	}
	used, complete, _, err := r.cardCoverage(ctx, db, []ModCardRoot{{Path: cards, Game: "kk"}}, rules)
	if err != nil || !complete["kk"] || !used["kk"]["amxs"] {
		t.Fatalf("legacy cache masked a referenced mod: %v, %v, %v", used, complete, err)
	}
	plan, err = r.makeUnusedPlan(ctx, rules, nil)
	if err != nil || plan.Counts["unreferenced"] != 1 {
		t.Fatalf("archive plan = %+v %v", plan, err)
	}
	if result, err := r.applyPlan(ctx, plan.ID, []int{0}); err != nil || result.Count != 1 {
		t.Fatalf("archive = %+v %v", result, err)
	}
	if _, err := os.Stat(archiveMod); !os.IsNotExist(err) {
		t.Fatalf("expected moved file: %v", err)
	}
	batches, err := r.archiveHistory(ctx)
	if err != nil || len(batches) != 1 || batches[0].Items[0].Hash == "" {
		t.Fatalf("history = %+v %v", batches, err)
	}
	if result, err := r.restoreArchive(ctx, batches[0].ID); err != nil || result.Count != 1 {
		t.Fatalf("restore = %+v %v", result, err)
	}
	if _, err := os.Stat(archiveMod); err != nil {
		t.Fatal(err)
	}
	preview, err := r.preview(ctx, "com.test.clothes", false)
	if err != nil || preview.Total != 1 || !strings.HasPrefix(preview.Rows[0].Source, "KK Mods") {
		t.Fatalf("restored index = %+v %v", preview, err)
	}
}

func TestReadExistingV2ModIndex(t *testing.T) {
	path := os.Getenv("ONION_TEST_V2_INDEX")
	if path == "" {
		t.Skip("set ONION_TEST_V2_INDEX to verify a V2 cache read-only")
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(path, true))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	r := &modRepository{db: db, database: path, thumbnailJobs: make(chan struct{}, 1)}
	ctx := context.Background()
	page, err := r.preview(ctx, "sakura", false)
	if err != nil || page.Total == 0 || len(page.Rows) == 0 {
		t.Fatalf("legacy preview returned %d results: %v", page.Total, err)
	}
	all, err := r.preview(ctx, "", false)
	if err != nil || all.Total == 0 {
		t.Fatalf("legacy index not readable: %v", err)
	}
	t.Logf("Read %d V2 index rows and found %d hits for sakura", all.Total, page.Total)
	for _, row := range page.Rows {
		response := httptest.NewRecorder()
		r.ServeHTTP(response, httptest.NewRequest("GET", "/mods/thumb/"+row.ID, nil))
		if response.Code == 200 {
			return
		}
	}
	t.Error("no thumbnails loaded from the existing V2 cache or ZIP previews")
}

func TestNativeModDuplicateHistoryRoundTrip(t *testing.T) {
	r, _, repo, _ := modFixture(t)
	ctx := context.Background()
	first := filepath.Join(repo, "First.zipmod")
	second := filepath.Join(repo, "Second.zipmod")
	manifest := `<manifest><guid>com.test.duplicate</guid><name>Duplicate</name></manifest>`
	for _, path := range []string{first, second} {
		writeFixtureMod(t, path, manifest, map[string][]byte{"abdata/chara/sample.unity3d": []byte("sample")})
	}
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	review, err := r.review(ctx)
	if err != nil || len(review.Duplicates) != 1 {
		t.Fatalf("duplicate review = %v %v", review.Duplicates, err)
	}
	files := review.Duplicates[0].Files
	compared, err := r.fingerprints(ctx, files)
	if err != nil || len(compared) != 2 || compared[0].ZIP == "" || compared[0].ZIP != compared[1].ZIP {
		t.Fatalf("compare = %+v %v", compared, err)
	}
	if result, err := r.archiveDuplicate(ctx, "com.test.duplicate", first); err != nil || result.Count != 1 {
		t.Fatalf("archive = %+v %v", result, err)
	}
	if _, err := os.Stat(first); !os.IsNotExist(err) {
		t.Fatalf("original should have moved: %v", err)
	}
	if _, err := os.Stat(second); err != nil {
		t.Fatal(err)
	}
	page, err := r.preview(ctx, "com.test.duplicate", false)
	if err != nil || len(page.Rows) != 1 || !sameModPath(page.Rows[0].Path, second) {
		t.Fatalf("remaining index = %+v %v", page, err)
	}
	history, err := r.historyFor(ctx, duplicateArchiveFolder)
	if err != nil || len(history) != 1 || history[0].Items[0].Source != first {
		t.Fatalf("history = %+v %v", history, err)
	}
	if result, err := r.restoreHistory(ctx, history[0].ID, duplicateArchiveFolder); err != nil || result.Count != 1 {
		t.Fatalf("restore = %+v %v", result, err)
	}
	if _, err := os.Stat(first); err != nil {
		t.Fatal(err)
	}
}

func TestModDuplicatePreviewsIdentifyTheExactCandidate(t *testing.T) {
	r, game, _, _ := modFixture(t)
	ctx := context.Background()
	const guid = "com.test.duplicate-preview"
	variants := map[string][]byte{
		"甲.zipmod": makeEditorPNG(t, 12, 12, color.RGBA{180, 30, 40, 255}),
		"乙.zipmod": makeEditorPNG(t, 12, 12, color.RGBA{30, 50, 180, 255}),
	}
	for name, preview := range variants {
		writeFixtureMod(t, filepath.Join(game, name), `<manifest><guid>`+guid+`</guid></manifest>`, map[string][]byte{
			"preview.png":                       preview,
			"abdata/list/characustom/item.csv":  []byte("0\n0\n0\nID,ThumbAB,ThumbTex\n1,chara/thumb/sample,sample.png\n"),
			"abdata/chara/thumb/sample.unity3d": []byte(name),
		})
	}
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	review, err := r.review(ctx)
	if err != nil || len(review.Duplicates) != 1 || len(review.Duplicates[0].Files) != len(variants) {
		t.Fatalf("duplicate review = %+v, %v", review.Duplicates, err)
	}
	for _, file := range review.Duplicates[0].Files {
		name := filepath.Base(file.Path)
		preview := httptest.NewRecorder()
		r.ServeHTTP(preview, httptest.NewRequest("GET", "/mods/thumb/"+file.PreviewID, nil))
		if preview.Code != 200 || !bytes.Equal(preview.Body.Bytes(), variants[name]) {
			t.Fatalf("incorrect thumbnail for %s: %d", name, preview.Code)
		}
		unity := httptest.NewRecorder()
		r.unityThumbnail(unity, httptest.NewRequest("GET", "/mods/unity/"+file.PreviewID+"?part=0", nil))
		if unity.Code != 200 || unity.Body.String() != name {
			t.Fatalf("incorrect Unity preview for %s: %d", name, unity.Code)
		}
	}
	unindexed := filepath.Join(game, "other.zipmod")
	writeFixtureMod(t, unindexed, `<manifest><guid>`+guid+`</guid></manifest>`, map[string][]byte{"preview.png": variants["甲.zipmod"]})
	response := httptest.NewRecorder()
	r.ServeHTTP(response, httptest.NewRequest("GET", "/mods/thumb/"+modDuplicatePreviewID("kk_mods", guid, unindexed), nil))
	if response.Code != 404 {
		t.Fatalf("served unindexed thumbnail: %d", response.Code)
	}
}

func TestModUnityThumbnailRouting(t *testing.T) {
	r, game, _, _ := modFixture(t)
	ctx := context.Background()
	writeFixtureMod(t, filepath.Join(game, "Thumb.zipmod"), `<manifest><guid>com.test.thumbnail</guid></manifest>`, map[string][]byte{
		"abdata/list/characustom/item.csv":  []byte("0\n0\n0\nID,ThumbAB,ThumbTex\n1,chara/thumb/sample,sample.png\n"),
		"abdata/chara/thumb/sample.unity3d": []byte("fixture-bundle"),
	})
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	preview, err := r.preview(ctx, "com.test.thumbnail", false)
	if err != nil || len(preview.Rows) != 1 {
		t.Fatalf("preview: %+v %v", preview, err)
	}
	endpoint := "/mods/unity/" + preview.Rows[0].ID
	listing := httptest.NewRecorder()
	r.unityThumbnail(listing, httptest.NewRequest("GET", endpoint, nil))
	if listing.Code != 200 || !strings.Contains(listing.Body.String(), "sample.png") {
		t.Fatalf("listing: %d %s", listing.Code, listing.Body.String())
	}
	bundle := httptest.NewRecorder()
	r.unityThumbnail(bundle, httptest.NewRequest("GET", endpoint+"?part=0", nil))
	if bundle.Code != 200 || bundle.Body.String() != "fixture-bundle" {
		t.Fatalf("bundle: %d %s", bundle.Code, bundle.Body.String())
	}
}

func TestNativeModSideloaderCleanup(t *testing.T) {
	r, game, _, _ := modFixture(t)
	bepinex := filepath.Join(filepath.Dir(game), "BepInEx")
	cache := filepath.Join(bepinex, "cache", "nested")
	if err := os.MkdirAll(cache, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(cache, "sideloader_zipmod_cache.bin"), []byte("cache"), 0o600); err != nil {
		t.Fatal(err)
	}
	settings := filepath.Join(bepinex, "settings.cfg")
	if err := os.WriteFile(settings, []byte("keep"), 0o600); err != nil {
		t.Fatal(err)
	}
	sources := []ModSource{{Key: "kk_mods", Root: game}}
	r.checkGames = func() error { return fmt.Errorf("fixture game running") }
	if outcome := r.clearSideloaderCaches(sources); outcome.Skipped == "" || len(outcome.Deleted) > 0 {
		t.Fatalf("open game = %+v", outcome)
	}
	r.checkGames = func() error { return nil }
	if outcome := r.clearSideloaderCaches(sources); len(outcome.Deleted) != 1 || len(outcome.Errors) > 0 {
		t.Fatalf("cleanup = %+v", outcome)
	}
	if _, err := os.Stat(settings); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(cache); !os.IsNotExist(err) {
		t.Fatalf("cache still present: %v", err)
	}
}

func TestNativeModAuthorImportsRulesAndRecyclesIdenticalFiles(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	ctx := context.Background()
	r.legacy["author_organize_protected_paths"] = json.RawMessage(`[{"source":"mod_repository","path":"Protected"}]`)
	r.legacy["unused_mod_archive_protected_paths"] = json.RawMessage(`[{"game":"kk","path":"Exempt"}]`)
	initial := r.ruleSettings("author")
	if len(initial.Protected) != 1 || initial.Protected[0].Source != "mod_repository" {
		t.Fatalf("legacy author rules = %+v", initial.Protected)
	}
	rules := r.importArchiveRules(initial.Protected, []ModSource{{Key: "kk_mods", Game: "kk", Root: game}, {Key: "mod_repository", Game: "repository", Root: repo}})
	if len(rules) != 2 || rules[1].Source != "kk_mods" || rules[1].Path != "Exempt" {
		t.Fatalf("import = %+v", rules)
	}
	duplicate := filepath.Join(repo, "copy.zipmod")
	keep := filepath.Join(repo, "OnionProtocol Modpack", "Characters", "Author", "kept.zipmod")
	writeFixtureMod(t, duplicate, `<manifest><guid>com.test.same</guid><author>Author</author></manifest>`, map[string][]byte{"abdata/chara/sample.unity3d": []byte("same")})
	data, err := os.ReadFile(duplicate)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(keep), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(keep, data, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	plan, err := r.makeAuthorPlan(ctx, ModRules{Protected: rules, Compatibility: true})
	if err != nil || plan.Counts["movable"] != 1 {
		t.Fatalf("plan = %+v %v", plan, err)
	}
	recycled := filepath.Join(filepath.Dir(game), "fixture-bin.zipmod")
	r.recycleFile = func(file string) error { return os.Rename(file, recycled) }
	result, err := r.applyPlan(ctx, plan.ID, nil)
	if err != nil || result.Recycled != 1 || result.Count != 0 || len(result.Warnings) != 0 {
		t.Fatalf("apply = %+v %v", result, err)
	}
	if _, err := os.Stat(recycled); err != nil {
		t.Fatal(err)
	}
	if page, err := r.preview(ctx, "com.test.same", false); err != nil || len(page.Rows) != 1 || !sameModPath(page.Rows[0].Path, keep) {
		t.Fatalf("index = %+v %v", page, err)
	}
}

func TestNativeModParallelCardScopesAndSharedCache(t *testing.T) {
	r, _, _, cards := modFixture(t)
	write := indexTestWriter(t, cards)
	write("clothes.png", "【KoiKatuClothes】ModID\x01com.test.clothes\x04Slot")
	write("scene.png", "\x051.0.0\x00\x00\x00\x00ModID\x01com.test.scene\x04Slot")
	roots := []ModCardRoot{{Path: cards, Game: "kk"}}
	ctx := context.Background()
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	used, complete, warnings, err := r.cardCoverage(ctx, db, roots, ModRules{Workers: 2, SceneWorkers: 2})
	if err != nil || !complete["kk"] || !used["kk"]["com.test.scene"] || !used["kk"]["com.test.clothes"] || len(warnings) != 0 {
		t.Fatalf("all cards = %v %v %v %v", used, complete, warnings, err)
	}
	var cached int
	if err := db.QueryRow(`SELECT count(*) FROM zipmod_v3_card_dependencies`).Scan(&cached); err != nil || cached != 2 {
		t.Fatalf("cached = %d %v", cached, err)
	}
	used, complete, _, err = r.cardCoverage(ctx, db, roots, ModRules{CardTypes: []string{"coordinate"}})
	if err != nil || !complete["kk"] || used["kk"]["com.test.scene"] || !used["kk"]["com.test.clothes"] {
		t.Fatalf("coordinate only = %v %v %v", used, complete, err)
	}
}

func TestNativeModDeepChunkAndRecommendations(t *testing.T) {
	r, game, _, _ := modFixture(t)
	ctx := context.Background()
	first, second := filepath.Join(game, "new.zipmod"), filepath.Join(game, "old.zipmod")
	manifest := `<manifest><guid>com.test.deep</guid><version>2.1</version></manifest>`
	bundle := bytes.Repeat([]byte{'x'}, int(modDeepChunk)+9)
	for _, path := range []string{first, second} {
		writeFixtureMod(t, path, manifest, map[string][]byte{"abdata/chara/bundle.unity3d": bundle})
	}
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	review, err := r.review(ctx)
	if err != nil || len(review.Duplicates) != 1 {
		t.Fatalf("review = %+v %v", review, err)
	}
	files := review.Duplicates[0].Files
	advice, err := r.recommendDuplicate(ctx, files[0], files[1])
	if err != nil || advice.Confidence != "exact" || advice.Side != "right" {
		t.Fatalf("advice = %+v %v", advice, err)
	}
	adv := compareModEvidence(modDuplicateEvidence{Signature: "new", ChaList: map[string]bool{"1": true, "2": true}, Version: "2.0"}, modDuplicateEvidence{Signature: "old", ChaList: map[string]bool{"1": true}, Version: "1.0"})
	if adv.Side != "right" || adv.Confidence != "likely" {
		t.Fatalf("subset advice = %+v", adv)
	}
	deep, err := r.fingerprints(ctx, files[:1])
	if err != nil || len(deep[0].Bundles) != 1 {
		t.Fatalf("deep bundle = %+v %v", deep, err)
	}
	part := deep[0].Bundles[0]
	if part.Size != int64(len(bundle)) {
		t.Fatalf("bundle size = %d", part.Size)
	}
	for index, size := range []int{int(modDeepChunk), 9} {
		chunk := httptest.NewRecorder()
		r.deepBundle(chunk, httptest.NewRequest("GET", fmt.Sprintf("%s?chunk=%d", part.URL, index), nil))
		if chunk.Code != 200 || chunk.Body.Len() != size {
			t.Fatalf("chunk %d = %d (%d bytes)", index, chunk.Code, chunk.Body.Len())
		}
	}
	r.setDeepSession(nil)
	if children, err := os.ReadDir(r.profile); err != nil || len(children) != 0 {
		t.Fatalf("temporary bundle remains: %v %v", children, err)
	}
}
