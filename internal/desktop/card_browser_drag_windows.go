package desktop

import (
	"errors"
	"fmt"
	"runtime"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const browserDropEffectCopy = 1
const browserDropEffectMove = 2

var (
	browserDragActive    atomic.Bool
	browserOLEActive     atomic.Bool
	browserOLE           = windows.NewLazySystemDLL("ole32.dll")
	browserShell         = windows.NewLazySystemDLL("shell32.dll")
	browserOleInitialize = browserOLE.NewProc("OleInitialize")
	browserOleUninit     = browserOLE.NewProc("OleUninitialize")
	browserDoDragDrop    = browserOLE.NewProc("DoDragDrop")
	browserParsePIDL     = browserShell.NewProc("SHParseDisplayName")
	browserOpenAndSelect = browserShell.NewProc("SHOpenFolderAndSelectItems")
	browserShellData     = browserShell.NewProc("SHCreateDataObject")
	browserKeyState      = browserClipboardUser.NewProc("GetAsyncKeyState")
	browserForeground    = browserClipboardUser.NewProc("GetForegroundWindow")

	browserIIDUnknown    = windows.GUID{Data4: [8]byte{0xc0, 0, 0, 0, 0, 0, 0, 0x46}}
	browserIIDData       = windows.GUID{Data1: 0x10e, Data4: browserIIDUnknown.Data4}
	browserIIDDropSource = windows.GUID{Data1: 0x121, Data4: browserIIDUnknown.Data4}
)

type browserCOMVTable struct {
	QueryInterface, AddRef, Release, GetData uintptr
}

type browserShellObject struct{ vtable *browserCOMVTable }

func (obj *browserShellObject) release() {
	_, _, _ = syscall.SyscallN(obj.vtable.Release, uintptr(unsafe.Pointer(obj)))
}

type browserDropVTable struct {
	QueryInterface, AddRef, Release, QueryContinueDrag, GiveFeedback uintptr
}

type browserDropSource struct {
	vtable     *browserDropVTable
	refs       atomic.Uint32
	target     browserGameTarget
	started    bool
	cancelled  atomic.Bool
	handedOff  atomic.Bool
	stopWorker chan struct{}
}

var browserDropSourceMethods = browserDropVTable{
	QueryInterface: windows.NewCallback(func(obj *browserDropSource, iid *windows.GUID, out **browserDropSource) uintptr {
		if out == nil {
			return 0x80004003 // E_POINTER
		}
		if iid != nil && (*iid == browserIIDUnknown || *iid == browserIIDDropSource) {
			*out = obj
			obj.refs.Add(1)
			return 0
		}
		*out = nil
		return 0x80004002 // E_NOINTERFACE
	}),
	AddRef:  windows.NewCallback(func(obj *browserDropSource) uintptr { return uintptr(obj.refs.Add(1)) }),
	Release: windows.NewCallback(func(obj *browserDropSource) uintptr { return uintptr(obj.refs.Add(^uint32(0))) }),
	QueryContinueDrag: windows.NewCallback(func(source *browserDropSource, escape, keys uint32) uintptr {
		source.started = true
		if escape != 0 || source.cancelled.Load() {
			return 0x00040101 // DRAGDROP_S_CANCEL
		}
		if keys&1 == 0 {
			// End OLE before handing the file to the game's legacy drop
			// receiver. Otherwise Windows can also deliver a second copy.
			source.target = browserGameUnderCursor()
			if source.target.window != 0 {
				return 0x00040101
			}
			// Once another application owns the drop it may be copying
			// files or waiting on a conflict dialog. Let it finish.
			source.handedOff.Store(true)
			return 0x00040100 // DRAGDROP_S_DROP
		}
		return 0
	}),
	GiveFeedback: windows.NewCallback(func(_ *browserDropSource, _ uint32) uintptr {
		return 0x00040102 // DRAGDROP_S_USEDEFAULTCURSORS
	}),
}

// The caller owns the absolute shell item and must release it with CoTaskMemFree.
func browserFilePIDL(path string) (unsafe.Pointer, error) {
	name, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return nil, err
	}
	var pidl unsafe.Pointer
	result, _, _ := browserParsePIDL.Call(uintptr(unsafe.Pointer(name)), 0, uintptr(unsafe.Pointer(&pidl)), 0, 0)
	if int32(result) < 0 || pidl == nil {
		return nil, fmt.Errorf("Windows 无法定位文件（%08x）", uint32(result))
	}
	return pidl, nil
}

