package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

func recycleModFile(path string) error {
	if !filepath.IsAbs(path) || strings.HasPrefix(path, `\\`) {
		return errors.New("回收站只支持本机磁盘上的绝对路径")
	}
	shell := windows.NewLazySystemDLL("shell32.dll")
	volume, err := windows.UTF16PtrFromString(filepath.VolumeName(path) + `\`)
	if err != nil {
		return err
	}
	type binInfo struct {
		Size  uint32
		Bytes int64
		Files int64
	}
	info := binInfo{Size: uint32(unsafe.Sizeof(binInfo{}))}
	if status, _, _ := shell.NewProc("SHQueryRecycleBinW").Call(uintptr(unsafe.Pointer(volume)), uintptr(unsafe.Pointer(&info))); int32(status) != 0 {
		return errors.New("无法确认此磁盘的回收站")
	}
	names, err := windows.UTF16FromString(path)
	if err != nil {
		return err
	}
	names = append(names, 0)
	type fileOperation struct {
		Window   uintptr
		Op       uint32
		From     *uint16
		To       *uint16
		Flags    uint16
		Aborted  int32
		Mappings uintptr
		Title    *uint16
	}
	// Request Explorer's undoable deletion. Keep WANTNUKEWARNING enabled so that
	// Windows must surface a non-recyclable file instead of deleting it silently.
	op := fileOperation{Op: 3, From: &names[0], Flags: 0x0040 | 0x4000 | 0x0400 | 0x0004}
	status, _, _ := shell.NewProc("SHFileOperationW").Call(uintptr(unsafe.Pointer(&op)))
	runtime.KeepAlive(names)
	if status != 0 || op.Aborted != 0 {
		return fmt.Errorf("回收站操作未完成（%d）", status)
	}
	if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
		return errors.New("文件没有离开原目录")
	}
	return nil
}

var modGameProcesses = []string{
	"charastudio.exe", "koikatu.exe", "koikatsu.exe", "koikatsu party.exe",
	"koikatsu party vr.exe", "koikatsusunshine.exe", "koikatuvr.exe",
}

func ensureModGamesClosed() error {
	return ensureGameProcessesClosed("", modGameProcesses)
}

func processOutsideGame(pid uint32, root string) bool {
	process, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
	if err != nil {
		return false
	}
	defer windows.CloseHandle(process)
	var path [32768]uint16
	length := uint32(len(path))
	if windows.QueryFullProcessImageName(process, 0, &path[0], &length) != nil {
		return false
	}
	dir := filepath.Dir(windows.UTF16ToString(path[:length]))
	return !sameModPath(upgradeLongPath(dir), upgradeLongPath(root))
}

func ensureGameProcessesClosed(root string, names []string) error {
	snapshot, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return fmt.Errorf("无法确认游戏进程状态：%w", err)
	}
	defer windows.CloseHandle(snapshot)
	var entry windows.ProcessEntry32
	entry.Size = uint32(unsafe.Sizeof(entry))
	for err = windows.Process32First(snapshot, &entry); err == nil; err = windows.Process32Next(snapshot, &entry) {
		name := windows.UTF16ToString(entry.ExeFile[:])
		if slices.Contains(names, strings.ToLower(name)) {
			if root != "" && processOutsideGame(entry.ProcessID, root) {
				continue
			}
			return fmt.Errorf("请先关闭游戏或工作室：%s", name)
		}
	}
	if !errors.Is(err, windows.ERROR_NO_MORE_FILES) {
		return fmt.Errorf("无法确认游戏进程状态：%w", err)
	}
	return nil
}

func modSystemMemory() (total, available int64) {
	kernel := windows.NewLazySystemDLL("kernel32.dll")
	var state struct {
		Size      uint32
		Load      uint32
		Total     uint64
		Available uint64
		Rest      [5]uint64
	}
	state.Size = uint32(unsafe.Sizeof(state))
	if ok, _, _ := kernel.NewProc("GlobalMemoryStatusEx").Call(uintptr(unsafe.Pointer(&state))); ok != 0 {
		return int64(state.Total), int64(state.Available)
	}
	return 0, 0
}

func moveModNoReplace(source, target string) error {
	// The move can cross volumes for the external repository. Omit REPLACE_EXISTING
	// so an occupied destination always remains intact.
	from, err := windows.UTF16PtrFromString(source)
	if err != nil {
		return err
	}
	to, err := windows.UTF16PtrFromString(target)
	if err != nil {
		return err
	}
	return windows.MoveFileEx(from, to, windows.MOVEFILE_COPY_ALLOWED|windows.MOVEFILE_WRITE_THROUGH)
}

func (r *modRepository) reveal(ctx context.Context, id string) error {
	row, err := r.find(ctx, id)
	if err != nil {
		return err
	}
	return showModFile(row)
}

func showModFile(row ModRow) error {
	file, err := modOpenIndexed(row)
	if err != nil {
		return err
	}
	_ = file.Close()
	system, err := windows.GetWindowsDirectory()
	if err != nil {
		return err
	}
	command := exec.Command(filepath.Join(system, "explorer.exe"))
	command.SysProcAttr = &syscall.SysProcAttr{CmdLine: `explorer.exe /select,"` + row.Path + `"`}
	if err := command.Start(); err != nil {
		return err
	}
	return command.Process.Release()
}
