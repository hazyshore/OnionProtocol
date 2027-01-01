package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
)

func TestCompletionRealV2CardDependencies(t *testing.T) {
	dataset := os.Getenv("ONION_TEST_COMPLETION_V2_CARDS")
	if dataset == "" {
		t.Skip("set ONION_TEST_COMPLETION_V2_CARDS to the V2 Mod completion output")
	}
	raw, err := os.ReadFile(dataset)
	if err != nil {
		t.Fatal(err)
	}
	var samples []struct {
		Path, Kind   string
		Requirements []completionRequirement
		Shaders      []completionShader
	}
	if err := json.Unmarshal(raw, &samples); err != nil || len(samples) == 0 {
		t.Fatalf("invalid V2 dataset: %v", err)
	}
	for _, sample := range samples {
		file, err := shareSingleFile(sample.Path)
		if err != nil {
			t.Error(err)
			continue
		}
		meta, err := shareCardMeta(file)
		if err != nil || meta == nil || meta.Kind != sample.Kind {
			t.Errorf("%s: metadata = %+v %v", filepath.Base(sample.Path), meta, err)
			continue
		}
		requirements, shaders, err := completionCardDependencies(context.Background(), file, meta)
		if err != nil {
			t.Error(err)
			continue
		}
		for _, want := range sample.Requirements {
			got := requirements[want.GUID]
			// V2 only stored the representative slot.
			got.OtherSlots = nil
			if !reflect.DeepEqual(got, want) {
				t.Errorf("%s: V3 %+v, V2 %+v", filepath.Base(sample.Path), got, want)
				break
			}
		}
		for _, want := range sample.Shaders {
			got := shaders[strings.ToLower(want.Name)]
			if got.Name != want.Name || got.Count != want.Count || !slices.Equal(got.Samples, want.Samples) {
				t.Errorf("%s: V3 shader %+v, V2 shader %+v", filepath.Base(sample.Path), got, want)
				break
			}
		}
		if len(requirements) != len(sample.Requirements) || len(shaders) != len(sample.Shaders) {
			t.Errorf("%s: V3 requirements/shaders = %d/%d, V2 = %d/%d", filepath.Base(sample.Path), len(requirements), len(shaders), len(sample.Requirements), len(sample.Shaders))
		}
	}
	t.Logf("compared %d cards against the V2 Mod completion parser", len(samples))
}

func completionFixtureMod(t *testing.T, path, guid string) {
	t.Helper()
	writeFixtureMod(t, path, "<manifest><guid>"+guid+"</guid><name>Fixture Mod</name><author>Fixture</author><version>1.0</version></manifest>", map[string][]byte{})
}

func completionFixtureRows(report CompletionReport) map[string]CompletionRow {
	rows := map[string]CompletionRow{}
	for _, row := range report.Rows {
		rows[row.GUID] = row
	}
	return rows
}

func completionTestCard(t *testing.T, name string, reqs []completionRequirement, shaders []string) []byte {
	t.Helper()
	makeEditorFixture(t, name)
	card, err := readEditorCard(name)
	if err != nil {
		t.Fatal(err)
	}
	kkex := card.block("KKEx")
	records, materials := &editorMP{kind: 'a'}, &editorMP{kind: 'a'}
	for _, r := range reqs {
		info := mpEditorMap()
		for key, value := range map[string]string{"ModID": r.GUID, "CategoryNo": r.Category, "Slot": r.Slot, "LocalSlot": r.LocalSlot, "Property": r.Property} {
			info.set(key, mpEditorValue(value))
		}
		records.items = append(records.items, mpEditorValue(info.append(nil)))
	}
	for i, shader := range shaders {
		entry := mpEditorMap()
		entry.set("ShaderName", mpEditorValue(shader))
		entry.set("MaterialName", mpEditorValue(fmt.Sprintf("Material %d", i)))
		materials.items = append(materials.items, entry)
	}
	uar, material := mpEditorMap(), mpEditorMap()
	uar.set("info", records)
	material.set("MaterialShaderList", mpEditorValue(materials.append(nil)))
	kkex.data = mpEditorMap()
	kkex.data.set("com.bepis.sideloader.universalautoresolver", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), uar}})
	kkex.data.set(editorMaterialID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), material}})
	kkex.changed = true
	raw, err := card.build(nil)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(name, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	return raw
}

