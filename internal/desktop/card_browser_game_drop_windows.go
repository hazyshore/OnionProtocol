package desktop

import (
	"encoding/binary"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	browserWMDropFiles = 0x0233
	browserAcceptFiles = 0x0010 // WS_EX_ACCEPTFILES
)

var (
	browserGetCursorPos   = browserClipboardUser.NewProc("GetCursorPos")
	browserWindowAt       = browserClipboardUser.NewProc("WindowFromPoint")
	browserScreenToClient = browserClipboardUser.NewProc("ScreenToClient")
	browserGetClientRect  = browserClipboardUser.NewProc("GetClientRect")
	browserGetStyle       = browserClipboardUser.NewProc("GetWindowLongW")
	browserPostMessage    = browserClipboardUser.NewProc("PostMessageW")
)

type browserPoint struct{ X, Y int32 }

type browserGameTarget struct {
	window windows.HWND
	pid    uint32
	point  browserPoint
	game   string
}

func browserGameName(exe string) string {
	switch strings.ToLower(filepath.Base(exe)) {
	case "koikatu.exe", "koikatsu.exe", "koikatsu party.exe":
		return "KK"
	case "koikatsusunshine.exe":
		return "KKS"
	case "charastudio.exe":
		return "CharaStudio"
	}
	return ""
}

// Resolve the actual window at release in Windows screen coordinates. A
// WebView's CSS pixels cannot be used across monitors with different DPI.
func browserGameUnderCursor() browserGameTarget {
	var point browserPoint
	if ok, _, _ := browserGetCursorPos.Call(uintptr(unsafe.Pointer(&point))); ok == 0 {
		return browserGameTarget{}
	}
	// WindowFromPoint takes POINT by value on Windows x64.
	xy := uint64(uint32(point.X)) | uint64(uint32(point.Y))<<32
	hwnd, _, _ := browserWindowAt.Call(uintptr(xy))
	return browserGameAt(windows.HWND(hwnd), point)
}

func browserGameAt(hwnd windows.HWND, point browserPoint) browserGameTarget {
	var class [64]uint16
	n, err := windows.GetClassName(hwnd, &class[0], int32(len(class)))
	if err != nil || windows.UTF16ToString(class[:n]) != "UnityWndClass" {
		return browserGameTarget{}
	}
	var pid uint32
	if _, err := windows.GetWindowThreadProcessId(hwnd, &pid); err != nil || pid == 0 {
		return browserGameTarget{}
	}
	process, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
	if err != nil {
		return browserGameTarget{}
	}
	defer windows.CloseHandle(process)
	var path [1024]uint16
	length := uint32(len(path))
	if windows.QueryFullProcessImageName(process, 0, &path[0], &length) != nil {
		return browserGameTarget{}
	}
	game := browserGameName(windows.UTF16ToString(path[:length]))
	if game == "" {
		return browserGameTarget{}
	}
	var rect windows.Rect
	if ok, _, _ := browserScreenToClient.Call(uintptr(hwnd), uintptr(unsafe.Pointer(&point))); ok == 0 {
		return browserGameTarget{}
	}
	if ok, _, _ := browserGetClientRect.Call(uintptr(hwnd), uintptr(unsafe.Pointer(&rect))); ok == 0 ||
		point.X < 0 || point.Y < 0 || point.X >= rect.Right || point.Y >= rect.Bottom {
		return browserGameTarget{}
	}
	return browserGameTarget{window: hwnd, pid: pid, point: point, game: game}
}

// The game's Drag & Drop plugin receives WM_DROPFILES and owns the HDROP
// after a successful post. No clipboard, game directory or card is modified.
func (target browserGameTarget) drop(paths []string) (string, error) {
	studio := target.game == "CharaStudio"
	if !studio && len(paths) != 1 {
		return "", errors.New("请一次拖一张卡片到捏人界面")
	}
	var pid uint32
	if _, err := windows.GetWindowThreadProcessId(target.window, &pid); err != nil || pid != target.pid {
		return "", errors.New("游戏窗口已改变，请重新拖放")
	}
	style, _, _ := browserGetStyle.Call(uintptr(target.window), ^uintptr(19)) // GWL_EXSTYLE = -20
	if style&browserAcceptFiles == 0 {
		return "", fmt.Errorf("%s 未启用文件拖放，请检查游戏的 Drag & Drop 插件", target.game)
	}
	data, err := browserEncodeFileDrop(paths)
	if err != nil {
		return "", err
	}
	binary.LittleEndian.PutUint32(data[4:], uint32(target.point.X))
	binary.LittleEndian.PutUint32(data[8:], uint32(target.point.Y))
	handle, err := browserClipboardAlloc(data)
	if err != nil {
		return "", err
	}
	if ok, _, err := browserPostMessage.Call(uintptr(target.window), browserWMDropFiles, handle, 0); ok == 0 {
		browserGlobalFree.Call(handle)
		if errors.Is(err, windows.ERROR_ACCESS_DENIED) {
			return "", errors.New("Windows 拒绝拖放，请用相同权限运行游戏和洋葱协议")
		}
		return "", fmt.Errorf("发送卡片到游戏失败：%w", err)
	}
	if studio {
		return "已发送到工作室，请在工作室中查看读取结果", nil
	}
	return "已发送到 " + target.game + "，请在游戏中查看读取结果", nil
}
