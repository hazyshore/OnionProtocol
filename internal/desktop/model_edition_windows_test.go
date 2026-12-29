package desktop

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"unsafe"

	"golang.org/x/sys/windows"
)

func TestPreviewInstallationPrefersSourceAndKeepsPreferences(t *testing.T) {
	paths := map[string]string{}
	a := &App{repository: &modRepository{prefs: modPreferences{Paths: paths}}}
	root := func(game string) string {
		dir := t.TempDir()
		for _, sub := range []string{"UserData", "abdata", "mods", "BepInEx"} {
			if err := os.Mkdir(filepath.Join(dir, sub), 0700); err != nil {
				t.Fatal(err)
			}
		}
		if err := os.WriteFile(filepath.Join(dir, settingsGameExecutables[game][0]), nil, 0600); err != nil {
			t.Fatal(err)
		}
		return dir
	}
	kk, kks := root("kk"), root("kks")
	for _, tc := range []struct{ source, kk, kks, want string }{
		{"kk", kk, kks, "kk"}, {"kks", kk, kks, "kks"},
		{"kk", "", kks, "kks"}, {"kks", kk, "", "kk"},
		{"kk", filepath.Join(t.TempDir(), "gone"), kks, "kks"},
		{"kks", kk, t.TempDir(), "kk"},
		{"kk", "", "", ""}, {"kks", kks, kk, ""}, {"other", kk, kks, ""},
	} {
		paths["kk_root"], paths["kks_root"] = tc.kk, tc.kks
		got, dir, err := a.previewInstallation(tc.source)
		if tc.want == "" {
			if err == nil || got != "" || dir != "" {
				t.Fatalf("invalid roots accepted: %+v", tc)
			}
		} else if err != nil || got != tc.want || dir != paths[tc.want+"_root"] {
			t.Fatalf("%+v: %q %q %v", tc, got, dir, err)
		}
		if paths["kk_root"] != tc.kk || paths["kks_root"] != tc.kks {
			t.Fatal("preview rewrote paths")
		}
	}
}

func TestPreviewStockHeadKeepsMissingSlot(t *testing.T) {
	face := modelFields{"headId": 812, "shapeValueFace": []any{.5}}
	head := modelFields{"role": "head", "categoryNo": 100, "index": 0, "slot": 812, "guid": "custom", "missingZipmod": true, "fields": face}
	input := modelFields{"face": face, "pieces": []modelFields{head}}
	v, id := previewStockHead(input)
	if id != "custom" || v["pieces"].([]modelFields)[0]["slot"] != 0 || v["face"].(modelFields)["headId"] != 0 {
		t.Fatal(v)
	}
	if head["slot"] != 812 || face["headId"] != 812 || !materialSlotIndex(input)["4/0"].Missing {
		t.Fatal("lost source identity")
	}
	head["guid"] = "deathweasel.nohead"
	if _, id := previewStockHead(input); id != "" {
		t.Fatal("replaced intentionally hidden head")
	}
	head["guid"] = "custom"
	delete(head, "missingZipmod")
	if _, id := previewStockHead(input); id != "" {
		t.Fatal("replaced available head")
	}
}

func TestUnityEditionViewRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "source.png")
	original, _ := makeEditorFixture(t, path)
	if kind, err := new(App).ModelDropKind(path); err != nil || kind != "character" {
		t.Fatal(kind, err)
	}
	for _, target := range []string{"kks", "kk"} {
		source, err := readEditorCard(path)
		if err != nil {
			t.Fatal(err)
		}
		before := bytes.Clone(source.block("KKEx").raw)
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if target == "kks" && !bytes.Equal(raw, original) {
			t.Fatal("changed fixture")
		}
		in := unityInputs{path: path, token: source.token, info: ModelInfo{Game: target, SourceGame: source.game}}
		if _, err := source.convert(target); err != nil {
			t.Fatal(err)
		}
		expected, err := source.build(nil)
		if err != nil {
			t.Fatal(err)
		}
		view := unityEditionView{session: rand.Text()}
		defer view.close()
		in.editionView = &view
		stage := t.TempDir()
		if err := in.writeExtensions(stage); err != nil {
			t.Fatal(err)
		}
		entries, err := os.ReadDir(stage)
		if err != nil || len(entries) != 1 || entries[0].Name() != "extensions.json" {
			t.Fatal("unexpected staged card", entries, err)
		}
		n := len(expected) + editionHeaderBytes
		addr, err := windows.MapViewOfFile(view.handle, windows.FILE_MAP_READ, 0, 0, uintptr(n))
		if err != nil {
			t.Fatal(err)
		}
		data := bytes.Clone(unsafe.Slice((*byte)(unsafe.Pointer(addr)), n))
		if err = windows.UnmapViewOfFile(addr); err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256(expected)
		if int(binary.LittleEndian.Uint32(data)) != len(expected) || string(data[4:68]) != in.token || string(data[68:editionHeaderBytes]) != hex.EncodeToString(sum[:]) || !bytes.Equal(data[editionHeaderBytes:], expected) {
			t.Fatal("conversion differs from editor output")
		}
		result, err := parseEditorCard(data[editionHeaderBytes:])
		if err != nil || result.game != target || !bytes.Equal(result.block("KKEx").raw, before) {
			t.Fatal(target, err)
		}
		if after, err := os.ReadFile(path); err != nil || !bytes.Equal(after, raw) {
			t.Fatal("source overwritten")
		}
		view.close()
		name, _ := windows.UTF16PtrFromString("Local\\OnionPreview-" + view.session + "-card")
		h, err := windows.CreateFileMapping(windows.InvalidHandle, nil, windows.PAGE_READWRITE, 0, 128, name)
		if h != 0 {
			windows.CloseHandle(h)
		}
		if err != nil {
			t.Fatal("mapping survived close", err)
		}
		if err := os.WriteFile(path, expected, 0600); err != nil {
			t.Fatal(err)
		}
		if err := in.writeExtensions(stage); err == nil || view.handle != 0 {
			t.Fatal("accepted changed source")
		}
	}
}