func TestCompletionStructuredLookupShadersAndSceneFolders(t *testing.T) {
	repo, game, first, cards := modFixture(t)
	app := &App{repository: repo}
	second := t.TempDir()
	if err := repo.setConfiguredPath("mod_repository_2", second); err != nil {
		t.Fatal(err)
	}
	const guid = "com.test.multiple"
	wrong, right := filepath.Join(first, "wrong.zipmod"), filepath.Join(second, "right.zipmod")
	for _, fixture := range []struct{ path, slot string }{{wrong, "12"}, {right, "42"}} {
		writeFixtureMod(t, fixture.path, "<manifest><guid>"+guid+"</guid><author>Author</author></manifest>", map[string][]byte{
			"abdata/list/characustom/accessories.csv": []byte("15\n0\nlist\nID,Name\n" + fixture.slot + ",Fixture\n"),
		})
	}
	const shader = "Shader Forge/Example Custom"
	const shaderInstalled = "Material/Installed"
	const shaderMissing = "Material/Unknown"
	shaderMod := filepath.Join(first, "shader.zipmod")
	writeFixtureMod(t, shaderMod, "<manifest><guid>com.test.shader</guid><author>Author</author><MaterialEditor><Shader Name=\""+shader+"\"/></MaterialEditor></manifest>", map[string][]byte{})
	writeFixtureMod(t, filepath.Join(game, "installed-shader.zipmod"), "<manifest><guid>com.test.shader.installed</guid><MaterialEditor><Shader Name=\""+shaderInstalled+"\"/></MaterialEditor></manifest>", map[string][]byte{})
	const sceneGUID = "com.test.scene"
	completionFixtureMod(t, filepath.Join(first, "studio.zipmod"), sceneGUID)
	card := filepath.Join(cards, "character.png")
	req := completionRequirement{GUID: guid, Category: "15", Slot: "42", LocalSlot: "305", Property: "Accessory"}
	completionTestCard(t, card, []completionRequirement{req}, []string{shader, strings.ToLower(shader), "Shader Forge/Main_Skin", shaderInstalled, shaderMissing})
	coordinate := "【KoiKatuClothes】ModID\x01" + guid + "\x04Slot"
	writer := indexTestWriter(t, cards)
	writer("coordinate.png", coordinate)
	scene := "\x051.0.0\x00\x00\x00\x00ModID\x01" + sceneGUID + "\x04Slot"
	writer("scene.png", scene)
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	queue, err := app.CompletionQueuePaths([]string{cards})
	if err != nil || len(queue.Cards) != 3 {
		t.Fatalf("queue = %+v %v", queue, err)
	}
	report, err := app.CompletionCheck(queue.Cards)
	if err != nil {
		t.Fatal(err)
	}
	located, shaders := map[string]CompletionRow{}, map[string]CompletionRow{}
	for _, row := range report.Rows {
		if row.Shader != "" {
			shaders[row.Shader] = row
		} else {
			located[row.Card] = row
		}
	}
	confirmed, manual, studio := located["character.png"], located["coordinate.png"], located["scene.png"]
	if confirmed.Local != "available" || !sameModPath(confirmed.ModPath, right) || confirmed.Category != req.Category || confirmed.Slot != req.Slot || confirmed.LocalSlot != req.LocalSlot || confirmed.Property != req.Property {
		t.Fatalf("structured resolution = %+v", confirmed)
	}
	if manual.Local != "guid_only" || !sameModPath(manual.ModPath, wrong) {
		t.Fatalf("ambiguous resolution = %+v", manual)
	}
	if studio.Source != "scene_modid" || studio.TargetFolder != completionSceneFolder {
		t.Fatalf("scene target = %+v", studio)
	}
	if shaders[shader].Local != "shader_repository_available" || shaders[shader].Materials != 2 ||
		shaders[shaderInstalled].Local != "shader_installed" || shaders["Shader Forge/Main_Skin"].Local != "shader_builtin" || shaders[shaderMissing].Local != "shader_unmatched" {
		t.Fatalf("shader resolution = %+v", shaders)
	}
	target := filepath.Join(t.TempDir(), "missing.json")
	if n, err := app.CompletionExport(report.ID, target); err != nil || n != 1 {
		t.Fatalf("GUID-only export = %d %v", n, err)
	}
	copied, err := app.CompletionCopy(report.ID, []string{confirmed.ID, studio.ID, shaders[shader].ID}, true)
	if err != nil || copied.Count != 3 || len(copied.Warnings) > 0 {
		t.Fatalf("copy = %+v %v", copied, err)
	}
	for _, file := range []string{
		filepath.Join(game, completionCharacterFolder, "Author", "right.zipmod"),
		filepath.Join(game, completionCharacterFolder, "Author", "shader.zipmod"),
		filepath.Join(game, completionSceneFolder, "Fixture", "studio.zipmod"),
	} {
		if !completionFileExists(file) {
			t.Errorf("missing copied file %s", file)
		}
	}
}

func TestCompletionReportBatches(t *testing.T) {
	repo, _, store, cards := modFixture(t)
	app := &App{repository: repo}
	const local = "org.test.zzz"
	completionFixtureMod(t, filepath.Join(store, "last.zipmod"), local)
	if _, err := repo.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	reqs := make([]completionRequirement, 2*completionBatchSize+1)
	for i := range reqs {
		reqs[i].GUID = fmt.Sprintf("org.test.mod%05d", i)
	}
	reqs[len(reqs)-1].GUID = local
	path := filepath.Join(cards, "large.png")
	completionTestCard(t, path, reqs, nil)
	queue := []CompletionCard{{Path: path, Game: "kk"}}
	first, err := app.CompletionCheck(queue)
	if err != nil || first.Total != len(reqs) || len(first.Rows) != completionBatchSize {
		t.Fatalf("first batch = %d/%d, err = %v", len(first.Rows), first.Total, err)
	}
	full, err := app.checkCompletion(queue, false)
	if err != nil || len(full.Rows) != len(reqs) {
		t.Fatalf("import check returned %d rows, err = %v", len(full.Rows), err)
	}
	rows := first.Rows
	for len(rows) < first.Total {
		batch, err := app.CompletionReportPage(first.ID, first.Revision, len(rows))
		if err != nil || len(batch) == 0 || len(batch) > completionBatchSize {
			t.Fatalf("batch at %d = %d, err = %v", len(rows), len(batch), err)
		}
		rows = append(rows, batch...)
	}
	for i, row := range rows {
		if row.GUID != reqs[i].GUID || row.ID != fmt.Sprint(i+1) {
			t.Fatalf("unexpected row %d: %s, %s", i, row.ID, row.GUID)
		}
	}
	last := &rows[len(rows)-1]
	copied, err := app.CompletionCopy(first.ID, []string{last.ID}, true)
	if err != nil || copied.Count != 1 || len(copied.Report.Rows) != completionBatchSize || last.Local != "available" {
		t.Fatalf("copy last row = %d, %v, %v", copied.Count, copied.Warnings, err)
	}
	next := copied.Report
	tail, err := app.CompletionReportPage(next.ID, next.Revision, len(rows)-1)
	if err != nil || len(tail) != 1 || tail[0].Local != "installed" {
		t.Fatalf("updated last batch = %v, %v", tail, err)
	}
	for _, offset := range []int{-1, first.Total, first.Total + 1} {
		if _, err := app.CompletionReportPage(next.ID, next.Revision, offset); err == nil {
			t.Fatalf("accepted invalid offset %d", offset)
		}
	}
	if _, err := app.CompletionReportPage(first.ID, first.Revision, 1); err == nil {
		t.Fatal("mixed report revisions")
	}
	if _, err := app.CompletionReportPage("expired", next.Revision, 1); err == nil {
		t.Fatal("accepted expired report")
	}
}

