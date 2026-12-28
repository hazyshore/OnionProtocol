package desktop

import (
	"os"
	"path/filepath"
	"runtime"
	"syscall"
	"testing"
	"unsafe"

	"golang.org/x/sys/windows"
)

func TestBrowserGameDropTargets(t *testing.T) {
	for exe, want := range map[string]string{
		`D:\游戏\Koikatu.exe`: "KK", "KOIKATSU PARTY.EXE": "KK",
		"KoikatsuSunshine.exe": "KKS", "CharaStudio.exe": "", "Koikatu.exe.bak": "",
	} {
		if got := browserGameName(exe); got != want {
			t.Fatalf("game for %q: got %q, want %q", exe, got, want)
		}
	}
	var source browserDropSource
	for _, test := range []struct{ escape, keys, want uintptr }{{0, 1, 0}, {1, 0, 0x40101}, {1, 1, 0x40101}} {
		got, _, _ := syscall.SyscallN(browserDropSourceMethods.QueryContinueDrag, uintptr(unsafe.Pointer(&source)), test.escape, test.keys)
		if got != test.want || source.target.window != 0 {
			t.Fatalf("unexpected game handoff: %x %+v", got, source.target)
		}
	}
}

func TestBrowserGameDropBeforeOLEStart(t *testing.T) {
	const failed = 0x80004005
	var source browserDropSource
	if !source.needsGameRelease(failed, 0) {
		t.Fatal("lost WebView drag before OLE startup")
	}
	for _, result := range []uintptr{0, 0x40100, 0x40101, 0x80070005} {
		if source.needsGameRelease(result, 0) {
			t.Fatalf("unexpected fallback for %x", result)
		}
	}
	if source.needsGameRelease(failed, browserDropEffectCopy) {
		t.Fatal("retry after transfer")
	}
	for _, escape := range []uintptr{0, 1} {
		s := new(browserDropSource)
		syscall.SyscallN(browserDropSourceMethods.QueryContinueDrag, uintptr(unsafe.Pointer(s)), escape, 1)
		if s.needsGameRelease(failed, 0) {
			t.Fatal("retry after OLE took control")
		}
	}
}

func TestBrowserGameDropMessage(t *testing.T) {
	// A hidden file receiver exercises the same Win32 protocol as the plugin
	// without loading anything into a running game.
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	class, _ := windows.UTF16PtrFromString("STATIC")
	hwnd, _, err := browserClipboardUser.NewProc("CreateWindowExW").Call(browserAcceptFiles,
		uintptr(unsafe.Pointer(class)), 0, 0, 0, 0, 400, 300, 0, 0, 0, 0)
	if hwnd == 0 {
		t.Fatal(err)
	}
	defer browserClipboardUser.NewProc("DestroyWindow").Call(hwnd)
	if browserGameAt(windows.HWND(hwnd), browserPoint{}).window != 0 {
		t.Fatal("non-game receiver misidentified")
	}
	target := browserGameTarget{window: windows.HWND(hwnd), pid: windows.GetCurrentProcessId(), game: "KK", point: browserPoint{85, 120}}
	path := filepath.Join(t.TempDir(), "测试 角色, 01.png")
	if err := os.WriteFile(path, []byte("fixture"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := target.drop([]string{path, path}); err == nil {
		t.Fatal("multiple cards sent to maker")
	}
	if _, err := target.drop([]string{path}); err != nil {
		t.Fatal(err)
	}
	var msg struct {
		window, message, wparam, lparam uintptr
		time                            uint32
		point                           browserPoint
		private                         uint32
	}
	peek := browserClipboardUser.NewProc("PeekMessageW")
	if ok, _, _ := peek.Call(uintptr(unsafe.Pointer(&msg)), hwnd, browserWMDropFiles, browserWMDropFiles, 1); ok == 0 {
		t.Fatal("no WM_DROPFILES")
	}
	defer browserShell.NewProc("DragFinish").Call(msg.wparam)
	var point browserPoint
	browserShell.NewProc("DragQueryPoint").Call(msg.wparam, uintptr(unsafe.Pointer(&point)))
	paths, err := browserReadFileDrop(msg.wparam)
	if err != nil || len(paths) != 1 || paths[0] != path || point != target.point {
		t.Fatalf("received %+v at %+v: %v", paths, point, err)
	}
	if ok, _, _ := peek.Call(uintptr(unsafe.Pointer(&msg)), hwnd, browserWMDropFiles, browserWMDropFiles, 1); ok != 0 {
		t.Fatal("duplicate drop")
	}
}
