package desktop

import (
	"encoding/binary"
	"errors"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	browserCFUnicodeText = 13
	browserCFDrop        = 15
	browserDropHeader    = 20
	browserClipboardMax  = 16 << 20
	browserTransferLimit = 4096
)

var (
	browserClipboardUser   = windows.NewLazySystemDLL("user32.dll")
	browserClipboardKernel = windows.NewLazySystemDLL("kernel32.dll")
	browserOpenClipboard   = browserClipboardUser.NewProc("OpenClipboard")
	browserCloseClipboard  = browserClipboardUser.NewProc("CloseClipboard")
	browserEmptyClipboard  = browserClipboardUser.NewProc("EmptyClipboard")
	browserGetClipboard    = browserClipboardUser.NewProc("GetClipboardData")
	browserSetClipboard    = browserClipboardUser.NewProc("SetClipboardData")
	browserClipboardSeq    = browserClipboardUser.NewProc("GetClipboardSequenceNumber")
	browserRegisterFormat  = browserClipboardUser.NewProc("RegisterClipboardFormatW")
	browserGlobalAlloc     = browserClipboardKernel.NewProc("GlobalAlloc")
	browserGlobalFree      = browserClipboardKernel.NewProc("GlobalFree")
	browserGlobalLock      = browserClipboardKernel.NewProc("GlobalLock")
	browserGlobalUnlock    = browserClipboardKernel.NewProc("GlobalUnlock")
	browserGlobalSize      = browserClipboardKernel.NewProc("GlobalSize")
	browserMoveMemory      = windows.NewLazySystemDLL("ntdll.dll").NewProc("RtlMoveMemory")
	browserDragQueryFile   = windows.NewLazySystemDLL("shell32.dll").NewProc("DragQueryFileW")
	browserFindOwner       = windows.NewCallback(func(hwnd windows.HWND, result *windows.HWND) uintptr {
		var pid uint32
		_, _ = windows.GetWindowThreadProcessId(hwnd, &pid)
		if pid == windows.GetCurrentProcessId() && windows.IsWindowVisible(hwnd) {
			*result = hwnd
			return 0
		}
		return 1
	})
)

type browserClipboardSnapshot struct {
	paths    []string
	cut      bool
	sequence uintptr
}

// Independent card windows use the same App. Keep the exact cut intent and
// paths while Windows still has our clipboard, even if another process has
// it open. A later copy in Explorer must always supersede this snapshot.
type browserFileClipboard struct {
	mu     sync.Mutex
	last   browserClipboardSnapshot
	system *browserClipboardSystem
}

type browserClipboardSystem struct {
	sequence func() uintptr
	write    func(*browserClipboardSnapshot) error
	read     func() (browserClipboardSnapshot, error)
	clear    func(uintptr) error
}

func (c *browserFileClipboard) backend() browserClipboardSystem {
	if c.system != nil {
		return *c.system
	}
	return browserClipboardSystem{
		sequence: func() uintptr { n, _, _ := browserClipboardSeq.Call(); return n },
		write:    writeBrowserClipboard, read: readBrowserClipboard, clear: clearBrowserClipboard,
	}
}

func (c *browserFileClipboard) snapshot() (browserClipboardSnapshot, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	b := c.backend()
	if c.last.sequence != 0 && c.last.sequence == b.sequence() {
		return c.last, nil
	}
	c.last = browserClipboardSnapshot{}
	return b.read()
}

func (c *browserFileClipboard) clear(sequence uintptr) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.last.sequence == sequence {
		c.last = browserClipboardSnapshot{}
	}
	return c.backend().clear(sequence)
}

func (a *App) SetCardBrowserClipboard(ids []string, folder string, cut bool) error {
	c := &a.cardBrowserOps.clipboard
	c.mu.Lock()
	defer c.mu.Unlock()
	var paths []string
	if folder != "" {
		path, err := a.library.browserDestination(folder)
		if err != nil {
			return err
		}
		if a.library.protectedBrowserFolder(path) {
			return errors.New("不能复制或剪切已登记的浏览器根目录及其上级")
		}
		paths = []string{path}
	} else {
		var err error
		paths, err = a.browserPathsForCards(ids)
		if err != nil {
			return err
		}
	}
	snapshot := browserClipboardSnapshot{paths: paths, cut: cut}
	if err := c.backend().write(&snapshot); err != nil {
		return err
	}
	c.last = snapshot
	return nil
}

