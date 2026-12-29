package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"image/color"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
)

func TestSceneAnalyzeExportAndExtract(t *testing.T) {
	dir := t.TempDir()
	standalone, _ := makeEditorFixture(t, filepath.Join(dir, "source.png"))
	pngSize, err := editorPNGSize(standalone)
	if err != nil {
		t.Fatal(err)
	}
	studio := []byte("\x051.0.0")
	number := func(n uint32) { studio = binary.LittleEndian.AppendUint32(studio, n) }
	base := func(key uint32) {
		number(key)
		studio = append(studio, make([]byte, 40)...)
		studio = append(studio, 1)
	}
	name := func(s string) { studio = append(append(studio, byte(len(s))), s...) }
	number(1)
	number(20)
	number(3)
	base(21)
	name("folder")
	number(1)
	number(5)
	base(23)
	name("camera")
	studio = append(studio, 1)
	for range 3 {
		studio = append(studio, 0)
	}
	studio = append(studio, []byte("timeline sceneInfo <root name=\"Timeline\" duration=\"4.5\">")...)
	for range 3 {
		studio = append(studio, []byte(`<interpolable id="guideObjectPosition" guideObjectPath="Body/hand"><keyframe/><keyframe/><keyframe/></interpolable>`)...)
	}
	studio = append(studio, []byte("</root>\x00sound\x00")...)
	// The embedded payload ends at its declared length and omits the outer PNG.
	record := bytes.TrimSuffix(standalone[pngSize:], []byte("test tail"))
	studio = append(studio, record...)
	original := append(makeEditorPNG(t, 32, 18, color.RGBA{10, 20, 30, 255}), studio...)
	path := filepath.Join(dir, "场景.png")
	if err := os.WriteFile(path, original, 0o600); err != nil {
		t.Fatal(err)
	}

	app := &App{}
	ready := make(chan struct{})
	close(ready)
	extractFolder := filepath.Join(dir, "legacy extract")
	if err := os.Mkdir(extractFolder, 0o700); err != nil {
		t.Fatal(err)
	}
	profile := filepath.Join(dir, "profile")
	legacy := map[string]json.RawMessage{sceneExtractDirKey: json.RawMessage(rawModJSON(extractFolder))}
	app.ready, app.repository = ready, newModRepository(profile, dir, legacy)
	direct, err := app.SceneExtractSelected(path)
	if err != nil || len(direct.Files) != 1 || direct.Folder != extractFolder {
		t.Fatalf("direct extraction into V2 directory: %+v, %v", direct, err)
	}
	if fresh := newModRepository(profile, dir, nil); fresh.configuredPath(sceneExtractDirKey) != extractFolder {
		t.Fatal("the extraction folder did not persist")
	}
	if !app.SceneIsCard(path) || app.SceneIsCard(filepath.Join(dir, "source.png")) {
		t.Fatal("drag/drop scene validation accepted the wrong file")
	}
	view, err := app.SceneAnalyze(path)
	if err != nil || view.CharacterCount != 1 || !strings.Contains(view.Timeline, "角色动画") ||
		!strings.Contains(view.Timeline, "轨道 3，关键帧 9") || !strings.Contains(view.Report, "林 初") {
		t.Fatalf("view = %+v, err %v", view, err)
	}
	target := filepath.Join(dir, "场景.koi_scene.json")
	camera, err := app.SceneObjectDetails(view.ID, 1)
	if err != nil || camera.Path != "20/0:5" || view.Details.Objects[1].Key != 23 || !view.Details.Objects[1].Visible {
		t.Fatalf("scene camera = %+v, %v", camera, err)
	}
	if _, err := app.SceneObjectDetails(view.ID, 2); err == nil {
		t.Fatal("out-of-range object index was accepted")
	}
	if err := app.SceneExport(view.ID, target); err != nil {
		t.Fatal(err)
	}
	var exported sceneAnalysis
	if err := readJSON(target, &exported); err != nil || len(exported.Objects) != 2 || exported.ObjectCount != 1 ||
		exported.Objects[1].Name != "camera" || exported.Objects[1].Path != "20/0:5" ||
		!exported.Environment.Complete || !exported.Timeline.SFX || exported.Timeline.Duration != 4.5 ||
		len(exported.EmbeddedCharacters[0].BlockNames) != 3 {
		t.Fatalf("export = %+v, err %v", exported, err)
	}
	if err := app.SceneExport("stale", target); err == nil {
		t.Fatal("export accepted an invalid analysis ID")
	}
	out, err := app.SceneExtract(view.ID, dir)
	if err != nil || len(out.Files) != 1 || out.Warning != "" {
		t.Fatalf("extract = %+v, err %v", out, err)
	}
	expected := append(bytes.Clone(standalone[:pngSize]), record...)
	if got, err := os.ReadFile(out.Files[0]); err != nil || !bytes.Equal(got, expected) {
		t.Fatalf("extracted file differs from embedded bytes, err %v", err)
	}
	parsed, err := app.EditorRead(out.Files[0])
	if err != nil || parsed.Title != "林 初" {
		t.Fatalf("extracted character cannot be read by editor, err %v", err)
	}
	again, err := app.SceneExtract(view.ID, dir)
	if err != nil || len(again.Files) != 1 || !strings.HasSuffix(again.Files[0], "_1.png") || out.Files[0] == again.Files[0] {
		t.Fatalf("duplicate extract = %+v, err %v", again, err)
	}
	if got, err := os.ReadFile(path); err != nil || !bytes.Equal(got, original) {
		t.Fatal("scene input changed during processing")
	}
	if err := os.WriteFile(path, append(original, 1), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := app.SceneExtract(view.ID, dir); err == nil {
		t.Fatal("extraction accepted modified source")
	}
	invalid, err := app.SceneAnalyze(filepath.Join(dir, "source.png"))
	if err != nil || !strings.Contains(invalid.Report, "场景卡：否") || invalid.CharacterCount != 0 {
		t.Fatalf("character card did not produce a non-scene diagnostic: %+v, %v", invalid, err)
	}
}

func TestSceneTimelineErrorsRemainInReport(t *testing.T) {
	ctx := context.Background()
	tests := []struct {
		tail, classification string
		present, duration    bool
	}{
		{"no timeline", "static", false, false},
		{`timeline sceneInfo <root duration="3"><interpolable id="camera"><k/></interpolable></root>`, "dynamic", true, true},
		{`timeline sceneInfo <root name="Timeline" duration="Inf"/>`, "dynamic", true, false},
		{`timeline sceneInfo <root><interpolable></root>`, "unknown", false, false},
	}
	for _, test := range tests {
		payload := io.NewSectionReader(strings.NewReader(test.tail), 0, int64(len(test.tail)))
		got, err := inspectSceneTimeline(ctx, payload, 0, nil)
		if err != nil || got.Classification != test.classification || got.Present != test.present || got.DurationKnown != test.duration {
			t.Errorf("%s: timeline = %+v, err %v", test.classification, got, err)
		}
	}
}

func TestSceneObjectLabelsByDictionaryKey(t *testing.T) {
	names := mpEditorMap()
	names.set("218", mpEditorValue("West wall"))
	record := mpEditorMap()
	record.set("SceneDicKey", mpEditorValue(218))
	record.set("ModID", mpEditorValue("example.walls"))
	record.set("Name", mpEditorValue("Walls"))
	plugins := mpEditorMap()
	add := func(id, field string, value *editorMP) {
		data := mpEditorMap()
		data.set(field, value)
		plugins.set(id, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(0), data}})
	}
	add("org.njaecha.plugins.treenodenaming", "names", mpEditorValue(names.append(nil)))
	add("com.bepis.sideloader.universalautoresolver", "itemInfo", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(record.append(nil))}})
	data := plugins.append(nil)
	raw := binary.LittleEndian.AppendUint32([]byte("\x04KKEx\x03\x00\x00\x00"), uint32(len(data)))
	raw = append(raw, data...)
	payload := io.NewSectionReader(bytes.NewReader(raw), 0, int64(len(raw)))
	ctx := context.Background()
	index, ok := shareSceneKKEx(ctx, payload)
	if !ok {
		t.Fatal("missing plugin index")
	}
	info := sceneAnalysis{Objects: make([]sceneObject, 501)}
	info.Objects[500] = sceneObject{ObjectType: 1, DictionaryKey: 218, ItemNumber: 21}
	readSceneObjectLabels(ctx, payload, info.Objects, index)
	objects := info.details().Objects
	if len(objects) != 501 || objects[500].Name != "West wall" || objects[500].ModGUID != "example.walls" || objects[500].ModName != "Walls" {
		t.Fatal("renamed Mod item missing from full object tree")
	}
}