func TestUnityEditionViewRejectsInvalidSession(t *testing.T) {
	path := filepath.Join(t.TempDir(), "card.png")
	makeEditorFixture(t, path)
	source, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	v := unityEditionView{session: rand.Text()}
	defer v.close()
	if err := v.publish(source, "kk"); err == nil || v.handle != 0 {
		t.Fatal("unexpected same-edition projection")
	}
	source.truncated = true
	if err := v.publish(source, "kks"); err == nil || v.handle != 0 {
		t.Fatal("unexpected conversion of truncated card")
	}
	if _, err := new(App).ModelDropKind(filepath.Dir(path)); err == nil {
		t.Fatal("accepted directory")
	}
	if _, err := new(App).ModelDropKind(path + "x"); err == nil {
		t.Fatal("accepted missing file")
	}
}

// Opt-in with a real source card and a compatible costume. Hide the
// source installation only in this App, without editing user preferences.
func TestLocalCrossEditionPreview(t *testing.T) {
	path := os.Getenv("ONION_TEST_CROSS_CARD")
	suit := os.Getenv("ONION_TEST_CROSS_COORDINATE")
	if path == "" || suit == "" {
		t.Skip("requires local cards and the other game's resources")
	}
	original, err := readEditorCard(path)
	if err != nil {
		t.Fatal(err)
	}
	target := "kks"
	if original.game == "kks" {
		target = "kk"
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		t.Fatal(err)
	}
	home := filepath.Join(cache, "OnionProtocol")
	repo := newModRepository(filepath.Join(home, "V3"), filepath.Join(home, "cache"), legacyModConfig(home))
	for _, sub := range []string{"root", "mods", "coordinate", "bepinex", "female", "male"} {
		repo.prefs.Paths[original.game+"_"+sub] = ""
	}
	app := &App{repository: repo}
	app.model.session.helperDir = os.Getenv("ONION_TEST_CHARACTER_CORE")
	defer app.ModelStop()
	check := func(info ModelInfo, trial bool) {
		t.Helper()
		if info.Game != target || info.SourceGame != original.game || info.Outfit != 0 || info.Outfits < 1 || info.Outfits != len(info.OutfitNames) || (info.TrialName != "") != trial {
			t.Fatalf("incorrect preview edition or outfit: %q -> %q, %d / %d", info.SourceGame, info.Game, info.Outfit, info.Outfits)
		}
		if app.model.unityToken != original.token || (app.model.sourceToken == "") != trial || !sameModPath(app.model.root, repo.configuredPath(target+"_root")) {
			t.Fatal("incorrect source identity, trial permissions or resource root")
		}
		if expected := modelOutfitNames(original, info.Outfits); !slices.Equal(expected, info.OutfitNames) {
			t.Fatal("lost source outfits")
		}
		in, err := app.unityInputs(info.ID, target)
		if err != nil {
			t.Fatal(err)
		}
		view := unityEditionView{session: rand.Text()}
		defer view.close()
		in.editionView = &view
		if err := in.writeExtensions(t.TempDir()); err != nil || view.handle == 0 {
			t.Fatalf("in-memory conversion failed: %v", err)
		}
	}
	base, err := app.ModelOpen(path, 0)
	if err != nil {
		t.Fatal(err)
	}
	check(base, false)
	active, err := app.ModelTryOn(path, 0, base.Shoes, suit)
	if err != nil {
		t.Fatal(err)
	}
	check(active, true)
	if _, err := app.ModelTryOn(path, 0, base.Shoes, path); err == nil || app.model.id != active.ID {
		t.Fatal("invalid try-on replaced active preview")
	}
	restored, err := app.ModelOpenWithShoes(path, 0, base.Shoes)
	if err != nil {
		t.Fatal(err)
	}
	check(restored, false)
	if restored.ID == base.ID || restored.ID == active.ID {
		t.Fatal("session reused access ID")
	}
	if _, err := editorLoadVersion(path, original.token); err != nil {
		t.Fatal(err)
	}
}