func TestCompletionCoordinateFormalRequirements(t *testing.T) {
	cardDir := t.TempDir()
	root := mpEditorMap()
	resolve := &editorMP{kind: 'a', items: []*editorMP{mpEditorValue("com.test.structured"), mpEditorValue(42), mpEditorValue(100), mpEditorValue("Accessory"), mpEditorValue(15)}}
	uar := mpEditorMap()
	uar.set("info", &editorMP{kind: 'a', items: []*editorMP{resolve}})
	root.set("com.bepis.sideloader.universalautoresolver", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), uar}})
	kkex := root.append(nil)
	data := []byte("【KoiKatuClothes】ModID\x01com.test.noise\x04Slot KKEx")
	data = binary.LittleEndian.AppendUint32(data, 1)
	data = binary.LittleEndian.AppendUint32(data, uint32(len(kkex)))
	data = append(data, kkex...)
	indexTestWriter(t, cardDir)("clothes.png", string(data))
	file, err := shareSingleFile(filepath.Join(cardDir, "clothes.png"))
	if err != nil {
		t.Fatal(err)
	}
	meta, err := shareCardMeta(file)
	if err != nil || meta == nil {
		t.Fatalf("coordinate metadata = %+v %v", meta, err)
	}
	requirements, _, err := completionCardDependencies(context.Background(), file, meta)
	want := completionRequirement{GUID: "com.test.structured", Category: "15", Slot: "42", LocalSlot: "100", Property: "Accessory", Source: "uar_modid"}
	if err != nil || len(requirements) != 1 || !reflect.DeepEqual(requirements[want.GUID], want) {
		t.Fatalf("coordinate requirements = %+v %v", requirements, err)
	}
}

func TestShortHeadModCompletionAndPackage(t *testing.T) {
	repo, game, _, cards := modFixture(t)
	app := &App{repository: repo}
	// A missing "amxs" must not be satisfied by an unrelated "mxs".
	completionFixtureMod(t, filepath.Join(game, "other.zipmod"), "mxs")
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(cards, "head.png")
	head := completionRequirement{GUID: "amxs", Category: "100", Slot: "67422321", LocalSlot: "100002717", Property: "ChaFileFace.headId"}
	top := completionRequirement{GUID: "AMXS", Category: "105", Slot: "67422324", LocalSlot: "100002719", Property: "outfit0.ChaFileClothes.ClothesTop"}
	completionTestCard(t, path, []completionRequirement{top, head, top}, nil)
	queue, err := app.CompletionQueuePaths([]string{path})
	if err != nil {
		t.Fatal(err)
	}
	for range 2 {
		report, err := app.CompletionCheck(queue.Cards)
		if err != nil || len(report.Rows) != 1 {
			t.Fatalf("report = %+v, %v", report.Rows, err)
		}
		row := report.Rows[0]
		if row.Local != "not_found" || row.GUID != head.GUID || row.Slot != head.Slot || row.Category != head.Category || row.Property != head.Property {
			t.Fatalf("missing head = %+v", row)
		}
	}
	build := func() ShareResult {
		t.Helper()
		result, err := app.ShareBuildPackage([]string{path}, filepath.Join(t.TempDir(), "out.zip"), SharePackageOptions{Installed: true})
		if err != nil {
			t.Fatal(err)
		}
		return result
	}
	if result := build(); !slices.Equal(result.Missing, []string{head.GUID}) || result.Mods != 0 {
		t.Fatalf("missing package = %+v", result)
	}
	completionFixtureMod(t, filepath.Join(game, "head.zipmod"), head.GUID)
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	report, err := app.CompletionCheck(queue.Cards)
	if err != nil || len(report.Rows) != 1 || report.Rows[0].Local != "installed" {
		t.Fatalf("installed head = %+v, %v", report.Rows, err)
	}
	if result := build(); len(result.Missing) != 0 || result.Mods != 1 {
		t.Fatalf("installed package = %+v", result)
	}
}

