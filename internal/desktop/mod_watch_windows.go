package desktop

import (
	"context"
	"database/sql"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type modIndexNotice struct {
	Source   string `json:"source"`
	Label    string `json:"label"`
	Game     string `json:"game"`
	Added    int    `json:"added"`
	Replaced int    `json:"replaced"`
	Removed  int    `json:"removed"`
	Invalid  int    `json:"invalid"`
	Failed   bool   `json:"failed"`
	scan     *modScanSource
}

type modWatcher struct {
	cancel context.CancelFunc
	done   chan struct{}
	reload chan struct{}
	emit   func(modIndexNotice)
	delay  time.Duration
}

// A burst of writes to one zipmod or a whole copied folder is one refresh.
// Keep reading Windows notifications while a previous batch is being indexed.
type modWatchRoot struct {
	cancel context.CancelFunc
	root   string
	wake   chan struct{}
	mu     sync.Mutex
	paths  map[string]bool
	ready  chan struct{}
}

func (a *App) startModWatch(ctx context.Context) {
	a.repository.watchMods(ctx, 1800*time.Millisecond, func(n modIndexNotice) {
		if n.scan != nil {
			a.model.refreshPreviewMods(*n.scan)
			n.scan = nil
		}
		runtime.EventsEmit(ctx, "onion:mods-indexed", n)
	})
}

// Reuse the scan for an open parts library. Its live list ranks duplicate
// packages differently from the repository, so keep its own resolver.
func (m *modelPreview) refreshPreviewMods(scan modScanSource) {
	idx := &m.kkIndex
	switch scan.Source.Key {
	case "kk_mods":
	case "kks_mods":
		idx = &m.kksIndex
	default:
		return
	}
	idx.Lock()
	if idx.catalog == nil || !sameModPath(idx.root, scan.Source.Root) {
		idx.Unlock()
		return
	}
	migration := idx.migration
	idx.until = time.Time{}
	idx.Unlock()
	catalog := makePreviewCatalog(scan, migration)
	stat, err := os.Stat(scan.Source.Root)
	idx.Lock()
	defer idx.Unlock()
	if err == nil && idx.until.IsZero() && idx.migration == migration && sameModPath(idx.root, scan.Source.Root) {
		idx.catalog, idx.stamp, idx.until = catalog, stat.ModTime(), time.Now().Add(45*time.Second)
	}
}

func (r *modRepository) watchMods(parent context.Context, delay time.Duration, emit func(modIndexNotice)) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.modWatch != nil {
		return
	}
	ctx, cancel := context.WithCancel(parent)
	w := &modWatcher{cancel: cancel, done: make(chan struct{}), reload: make(chan struct{}, 1), emit: emit, delay: delay}
	r.modWatch = w
	go r.watchModSources(ctx, w)
}

func (r *modRepository) reloadModWatchLocked() {
	if w := r.modWatch; w != nil {
		select {
		case w.reload <- struct{}{}:
		default:
		}
	}
}

func (r *modRepository) stopModWatch() {
	r.mu.Lock()
	w := r.modWatch
	r.modWatch = nil
	r.mu.Unlock()
	if w != nil {
		w.cancel()
		<-w.done
	}
}