func TestSceneTimelineExportBeyondPreview(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "timeline.png")
	target := filepath.Join(dir, "timeline.xml")
	frame := `<keyframe time="0.1" value="1"><curveKeyframe time="0" inTangent="0"/></keyframe>`
	track := `<interpolable owner="Timeline" alias="A &amp; B">` + strings.Repeat(frame, scenePreviewKeyframes+1) + "</interpolable>"
	raw := `<root duration="27"><interpolableGroup name="Camera">` + strings.Repeat(track, 49) + "</interpolableGroup></root>"
	card := makeEditorPNG(t, 32, 18, color.RGBA{A: 255})
	card = append(card, "\x051.0.0\x00\x00\x00\x00timeline sceneInfo <root/>\x04KKEx"...)
	plugin := mpEditorMap()
	plugin.set("sceneInfo", mpEditorValue(raw))
	plugins := mpEditorMap()
	plugins.set("timeline", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(0), plugin}})
	data := plugins.append(nil)
	card = binary.LittleEndian.AppendUint32(card, 3)
	card = binary.LittleEndian.AppendUint32(card, uint32(len(data)))
	card = append(card, data...)
	if err := os.WriteFile(path, card, 0600); err != nil {
		t.Fatal(err)
	}
	app := &App{}
	view, err := app.SceneAnalyze(path)
	if err != nil || len(view.Details.TimelineTracks) != 49 || len(view.Details.TimelineTracks[0].Times) != scenePreviewKeyframes {
		t.Fatalf("preview limits: %v", err)
	}
	if err := exportSceneTimeline(app.scene.result, target, nil); err != nil {
		t.Fatal(err)
	}
	if got, err := os.ReadFile(target); err != nil || string(got) != raw {
		t.Fatalf("export differs from embedded Timeline XML: %v", err)
	}
	if err := exportSceneTimeline(app.scene.result, target, map[int]bool{48: true}); err != nil {
		t.Fatal(err)
	}
	want := strings.Replace(raw, strings.Repeat(track, 49), track, 1)
	if got, err := os.ReadFile(target); err != nil || string(got) != want {
		t.Fatal("selection beyond first page lost keyframes or curves")
	}
	if err := os.WriteFile(path, append(card, 1), 0600); err != nil {
		t.Fatal(err)
	}
	if err := exportSceneTimeline(app.scene.result, target, nil); err == nil {
		t.Fatal("export accepted a modified scene")
	}
}