func TestCompletionKeepsV2CacheFieldsAndInvalidatesOldParser(t *testing.T) {
	r, _, _, cards := modFixture(t)
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	name := filepath.Join(cards, "character.png")
	completionTestCard(t, name, nil, nil)
	file, err := shareSingleFile(name)
	if err != nil {
		t.Fatal(err)
	}
	meta, err := shareCardMeta(file)
	if err != nil || meta == nil {
		t.Fatalf("metadata = %+v %v", meta, err)
	}
	ctx := context.Background()
	key, present := readCompletionCache(ctx, db, file, meta)
	if present {
		t.Fatal("fresh fixture unexpectedly cached")
	}
	req := `[{"guid":"com.test.fixture","category":"12","slot":"34","local_slot":"100","property_name":"Accessory","source":"uar_modid","raw_key":"ModID"}]`
	shader := `[{"shader_name":"Fixture/Shader","source":"materialeditor","material_count":2,"sample_materials":["One","Two"]}]`
	_, err = db.Exec(`INSERT INTO mod_check_card_cache(path_key,path,file_size,mtime_ns,file_type,parser_version,requirements_json,shaders_json,updated_at) VALUES(?,?,?,?,?,1,?,?,1)`,
		key.key, key.path, key.size, key.mtime, key.kind, req, shader)
	if err != nil {
		t.Fatal(err)
	}
	if _, found := readCompletionCache(ctx, db, file, meta); found {
		t.Fatal("accepted a cache built before short resolver IDs were supported")
	}
	if _, err := db.Exec("UPDATE mod_check_card_cache SET parser_version=? WHERE path_key=?", completionCardCacheVersion, key.key); err != nil {
		t.Fatal(err)
	}
	cached, found := readCompletionCache(ctx, db, file, meta)
	if !found || cached.requirements["com.test.fixture"].LocalSlot != "100" || cached.shaders["fixture/shader"].Count != 2 {
		t.Fatalf("failed to read cached V2 fields: %+v", cached)
	}
	cached.shaders["fixture/shader"] = completionShader{Name: "Fixture/Shader", Count: 1, Samples: []string{"One"}}
	if err = writeCompletionCache(ctx, db, []completionCacheRecord{cached}); err != nil {
		t.Fatal(err)
	}
	var raw string
	if err = db.QueryRow(`SELECT shaders_json FROM mod_check_card_cache WHERE path_key=?`, key.key).Scan(&raw); err != nil ||
		!strings.Contains(raw, `"shader_name":"Fixture/Shader","material_count":1,"sample_materials":["One"]`) {
		t.Fatalf("cache JSON no longer matches V2 fields = %s %v", raw, err)
	}
	f, err := os.OpenFile(name, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	_, err = f.WriteString("changed")
	if err2 := f.Close(); err != nil || err2 != nil {
		t.Fatal(err, err2)
	}
	file, err = shareSingleFile(name)
	if err != nil {
		t.Fatal(err)
	}
	if _, present := readCompletionCache(ctx, db, file, meta); present {
		t.Fatal("stale cache was accepted after changing the card")
	}
}

func TestCompletionSkipsLargeKKExTexture(t *testing.T) {
	f, err := os.Create(filepath.Join(t.TempDir(), "kkex.dat"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	const textureSize = 75 << 20
	prefix := binary.BigEndian.AppendUint32([]byte{0x82, 0xa4, 'j', 'u', 'n', 'k', 0xc6}, textureSize)
	if _, err = f.Write(prefix); err != nil {
		t.Fatal(err)
	}
	if _, err = f.Seek(textureSize, io.SeekCurrent); err != nil {
		t.Fatal(err)
	}
	shader := mpEditorMap()
	shader.set("ShaderName", mpEditorValue("Material/Example"))
	material := mpEditorMap()
	material.set("MaterialShaderList", mpEditorValue((&editorMP{kind: 'a', items: []*editorMP{shader}}).append(nil)))
	plugins := mpEditorMap()
	plugins.set(editorMaterialID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), material}})
	suffix := plugins.append(nil)[1:]
	if _, err = f.Write(suffix); err != nil {
		t.Fatal(err)
	}
	size := int64(len(prefix) + len(suffix) + textureSize)
	parsed, err := completionReadKKEx(io.NewSectionReader(f, 0, size))
	if got := completionMaterialShaders(parsed)["material/example"]; err != nil || got.Count != 1 {
		t.Fatalf("selective KKEx = %+v %v", got, err)
	}
}

