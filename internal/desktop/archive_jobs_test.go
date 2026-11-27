package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"image/color"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func testSevenZipPath() string {
	for _, name := range []string{"../../dist/onionprotocol-v3-native/tools/7zip/7z.exe", "../../third_party/7zip/7z.exe"} {
		path, err := filepath.Abs(name)
		if err == nil {
			if info, err := os.Stat(path); err == nil && !info.IsDir() {
				return path
			}
		}
	}
	return ""
}

func TestArchiveJobsRoundTrip(t *testing.T) {
	binary := testSevenZipPath()
	if binary == "" {
		t.Skip("7-Zip is not available")
	}
	for _, fixture := range []struct {
		name   string
		media  bool
		onion  bool
		layers int
	}{
		{"legacy password", true, false, 1},
		{"legacy layers", true, false, 3},
		{"Onion image and password", true, true, 1},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			tmp := t.TempDir()
			source, media := filepath.Join(tmp, "原始资料"), filepath.Join(tmp, "素材")
			for _, dir := range []string{source, media} {
				if err := os.Mkdir(dir, 0o700); err != nil {
					t.Fatal(err)
				}
			}
			body := make([]byte, 74000)
			if _, err := rand.Read(body); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(source, "验证.bin"), body, 0o600); err != nil {
				t.Fatal(err)
			}
			cover := filepath.Join(media, "样本.png")
			if err := os.WriteFile(cover, makeEditorPNG(t, 12, 12, color.RGBA{80, 90, 100, 255}), 0o600); err != nil {
				t.Fatal(err)
			}
			app := &App{archive: archiveState{file: filepath.Join(tmp, "settings.json"), tool: binary}}
			settings := ArchiveSettings{Pack: filepath.Join(tmp, "打包结果"), Unpack: filepath.Join(tmp, "解包结果")}
			if fixture.media {
				settings.Media = media
			}
			if _, err := app.ArchiveSaveSettings(settings); err != nil {
				t.Fatal(err)
			}
			pack := ArchiveRequest{Mode: "pack", Paths: []string{source}, Image: cover, Pack: ArchivePackOptions{
				Password: "fixture-test", Onion: fixture.onion, KeyMode: "image+password", Layers: fixture.layers,
				Volume: "32K", Level: 0, Threads: 1,
			}}
			packed, err := app.ArchiveExecute(pack)
			if err != nil || packed.Completed != 1 {
				t.Fatalf("pack output = %+v, err %v", packed, err)
			}
			packedFiles, _ := os.ReadDir(packed.Items[0].Output)
			if len(packedFiles) < 2 {
				t.Fatal("pack did not split the archive")
			}
			unpack := ArchiveRequest{Mode: "unpack", Paths: []string{packed.Items[0].Output}, Image: cover,
				Unpack: ArchiveUnpackOptions{Passwords: []string{"wrong", "fixture-test"}}}
			result, err := app.ArchiveExecute(unpack)
			if err != nil || result.Completed != 1 {
				t.Fatalf("unpack output = %+v, err %v", result, err)
			}
			matched := false
			err = filepath.WalkDir(result.Items[0].Output, func(path string, entry fs.DirEntry, err error) error {
				if err != nil || entry.IsDir() || entry.Name() != "验证.bin" {
					return err
				}
				data, err := os.ReadFile(path)
				matched = err == nil && bytes.Equal(body, data)
				return err
			})
			if err != nil || !matched {
				t.Fatalf("files did not survive the round trip: %v", err)
			}
			if strings.Contains(app.RuntimeLogRead(0).Text, "fixture-test") {
				t.Fatal("archive job wrote the archive password to the log")
			}
		})
	}
}