func TestSceneTrackBindingsAndSelection(t *testing.T) {
	const start = `<root duration="10"><interpolableGroup name="A">`
	const bound = `<interpolable objectIndex="1" alias="Face &amp; eyes" enabled="false" id="characterEyes"><keyframe time="1"/></interpolable>`
	const other = `<interpolableGroup name="B"><interpolable objectIndex="0"/><interpolable objectIndex="9"/></interpolableGroup>`
	const global = `<interpolable id="cameraFOV"/>`
	raw := []byte(start + other + bound + "</interpolableGroup>" + global + "</root>")
	var timeline SceneTimeline
	if err := timeline.readXML(context.Background(), raw, sceneTimelineClues{}); err != nil {
		t.Fatal(err)
	}
	objects := []sceneObject{{DictionaryKey: 349}, {DictionaryKey: 12}}
	timeline.bindObjects(objects)
	tracks := timeline.previewTracks
	if len(tracks) != 4 || tracks[0].Target == nil || *tracks[0].Target != 1 || tracks[2].Target == nil || *tracks[2].Target != 0 || !tracks[2].Disabled {
		t.Fatalf("unexpected bindings: %+v", tracks)
	}
	if tracks[1].Target != nil || tracks[1].Reference == nil || tracks[3].Reference != nil || tracks[3].Target != nil {
		t.Fatal("lost distinction between invalid and global references")
	}
	var out bytes.Buffer
	if err := writeSelectedTracks(&out, raw, map[int]bool{2: true}); err != nil || out.String() != start+bound+"</interpolableGroup></root>" {
		t.Fatalf("filtered XML: %s, %v", out.String(), err)
	}
	app := &App{scene: sceneState{result: &sceneAnalysis{id: "a", Timeline: timeline}}}
	for _, indices := range [][]int{nil, {-1}, {4}} {
		if _, err := app.SceneExportTracks("a", indices); err == nil {
			t.Fatal("invalid selection accepted")
		}
	}
	if _, err := app.SceneExportTracks("stale", []int{0}); err == nil {
		t.Fatal("stale selection accepted")
	}
}