func TestCompletionCloudCheckOutcomes(t *testing.T) {
	for _, tc := range []struct {
		name, token, kind                   string
		status, requests, checked, failures int
	}{
		{"missing", "", "missing_key", 401, 1, 0, 1},
		{"invalid", "secret", "invalid_key", 401, 1, 0, 1},
		{"denied", "secret", "access_denied", 403, 1, 0, 1},
		{"throttle", "secret", "rate_limited", 429, 1, 0, 1},
		{"repeated", "secret", "server", 503, 3, 0, 3},
		{"partial", "secret", "invalid_key", 401, 2, 2, 1},
		{"cancel", "secret", "", 200, 2, 2, 0},
		{"malformed", "secret", "response", 200, 3, 0, 3},
		{"success", "secret", "", 200, 3, 4, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r, _, _, _ := modFixture(t)
			app := &App{repository: r}
			var calls atomic.Int32
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
				n := calls.Add(1)
				if tc.name == "cancel" && n == 2 {
					app.ModRepositoryCancel()
					return
				}
				if tc.name == "success" || tc.name == "cancel" || tc.name == "partial" && n == 1 {
					fmt.Fprint(w, `{"results":[]}`)
					return
				}
				w.WriteHeader(tc.status)
				if tc.status == 401 {
					fmt.Fprint(w, `{"error":"unauthorized","message":"secret"}`)
				} else {
					fmt.Fprint(w, `{"error":"private_secret"}`)
				}
			}))
			defer server.Close()
			r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: tc.token, Device: "fixture", BatchSize: 1}))
			app.completion.cloudHTTP = server.Client()
			app.completion.report = CompletionReport{ID: "fixture", Rows: []CompletionRow{
				{ID: "1", GUID: "one", Local: "not_found", Cloud: "unchecked"},
				{ID: "2", GUID: "one", Local: "not_found", Cloud: "unchecked"},
				{ID: "3", GUID: "two", Local: "guid_only", Cloud: "available", Candidates: []CompletionCandidate{{ID: "existing"}}},
				{ID: "4", GUID: "three", Local: "not_found", Cloud: "unchecked"},
				{ID: "5", GUID: "outside", Local: "not_found", Cloud: "unchecked"},
			}}
			report, err := app.CompletionCheckCloud("fixture", []string{"1", "2", "3", "4"}, true)
			s := report.CloudCheck
			if err != nil || s == nil || calls.Load() != int32(tc.requests) || s.Total != 4 || s.Checked != tc.checked || s.Available != 0 || s.Canceled != (tc.name == "cancel") {
				t.Fatalf("check = %+v calls = %d error = %v", s, calls.Load(), err)
			}
			if tc.failures > 0 {
				if len(s.Issues) != 1 || s.Issues[0].Kind != tc.kind || s.Issues[0].Count != tc.failures || strings.Contains(rawModJSON(s), "secret") {
					t.Fatalf("issues = %+v", s.Issues)
				}
				if report.Rows[2].Cloud != "available" || len(report.Rows[2].Candidates) != 1 || report.Rows[3].Cloud != "unchecked" {
					t.Fatal("failed request overwrote previous results")
				}
			} else if len(s.Issues) != 0 || report.Rows[0].Cloud != "not_listed" {
				t.Fatal("successful empty result was treated as a failure")
			}
			for i, row := range report.Rows[:4] {
				if row.CloudPending != (i >= tc.checked) {
					t.Fatalf("unexpected retry state for row %s", row.ID)
				}
			}
			if report.Rows[4].Cloud != "unchecked" || report.Rows[4].CloudPending {
				t.Fatal("out-of-scope row was modified")
			}
		})
	}
}

func TestCompletionDownloadGroupsCloudErrors(t *testing.T) {
	r, _, _, _ := modFixture(t)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		w.WriteHeader(http.StatusForbidden)
		fmt.Fprint(w, `{"error":"device_limit_exceeded"}`)
	}))
	defer server.Close()
	r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: "secret", Device: "fixture"}))
	app := &App{repository: r}
	app.completion.cloudHTTP = server.Client()
	app.completion.report.ID = "test"
	for _, id := range []string{"one", "two"} {
		app.completion.report.Rows = append(app.completion.report.Rows, CompletionRow{
			ID: id, Game: "kk", GUID: id, Local: "not_found", Cloud: "available",
			cloudCandidates: []completionCloudEntry{{SHA: id}},
		})
	}
	result, err := app.CompletionDownloadSelection("test", nil, false, nil)
	if err != nil || result.Count != 0 || len(result.Warnings) != 0 || len(result.CloudIssues) != 1 {
		t.Fatalf("download failures = %+v %v, %v", result.CloudIssues, result.Warnings, err)
	}
	if history, err := app.CompletionDownloadHistory("", false, 0); err != nil || history.Total != 0 || len(result.SavedFolders) != 0 {
		t.Fatalf("failed downloads recorded: %+v %v", history, err)
	}
	issue := result.CloudIssues[0]
	slices.Sort(issue.Dependencies)
	if issue.Kind != "device_limit" || issue.Count != 2 || !slices.Equal(issue.Dependencies, []string{"one", "two"}) {
		t.Fatalf("grouped errors = %+v", issue)
	}
}

func TestCompletionCloudErrorKinds(t *testing.T) {
	for _, tc := range []struct {
		err  error
		kind string
	}{
		{completionServiceError{403, "device_limit_exceeded"}, "device_limit"},
		{completionServiceError{403, "key_inactive"}, "inactive_key"},
		{completionServiceError{429, "quota_exceeded"}, "quota"},
		{completionServiceError{401, "ticket_expired"}, "ticket_expired"},
		{completionServiceError{404, ""}, "endpoint"},
		{completionServiceError{504, ""}, "timeout"},
		{context.DeadlineExceeded, "timeout"},
		{completionTransportError{io.EOF}, "network"},
	} {
		if got := completionIssue(tc.err, true); got.Kind != tc.kind {
			t.Errorf("got %+v, want %s", got, tc.kind)
		}
	}
}

