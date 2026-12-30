package desktop

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

// Use real DROPFILES handles and real card transfers, but never read or
// replace the user's clipboard. Simulate a clipboard viewer holding it open.
func TestCardBrowserClipboardPaste(t *testing.T) {
	app, root, target, destination := newBrowserTransferTestApp(t)
	var system browserClipboardSnapshot
	busy := false
	app.cardBrowserOps.clipboard.system = &browserClipboardSystem{
		sequence: func() uintptr { return system.sequence },
		write: func(next *browserClipboardSnapshot) error {
			raw, err := browserEncodeFileDrop(next.paths)
			if err != nil {
				return err
			}
			handle, err := browserClipboardAlloc(raw)
			if err != nil {
				return err
			}
			defer browserGlobalFree.Call(handle)
			paths, err := browserReadFileDrop(handle)
			if err != nil {
				return err
			}
			if !slices.Equal(paths, next.paths) {
				t.Fatal("file drop round trip", paths)
			}
			next.sequence = system.sequence + 1
			system = browserClipboardSnapshot{sequence: next.sequence, paths: paths, cut: next.cut}
			return nil
		},
		read: func() (browserClipboardSnapshot, error) {
			if busy {
				return browserClipboardSnapshot{}, errors.New("busy")
			}
			return system, nil
		},
		clear: func(sequence uintptr) error {
			if sequence == system.sequence {
				system = browserClipboardSnapshot{sequence: sequence + 1}
			}
			return nil
		},
	}
	write := indexTestWriter(t, root)
	names := []string{"角色 一.png", "角色 二.png"}
	for _, file := range names {
		write(file, "KoiKatuCharaSun")
	}
	app.library.refresh()
	waitForScan(t, app.library)
	var ids []string
	for _, c := range app.CardBrowserList("", "all", "name", "", true).Cards {
		ids = append(ids, c.ID)
	}
	if len(ids) != len(names) {
		t.Fatal("wrong source selection", ids)
	}
	if err := app.SetCardBrowserClipboard(ids, "", true); err != nil {
		t.Fatal(err)
	}
	busy = true
	if !app.CardBrowserHasClipboardFiles() {
		t.Fatal("cut not available for paste")
	}
	plan, err := app.PreviewCardBrowserPaste(destination)
	if err != nil || plan.Action != "move" || len(plan.Items) != 2 {
		t.Fatalf("paste preview: %+v %v", plan, err)
	}
	for _, item := range plan.Items {
		if item.Skip != "" || filepath.Dir(item.Target) != target {
			t.Fatal(item)
		}
	}
	result, err := app.ExecuteCardBrowserOperation(plan.ID)
	if err != nil || result.Count != 2 || len(result.Issues) > 0 {
		t.Fatalf("move: %+v %v", result, err)
	}
	busy = false
	if len(system.paths) != 0 || app.CardBrowserHasClipboardFiles() {
		t.Fatal("cut still present after successful move")
	}
	for _, file := range names {
		if _, err := os.Stat(filepath.Join(root, file)); !os.IsNotExist(err) {
			t.Fatal("source remains", err)
		}
		if _, err := os.Stat(filepath.Join(target, file)); err != nil {
			t.Fatal(err)
		}
	}

	waitForScan(t, app.library)
	if result, err := app.UndoCardBrowserOperation(result.ID); err != nil || result.Count != 2 {
		t.Fatal("undo cut", result, err)
	}
	waitForScan(t, app.library)
	for _, file := range names {
		if _, err := os.Stat(filepath.Join(root, file)); err != nil {
			t.Fatal("missing restored source", err)
		}
	}
	if err := app.SetCardBrowserClipboard(ids, "", true); err != nil {
		t.Fatal(err)
	}
	// A later copy from Explorer must win over the cached cut.
	system = browserClipboardSnapshot{sequence: system.sequence + 1, paths: []string{filepath.Join(root, names[0])}}
	external, err := app.PreviewCardBrowserPaste(destination)
	if err != nil || external.Action != "copy" || len(external.Items) != 1 {
		t.Fatal("paste ignored external clipboard", external, err)
	}
}