func (r *modRepository) watchModSources(ctx context.Context, w *modWatcher) {
	defer close(w.done)
	var workers sync.WaitGroup
	defer workers.Wait()
	roots := make(map[string]*modWatchRoot)
	for ctx.Err() == nil {
		db, err := r.connection()
		var sources []ModSource
		if err == nil {
			sources, err = r.modWatchSources(ctx, db)
		}
		if err != nil {
			r.logs.add("Mod 仓库", "无法读取自动索引来源 · %v", err)
			select {
			case <-ctx.Done():
				return
			case <-w.reload:
			case <-time.After(30 * time.Second):
			}
			continue
		}
		live := make(map[string]bool)
		for _, s := range sources {
			live[s.Key] = true
			if old := roots[s.Key]; old != nil && sameModPath(s.Root, old.root) {
				continue
			}
			if old := roots[s.Key]; old != nil {
				old.cancel()
			}
			child, cancel := context.WithCancel(ctx)
			watch := newModWatchRoot(s.Root, cancel)
			roots[s.Key] = watch
			workers.Add(1)
			go func() {
				defer workers.Done()
				r.runModWatch(child, w, s, watch)
			}()
		}
		for key, watch := range roots {
			if !live[key] {
				watch.cancel()
				delete(roots, key)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-w.reload:
		}
	}
}

func (r *modRepository) modWatchSources(ctx context.Context, db *sql.DB) ([]ModSource, error) {
	sources, err := r.sources(ctx, db)
	if err != nil {
		return nil, err
	}
	seen := make(map[string]bool)
	var active []ModSource
	for _, s := range sources {
		if s.Root == "" && (s.Game == "kk" || s.Game == "kks") {
			if root := r.configuredPath(s.Game + "_root"); root != "" {
				s.Root = filepath.Join(root, "mods")
			}
		}
		key := normalizedModKey(s.Root)
		if filepath.IsAbs(s.Root) && !seen[key] {
			active = append(active, s)
			seen[key] = true
		}
	}
	return active, nil
}

func newModWatchRoot(root string, cancel context.CancelFunc) *modWatchRoot {
	return &modWatchRoot{root: root, cancel: cancel, wake: make(chan struct{}, 1), ready: make(chan struct{})}
}

func modNotification(action uint32, name string) bool {
	if !filepath.IsLocal(name) {
		return false
	}
	for dir := range strings.SplitSeq(filepath.ToSlash(name), "/") {
		if strings.EqualFold(dir, "_DuplicateArchive") || strings.EqualFold(dir, "OnionProtocol_Backups") {
			return false
		}
	}
	// A file write also modifies its parent directory. Only name events
	// can move a whole subtree in or out of the index.
	return isModArchive(name) || action != windows.FILE_ACTION_MODIFIED
}

func (watch *modWatchRoot) listen(ctx context.Context) {
	initialized := false
	for ctx.Err() == nil {
		err := readFolderNotifications(ctx, watch.root, func(data []byte) {
			if data == nil && !initialized {
				initialized = true
				close(watch.ready)
				return
			}
			paths := folderNotificationPaths(data, modNotification)
			if len(data) > 0 && len(paths) == 0 {
				return
			}
			watch.mu.Lock()
			if watch.paths == nil {
				watch.paths = make(map[string]bool)
			}
			if len(paths) == 0 {
				watch.paths[""] = true
			}
			for _, name := range paths {
				if len(watch.paths) >= 4096 {
					watch.paths[""] = true
					break
				}
				watch.paths[name] = true
			}
			watch.mu.Unlock()
			select {
			case watch.wake <- struct{}{}:
			default:
			}
		})
		if ctx.Err() != nil || errors.Is(err, windows.ERROR_INVALID_FUNCTION) || errors.Is(err, windows.ERROR_NOT_SUPPORTED) {
			return
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(5 * time.Second):
		}
	}
}

func (r *modRepository) runModWatch(ctx context.Context, w *modWatcher, s ModSource, watch *modWatchRoot) {
	stopped := make(chan struct{})
	go func() { defer close(stopped); watch.listen(ctx) }()
	defer func() { watch.cancel(); <-stopped }()
	timer := time.NewTimer(time.Hour)
	timer.Stop()
	defer timer.Stop()
	var pending map[string]bool
	attempts := 0
	for {
		select {
		case <-ctx.Done():
			return
		case <-stopped:
			return
		case <-watch.wake:
			attempts = 0
			timer.Reset(w.delay)
		case <-timer.C:
			watch.mu.Lock()
			if pending == nil {
				pending = watch.paths
			} else {
				for name := range watch.paths {
					pending[name] = true
				}
			}
			watch.paths = nil
			watch.mu.Unlock()
			if len(pending) == 0 {
				continue
			}
			db, err := r.connection()
			if err == nil && !modPathsRelevant(ctx, db, s.Root, pending) {
				pending = nil
				continue
			}
			var result modIndexNotice
			if err == nil {
				job, done, busy := r.startJob(ctx, "Mod 仓库", "自动更新 "+s.Label+" 索引", &err, true)
				if busy != nil {
					timer.Reset(w.delay)
					continue
				}
				// Recheck after acquiring the job. Settings may have switched
				// the index or a source while this batch was waiting.
				db, err = r.connection()
				if err == nil {
					var sources []ModSource
					sources, err = r.modWatchSources(job, db)
					for _, current := range sources {
						if current.Key == s.Key && sameModPath(current.Root, s.Root) {
							result, err = r.refreshModSource(job, db, current, pending, attempts < 2)
							break
						}
					}
				}
				done()
			}
			if ctx.Err() != nil {
				return
			}
			if err != nil {
				attempts++
				if attempts <= 2 {
					timer.Reset(2 * w.delay)
					continue
				}
				r.logs.add("Mod 仓库", "自动更新失败 · %s · %v", s.Label, err)
				result = modIndexNotice{Source: s.Key, Label: s.Label, Game: s.Game, Failed: true}
			}
			if result.Source != "" {
				w.emit(result)
			}
			pending = nil
			attempts = 0
		}
	}
}

// An imported directory may arrive as just one rename. Ignore ordinary
// downloads and temporary files, including a database kept under a Mod root.
func modPathsRelevant(ctx context.Context, db *sql.DB, root string, paths map[string]bool) bool {
	for name := range paths {
		if name == "" || isModArchive(name) {
			return true
		}
	}
	for name := range paths {
		if ctx.Err() != nil {
			return false
		}
		path := filepath.Join(root, name)
		if stat, err := os.Lstat(path); err == nil {
			if !stat.IsDir() || stat.Mode()&os.ModeSymlink != 0 {
				continue
			}
			found := false
			_ = filepath.WalkDir(path, func(_ string, d fs.DirEntry, err error) error {
				if ctx.Err() != nil {
					return fs.SkipAll
				}
				if err != nil {
					return nil
				}
				if d.IsDir() && (strings.EqualFold(d.Name(), "_DuplicateArchive") || strings.EqualFold(d.Name(), "OnionProtocol_Backups")) {
					return fs.SkipDir
				}
				if !d.IsDir() && isModArchive(d.Name()) {
					found = true
					return fs.SkipAll
				}
				return nil
			})
			if found {
				return true
			}
		} else {
			prefix := normalizedModKey(path) + string(filepath.Separator)
			var one int
			err := db.QueryRowContext(ctx, `SELECT 1 FROM zipmod_cache WHERE root=? AND path>=? AND path<? LIMIT 1`, normalizedModKey(root), prefix, prefix+"\U0010ffff").Scan(&one)
			if !errors.Is(err, sql.ErrNoRows) {
				return true
			}
		}
	}
	return false
}

func (r *modRepository) refreshModSource(ctx context.Context, db *sql.DB, s ModSource, paths map[string]bool, retryInvalid bool) (modIndexNotice, error) {
	var notice modIndexNotice
	delta := &modScanDelta{force: make(map[string]bool)}
	for name := range paths {
		if isModArchive(name) {
			delta.force[normalizedModKey(filepath.Join(s.Root, name))] = true
		}
	}
	var previous string
	err := db.QueryRowContext(ctx, `SELECT source_root FROM zipmod_global_sources WHERE source_key=?`, s.Key).Scan(&previous)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return notice, err
	}
	if previous == "" || !sameModPath(previous, s.Root) {
		delta = nil
	}
	scan, cache, err := r.scanModFiles(ctx, db, s, nil, true, delta)
	if err != nil {
		return notice, err
	}
	if delta != nil && len(cache) == 0 && len(delta.removed) == 0 {
		return notice, nil
	}
	if retryInvalid {
		for path, item := range cache {
			if !item.OK && (delta != nil || paths[item.Relative]) {
				return notice, errors.New("正在等待 Mod 文件写入完成：" + path)
			}
		}
	}
	if err = commitModSource(ctx, db, scan, cache, delta); err != nil {
		return notice, err
	}
	r.mu.Lock()
	clear(r.plans)
	r.mu.Unlock()
	notice = modIndexNotice{Source: s.Key, Label: s.Label, Game: s.Game, scan: &scan}
	if delta != nil {
		notice.Added, notice.Replaced, notice.Removed, notice.Invalid = delta.added, delta.replaced, len(delta.removed), delta.invalid
	} else {
		for _, item := range cache {
			if !item.OK {
				notice.Invalid++
			}
		}
	}
	return notice, nil
}

// A replacement can change its GUID, migration aliases or duplicate winner.
// Compare resolved paths before writing so untouched records keep their age.
func reconcileModGUIDs(ctx context.Context, tx *sql.Tx, scan modScanSource, changed map[string]modFileCache) (map[string]bool, error) {
	rows, err := tx.QueryContext(ctx, `SELECT guid,path FROM zipmod_global_index WHERE source_key=?`, scan.Source.Key)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	keep := make(map[string]bool, len(scan.Index))
	var remove []string
	for rows.Next() {
		var guid, path string
		if err = rows.Scan(&guid, &path); err != nil {
			return nil, err
		}
		_, touched := changed[normalizedModKey(path)]
		if next, exists := scan.Index[guid]; exists && !touched && next.Path == path {
			keep[guid] = true
		} else {
			remove = append(remove, guid)
		}
	}
	if err = rows.Err(); err != nil {
		return nil, err
	}
	for _, guid := range remove {
		if _, err = tx.ExecContext(ctx, `DELETE FROM zipmod_global_index WHERE source_key=? AND guid=?`, scan.Source.Key, guid); err != nil {
			return nil, err
		}
	}
	return keep, nil
}
