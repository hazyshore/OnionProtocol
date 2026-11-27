package desktop

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
)

func compareEditorReport(got, want any, path string) string {
	if reflect.DeepEqual(got, want) {
		return ""
	}
	switch expected := want.(type) {
	case map[string]any:
		if actual, ok := got.(map[string]any); ok {
			keys := make([]string, 0, len(expected))
			for key := range expected {
				keys = append(keys, key)
			}
			slices.Sort(keys)
			for _, key := range keys {
				if diff := compareEditorReport(actual[key], expected[key], path+"."+key); diff != "" {
					return diff
				}
			}
			if len(actual) != len(expected) {
				return fmt.Sprintf("%s map keys V3 %d V2 %d", path, len(actual), len(expected))
			}
			return ""
		}
	case []any:
		if actual, ok := got.([]any); ok {
			for i := 0; i < min(len(actual), len(expected)); i++ {
				if diff := compareEditorReport(actual[i], expected[i], fmt.Sprintf("%s[%d]", path, i)); diff != "" {
					return diff
				}
			}
			if len(actual) != len(expected) {
				return fmt.Sprintf("%s array length V3 %d V2 %d", path, len(actual), len(expected))
			}
			return ""
		}
	}
	return fmt.Sprintf("%s V3 %.150v V2 %.150v", path, got, want)
}

func TestEditorReportsAgainstV2(t *testing.T) {
	path := os.Getenv("ONION_TEST_EDITOR_PARITY")
	if path == "" {
		t.Skip("set ONION_TEST_EDITOR_PARITY to V2-generated reports")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var samples []struct {
		Path       string
		Inspection map[string]any
		Detail     struct {
			Chunks, Head int
			Hair         []int
			Coordinates  []editorDetailCoordinate
		}
		Shape []float64
		KKEx  map[string]any
	}
	if err = json.Unmarshal(data, &samples); err != nil {
		t.Fatal(err)
	}
	for _, sample := range samples {
		card, err := readEditorCard(sample.Path)
		if err != nil {
			t.Fatal(err)
		}
		name := filepath.Base(sample.Path)
		output, err := card.inspection()
		if err != nil {
			t.Fatal(err)
		}
		var detail map[string]any
		if err = json.Unmarshal(output, &detail); err != nil {
			t.Fatal(err)
		}
		for _, key := range []string{"product_no", "header", "version", "face_image_size", "png_size", "edit_summary", "block_overview", "blocks"} {
			if diff := compareEditorReport(detail[key], sample.Inspection[key], key); diff != "" {
				t.Errorf("%s %s", name, diff)
			}
		}
		d := card.detailValues()
		if d.Chunks != sample.Detail.Chunks || d.Head != sample.Detail.Head || !slices.Equal(d.Hair, sample.Detail.Hair) || len(d.Coordinates) != len(sample.Detail.Coordinates) {
			t.Errorf("%s detail: V3 head/chunks/hair/sets %d/%d/%v/%d, V2 %d/%d/%v/%d", name, d.Head, d.Chunks, d.Hair, len(d.Coordinates),
				sample.Detail.Head, sample.Detail.Chunks, sample.Detail.Hair, len(sample.Detail.Coordinates))
		}
		for i := 0; i < min(len(d.Coordinates), len(sample.Detail.Coordinates)); i++ {
			current, want := d.Coordinates[i], sample.Detail.Coordinates[i]
			if !slices.Equal(current.Clothes, want.Clothes) || !slices.Equal(current.Sub, want.Sub) || !slices.Equal(current.Accessories, want.Accessories) {
				t.Errorf("%s Coordinate[%d] V3 %+v V2 %+v", name, i, current, want)
			}
		}
		if len(sample.Shape) > 0 {
			shape := d.Face.at("shapeValueFace")
			values := []float64{}
			if shape != nil {
				for _, item := range shape.items {
					if n, ok := editorFaceFloat(item); ok {
						values = append(values, n)
					}
				}
			}
			if !slices.Equal(values, sample.Shape) {
				t.Errorf("%s face shape count V3 %d V2 %d", name, len(values), len(sample.Shape))
			}
		}
		raw, err := card.kkexJSON()
		if err != nil {
			t.Fatal(err)
		}
		var report map[string]any
		if err = json.Unmarshal(raw, &report); err != nil {
			t.Fatal(err)
		}
		for _, item := range report["plugins"].([]any) {
			plugin := item.(map[string]any)
			for key := range plugin {
				if key != "name" && key != "version" && key != "keys" {
					delete(plugin, key)
				}
			}
		}
		for _, key := range []string{"version", "raw_size", "plugin_count", "plugins", "textures", "ksox_textures", "embedded_images"} {
			if diff := compareEditorReport(report[key], sample.KKEx[key], key); diff != "" {
				t.Errorf("%s %s", name, diff)
			}
		}
	}
	t.Logf("Compared reports on %d V2 cards", len(samples))
}

func TestEditorBatchOptionsPreserveFoldersAndCSV(t *testing.T) {
	root := t.TempDir()
	sources := filepath.Join(root, "sources")
	kk := filepath.Join(sources, "KK", "角色.png")
	kks := filepath.Join(sources, "KKS", "角色.png")
	for _, source := range []string{kk, kks} {
		if err := os.MkdirAll(filepath.Dir(source), 0o700); err != nil {
			t.Fatal(err)
		}
		makeEditorFixture(t, source)
	}
	app := &App{}
	old, err := readEditorCard(kks)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = app.EditorConvert(kks, old.token, "kks"); err != nil {
		t.Fatal(err)
	}
	beforeKK, err := os.ReadFile(kk)
	if err != nil {
		t.Fatal(err)
	}
	beforeKKS, err := os.ReadFile(kks)
	if err != nil {
		t.Fatal(err)
	}
	preview, err := app.EditorBatchPreview([]string{kk, kks}, "kks")
	if err != nil || preview.Convert != 1 || preview.Copy != 1 {
		t.Fatalf("setup = %+v, %v", preview, err)
	}
	result, err := app.EditorBatchConvertWithOptions([]string{kk, kks}, EditorBatchOptions{Folder: root, Game: "kks", TaskName: preview.TaskName, PreserveStructure: true})
	if err != nil || result.Converted != 1 || result.Skipped != 1 || len(result.Failed) != 0 {
		t.Fatalf("batch = %+v, %v", result, err)
	}
	if _, err = os.Stat(filepath.Join(result.Output, "KK", "角色.png")); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(filepath.Join(result.Output, "KKS", "角色.png")); !os.IsNotExist(err) {
		t.Fatal("the already-target card should be skipped")
	}
	record, err := os.ReadFile(result.Record)
	if err != nil || !strings.HasPrefix(string(record), "\ufeffsource_path,source_game,target_game,action,output_path,status,error\r\n") ||
		!strings.Contains(string(record), ",skip,,skipped,") {
		t.Fatalf("conversion_record.csv = %q, %v", record, err)
	}
	for _, test := range []struct {
		Path string
		Want []byte
	}{{kk, beforeKK}, {kks, beforeKKS}} {
		if got, err := os.ReadFile(test.Path); err != nil || !slices.Equal(got, test.Want) {
			t.Fatalf("source changed: %s", err)
		}
	}
}