func (a *App) RevealCardBrowserFile(id string) error {
	paths, err := a.browserPathsForCards([]string{id})
	if err != nil {
		return err
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	if result, _, _ := browserOleInitialize.Call(0); int32(result) < 0 {
		return fmt.Errorf("无法初始化 Windows 资源管理器（%08x）", uint32(result))
	}
	defer browserOleUninit.Call()
	pidl, err := browserFilePIDL(paths[0])
	if err != nil {
		return err
	}
	defer windows.CoTaskMemFree(pidl)
	// With zero child items, the absolute PIDL identifies the file to select.
	if result, _, _ := browserOpenAndSelect.Call(uintptr(pidl), 0, 0, 0); int32(result) < 0 {
		return fmt.Errorf("无法在资源管理器中选中卡片（%08x）", uint32(result))
	}
	return nil
}

func browserFileDataObject(paths []string) (*browserShellObject, error) {
	if len(paths) == 0 {
		return nil, errors.New("没有要拖放的文件")
	}
	pidls := make([]unsafe.Pointer, 0, len(paths))
	defer func() {
		for _, pidl := range pidls {
			windows.CoTaskMemFree(pidl)
		}
	}()
	for _, path := range paths {
		pidl, err := browserFilePIDL(path)
		if err != nil {
			return nil, err
		}
		pidls = append(pidls, pidl)
	}
	// The empty desktop PIDL is the common namespace parent for multi-folder selections.
	var desktop uint16
	var obj *browserShellObject
	result, _, _ := browserShellData.Call(uintptr(unsafe.Pointer(&desktop)), uintptr(len(pidls)), uintptr(unsafe.Pointer(&pidls[0])),
		0, uintptr(unsafe.Pointer(&browserIIDData)), uintptr(unsafe.Pointer(&obj)))
	if int32(result) < 0 || obj == nil {
		return nil, fmt.Errorf("无法创建 Windows 文件拖放数据（%08x）", uint32(result))
	}
	return obj, nil
}

// WebView2 may still have mouse capture when DoDragDrop returns E_FAIL.
// Never retry an OLE drag that has started, completed or been cancelled.
func (source *browserDropSource) needsGameRelease(result uintptr, effect uint32) bool {
	return uint32(result) == 0x80004005 && !source.started && effect == 0
}

type browserDragResult struct {
	target browserGameTarget
	err    error
}

// Only the gesture owner sends WM_DROPFILES. OLE can stall before its
// first callback when crossing Explorer. Keep it off the release path,
// and bound outstanding shell calls to one even across card windows.
func browserStartFileDrag(paths []string, source *browserDropSource) <-chan browserDragResult {
	done := make(chan browserDragResult, 1)
	if !browserOLEActive.CompareAndSwap(false, true) {
		done <- browserDragResult{err: errors.New("Windows 文件拖放尚未结束，请稍后再试")}
		return done
	}
	source.stopWorker = make(chan struct{})
	go func() {
		result := browserRunDragWorker(paths, source.stopWorker)
		browserOLEActive.Store(false)
		done <- result
	}()
	return done
}

func browserTrackRelease(owner uintptr, source *browserDropSource, done <-chan browserDragResult) (browserGameTarget, error) {
	defer source.cancelled.Store(true)
	if source.stopWorker != nil {
		defer close(source.stopWorker)
	}
	deadline := time.Now().Add(30 * time.Second)
	var shellErr error
	for owner != 0 && time.Now().Before(deadline) {
		select {
		case result := <-done:
			if result.err == nil {
				return result.target, nil
			}
			shellErr = result.err
			done = nil
		default:
		}
		active, _, _ := browserForeground.Call()
		escape, _, _ := browserKeyState.Call(0x1b)
		right, _, _ := browserKeyState.Call(2)
		if active != owner || (escape|right)&0x8000 != 0 {
			break
		}
		if left, _, _ := browserKeyState.Call(1); left&0x8000 == 0 {
			target := browserGameUnderCursor()
			if done != nil {
				// Give a responsive OLE loop priority, including explicit
				// cancellation. An overdue callback cannot send a second copy.
				select {
				case result := <-done:
					if result.err == nil {
						return result.target, nil
					}
					shellErr = result.err
				case <-time.After(120 * time.Millisecond):
					shellErr = errors.New("Windows 文件拖放未响应，请重试")
				}
			}
			if target.window != 0 {
				return target, nil
			}
			return browserGameTarget{}, shellErr
		}
		time.Sleep(8 * time.Millisecond)
	}
	return browserGameTarget{}, nil
}

func (a *App) DragCardBrowserFiles(ids []string) (string, error) {
	if len(ids) == 0 || len(ids) > browserTransferLimit {
		return "", errors.New("请选择要拖放的卡片")
	}
	if !browserDragActive.CompareAndSwap(false, true) {
		return "", nil
	}
	defer browserDragActive.Store(false)
	// Capture the target before filesystem work in case the mouse button
	// is already up by the time the WebView bridge starts the OLE loop.
	owner, _, _ := browserForeground.Call()
	initial := browserGameUnderCursor()
	paths, err := a.browserPathsForCards(ids)
	if err != nil {
		return "", err
	}
	source := &browserDropSource{vtable: &browserDropSourceMethods}
	var done <-chan browserDragResult
	if initial.window == 0 {
		done = browserStartFileDrag(paths, source)
	}
	target, err := browserTrackRelease(owner, source, done)
	if err != nil || target.window == 0 {
		return "", err
	}
	if initial.window != 0 && (target.window != initial.window || target.pid != initial.pid) {
		return "", nil
	}
	return target.drop(paths)
}

func browserRunFileDrag(paths []string, source *browserDropSource) browserDragResult {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	if result, _, _ := browserOleInitialize.Call(0); int32(result) < 0 {
		return browserDragResult{err: fmt.Errorf("无法启动 Windows 文件拖放（%08x）", uint32(result))}
	}
	defer browserOleUninit.Call()
	obj, err := browserFileDataObject(paths)
	if err != nil {
		return browserDragResult{err: err}
	}
	defer obj.release()
	if state, _, _ := browserKeyState.Call(1); source.cancelled.Load() || state&0x8000 == 0 {
		return browserDragResult{err: errors.New("文件拖放已结束")}
	}
	source.refs.Store(1)
	var pin runtime.Pinner
	pin.Pin(source)
	defer pin.Unpin()
	var effect uint32
	result, _, _ := browserDoDragDrop.Call(uintptr(unsafe.Pointer(obj)), uintptr(unsafe.Pointer(source)),
		browserDropEffectCopy|browserDropEffectMove, uintptr(unsafe.Pointer(&effect)))
	if source.needsGameRelease(result, effect) {
		return browserDragResult{err: fmt.Errorf("Windows 文件拖放失败（%08x）", uint32(result))}
	}
	if int32(result) < 0 {
		return browserDragResult{}
	}
	return browserDragResult{target: source.target}
}