func TestArchiveV2OnionInterop(t *testing.T) {
	source := os.Getenv("ONION_TEST_V2_ARCHIVE_DIR")
	if source == "" {
		t.Skip("V2 Onion fixture is not configured")
	}
	ctx := context.Background()
	work := t.TempDir()
	cover := filepath.Join(source, "cover.png")
	payload := filepath.Join(source, "payload.zip")
	legacy := filepath.Join(source, "v2.png")
	f, ok, err := readArchiveOnion(legacy)
	if err != nil || !ok {
		t.Fatalf("cannot read V2 footer: %v", err)
	}
	const password = "fixture only"
	if _, err := openArchiveOnion(ctx, legacy, work, work, f, "wrong", cover); err == nil {
		t.Fatal("wrong Onion password succeeded")
	}
	if _, err := os.Stat(filepath.Join(work, "payload.zip")); !os.IsNotExist(err) {
		t.Fatal("unauthenticated decryption published a file")
	}
	decoded, err := openArchiveOnion(ctx, legacy, work, work, f, password, cover)
	if err != nil {
		t.Fatal(err)
	}
	ref, _ := os.ReadFile(payload)
	got, err := os.ReadFile(decoded)
	if err != nil || !bytes.Equal(ref, got) {
		t.Fatalf("legacy payload differs: %v", err)
	}
	if binary := testSevenZipPath(); binary != "" {
		app := &App{archive: archiveState{file: filepath.Join(work, "settings.json"), tool: binary}}
		if _, err := app.ArchiveSaveSettings(ArchiveSettings{Unpack: filepath.Join(work, "unpack")}); err != nil {
			t.Fatal(err)
		}
		plain, err := app.ArchiveExecute(ArchiveRequest{Mode: "unpack", Paths: []string{payload}})
		if err != nil || plain.Completed != 1 {
			t.Fatalf("ordinary ZIP could not be extracted: %+v, %v", plain, err)
		}
		text, err := os.ReadFile(filepath.Join(plain.Items[0].Output, "cat", "review.txt"))
		if err != nil || string(text) != "普通的 ZIP 测试文件。" {
			t.Fatalf("ordinary ZIP contents differ: %v", err)
		}
		failed, err := app.ArchiveExecute(ArchiveRequest{Mode: "unpack", Paths: []string{legacy}, Image: cover, Unpack: ArchiveUnpackOptions{Passwords: []string{"wrong"}, DeleteSource: true}})
		if err != nil || failed.Completed != 0 || len(failed.Items) != 1 || failed.Items[0].Error == "" {
			t.Fatalf("wrong password did not produce a failed item: %+v, %v", failed, err)
		}
		if _, err := os.Stat(legacy); err != nil {
			t.Fatal("failed archive task removed the input")
		}
	}
	destination := filepath.Join(source, "v3.png")
	if err := sealArchiveOnion(ctx, payload, cover, destination, work, onionFooter{Mode: "image+password", Package: "interop-v3", Part: 1, Count: 1}, password, cover); err != nil {
		t.Fatal(err)
	}
}

