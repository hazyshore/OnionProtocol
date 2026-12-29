package desktop

import (
	"context"
	"encoding/binary"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"
	"unicode/utf16"

	"golang.org/x/sys/windows"
)

type browserRootWatch struct {
	cancel context.CancelFunc
	timer  *time.Timer
	epoch  uint64
}

func (l *library) watchBrowser(ctx context.Context) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.watchContext = ctx
	l.syncBrowserWatchersLocked()
}

func (l *library) stopBrowserWatches() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.watchContext = nil
	l.syncBrowserWatchersLocked()
}

func (l *library) syncBrowserWatchersLocked() {
	roots := l.roots
	if !l.managed && l.state.Root != "" {
		roots = []string{l.state.Root}
	}
	if l.watchContext == nil {
		roots = nil
	}
	for root, watch := range l.watchers {
		if browserRootIndex(roots, root) < 0 {
			watch.cancel()
			if watch.timer != nil {
				watch.timer.Stop()
			}
			delete(l.watchers, root)
		}
	}
	for _, root := range roots {
		if l.watchers[root] != nil {
			continue
		}
		if l.watchers == nil {
			l.watchers = make(map[string]*browserRootWatch)
		}
		ctx, cancel := context.WithCancel(l.watchContext)
		watch := &browserRootWatch{cancel: cancel}
		l.watchers[root] = watch
		go l.runBrowserWatch(ctx, root, watch)
	}
}

func (l *library) runBrowserWatch(ctx context.Context, root string, watch *browserRootWatch) {
	for ctx.Err() == nil {
		err := readFolderNotifications(ctx, root, func(data []byte) {
			names := folderNotificationPaths(data, nil)
			l.mu.Lock()
			defer l.mu.Unlock()
			if l.watchers[root] == watch && (len(names) == 0 || l.hasRelevantBrowserChange(root, names)) {
				l.scheduleBrowserChangeLocked(root, watch)
			}
		})
		if ctx.Err() != nil {
			return
		}
		if errors.Is(err, windows.ERROR_INVALID_FUNCTION) || errors.Is(err, windows.ERROR_NOT_SUPPORTED) {
			l.logs.add("卡片浏览器", "目录不支持自动刷新：%s", root)
			return
		}
		retry := time.NewTimer(2 * time.Second)
		select {
		case <-ctx.Done():
			retry.Stop()
			return
		case <-retry.C:
		}
	}
}

func (l *library) hasRelevantBrowserChange(root string, names []string) bool {
	for _, rel := range names {
		if !filepath.IsLocal(rel) {
			continue
		}
		normal := strings.ToLower(filepath.ToSlash(rel))
		protected := false
		for part := range strings.SplitSeq(normal, "/") {
			if part == ".onion_resource_cache" || strings.HasPrefix(part, ".onion-") {
				protected = true
				break
			}
		}
		if protected {
			continue
		}
		if strings.EqualFold(filepath.Ext(rel), ".png") {
			return true
		}
		path := filepath.Join(root, rel)
		if info, err := os.Stat(path); err == nil && info.IsDir() {
			return true
		}
		value := l.rootCatalogs[root]
		if !l.managed {
			value = l.current
		}
		if value != nil {
			for _, folder := range value.folders {
				if strings.EqualFold(folder.Path, filepath.ToSlash(rel)) {
					return true
				}
			}
		}
	}
	return false
}

func (l *library) scheduleBrowserChangeLocked(root string, watch *browserRootWatch) {
	watch.epoch++
	epoch := watch.epoch
	if watch.timer != nil {
		watch.timer.Stop()
	}
	watch.timer = time.AfterFunc(600*time.Millisecond, func() {
		l.mu.Lock()
		defer l.mu.Unlock()
		if l.watchers[root] == watch && watch.epoch == epoch {
			l.queueBrowserRefreshLocked(root)
		}
	})
}

// nil marks the first successful subscription. A non-nil empty buffer
// means Windows lost individual events and the consumer must reconcile.
func readFolderNotifications(ctx context.Context, root string, notify func([]byte)) error {
	name, err := windows.UTF16PtrFromString(root)
	if err != nil {
		return err
	}
	handle, err := windows.CreateFile(name, windows.FILE_LIST_DIRECTORY, windows.FILE_SHARE_READ|windows.FILE_SHARE_WRITE|windows.FILE_SHARE_DELETE,
		nil, windows.OPEN_EXISTING, windows.FILE_FLAG_BACKUP_SEMANTICS|windows.FILE_FLAG_OVERLAPPED, 0)
	if err != nil {
		return err
	}
	defer windows.CloseHandle(handle)
	changed, err := windows.CreateEvent(nil, 1, 0, nil)
	if err != nil {
		return err
	}
	defer windows.CloseHandle(changed)
	stop, err := windows.CreateEvent(nil, 1, 0, nil)
	if err != nil {
		return err
	}
	defer windows.CloseHandle(stop)
	signalled := make(chan struct{})
	stopCallback := context.AfterFunc(ctx, func() {
		_ = windows.SetEvent(stop)
		close(signalled)
	})
	defer func() {
		if !stopCallback() {
			<-signalled
		}
	}()
	buffer := make([]byte, 32*1024)
	op := &windows.Overlapped{HEvent: changed}
	var memory runtime.Pinner
	memory.Pin(&buffer[0])
	memory.Pin(op)
	defer memory.Unpin()
	const mask = windows.FILE_NOTIFY_CHANGE_FILE_NAME | windows.FILE_NOTIFY_CHANGE_DIR_NAME | windows.FILE_NOTIFY_CHANGE_SIZE | windows.FILE_NOTIFY_CHANGE_LAST_WRITE
	initialized := false
	for ctx.Err() == nil {
		if err := windows.ResetEvent(changed); err != nil {
			return err
		}
		*op = windows.Overlapped{HEvent: changed}
		if err := windows.ReadDirectoryChanges(handle, &buffer[0], uint32(len(buffer)), true, mask, nil, op, 0); err != nil && !errors.Is(err, windows.ERROR_IO_PENDING) {
			return err
		}
		if !initialized {
			notify(nil) // Reconcile changes since the last saved snapshot or a disconnected drive.
			initialized = true
		}
		event, err := windows.WaitForMultipleObjects([]windows.Handle{stop, changed}, false, windows.INFINITE)
		var count uint32
		if err != nil || event != windows.WAIT_OBJECT_0+1 {
			_ = windows.CancelIoEx(handle, op)
			_ = windows.GetOverlappedResult(handle, op, &count, true)
			return errors.Join(err, ctx.Err())
		}
		if err := windows.GetOverlappedResult(handle, op, &count, false); err != nil {
			return err
		}
		notify(buffer[:count])
	}
	return ctx.Err()
}

func folderNotificationPaths(data []byte, accept func(uint32, string) bool) []string {
	var paths []string
	for len(data) >= 12 {
		next, size := int(binary.LittleEndian.Uint32(data)), int(binary.LittleEndian.Uint32(data[8:]))
		if size < 2 || size%2 != 0 || size > len(data)-12 {
			return nil
		}
		words := make([]uint16, size/2)
		for i := range words {
			words[i] = binary.LittleEndian.Uint16(data[12+2*i:])
		}
		name := string(utf16.Decode(words))
		if accept == nil || accept(binary.LittleEndian.Uint32(data[4:]), name) {
			paths = append(paths, name)
		}
		if next == 0 {
			break
		}
		if next < 12+size || next > len(data) {
			return nil
		}
		data = data[next:]
	}
	return paths
}
