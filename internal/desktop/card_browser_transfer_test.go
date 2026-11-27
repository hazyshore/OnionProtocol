package desktop

import (
	"context"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"golang.org/x/sys/windows"
)

func TestCardBrowserWindowsFileDrop(t *testing.T) {
	want := []string{`C:\我的卡片\人物 🐱.png`, `D:\服装库\收藏`, `\\server\share\scene.png`}
	data, err := browserEncodeFileDrop(want)
	if err != nil {
		t.Fatal(err)
	}
	handle, err := browserClipboardAlloc(data)
	if err != nil {
		t.Fatal(err)
	}
	defer browserGlobalFree.Call(handle)
	got, err := browserReadFileDrop(handle) // Let Windows parse the generated payload.
	if err != nil || !slices.Equal(got, want) {
		t.Fatalf("CF_HDROP round trip: %v, %v", got, err)
	}
	words, err := windows.UTF16FromString("\"" + want[0] + "\"\r\nnot a path\r\n" + want[1])
	if err != nil {
		t.Fatal(err)
	}
	if got := browserClipboardTextPaths(browserClipboardBytes(words)); !slices.Equal(got, want[:2]) {
		t.Fatalf("text fallback: %v", got)
	}
	data[0] = 0
	bad, err := browserClipboardAlloc(data)
	if err != nil {
		t.Fatal(err)
	}
	defer browserGlobalFree.Call(bad)
	if _, err := browserReadFileDrop(bad); err == nil {
		t.Fatal("invalid DROPFILES header was accepted")
	}
}

func newBrowserTransferTestApp(t *testing.T) (*App, string, string, string) {
	t.Helper()
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	root, profile := filepath.Join(base, "卡片库"), filepath.Join(base, "profile")
	target := filepath.Join(root, "目标")
	if err := os.MkdirAll(target, 0o700); err != nil {
		t.Fatal(err)
	}
	l := newLibrary(filepath.Join(profile, "CardBrowser"))
	app := &App{library: l, repository: newModRepository(profile, filepath.Join(profile, "cache"), nil)}
	if err := l.addBrowserRoots([]string{root}); err != nil {
		t.Fatal(err)
	}
	waitForScan(t, l)
	t.Cleanup(func() { waitForScan(t, l) })
	app.cardBrowserOps.recycle = func(path string) error {
		return browserMoveLocal(path, filepath.Join(base, "recycled-"+shareID()))
	}
	return app, root, target, root + "|目标"
}

