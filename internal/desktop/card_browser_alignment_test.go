package desktop

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"syscall"
	"testing"
	"time"
	"unsafe"
)

func TestCardBrowserObservesExternalFolderChanges(t *testing.T) {
	app, root, _, _ := newBrowserTransferTestApp(t)
	l := app.library
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	l.watchBrowser(ctx)
	defer l.stopBrowserWatches()
	initial := l.status().Revision
	await := func(condition func() bool) {
		t.Helper()
		deadline := time.Now().Add(10 * time.Second)
		for time.Now().Before(deadline) {
			if condition() {
				return
			}
			time.Sleep(25 * time.Millisecond)
		}
		t.Fatalf("folder watcher did not publish the expected index: %+v", l.status())
	}
	await(func() bool { state := l.status(); return state.Revision > initial && !state.Running })
	sub := filepath.Join(root, "新增")
	if err := os.Mkdir(sub, 0o700); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, sub)("卡片.png", "KoiKatuChara")
	await(func() bool { return l.browse("", "all", "name", 1).Total == 1 })
	if err := os.Rename(sub, filepath.Join(root, "外部移动")); err != nil {
		t.Fatal(err)
	}
	await(func() bool {
		found := l.browse("", "all", "name", 1)
		return found.Total == 1 && found.Cards[0].File == "外部移动/卡片.png"
	})
	if err := os.Remove(filepath.Join(root, "外部移动", "卡片.png")); err != nil {
		t.Fatal(err)
	}
	await(func() bool { return !l.status().Running && l.browse("", "all", "name", 1).Total == 0 })
}

func TestCardBrowserRestoresAndMovesV2FolderMarks(t *testing.T) {
	app, root, target, key := newBrowserTransferTestApp(t)
	app.library.configureScan("", 2)
	_, store := app.library.browserCardSnapshot()
	file := browserFolderMarksPath(store, root)
	pathKey := cardBrowserPathKey(target)
	legacy := filepath.Join(root, ".onion_resource_cache", "resource_tags.json")
	if err := replaceJSON(legacy, map[string]any{
		"folder_marks": map[string]CardBrowserFolderMark{
			pathKey: {Path: target, Favorite: true, TextColor: "#ff0999"},
		},
		"tags_by_path": map[string][]string{"shared": {"V2"}},
	}); err != nil {
		t.Fatal(err)
	}
	if got := app.CardBrowserFolders().Marks[pathKey]; !got.Favorite || got.TextColor != "#ff0999" {
		t.Fatalf("V2 mark: %+v", got)
	}
	if err := app.RememberCardBrowserFolder(key); err != nil {
		t.Fatal(err)
	}
	if err := app.SetCardBrowserFolderMark(key, "background", "#007700"); err != nil {
		t.Fatal(err)
	}
	if sameModPath(legacy, file) {
		t.Fatal("editing favorites wrote back to the old cache")
	}
	newPath, err := app.EditCardBrowserFolder(key, "已移动", false)
	if err != nil {
		t.Fatal(err)
	}
	prefs := app.CardBrowserFolders()
	if match := prefs.Marks[cardBrowserPathKey(newPath)]; !match.Favorite || match.Background != "#007700" || prefs.Marks[pathKey].Path != "" {
		t.Fatalf("marks did not follow renamed folder: %+v", prefs)
	}
	if !slices.Equal(prefs.Recent, []string{newPath}) {
		t.Fatalf("recent position did not follow renamed folder: %v", prefs.Recent)
	}
	var content map[string]json.RawMessage
	if err := readJSON(file, &content); err != nil || string(content["tags_by_path"]) != `{"shared":["V2"]}` {
		t.Fatalf("V2 tag data changed: %s %v", content["tags_by_path"], err)
	}
}