func TestSceneWorkbenchPreviewsAndSelectedExtraction(t *testing.T) {
	dir := t.TempDir()
	standalone, _ := makeEditorFixture(t, filepath.Join(dir, "source.png"))
	pngSize, err := editorPNGSize(standalone)
	if err != nil {
		t.Fatal(err)
	}
	record := bytes.TrimSuffix(standalone[pngSize:], []byte("test tail"))
	cover := makeEditorPNG(t, 64, 36, color.RGBA{10, 20, 30, 255})
	scenePath := filepath.Join(dir, "scene.png")
	sourceData := append(bytes.Clone(cover), []byte("\x051.0.0\x00\x00\x00\x00")...)
	sourceData = append(sourceData, []byte(`timeline sceneInfo <root name="Timeline" duration="4.5"><interpolable alias="Camera" id="camera"><keyframe time="0"/><keyframe time="2.5"/><keyframe time="NaN"/></interpolable></root>`)...)
	sourceData = append(append(sourceData, record...), record...)
	if err := os.WriteFile(scenePath, sourceData, 0o600); err != nil {
		t.Fatal(err)
	}
	ready := make(chan struct{})
	close(ready)
	output := t.TempDir()
	app := &App{ready: ready, scene: sceneState{lastFolder: output}}
	source, err := app.SceneSource(scenePath)
	if err != nil || source.Width != 64 || source.Height != 36 || source.PreviewURL == "" {
		t.Fatalf("preview source = %+v, %v", source, err)
	}
	request := func(url string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		app.scenePreview(w, httptest.NewRequest(http.MethodGet, url, nil))
		return w
	}
	if w := request(source.PreviewURL); w.Code != http.StatusOK || !bytes.Equal(w.Body.Bytes(), cover) {
		t.Fatalf("cover returned %d with %d bytes", w.Code, w.Body.Len())
	}
	view, err := app.SceneAnalyze(scenePath)
	if err != nil || view.CharacterCount != 2 || len(view.Details.Characters) != 2 {
		t.Fatalf("analyze view = %+v, %v", view, err)
	}
	tracks := view.Details.TimelineTracks
	if len(tracks) != 1 || tracks[0].Name != "Camera" || tracks[0].Keyframes != 3 || !slices.Equal(tracks[0].Times, []float64{0, 2.5}) {
		t.Fatalf("tracks = %+v", tracks)
	}
	portrait := view.Details.Characters[1].PreviewURL
	if w := request(portrait); w.Code != http.StatusOK || !bytes.Equal(w.Body.Bytes(), standalone[:pngSize]) {
		t.Fatalf("portrait returned %d with %d bytes", w.Code, w.Body.Len())
	}
	if _, err := app.SceneExtractCharacters(view.ID, []int{0, 2}); err == nil {
		t.Fatal("extraction accepted an invalid selection")
	}
	if entries, err := os.ReadDir(output); err != nil || len(entries) != 0 {
		t.Fatalf("invalid selection wrote files: %v, %v", entries, err)
	}
	files, err := app.SceneExtractCharacters(view.ID, []int{1, 1})
	if err != nil || len(files.Files) != 1 || !strings.Contains(filepath.Base(files.Files[0]), "_02_") {
		t.Fatalf("selected extraction = %+v, %v", files, err)
	}
	want := append(bytes.Clone(standalone[:pngSize]), record...)
	if data, err := os.ReadFile(files.Files[0]); err != nil || !bytes.Equal(data, want) {
		t.Fatalf("selected extraction did not retain character payload, %v", err)
	}
	if _, err := app.SceneSource(scenePath); err != nil {
		t.Fatal(err)
	}
	if w := request(source.PreviewURL); w.Code != http.StatusNotFound {
		t.Fatalf("stale cover returned %d", w.Code)
	}
	if _, err := app.SceneAnalyze(scenePath); err != nil {
		t.Fatal(err)
	}
	if w := request(portrait); w.Code != http.StatusNotFound {
		t.Fatalf("stale portrait returned %d", w.Code)
	}
}