func writeBrowserTransferFixture(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

func assertBrowserTransferFile(t *testing.T, path, content string) {
	t.Helper()
	got, err := os.ReadFile(path)
	if err != nil || string(got) != content {
		t.Fatalf("%s: got %q, %v, wanted %q", path, got, err, content)
	}
}

func TestCardBrowserDirectoryTransferConflictsAndUndo(t *testing.T) {
	app, root, target, key := newBrowserTransferTestApp(t)
	source := filepath.Join(root, "角色.精选")
	relative := filepath.Join("子目录", "读我.txt")
	file := filepath.Join(source, relative)
	writeBrowserTransferFixture(t, file, "incoming")
	if err := os.Mkdir(filepath.Join(source, "空目录"), 0o700); err != nil {
		t.Fatal(err)
	}
	existing := filepath.Join(target, filepath.Base(source), "existing.txt")
	writeBrowserTransferFixture(t, existing, "original")
	dbPath := app.library.store.legacyResourceDatabase()
	db, err := openBrowserTagDatabase(dbPath, false)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec("INSERT INTO resource_user_tags VALUES(?,?,?,?)", cardBrowserPathKey(file), file, "收藏", 1)
	_ = db.Close()
	if err != nil {
		t.Fatal(err)
	}
	preview := func(move bool) CardBrowserOperationView {
		t.Helper()
		plan, err := app.PreviewCardBrowserFolderTransfer(root+"|角色.精选", key, move)
		if err != nil || len(plan.Items) != 1 || !plan.Items[0].CanReplace {
			t.Fatalf("directory conflict: %+v, %v", plan, err)
		}
		return plan
	}
	copied := preview(false)
	if _, err := app.ExecuteCardBrowserOperation(copied.ID); err == nil {
		t.Fatal("unresolved conflict executed")
	}
	copied, err = app.ResolveCardBrowserTransferConflicts(copied.ID, map[string]string{source: "rename"})
	renamed := filepath.Join(target, "角色.精选 (1)")
	if err != nil || copied.Items[0].Target != renamed {
		t.Fatalf("V2 folder suffix: %+v, %v", copied, err)
	}
	result, err := app.ExecuteCardBrowserOperation(copied.ID)
	if err != nil || result.Count != 1 || len(result.Issues) > 0 || !result.Undoable {
		t.Fatalf("copy: %+v, %v", result, err)
	}
	assertBrowserTransferFile(t, filepath.Join(renamed, relative), "incoming")
	assertBrowserTransferFile(t, existing, "original")
	if stat, err := os.Stat(filepath.Join(renamed, "空目录")); err != nil || !stat.IsDir() {
		t.Fatalf("empty directory was not copied: %v", err)
	}
	tags := readBrowserManualTags(dbPath)
	for _, path := range []string{file, filepath.Join(renamed, relative)} {
		if !slices.Equal(tags[cardBrowserPathKey(path)], []string{"收藏"}) {
			t.Fatalf("folder copy lost tags: %v", tags)
		}
	}
	if result, err = app.UndoCardBrowserOperation(result.ID); err != nil || result.Count != 1 {
		t.Fatalf("copy undo: %+v, %v", result, err)
	}
	if _, err := os.Stat(renamed); !os.IsNotExist(err) {
		t.Fatalf("copy undo left target: %v", err)
	}
	moved := preview(true)
	moved, err = app.ResolveCardBrowserTransferConflicts(moved.ID, map[string]string{source: "skip"})
	if err != nil || moved.Items[0].Skip == "" {
		t.Fatalf("skip conflict: %+v, %v", moved, err)
	}
	if result, err = app.ExecuteCardBrowserOperation(moved.ID); err != nil || result.Skipped != 1 || result.Retryable {
		t.Fatalf("skip should not be retryable: %+v, %v", result, err)
	}
	moved = preview(true)
	moved, err = app.ResolveCardBrowserTransferConflicts(moved.ID, map[string]string{source: "overwrite"})
	if err != nil || !moved.Items[0].Overwrite {
		t.Fatalf("replace preview: %+v, %v", moved, err)
	}
	if result, err = app.ExecuteCardBrowserOperation(moved.ID); err != nil || result.Count != 1 || len(result.Issues) > 0 {
		t.Fatalf("move: %+v, %v", result, err)
	}
	final := filepath.Join(target, filepath.Base(source), relative)
	assertBrowserTransferFile(t, final, "incoming")
	if _, err := os.Stat(source); !os.IsNotExist(err) {
		t.Fatalf("move left source: %v", err)
	}
	if _, err := os.Stat(existing); !os.IsNotExist(err) {
		t.Fatalf("folder replace merged old data: %v", err)
	}
	tags = readBrowserManualTags(dbPath)
	if len(tags[cardBrowserPathKey(file)]) != 0 || !slices.Equal(tags[cardBrowserPathKey(final)], []string{"收藏"}) {
		t.Fatalf("folder move did not move tags: %v", tags)
	}
	if result, err = app.UndoCardBrowserOperation(result.ID); err != nil || result.Count != 1 {
		t.Fatalf("move undo: %+v, %v", result, err)
	}
	assertBrowserTransferFile(t, file, "incoming")
	protected, err := app.PreviewCardBrowserDrop([]string{root, source}, root+"|角色.精选/子目录", false)
	if err != nil || len(protected.Items) != 2 || protected.Items[0].Skip == "" || protected.Items[1].Skip == "" {
		t.Fatalf("protected root or recursive target accepted: %+v, %v", protected, err)
	}
}

func TestCardBrowserRetriesOnlyTheFailedTransfers(t *testing.T) {
	app, root, target, key := newBrowserTransferTestApp(t)
	first, second, skipped := filepath.Join(root, "成功.txt"), filepath.Join(root, "待重试.txt"), filepath.Join(root, "手动跳过.txt")
	for _, path := range []string{first, second, skipped} {
		writeBrowserTransferFixture(t, path, "source")
	}
	writeBrowserTransferFixture(t, filepath.Join(target, filepath.Base(skipped)), "existing")
	plan, err := app.PreviewCardBrowserDrop([]string{first, second, skipped}, key, false)
	if err != nil {
		t.Fatal(err)
	}
	plan, err = app.ResolveCardBrowserTransferConflicts(plan.ID, map[string]string{skipped: "skip"})
	if err != nil {
		t.Fatal(err)
	}
	blocker := filepath.Join(target, filepath.Base(second))
	writeBrowserTransferFixture(t, blocker, "arrived after preview")
	result, err := app.ExecuteCardBrowserOperation(plan.ID)
	if err != nil || result.Count != 1 || result.Skipped != 1 || !result.Retryable || len(result.Issues) != 1 {
		t.Fatalf("mixed result: %+v, %v", result, err)
	}
	assertBrowserTransferFile(t, blocker, "arrived after preview")
	if history := app.CardBrowserHistory(); len(history) != 1 || !history[0].Retryable {
		t.Fatalf("failure missing from history: %+v", history)
	}
	retry, err := app.PreviewCardBrowserRetry(result.ID)
	if err != nil || len(retry.Items) != 1 || retry.Items[0].Source != second || !retry.Items[0].Conflict {
		t.Fatalf("retry replayed successful or skipped work: %+v, %v", retry, err)
	}
	retry, err = app.ResolveCardBrowserTransferConflicts(retry.ID, map[string]string{second: "rename"})
	if err != nil {
		t.Fatal(err)
	}
	renamed := filepath.Join(target, "待重试 (1).txt")
	if retry.Items[0].Target != renamed {
		t.Fatalf("V2 file suffix: %+v", retry.Items[0])
	}
	resolved, err := app.ExecuteCardBrowserOperation(retry.ID)
	if err != nil || resolved.Count != 1 || resolved.Retryable {
		t.Fatalf("retry: %+v, %v", resolved, err)
	}
	assertBrowserTransferFile(t, renamed, "source")
	if _, err := app.PreviewCardBrowserRetry(result.ID); err == nil {
		t.Fatal("old failure still retryable after success")
	}
}

func TestCardBrowserCanceledDirectoryCopyLeavesNoTarget(t *testing.T) {
	app, root, target, _ := newBrowserTransferTestApp(t)
	source := filepath.Join(root, "source")
	writeBrowserTransferFixture(t, filepath.Join(source, "nested", "file.txt"), "source")
	info, err := browserTransferInfo(source)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	destination := filepath.Join(target, "source")
	applied, _, err := app.publishBrowserTransfer(ctx, CardBrowserOperationItem{
		Source: source, Target: destination, transfer: &browserTransferItem{info: info},
	}, false)
	if applied || err == nil {
		t.Fatalf("canceled copy: %v, %v", applied, err)
	}
	if entries, err := os.ReadDir(target); err != nil || len(entries) != 0 {
		t.Fatalf("canceled copy left staged or published files: %v, %v", entries, err)
	}
}

func TestCardBrowserCrossVolumeDirectoryMove(t *testing.T) {
	other := os.Getenv("ONION_TEST_CARD_TRANSFER_VOLUME")
	if other == "" {
		t.Skip("other volume is not configured")
	}
	sourceParent, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	other, err = filepath.EvalSymlinks(other)
	if err != nil {
		t.Fatal(err)
	}
	if filepath.VolumeName(other) == filepath.VolumeName(sourceParent) {
		t.Skip("the temporary directory is already on the other volume")
	}
	targetParent, err := os.MkdirTemp(other, "onion-card-transfer-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(targetParent) })
	source := filepath.Join(sourceParent, "需要跨卷的文件夹")
	relative := filepath.Join("nested", "readme.txt")
	writeBrowserTransferFixture(t, filepath.Join(source, relative), "cross-volume")
	info, err := browserTransferInfo(source)
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(targetParent, filepath.Base(source))
	app := &App{}
	applied, digest, err := app.publishBrowserTransfer(context.Background(), CardBrowserOperationItem{
		Source: source, Target: target, transfer: &browserTransferItem{info: info},
	}, true)
	if err != nil || !applied {
		t.Fatalf("cross-volume publish: %v, %v", applied, err)
	}
	assertBrowserTransferFile(t, filepath.Join(target, relative), "cross-volume")
	if entries, err := os.ReadDir(sourceParent); err != nil || len(entries) != 0 {
		t.Fatalf("source volume was not cleared: %v, %v", entries, err)
	}
	if entries, err := os.ReadDir(targetParent); err != nil || len(entries) != 1 {
		t.Fatalf("destination volume has extra copies: %v, %v", entries, err)
	}
	if got, err := browserTransferDigest(context.Background(), target); err != nil || digest != got {
		t.Fatalf("cross-volume target digest: %x != %x, %v", digest, got, err)
	}
}
