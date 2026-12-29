package desktop

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"syscall"

	"golang.org/x/sys/windows"
)

type browserDragReply struct {
	Window windows.HWND
	PID    uint32
	Point  browserPoint
	Game   string
	Error  string
}

// DoDragDrop can block before the first IDropSource callback, preventing
// even Explorer from starting another drag. Run only the shell operation
// in a disposable instance of this executable. The game drop stays in the
// parent. Closing stdin also cancels a stuck drag if the parent exits.
func browserRunDragWorker(paths []string, stop <-chan struct{}) browserDragResult {
	exe, err := os.Executable()
	if err != nil {
		return browserDragResult{err: err}
	}
	cmd := exec.Command(exe, "-card-file-drag")
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: windows.CREATE_NO_WINDOW}
	var out bytes.Buffer
	cmd.Stdout = &out
	input, err := cmd.StdinPipe()
	if err != nil {
		return browserDragResult{err: err}
	}
	defer input.Close()
	if err := cmd.Start(); err != nil {
		return browserDragResult{err: err}
	}
	finished := make(chan struct{})
	defer close(finished)
	go func() {
		select {
		case <-stop:
			input.Close()
		case <-finished:
		}
	}()
	if err := json.NewEncoder(input).Encode(paths); err != nil {
		input.Close()
		_ = cmd.Wait()
		return browserDragResult{err: err}
	}
	if err := cmd.Wait(); err != nil {
		return browserDragResult{err: err}
	}
	var reply browserDragReply
	if err := json.Unmarshal(out.Bytes(), &reply); err != nil {
		return browserDragResult{err: err}
	}
	if reply.Error != "" {
		return browserDragResult{err: errors.New(reply.Error)}
	}
	return browserDragResult{target: browserGameTarget{
		window: reply.Window, pid: reply.PID, point: reply.Point, game: reply.Game,
	}}
}

func runBrowserDragWorker() {
	for _, f := range []*os.File{os.Stdin, os.Stdout} {
		if typ, err := windows.GetFileType(windows.Handle(f.Fd())); err != nil || typ != windows.FILE_TYPE_PIPE {
			return
		}
	}
	var paths []string
	if err := json.NewDecoder(os.Stdin).Decode(&paths); err != nil || len(paths) == 0 || len(paths) > browserTransferLimit {
		return
	}
	source := &browserDropSource{vtable: &browserDropSourceMethods}
	go func() {
		_, _ = io.Copy(io.Discard, os.Stdin)
		source.cancelled.Store(true)
		if !source.handedOff.Load() {
			// This process owns only the pending OLE drag. Exiting frees
			// Windows' drag state even if COM never calls us back.
			os.Exit(0)
		}
	}()
	result := browserRunFileDrag(paths, source)
	t := result.target
	reply := browserDragReply{Window: t.window, PID: t.pid, Point: t.point, Game: t.game}
	if result.err != nil {
		reply.Error = result.err.Error()
	}
	_ = json.NewEncoder(os.Stdout).Encode(reply)
}