func TestSceneExtractNumberedCoverAndPaddedPortrait(t *testing.T) {
	dir := t.TempDir()
	original, _ := makeEditorFixture(t, filepath.Join(dir, "original.png"))
	card, err := parseEditorCard(original)
	if err != nil {
		t.Fatal(err)
	}
	card.tail = nil
	tiny := makeEditorPNG(t, 1, 1, color.RGBA{})
	padded := append(bytes.Clone(card.face), []byte("extra")...)
	scene := append(bytes.Clone(card.preview), []byte("\x051.0.0\x00\x00\x00\x00")...)
	var records [][]byte
	for _, face := range [][]byte{tiny, padded, tiny} {
		card.face = face
		raw, err := card.build(nil)
		if err != nil {
			t.Fatal(err)
		}
		record := raw[len(card.preview):]
		records = append(records, record)
		scene = append(scene, record...)
	}
	path := filepath.Join(dir, "scene.png")
	if err := os.WriteFile(path, scene, 0600); err != nil {
		t.Fatal(err)
	}
	app := &App{}
	view, err := app.SceneAnalyze(path)
	if err != nil || len(view.Details.Characters) != 3 {
		t.Fatalf("characters = %d, %v", view.CharacterCount, err)
	}
	out, err := app.SceneExtract(view.ID, dir)
	if err != nil || len(out.Files) != 3 || !strings.Contains(out.Warning, "2 张") {
		t.Fatalf("extraction = %+v, %v", out, err)
	}
	var first []byte
	for i, file := range out.Files {
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		got, err := parseEditorCard(raw)
		if err != nil || !bytes.Equal(raw[len(got.preview):], records[i]) {
			t.Fatalf("record %d changed or unreadable: %v", i, err)
		}
		w := httptest.NewRecorder()
		app.scenePreview(w, httptest.NewRequest(http.MethodGet, view.Details.Characters[i].PreviewURL, nil))
		if w.Code != http.StatusOK || !bytes.Equal(w.Body.Bytes(), got.preview) {
			t.Fatalf("preview %d differs from extracted cover", i)
		}
		if i == 1 {
			if !bytes.Equal(got.preview, card.preview) {
				t.Fatal("outer PNG contains trailing bytes")
			}
		} else {
			if got.width != 252 || got.height != 352 || bytes.Equal(first, got.preview) {
				t.Fatal("expected distinct numbered covers")
			}
			first = got.preview
		}
	}
}

