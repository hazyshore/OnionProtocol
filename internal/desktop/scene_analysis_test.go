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
		got, err := inspectSceneTimeline(ctx, payload, 0)
		if err != nil || got.Classification != test.classification || got.Present != test.present || got.DurationKnown != test.duration {
			t.Errorf("%s: timeline = %+v, err %v", test.classification, got, err)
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