func (a *App) CardBrowserHasClipboardFiles() bool {
	snapshot, err := a.cardBrowserOps.clipboard.snapshot()
	return err == nil && len(snapshot.paths) > 0
}

func (a *App) PreviewCardBrowserPaste(destination string) (CardBrowserOperationView, error) {
	snapshot, err := a.cardBrowserOps.clipboard.snapshot()
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	if len(snapshot.paths) == 0 {
		return CardBrowserOperationView{}, errors.New("剪贴板中没有可粘贴的文件或文件夹")
	}
	return a.previewBrowserTransfer(browserTransferRequest{sources: snapshot.paths, destination: destination, move: snapshot.cut, clipboard: snapshot.sequence}, nil, "")
}

func withBrowserClipboard(write bool, run func() error) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	var owner windows.HWND
	if write {
		_ = windows.EnumWindows(browserFindOwner, unsafe.Pointer(&owner))
		if owner == 0 {
			return errors.New("无法找到卡片浏览器的窗口")
		}
	}
	for range 6 {
		if ok, _, _ := browserOpenClipboard.Call(uintptr(owner)); ok != 0 {
			defer browserCloseClipboard.Call()
			return run()
		}
		time.Sleep(15 * time.Millisecond)
	}
	return errors.New("Windows 剪贴板暂时被占用，请重试")
}

func browserPreferredDropEffect() uintptr {
	name, _ := windows.UTF16PtrFromString("Preferred DropEffect")
	format, _, _ := browserRegisterFormat.Call(uintptr(unsafe.Pointer(name)))
	runtime.KeepAlive(name)
	return format
}

func browserClipboardBytes(words []uint16) []byte {
	result := make([]byte, 2*len(words))
	for i, word := range words {
		binary.LittleEndian.PutUint16(result[2*i:], word)
	}
	return result
}

func browserEncodeFileDrop(paths []string) ([]byte, error) {
	if len(paths) == 0 || len(paths) > browserTransferLimit {
		return nil, errors.New("剪贴板文件数量无效")
	}
	drop := make([]byte, browserDropHeader)
	binary.LittleEndian.PutUint32(drop, browserDropHeader)
	binary.LittleEndian.PutUint32(drop[16:], 1) // DROPFILES.fWide
	for _, path := range paths {
		words, err := windows.UTF16FromString(path)
		if err != nil {
			return nil, err
		}
		if len(drop)+2*len(words)+2 > browserClipboardMax {
			return nil, errors.New("剪贴板路径过长")
		}
		drop = append(drop, browserClipboardBytes(words)...)
	}
	return append(drop, 0, 0), nil
}

func browserClipboardAlloc(data []byte) (uintptr, error) {
	handle, _, err := browserGlobalAlloc.Call(2, uintptr(len(data))) // GMEM_MOVEABLE
	if handle == 0 {
		return 0, err
	}
	ptr, _, err := browserGlobalLock.Call(handle)
	if ptr == 0 {
		browserGlobalFree.Call(handle)
		return 0, err
	}
	browserMoveMemory.Call(ptr, uintptr(unsafe.Pointer(&data[0])), uintptr(len(data)))
	runtime.KeepAlive(data)
	browserGlobalUnlock.Call(handle)
	return handle, nil
}

func writeBrowserClipboard(snapshot *browserClipboardSnapshot) error {
	paths, cut := snapshot.paths, snapshot.cut
	drop, err := browserEncodeFileDrop(paths)
	if err != nil {
		return err
	}
	words, err := windows.UTF16FromString(strings.Join(paths, "\r\n"))
	if err != nil {
		return err
	}
	effect := byte(1)
	if cut {
		effect = 2
	}
	format := browserPreferredDropEffect()
	if format == 0 {
		return errors.New("无法注册 Windows 文件剪贴板格式")
	}
	formats := []uintptr{browserCFDrop, format, browserCFUnicodeText}
	var handles [3]uintptr
	defer func() {
		for _, handle := range handles {
			if handle != 0 {
				browserGlobalFree.Call(handle)
			}
		}
	}()
	for i, data := range [][]byte{drop, {effect, 0, 0, 0}, browserClipboardBytes(words)} {
		handles[i], err = browserClipboardAlloc(data)
		if err != nil {
			return err
		}
	}
	return withBrowserClipboard(true, func() error {
		if ok, _, err := browserEmptyClipboard.Call(); ok == 0 {
			return err
		}
		for i, format := range formats {
			if ok, _, err := browserSetClipboard.Call(format, handles[i]); ok == 0 {
				browserEmptyClipboard.Call()
				return err
			}
			handles[i] = 0 // Windows now owns the allocation.
		}
		snapshot.sequence, _, _ = browserClipboardSeq.Call()
		return nil
	})
}