func TestSceneV2FixtureExtraction(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_SCENE_V2_RESULTS")
	if fixture == "" {
		t.Skip("provide V2 scene card samples for cross-version extraction verification")
	}
	var samples []struct {
		Path, Version string
		Objects       int
		ExtractSHA    []string
	}
	if err := readJSON(fixture, &samples); err != nil || len(samples) == 0 {
		t.Fatalf("V2 samples: %v", err)
	}
	for i, sample := range samples {
		app := &App{}
		view, err := app.SceneAnalyze(sample.Path)
		if err != nil || view.CharacterCount != len(sample.ExtractSHA) {
			t.Fatalf("sample %d analyze: count=%d err=%v", i, view.CharacterCount, err)
		}
		info, _ := app.sceneResult(view.ID)
		if info.Version != sample.Version || info.ObjectCount != sample.Objects {
			t.Fatalf("sample %d metadata = %s, %d", i, info.Version, info.ObjectCount)
		}
		extracted, err := app.SceneExtract(view.ID, t.TempDir())
		if err != nil {
			t.Fatal(err)
		}
		var sha []string
		for _, path := range extracted.Files {
			data, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			hash := sha256.Sum256(data)
			sha = append(sha, hex.EncodeToString(hash[:]))
		}
		if !slices.Equal(sha, sample.ExtractSHA) {
			t.Errorf("sample %d: extracted card bytes differ from V2", i)
		}
	}
	t.Logf("compared %d scene cards with V2", len(samples))
}

func TestSceneV2ReportAndJSON(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_SCENE_V2_ALIGNMENT")
	if fixture == "" {
		t.Skip("provide V2 scene report and JSON references")
	}
	var samples []struct {
		Path, Report string
		Document     any
	}
	if err := readJSON(fixture, &samples); err != nil || len(samples) == 0 {
		t.Fatalf("V2 references: %v", err)
	}
	for _, sample := range samples {
		t.Run(filepath.Base(sample.Path), func(t *testing.T) {
			a := &App{}
			view, err := a.SceneAnalyze(sample.Path)
			if err != nil {
				t.Fatal(err)
			}
			target := filepath.Join(t.TempDir(), "output.koi_scene.json")
			if err := a.SceneExport(view.ID, target); err != nil {
				t.Fatal(err)
			}
			var got any
			if err := readJSON(target, &got); err != nil {
				t.Fatal(err)
			}
			var differences []string
			sceneJSONDifferences("scene", got, sample.Document, &differences)
			for _, difference := range differences {
				t.Error(difference)
			}
			wantReport := strings.Split(sample.Report, "\n")
			gotReport := strings.Split(view.Report, "\n")
			for i := 0; i < max(len(wantReport), len(gotReport)); i++ {
				if i >= len(wantReport) || i >= len(gotReport) {
					t.Errorf("report line count = %d, V2 = %d", len(gotReport), len(wantReport))
					break
				}
				if wantReport[i] != gotReport[i] {
					t.Errorf("report line %d = %q, V2 = %q", i+1, gotReport[i], wantReport[i])
					break
				}
			}
		})
	}
}

func sceneJSONDifferences(path string, got, want any, differences *[]string) {
	if len(*differences) >= 8 || reflect.DeepEqual(got, want) {
		return
	}
	switch w := want.(type) {
	case map[string]any:
		if g, ok := got.(map[string]any); ok {
			for key := range g {
				if _, ok := w[key]; !ok {
					*differences = append(*differences, path+"."+key+" unexpected")
				}
			}
			for key, value := range w {
				next, ok := g[key]
				if ok {
					sceneJSONDifferences(path+"."+key, next, value, differences)
				} else {
					*differences = append(*differences, path+"."+key+" missing")
				}
			}
			return
		}
	case []any:
		if g, ok := got.([]any); ok && len(g) == len(w) {
			for i := range w {
				sceneJSONDifferences(fmt.Sprintf("%s[%d]", path, i), g[i], w[i], differences)
			}
			return
		}
	}
	format := func(value any) string {
		raw, _ := json.Marshal(value)
		runes := []rune(string(raw))
		return string(runes[:min(180, len(runes))])
	}
	*differences = append(*differences, fmt.Sprintf("%s = %s, V2 = %s", path, format(got), format(want)))
}