func TestArchiveAgainstV2Workers(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_V2_ARCHIVE_WORKERS")
	if fixture == "" {
		t.Skip("V2 archive workers fixture is not configured")
	}
	var expected map[string][]string
	raw, err := os.ReadFile(filepath.Join(fixture, "expected.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(raw, &expected); err != nil {
		t.Fatal(err)
	}
	tool := testSevenZipPath()
	if tool == "" {
		t.Fatal("7-Zip is required with the V2 archive-worker fixtures")
	}
	root := t.TempDir()
	pack := filepath.Join(root, "pack")
	media := filepath.Join(fixture, "media")
	app := &App{archive: archiveState{file: filepath.Join(root, "archive.json"), tool: tool}}
	settings := ArchiveSettings{Pack: pack, Media: media}
	setOutput := func(dir string) {
		t.Helper()
		settings.Unpack = dir
		if _, err := app.ArchiveSaveSettings(settings); err != nil {
			t.Fatal(err)
		}
	}
	compare := func(label, output, reference string) {
		t.Helper()
		var files []string
		err := filepath.WalkDir(output, func(path string, entry fs.DirEntry, err error) error {
			if err != nil || entry.IsDir() {
				return err
			}
			relative, err := filepath.Rel(output, path)
			if err != nil {
				return err
			}
			files = append(files, filepath.ToSlash(relative))
			if reference != "" {
				v2, err := os.ReadFile(filepath.Join(reference, relative))
				if err != nil {
					return err
				}
				v3, err := os.ReadFile(path)
				if err != nil || !bytes.Equal(v2, v3) {
					t.Errorf("V2 and V3 contents differ for %s: %v", relative, err)
				}
			}
			return nil
		})
		slices.Sort(files)
		if err != nil || !slices.Equal(files, expected[label]) {
			t.Fatalf("%s V3 paths %v, V2 paths %v: %v", label, files, expected[label], err)
		}
	}
	setOutput(filepath.Join(root, "ordinary"))
	packed, err := app.ArchiveExecute(ArchiveRequest{Mode: "pack", Paths: []string{filepath.Join(fixture, "源文件夹")},
		Pack: ArchivePackOptions{Password: "fixture only", Layers: 1, Level: 0, Threads: 1, Volume: "32K", PlainCopy: true}})
	if err != nil || packed.Status != "success" {
		t.Fatalf("pack status: %+v, %v", packed, err)
	}
	compare("pack", pack, "")
	for _, name := range expected["pack"] {
		if err := archiveCopyNew(context.Background(), filepath.Join(pack, name), filepath.Join(fixture, "packed-v3", name)); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.MkdirAll(settings.Unpack, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(settings.Unpack, "顶层.txt"), []byte("既有文件"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, example := range []struct{ label, input, reference string }{
		{"ordinary", filepath.Join(fixture, "普通压缩包.zip"), "unpacked-v2"},
		{"split", filepath.Join(fixture, "plain-split", "资料.7z.002"), "split-v2"},
		{"media", filepath.Join(fixture, "packed-v2", "源文件夹_part2.png"), "media-v2"},
		{"media", filepath.Join(pack, "源文件夹_part2.png"), "media-v2"},
	} {
		setOutput(filepath.Join(root, example.label+filepath.Base(filepath.Dir(example.input))))
		if example.label == "ordinary" {
			setOutput(filepath.Join(root, "ordinary"))
		}
		result, err := app.ArchiveExecute(ArchiveRequest{Mode: "unpack", Paths: []string{example.input},
			Unpack: ArchiveUnpackOptions{Passwords: []string{"fixture only"}}})
		if err != nil || result.Status != "success" || result.Completed != 1 {
			t.Fatalf("%s status: %+v, %v", example.label, result, err)
		}
		compare(example.label, settings.Unpack, filepath.Join(fixture, example.reference))
	}
}

func TestArchiveNestedFilesAndRelativeQueue(t *testing.T) {
	tool := testSevenZipPath()
	if tool == "" {
		t.Skip("7-Zip is not available")
	}
	root := t.TempDir()
	makeZIP := func(members map[string][]byte) []byte {
		t.Helper()
		var data bytes.Buffer
		writer := zip.NewWriter(&data)
		for name, contents := range members {
			entry, err := writer.Create(name)
			if err != nil {
				t.Fatal(err)
			}
			if _, err = entry.Write(contents); err != nil {
				t.Fatal(err)
			}
		}
		if err := writer.Close(); err != nil {
			t.Fatal(err)
		}
		return data.Bytes()
	}
	card := append(makeEditorPNG(t, 12, 12, color.RGBA{80, 90, 100, 255}), []byte("【KoiKatuChara】fixture")...)
	mod := makeZIP(map[string][]byte{"manifest.xml": []byte("<manifest><guid>local.test</guid><name>Fixture</name></manifest>")})
	outer := makeZIP(map[string][]byte{
		"资料/无扩展名":   makeZIP(map[string][]byte{"验证.txt": []byte("inner")}),
		"资料/角色.png": card,
		"资料/模组.zip": mod,
	})
	source := filepath.Join(root, "拖入文件夹", "一级", "二级", "外层.zip")
	if err := os.MkdirAll(filepath.Dir(source), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(source, outer, 0o600); err != nil {
		t.Fatal(err)
	}
	items, err := archivePreviewEntries("unpack", []string{filepath.Join(root, "拖入文件夹")})
	if err != nil || len(items) != 1 {
		t.Fatalf("scan: %+v, %v", items, err)
	}
	app := &App{archive: archiveState{file: filepath.Join(root, "archive.json"), tool: tool}}
	output := filepath.Join(root, "output")
	if _, err := app.ArchiveSaveSettings(ArchiveSettings{Unpack: output}); err != nil {
		t.Fatal(err)
	}
	result, err := app.ArchiveExecute(ArchiveRequest{Mode: "unpack", Paths: []string{items[0].Path},
		RelativeParents: map[string]string{items[0].Path: items[0].Relative}, Unpack: ArchiveUnpackOptions{Preserve: true}})
	if err != nil || result.Status != "success" {
		t.Fatalf("unpack: %+v, %v", result, err)
	}
	content := filepath.Join(output, "一级", "二级", "资料")
	for name, expected := range map[string][]byte{"验证.txt": []byte("inner"), "角色.png": card, "模组.zip": mod} {
		data, err := os.ReadFile(filepath.Join(content, name))
		if err != nil || !bytes.Equal(data, expected) {
			t.Errorf("output %s did not survive: %v", name, err)
		}
	}
	if _, err := os.Stat(filepath.Join(content, "无扩展名")); !os.IsNotExist(err) {
		t.Fatalf("extracted inner archive was retained: %v", err)
	}
}

func TestArchivePreferencesImportAndProtectedSave(t *testing.T) {
	root := t.TempDir()
	legacy := filepath.Join(root, "config.json")
	const original = `{"passwords":["fixture only"],"delete_source":true,"keep_temp":true,"pack_key_mode":"图片+密码","pack_level":"3 - 快速压缩","pack_solid_block":"非固实","pack_thread_count":"12","clear_unpack_queue_done":true}`
	if err := os.WriteFile(legacy, []byte(original), 0o600); err != nil {
		t.Fatal(err)
	}
	app := &App{archive: archiveState{file: filepath.Join(root, "archive.json"), legacy: []string{legacy}}}
	prefs, err := app.ArchiveGetPreferences()
	if err != nil || !prefs.Unpack.Preserve || !prefs.Unpack.KeepTemp || prefs.Unpack.DeleteSource || !prefs.ClearQueue ||
		!slices.Equal(prefs.Unpack.Passwords, []string{"fixture only"}) || prefs.Pack.KeyMode != "image+password" ||
		prefs.Pack.Level != 3 || prefs.Pack.Threads != 12 || prefs.Pack.Solid != "non_solid" {
		t.Fatalf("import: %+v, %v", prefs, err)
	}
	prefs.Unpack.DeleteSource = true
	prefs.Unpack.Passwords = []string{"replacement secret"}
	if err := app.ArchiveSavePreferences(prefs); err != nil {
		t.Fatal(err)
	}
	if err := app.ArchiveSavePreferences(prefs); err != nil {
		t.Fatal(err)
	}
	loaded, err := app.ArchiveGetPreferences()
	if err != nil || loaded.Unpack.DeleteSource || !slices.Equal(loaded.Unpack.Passwords, prefs.Unpack.Passwords) {
		t.Fatalf("reload: %+v, %v", loaded, err)
	}
	protected, err := os.ReadFile(app.archive.preferencePath())
	if err != nil || bytes.Contains(protected, []byte("replacement secret")) {
		t.Fatalf("saved password was not protected: %v", err)
	}
	legacyBytes, err := os.ReadFile(legacy)
	if err != nil || string(legacyBytes) != original {
		t.Fatalf("V2 settings file changed: %v", err)
	}
}