func browserReadClipboardBytes(format uintptr) []byte {
	if format == 0 {
		return nil
	}
	handle, _, _ := browserGetClipboard.Call(format)
	if handle == 0 {
		return nil
	}
	return browserClipboardPayload(handle)
}

func browserClipboardPayload(handle uintptr) []byte {
	size, _, _ := browserGlobalSize.Call(handle)
	if size == 0 || size > browserClipboardMax {
		return nil
	}
	ptr, _, _ := browserGlobalLock.Call(handle)
	if ptr == 0 {
		return nil
	}
	defer browserGlobalUnlock.Call(handle)
	data := make([]byte, int(size))
	browserMoveMemory.Call(uintptr(unsafe.Pointer(&data[0])), ptr, size)
	runtime.KeepAlive(data)
	return data
}

func browserReadFileDrop(handle uintptr) ([]string, error) {
	if !browserValidFileDrop(browserClipboardPayload(handle)) {
		return nil, errors.New("剪贴板文件列表格式无效")
	}
	count, _, _ := browserDragQueryFile.Call(handle, 0xffffffff, 0, 0)
	if count == 0 || count > browserTransferLimit {
		return nil, errors.New("剪贴板文件数量无效")
	}
	paths := make([]string, 0, count)
	for index := range count {
		length, _, _ := browserDragQueryFile.Call(handle, index, 0, 0)
		if length == 0 || length > 32767 {
			return nil, errors.New("剪贴板包含无效的文件路径")
		}
		buffer := make([]uint16, length+1)
		n, _, _ := browserDragQueryFile.Call(handle, index, uintptr(unsafe.Pointer(&buffer[0])), uintptr(len(buffer)))
		if n != length {
			return nil, errors.New("无法读取剪贴板文件路径")
		}
		paths = append(paths, windows.UTF16ToString(buffer))
	}
	return paths, nil
}

func browserValidFileDrop(data []byte) bool {
	if len(data) < browserDropHeader {
		return false
	}
	offset := int(binary.LittleEndian.Uint32(data))
	if offset < browserDropHeader || offset >= len(data) {
		return false
	}
	width := 1
	if binary.LittleEndian.Uint32(data[16:]) != 0 {
		width = 2
		if offset%width != 0 {
			return false
		}
	}
	previousNull := false
	for i := offset; i+width <= len(data); i += width {
		null := data[i] == 0 && (width == 1 || data[i+1] == 0)
		if null && previousNull {
			return true
		}
		previousNull = null
	}
	return false
}

func browserClipboardTextPaths(data []byte) []string {
	words := make([]uint16, 0, len(data)/2)
	for i := 0; i+1 < len(data); i += 2 {
		word := binary.LittleEndian.Uint16(data[i:])
		if word == 0 {
			break
		}
		words = append(words, word)
	}
	var paths []string
	for _, line := range strings.Split(windows.UTF16ToString(words), "\n") {
		path := strings.Trim(strings.TrimSpace(line), "\"")
		if filepath.IsAbs(path) {
			paths = append(paths, path)
			if len(paths) > browserTransferLimit {
				break
			}
		}
	}
	return paths
}

func readBrowserClipboard() (snapshot browserClipboardSnapshot, err error) {
	err = withBrowserClipboard(false, func() error {
		handle, _, _ := browserGetClipboard.Call(browserCFDrop)
		if handle != 0 {
			var err error
			snapshot.paths, err = browserReadFileDrop(handle)
			if err != nil {
				return err
			}
		} else {
			snapshot.paths = browserClipboardTextPaths(browserReadClipboardBytes(browserCFUnicodeText))
		}
		effect := browserReadClipboardBytes(browserPreferredDropEffect())
		snapshot.cut = handle != 0 && len(effect) >= 4 && binary.LittleEndian.Uint32(effect) == 2
		snapshot.sequence, _, _ = browserClipboardSeq.Call()
		return nil
	})
	return snapshot, err
}

func clearBrowserClipboard(sequence uintptr) error {
	return withBrowserClipboard(true, func() error {
		current, _, _ := browserClipboardSeq.Call()
		if current == sequence {
			if ok, _, err := browserEmptyClipboard.Call(); ok == 0 {
				return err
			}
		}
		return nil
	})
}