func TestCompletionCloudPreservesSlotsAndDownloadsMultipleShaders(t *testing.T) {
	r, game, _, _ := modFixture(t)
	const provider, primary, shaderName = "com.test.cloud.shader", "com.test.same.guid", "Shader Forge/Fixture Custom"
	payloads := map[string][]byte{}
	var available []completionCloudEntry
	for _, version := range []string{"1", "2"} {
		file := filepath.Join(t.TempDir(), version+".zipmod")
		writeFixtureMod(t, file, "<manifest><guid>"+provider+"</guid><version>"+version+"</version><Shader Name=\""+shaderName+"\"/></manifest>", map[string][]byte{})
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		sha := fmt.Sprintf("%x", sha256.Sum256(raw))
		payloads[sha] = raw
		available = append(available, completionCloudEntry{Kind: "shader", Shader: shaderName, SHA: sha, Primary: provider, Name: "Shared Shader", Size: int64(len(raw)), Version: version})
	}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		out := func(value any) { _ = json.NewEncoder(w).Encode(value) }
		if raw, found := payloads[strings.TrimPrefix(req.URL.Path, "/artifact/")]; found {
			_, _ = w.Write(raw)
			return
		}
		var body struct {
			Requirements []map[string]string `json:"requirements"`
			Shaders      []string            `json:"shaders"`
			SHA          string              `json:"sha256"`
			Ticket       string              `json:"ticket"`
			Kind         string              `json:"kind"`
			Shader       string              `json:"shader_name"`
		}
		if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
			t.Error(err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		switch req.URL.Path {
		case "/resolve":
			want := []map[string]string{{"guid": primary, "category": "12", "slot": "26", "property_name": "Accessory"}, {"guid": primary, "category": "12", "slot": "30", "property_name": "Accessory"}}
			if fmt.Sprint(body.Requirements) != fmt.Sprint(want) || !slices.Equal(body.Shaders, []string{shaderName}) {
				t.Errorf("resolve = %+v", body)
			}
			out(map[string]any{"results": []completionCloudEntry{
				{Kind: "guid", GUID: primary, Status: "available", SHA: strings.Repeat("1", 64), Confidence: "category_slot", Name: "Slot 26"},
				{Kind: "guid", GUID: primary, Status: "available", SHA: strings.Repeat("2", 64), Confidence: "category_slot", Name: "Slot 30"},
				{Kind: "shader", Shader: shaderName, Status: "multi_candidate", Candidates: available},
			}})
		case "/resolve/candidate":
			if body.Kind != "shader" || body.Shader != shaderName || payloads[body.SHA] == nil {
				t.Errorf("candidate = %+v", body)
			}
			out(completionCloudEntry{SHA: body.SHA, Ticket: "test-" + body.SHA})
		case "/download":
			if body.Kind != "shader" || body.Shader != shaderName || payloads[body.SHA] == nil || body.Ticket != "test-"+body.SHA {
				t.Errorf("download = %+v", body)
			}
			out(completionCloudEntry{Link: "https://" + req.Host + "/artifact/" + body.SHA})
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()
	r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: "fixture-key", Device: "fixture-device"}))
	app := &App{repository: r}
	app.completion.cloudHTTP = server.Client()
	app.completion.report = CompletionReport{ID: "fixture", Rows: []CompletionRow{
		{ID: "a", Game: "kk", GUID: primary, Category: "12", Slot: "26", Property: "Accessory", Local: "not_found"},
		{ID: "b", Game: "kk", GUID: primary, Category: "12", Slot: "30", Property: "Accessory", Local: "guid_only"},
		{ID: "c", Game: "kk", Shader: shaderName, Local: "shader_unmatched"},
	}}
	report, err := app.CompletionCheckCloud("fixture", nil, false)
	if err != nil || len(report.Rows) != 3 {
		t.Fatalf("cloud rows = %+v %v", report, err)
	}
	if report.CloudCheck == nil || report.CloudCheck.Available != 3 || report.CloudCheck.Checked != 3 {
		t.Fatalf("cloud summary = %+v", report.CloudCheck)
	}
	if report.Rows[0].Name != "Slot 26" || report.Rows[1].Name != "Slot 30" || report.Rows[2].Cloud != "multiple" {
		t.Fatalf("cloud matching = %+v", report.Rows)
	}
	choices := map[string][]string{"c": {available[0].SHA, available[1].SHA}}
	result, err := app.CompletionDownloadSelection(report.ID, []string{"c"}, true, choices)
	if err != nil || result.Count != 2 || len(result.Warnings) != 0 || result.Report.Rows[2].Local != "downloaded" {
		t.Fatalf("multiple downloads = %+v %v", result, err)
	}
	if !slices.Equal(result.SavedFolders, []string{game}) {
		t.Fatalf("wrong download folders: %+v", result.SavedFolders)
	}
	reopened := &App{repository: r}
	history, err := reopened.CompletionDownloadHistory(strings.ToUpper(shaderName), true, 0)
	if err != nil || history.Total != 2 || len(history.Files) != 2 || history.Files[0].ID == history.Files[1].ID {
		t.Fatalf("saved shader files = %+v %v", history, err)
	}
	for _, name := range []string{"Shared Shader.zipmod", "Shared Shader (1).zipmod"} {
		path := filepath.Join(game, name)
		if !completionFileExists(path) || !slices.ContainsFunc(history.Files, func(record CompletionDownloadRecord) bool {
			return record.Path == path && record.GUID == provider && record.Source == "kk_mods"
		}) {
			t.Errorf("missing %s", name)
		}
	}
	if contents, err := os.ReadFile(app.completionDownloadFile()); err != nil || bytes.Contains(contents, []byte("fixture-key")) || bytes.Contains(contents, []byte(server.URL)) {
		t.Fatal("invalid download history or private cloud data persisted")
	}
	index, err := app.CompletionIndex()
	if err != nil || !index.Ready {
		t.Fatalf("download did not create the V2 source index = %+v %v", index, err)
	}
}