func TestCardBrowserV2RenameRules(t *testing.T) {
	source := filepath.Join(t.TempDir(), "My old Card.PNG")
	examples := []struct {
		options CardBrowserRenameOptions
		want    string
	}{
		{CardBrowserRenameOptions{Mode: "template", Template: "{{Card}}_{stem}_{number}_{n:04d}", Start: 2, Step: 3, Pad: 3}, "{Card}_My old Card_005_0005.PNG"},
		{CardBrowserRenameOptions{Mode: "replace", Find: "old", Replace: "new"}, "My new Card.PNG"},
		{CardBrowserRenameOptions{Mode: "affix", Prefix: "A-", Suffix: "-B"}, "A-My old Card-B.PNG"},
		{CardBrowserRenameOptions{Mode: "case", Case: "upper"}, "MY OLD CARD.PNG"},
		{CardBrowserRenameOptions{Mode: "case", Case: "title"}, "My Old Card.PNG"},
	}
	for _, sample := range examples {
		got, err := sample.options.filename(source, 1)
		if err != nil || got != sample.want {
			t.Fatalf("%s: %s, %v, wanted %s", sample.options.Mode, got, err, sample.want)
		}
	}
	target := filepath.Join(filepath.Dir(source), "My new Card.PNG")
	if err := os.WriteFile(target, []byte("existing"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := browserBatchRenameTarget(source, 0, examples[1].options, map[string]bool{}); err == nil {
		t.Fatal("V2-compatible batch preview accepted an occupied filename")
	}
}

func TestCardBrowserRevealValidatesCurrentFile(t *testing.T) {
	app, root, target, _ := newBrowserTransferTestApp(t)
	const name = "角色, 01.png"
	indexTestWriter(t, root)(name, "KoiKatuChara")
	indexTestWriter(t, target)(name, "KoiKatuChara")
	app.library.refresh()
	waitForScan(t, app.library)
	page := app.library.browse("", "all", "name", 1)
	if len(page.Cards) != 2 {
		t.Fatalf("expected two same-named cards, got %d", len(page.Cards))
	}
	for _, card := range page.Cards {
		want := filepath.Join(root, card.File)
		paths, err := app.browserPathsForCards([]string{card.ID})
		if err != nil || len(paths) != 1 || paths[0] != want {
			t.Fatalf("reveal target %v, %v, want %q", paths, err, want)
		}
		if err := os.Remove(want); err != nil {
			t.Fatal(err)
		}
		if err := app.RevealCardBrowserFile(card.ID); err == nil {
			t.Fatal("accepted a missing card")
		}
	}
}

func TestCardBrowserNativeDragPublishesWindowsFileList(t *testing.T) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	if status, _, _ := browserOleInitialize.Call(0); int32(status) < 0 {
		t.Fatalf("OLE initialization: %08x", uint32(status))
	}
	defer browserOleUninit.Call()
	files := []string{filepath.Join(t.TempDir(), "资源.png"), filepath.Join(t.TempDir(), "other.png")}
	for _, file := range files {
		if err := os.WriteFile(file, []byte("drag fixture"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	object, err := browserFileDataObject(files)
	if err != nil {
		t.Fatal(err)
	}
	defer object.release()
	format := struct {
		id     uint16
		target uintptr
		aspect uint32
		index  int32
		medium uint32
	}{id: browserCFDrop, aspect: 1, index: -1, medium: 1}
	var medium struct {
		kind    uint32
		handle  uintptr
		release uintptr
	}
	status, _, _ := syscall.SyscallN(object.vtable.GetData, uintptr(unsafe.Pointer(object)), uintptr(unsafe.Pointer(&format)), uintptr(unsafe.Pointer(&medium)))
	if int32(status) < 0 {
		t.Fatalf("native drop does not offer CF_HDROP: %08x", uint32(status))
	}
	defer browserOLE.NewProc("ReleaseStgMedium").Call(uintptr(unsafe.Pointer(&medium)))
	paths, err := browserReadFileDrop(medium.handle)
	if err != nil || len(paths) != len(files) {
		t.Fatalf("drag file list: %v, %v", paths, err)
	}
	for i, path := range paths {
		canonical, err := filepath.EvalSymlinks(files[i])
		if err != nil || !sameModPath(canonical, path) {
			t.Fatalf("drag path %q, wanted %q", path, files[i])
		}
	}
}