func TestCompletionDownloadHistory(t *testing.T) {
	r, game, repo, _ := modFixture(t)
	app := &App{repository: r}
	older := make([]CompletionDownloadRecord, completionDownloadPageSize+1)
	for i := range older {
		older[i] = CompletionDownloadRecord{ID: fmt.Sprint(i), Batch: "earlier", GUID: "test.earlier", Path: filepath.Join(game, fmt.Sprintf("Old %d.zipmod", i))}
	}
	if err := app.saveCompletionDownloads(older); err != nil {
		t.Fatal(err)
	}
	if err := app.saveCompletionDownloads([]CompletionDownloadRecord{
		{ID: "repo", Batch: "new", Source: "mod_repository", Path: filepath.Join(repo, "New.zipmod")},
		{ID: "custom", Batch: "new", Path: filepath.Join(t.TempDir(), "Moved.zipmod")},
	}); err != nil {
		t.Fatal(err)
	}
	app = &App{repository: r}
	last, err := app.CompletionDownloadHistory("", true, 0)
	if err != nil || last.Total != 2 || last.Files[0].ID != "custom" || last.Files[1].ID != "repo" {
		t.Fatalf("batch: %+v %v", last, err)
	}
	next, err := app.CompletionDownloadHistory("TEST.EARLIER", false, completionDownloadPageSize)
	if err != nil || next.Total != len(older) || len(next.Files) != 1 || next.Files[0].ID != "0" {
		t.Fatalf("next page: %+v %v", next, err)
	}
	filtered, err := app.CompletionDownloadHistory("new.zipmod", false, 0)
	if err != nil || filtered.Total != 1 || filtered.Files[0].ID != "repo" {
		t.Fatalf("name: %+v %v", filtered, err)
	}
	if app.CompletionRevealDownload("custom") == nil || app.CompletionRevealDownload("absent") == nil {
		t.Fatal("accepted a missing file or unknown record")
	}
}

func TestCompletionSharedIndexAndLocalCopy(t *testing.T) {
	r, game, repository, cardDir := modFixture(t)
	app := &App{repository: r}
	const installed, local, missing = "com.test.installed", "com.test.local", "com.test.missing"
	completionFixtureMod(t, filepath.Join(game, "Installed.zipmod"), installed)
	completionFixtureMod(t, filepath.Join(repository, "Local.zipmod"), local)
	conflict := filepath.Join(game, completionCharacterFolder, "Fixture", "Local.zipmod")
	completionFixtureMod(t, conflict, "com.test.unrelated")
	oldFile, err := os.ReadFile(conflict)
	if err != nil {
		t.Fatal(err)
	}
	cardPath := filepath.Join(cardDir, "服装.png")
	indexTestWriter(t, cardDir)(filepath.Base(cardPath), "【KoiKatuClothes】ModID\x01"+installed+"\x04Slot ModID\x01"+local+"\x04Slot ModID\x01"+missing+"\x04Slot")
	if err = r.setConfiguredPath("kk_coordinate", cardDir); err != nil {
		t.Fatal(err)
	}
	queue, err := app.CompletionGameQueue("kk", "coordinate")
	if err != nil || len(queue.Cards) != 1 || queue.Cards[0].Game != "kk" || !sameModPath(queue.Cards[0].Path, cardPath) {
		t.Fatalf("queue = %+v %v", queue, err)
	}
	if _, err = app.CompletionCheck(queue.Cards); err == nil {
		t.Fatal("checking without a built index succeeded")
	}
	queue, err = app.CompletionQueuePaths([]string{cardDir, cardPath})
	if err != nil || len(queue.Cards) != 1 {
		t.Fatalf("deduped queue = %+v %v", queue, err)
	}
	if _, err = r.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	index, err := app.CompletionIndex()
	if err != nil || !index.Ready || index.Count != 3 {
		t.Fatalf("index = %+v %v", index, err)
	}
	report, err := app.CompletionCheck(queue.Cards)
	if err != nil {
		t.Fatal(err)
	}
	rows := completionFixtureRows(report)
	if len(rows) != 3 || rows[installed].Local != "installed" || rows[local].Local != "available" || rows[missing].Local != "not_found" {
		t.Fatalf("rows = %+v", rows)
	}
	result, err := app.CompletionCopy(report.ID, []string{rows[missing].ID}, true)
	if err != nil || result.Count != 0 {
		t.Fatalf("wrong scope copied = %+v %v", result, err)
	}
	result, err = app.CompletionCopy(report.ID, []string{rows[local].ID}, true)
	if err != nil || result.Count != 0 || result.Skipped != 1 || len(result.Warnings) != 0 || completionFixtureRows(result.Report)[local].Local != "available" {
		t.Fatalf("same-name copy = %+v %v", result, err)
	}
	existing, err := os.ReadFile(conflict)
	if err != nil || !bytes.Equal(existing, oldFile) {
		t.Fatalf("existing file changed: %v", err)
	}
	if err := os.Remove(conflict); err != nil {
		t.Fatal(err)
	}
	result, err = app.CompletionCopy(report.ID, []string{rows[local].ID}, true)
	if err != nil || result.Count != 1 || len(result.Warnings) != 0 || completionFixtureRows(result.Report)[local].Local != "installed" {
		t.Fatalf("copy = %+v %v", result, err)
	}
	next, err := app.CompletionCheck(queue.Cards)
	if err != nil || completionFixtureRows(next)[local].Local != "installed" {
		t.Fatalf("shared index did not record copy = %+v %v", next, err)
	}
	if _, err = app.CompletionCopy(report.ID, nil, false); err == nil {
		t.Fatal("obsolete report ID accepted")
	}
	output := filepath.Join(t.TempDir(), "缺失清单")
	if count, err := app.CompletionExport(next.ID, output); err != nil || count != 1 {
		t.Fatalf("export count = %d %v", count, err)
	}
	records, warnings, err := loadModMissingList(output + ".json")
	if err != nil || len(warnings) != 0 || len(records) != 1 || records[0] != (modMissingRecord{missing, "KK", "服装.png"}) {
		t.Fatalf("shared export format = %+v %v %v", records, warnings, err)
	}
	if count, err := app.CompletionExport(next.ID, output+".json"); err != nil || count != 1 {
		t.Fatalf("confirmed JSON overwrite = %d %v", count, err)
	}
}

func TestCompletionCloudCandidateTicketAndVerification(t *testing.T) {
	r, game, repository, cardDir := modFixture(t)
	artifactPath := filepath.Join(t.TempDir(), "Cloud.zipmod")
	const cloud, installed = "com.test.cloud", "com.test.installed"
	completionFixtureMod(t, artifactPath, cloud)
	completionFixtureMod(t, filepath.Join(repository, "Installed.zipmod"), installed)
	payload, err := os.ReadFile(artifactPath)
	if err != nil {
		t.Fatal(err)
	}
	sha := fmt.Sprintf("%x", sha256.Sum256(payload))
	wrongSHA := strings.Repeat("b", 64)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Header.Get("Authorization") != "Bearer fixture-key" || req.Header.Get("X-Onion-Device") != "fixture-device" {
			t.Error("missing API credentials")
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		if req.URL.Path == "/artifact" {
			_, _ = w.Write(payload)
			return
		}
		reply := func(value any) { _ = json.NewEncoder(w).Encode(value) }
		var body struct {
			Version int                 `json:"api_version"`
			Needs   []map[string]string `json:"requirements"`
			GUID    string              `json:"guid"`
			SHA     string              `json:"sha256"`
			Ticket  string              `json:"ticket"`
		}
		if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
			t.Error(err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		switch req.URL.Path {
		case "/resolve":
			if body.Version != 2 || len(body.Needs) != 1 || body.Needs[0]["guid"] != cloud {
				t.Errorf("resolve payload = %+v", body)
			}
			reply(map[string]any{"results": []completionCloudEntry{
				{Expect: cloud, Status: "multi_candidate", Candidates: []completionCloudEntry{
					{GUID: cloud, SHA: sha, Filename: "Cloud.zipmod", Size: int64(len(payload))},
					{GUID: cloud, SHA: wrongSHA, Filename: "Bad.zipmod", Size: int64(len(payload))},
				}},
			}})
		case "/resolve/candidate":
			if body.GUID != cloud || body.SHA != sha {
				t.Errorf("candidate payload = %+v", body)
			}
			reply(completionCloudEntry{GUID: cloud, SHA: sha, Ticket: "fixture-ticket"})
		case "/download":
			if body.GUID != cloud || body.SHA != sha || body.Ticket != "fixture-ticket" {
				t.Errorf("download payload = %+v", body)
			}
			reply(completionCloudEntry{Link: "https://" + req.Host + "/artifact"})
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()
	r.legacy["cloud_mirror"] = json.RawMessage(rawModJSON(completionCloudConfig{Endpoint: server.URL, Enabled: true, Token: "fixture-key", Device: "fixture-device"}))
	app := &App{repository: r}
	app.completion.cloudHTTP = server.Client()
	settings := app.CompletionCloudSettings()
	if !settings.HasToken || strings.Contains(rawModJSON(settings), "fixture-key") {
		t.Fatalf("public settings = %+v", settings)
	}
	if _, err = r.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, cardDir)("cloud.png", "【KoiKatuClothes】ModID\x01"+cloud+"\x04Slot")
	queue, err := app.CompletionQueuePaths([]string{cardDir})
	if err != nil {
		t.Fatal(err)
	}
	report, err := app.CompletionCheck(queue.Cards)
	if err != nil {
		t.Fatal(err)
	}
	report, err = app.CompletionCheckCloud(report.ID, nil, false)
	row := completionFixtureRows(report)[cloud]
	if err != nil || row.Cloud != "multiple" || len(row.Candidates) != 2 {
		t.Fatalf("cloud candidates = %+v %v", report, err)
	}
	none, err := app.CompletionDownload(report.ID, nil, false, nil)
	if err != nil || none.Count != 0 || len(none.Warnings) != 1 {
		t.Fatalf("ambiguous candidate auto-downloaded = %+v %v", none, err)
	}
	dest := ModSource{Key: "kk_mods", Game: "kk", Root: game}
	invalid := completionCloudEntry{GUID: cloud, SHA: wrongSHA, Filename: "Bad.zipmod", Size: int64(len(payload))}
	if _, _, err = completionStoreDownload(context.Background(), invalid, cloud, dest, bytes.NewReader(payload)); err == nil {
		t.Fatal("bad SHA accepted")
	}
	files, err := os.ReadDir(game)
	if err != nil || len(files) != 0 {
		t.Fatalf("failed download left files = %v %v", files, err)
	}
	result, err := app.CompletionDownload(report.ID, []string{row.ID}, true, map[string]string{row.ID: sha})
	row = completionFixtureRows(result.Report)[cloud]
	if err != nil || result.Count != 1 || len(result.Warnings) != 0 || row.Local != "downloaded" || row.Cloud != "downloaded" {
		t.Fatalf("cloud download = %+v %v", result, err)
	}
	saved, err := os.ReadFile(filepath.Join(game, "Cloud.zipmod"))
	if err != nil || !bytes.Equal(saved, payload) {
		t.Fatalf("saved archive = %d bytes %v", len(saved), err)
	}
	next, err := app.CompletionCheck(queue.Cards)
	if err != nil || completionFixtureRows(next)[cloud].Local != "installed" {
		t.Fatalf("shared index did not record downloaded Mod = %+v %v", next, err)
	}
}
