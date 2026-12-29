package desktop

import (
	"context"
	"crypto/sha1"

	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"

	"golang.org/x/sys/windows"
)

type StorageRow struct {
	ID        string `json:"id"`
	Group     string `json:"group"`
	Count     int    `json:"count"`
	Bytes     int64  `json:"bytes"`
	Cleanable bool   `json:"cleanable"`
}
type StorageReport struct {
	LegacyDirs []string     `json:"legacyDirs,omitempty"`
	Token      string       `json:"token"`
	Rows       []StorageRow `json:"rows"`
	Skipped    int          `json:"skipped"`
	Auto       bool         `json:"auto"`
}
type StorageResult struct {
	Count   int   `json:"count"`
	Bytes   int64 `json:"bytes"`
	Skipped int   `json:"skipped"`
}

type storageState struct {
	mu    sync.Mutex
	plan  *storageScan
	timer *time.Timer
}
type storageItem struct {
	id, base, name, source string
	info                   fs.FileInfo
}
type storageScan struct {
	snapshotFile    string
	snapshotsByRoot map[string]storedSnapshot
	ctx             context.Context
	report          StorageReport
	rows            map[string]*StorageRow
	files           map[string]storageItem
	seen            map[string]bool
}

func newStorageScan(ctx context.Context) *storageScan {
	if ctx == nil {
		ctx = context.Background()
	}
	return &storageScan{ctx: ctx, rows: map[string]*StorageRow{}, files: map[string]storageItem{}, seen: map[string]bool{}, report: StorageReport{Token: shareID(), Rows: []StorageRow{}}}
}
func storageKey(path string) string { return strings.ToLower(filepath.Clean(path)) }
func storageLinked(st fs.FileInfo) bool {
	return st.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || browserTransferIsReparsePoint(st)
}
func storageDir(path string) bool {
	if !filepath.IsAbs(path) {
		return false
	}
	for p := filepath.Clean(path); ; p = filepath.Dir(p) {
		st, err := os.Lstat(p)
		if err != nil || !st.IsDir() || storageLinked(st) {
			return false
		}
		if filepath.Dir(p) == p {
			return true
		}
	}
}

// A disconnected drive, a renamed parent, a junction or a permission
// error is not evidence that a card directory was removed.
func storageMissing(source string) bool {
	if !filepath.IsAbs(source) || filepath.Clean(source) != source {
		return false
	}
	vol := filepath.VolumeName(source)
	if len(vol) != 2 || vol[1] != ':' {
		return false
	}
	drive, err := windows.UTF16PtrFromString(vol + string(os.PathSeparator))
	if err != nil || windows.GetDriveType(drive) != windows.DRIVE_FIXED {
		return false
	}
	if !storageDir(filepath.Dir(source)) {
		return false
	}
	_, err = os.Lstat(source)
	return errors.Is(err, fs.ErrNotExist)
}

func (s *storageScan) add(path string, st fs.FileInfo, id, group, base, source string) {
	key := storageKey(path)
	if s.seen[key] || !st.Mode().IsRegular() || storageLinked(st) {
		return
	}
	s.seen[key] = true
	row := s.rows[id]
	if row == nil {
		row = &StorageRow{ID: id, Group: group, Cleanable: base != ""}
		s.rows[id] = row
	}
	row.Count++
	row.Bytes += st.Size()
	if base != "" {
		name, err := modRelative(base, path)
		if err == nil {
			s.files[key] = storageItem{id, base, name, source, st}
		}
	}
}
func (s *storageScan) walk(dir string, visit func(string, fs.FileInfo)) {
	if !filepath.IsAbs(dir) || filepath.Dir(dir) == dir {
		return
	}
	if _, err := os.Lstat(dir); errors.Is(err, fs.ErrNotExist) {
		return
	}
	if !storageDir(dir) {
		s.report.Skipped++
		return
	}
	_ = filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if s.ctx.Err() != nil {
			return s.ctx.Err()
		}
		if err != nil {
			s.report.Skipped++
			return nil
		}
		st, err := d.Info()
		if err != nil || storageLinked(st) {
			s.report.Skipped++
			if d.IsDir() {
				return fs.SkipDir
			}
			return nil
		}
		if !st.IsDir() {
			visit(path, st)
		}
		return nil
	})
}
func (s *storageScan) file(path, id, group string) {
	if st, err := os.Lstat(path); err == nil {
		s.add(path, st, id, group, "", "")
	} else if !errors.Is(err, fs.ErrNotExist) {
		s.report.Skipped++
	}
}

var storageHash = regexp.MustCompile("^[0-9a-f]{64}$")
var storageFolder = regexp.MustCompile("_[0-9a-f]{16}$")
var storageThumb = regexp.MustCompile("^[0-9a-f]{40}([0-9a-f]{24})?[.]png$")

// Check that a manifest belongs to this path-derived cache folder.
// Never follow a path from JSON when choosing a deletion target.
func storageOrigin(dir string, custom bool) (string, bool) {
	var source string
	for _, name := range []string{"onion-v3-card-index.json", "scan_manifest.json", "thumbnail_prewarm_manifest.json"} {
		f := filepath.Join(dir, name)
		st, err := os.Lstat(f)
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil || storageLinked(st) || !st.Mode().IsRegular() || st.Size() > 64<<20 {
			return "", false
		}
		var m struct {
			Version      int
			Root, Folder string
			Resource     struct{ Folder string } `json:"resource_index"`
		}
		if readJSON(f, &m) != nil {
			return "", false
		}
		path := m.Root
		if name == "onion-v3-card-index.json" && m.Version != indexVersion {
			return "", false
		}
		if name == "scan_manifest.json" {
			path = m.Resource.Folder
		}
		if name == "thumbnail_prewarm_manifest.json" {
			path = m.Folder
		}
		if !filepath.IsAbs(path) || source != "" && !sameModPath(source, path) {
			return "", false
		}
		sum := sha1.Sum([]byte(path))
		if custom && !strings.HasSuffix(filepath.Base(dir), fmt.Sprintf("_%x", sum[:8])) {
			// Windows short paths can expand when the cache key is computed.
			// Only resolve existing local directories, never a remote manifest path.
			if len(filepath.VolumeName(path)) != 2 || !storageDir(path) {
				return "", false
			}
			canonical, err := filepath.EvalSymlinks(path)
			sum = sha1.Sum([]byte(canonical))
			if err != nil || !strings.HasSuffix(filepath.Base(dir), fmt.Sprintf("_%x", sum[:8])) {
				return "", false
			}
		}
		source = path
	}
	return source, source != ""
}
func (s *storageScan) cards(dir string, custom bool) {
	if _, err := os.Lstat(dir); errors.Is(err, fs.ErrNotExist) {
		return
	}
	if !storageDir(dir) {
		s.report.Skipped++
		return
	}
	source, valid := storageOrigin(dir, custom)
	if !custom {
		valid = valid && sameModPath(source, filepath.Dir(dir))
	}
	stale := custom && valid && storageMissing(source)
	if !custom && valid {
		s.report.LegacyDirs = append(s.report.LegacyDirs, dir)
	}
	s.walk(dir, func(path string, st fs.FileInfo) {
		rel, _ := filepath.Rel(dir, path)
		name := st.Name()
		thumb := filepath.Dir(rel) == "thumbnails" && storageThumb.MatchString(name)
		manifest := rel == "scan_manifest.json" || rel == "thumbnail_prewarm_manifest.json" || rel == "onion-v3-card-index.json"
		switch {
		case valid && (thumb || manifest || rel == "onion-v3-card-index.bin"):
			id := "cardIndex"
			if thumb {
				id = "cardThumbs"
			}
			if !custom {
				id = "legacyCards"
			} else if stale {
				id = "stale"
			}
			// Retain a live manifest if it is needed to identify legacy thumbnail folders.
			if custom && !stale && manifest && name != "onion-v3-card-index.json" {
				s.add(path, st, "cardMeta", "index", "", "")
				return
			}
			s.add(path, st, id, "cache", dir, source)
		case strings.HasPrefix(name, "resource_browser_cache.sqlite3"):
			s.add(path, st, "browserDB", "index", "", "")
		case name == "resource_tags.json":
			s.add(path, st, "preferences", "app", "", "")
		default:
			s.add(path, st, "cardMeta", "index", "", "")
		}
	})
}
func (s *storageScan) browser(a *App, onlyStale bool) []string {
	l := a.library
	l.mu.Lock()
	roots := slices.Clone(l.roots)
	if l.state.Root != "" && !slices.Contains(roots, l.state.Root) {
		roots = append(roots, l.state.Root)
	}
	store := l.store
	l.mu.Unlock()
	if store.perFolder {
		s.snapshots(store.mergedPath())
		parent := filepath.Join(store.browserCacheDir(), "resource_browser_folders")
		if storageDir(parent) {
			entries, err := os.ReadDir(parent)
			if err != nil {
				s.report.Skipped++
			}
			for _, entry := range entries {
				if s.ctx.Err() != nil {
					break
				}
				if entry.IsDir() && storageFolder.MatchString(entry.Name()) {
					s.cards(filepath.Join(parent, entry.Name()), true)
				}
			}
		} else if _, err := os.Lstat(parent); !errors.Is(err, fs.ErrNotExist) {
			s.report.Skipped++
		}
	}
	if !onlyStale {
		// Only inspect known card roots, never search entire drives for old caches.
		known := slices.Clone(roots)
		for _, game := range []string{"kk", "kks"} {
			for _, sub := range settingsGameSubdirs {
				if sub.key == "mods" || sub.key == "bepinex" {
					continue
				}
				p := a.repository.configuredPath(game + "_" + sub.key)
				if base := a.repository.configuredPath(game + "_root"); p == "" && base != "" {
					p = filepath.Join(base, sub.path)
				}
				known = append(known, p)
			}
		}
		checked := map[string]bool{}
		for _, p := range known {
			if filepath.IsAbs(p) && !checked[storageKey(p)] {
				checked[storageKey(p)] = true
				s.cards(filepath.Join(p, ".onion_resource_cache"), false)
			}
		}
		if store.cacheDir != "" {
			s.walk(filepath.Join(store.cacheDir, "OnionProtocol.V3", "indexes"), func(path string, st fs.FileInfo) { s.add(path, st, "cardMeta", "index", "", "") })
		}
	}
	return roots
}
func (s *storageScan) owned(dir, id, ext string) {
	s.walk(dir, func(path string, st fs.FileInfo) {
		name := st.Name()
		parent := filepath.Dir(path)
		expected := sameModPath(parent, dir)
		if id == "packages" {
			expected = sameModPath(filepath.Dir(parent), dir)
		}
		if expected && strings.HasSuffix(name, ext) && storageHash.MatchString(strings.TrimSuffix(name, ext)) {
			s.add(path, st, id, "cache", dir, "")
		} else {
			s.add(path, st, "other", "app", "", "")
		}
	})
}
func (s *storageScan) collect(a *App, assets bool) error {
	roots := s.browser(a, false)
	profile := a.repository.profile
	home := filepath.Dir(profile)
	db := a.repository.indexFile()
	cloud := a.pluginCloudLegacyDir(a.pluginCloudConfig())
	s.owned(a.repository.unityCache(), "modThumbs", ".png")
	s.owned(filepath.Join(profile, "upgrade-catalog-cache"), "manifests", ".json")
	s.owned(filepath.Join(cloud, "packages"), "packages", ".zip")
	s.owned(filepath.Join(profile, "unity-reader-v1"), "packets", ".packet")
	for _, suffix := range []string{"", "-wal", "-shm"} {
		s.file(db+suffix, "modDB", "index")
		s.file(filepath.Join(home, "cache", "resource_browser_cache.sqlite3")+suffix, "browserDB", "index")
	}
	for _, item := range []struct{ path, id, group string }{
		{filepath.Join(filepath.Dir(db), "zipmod_thumbnails"), "legacyMods", "index"},
		{filepath.Join(home, "cache", "resource_thumbnails"), "cardMeta", "index"},
		{filepath.Join(home, "CardBrowser", "indexes"), "cardMeta", "index"},
		{filepath.Join(home, "Archives"), "archives", "history"},
		{filepath.Join(home, "logs"), "logs", "history"},
		{filepath.Join(home, "cleanup_tasks"), "records", "history"},
		{filepath.Join(profile, "model-runtime"), "runtime", "app"},
	} {
		s.walk(item.path, func(path string, st fs.FileInfo) { s.add(path, st, item.id, item.group, "", "") })
	}
	for _, game := range []string{"kk", "kks"} {
		root := a.repository.configuredPath(game + "_root")
		if !filepath.IsAbs(root) {
			continue
		}
		dir := filepath.Join(root, upgradeHistoryDir)
		s.walk(dir, func(path string, st fs.FileInfo) {
			id := "backups"
			if _, err := modRelative(filepath.Join(dir, ".downloads"), path); err == nil {
				id = "downloads"
			}
			s.add(path, st, id, "history", "", "")
		})
	}
	s.walk(home, func(path string, st fs.FileInfo) {
		if strings.EqualFold(filepath.Ext(path), ".json") {
			s.add(path, st, "preferences", "app", "", "")
		} else {
			s.add(path, st, "other", "app", "", "")
		}
	})
	if assets {
		for _, game := range []string{"kk", "kks"} {
			for _, sub := range settingsGameSubdirs {
				root := a.repository.configuredPath(game + "_" + sub.key)
				if root == "" {
					if parent := a.repository.configuredPath(game + "_root"); parent != "" {
						root = filepath.Join(parent, sub.path)
					}
				}
				if sub.key == "bepinex" {
					if root != "" {
						s.walk(filepath.Join(root, "plugins"), func(path string, st fs.FileInfo) { s.add(path, st, "plugins", "assets", "", "") })
					}
				} else if sub.key == "mods" {
					s.mods(root)
				} else {
					roots = append(roots, root)
				}
			}
		}
		for _, k := range []string{"mod_repository", "mod_repository_2"} {
			s.mods(a.repository.configuredPath(k))
		}
		for _, root := range roots {
			s.walk(root, func(path string, st fs.FileInfo) {
				if strings.EqualFold(filepath.Ext(path), ".png") && !strings.Contains(storageKey(path), ".onion_resource_cache"+string(os.PathSeparator)) {
					s.add(path, st, "cards", "assets", "", "")
				}
			})
		}
	}
	if err := s.ctx.Err(); err != nil {
		return err
	}
	for _, row := range s.rows {
		s.report.Rows = append(s.report.Rows, *row)
	}
	slices.SortFunc(s.report.Rows, func(a, b StorageRow) int { return strings.Compare(a.ID, b.ID) })
	return nil
}
func (s *storageScan) mods(root string) {
	s.walk(root, func(path string, st fs.FileInfo) {
		if strings.EqualFold(filepath.Ext(path), ".zipmod") {
			s.add(path, st, "mods", "assets", "", "")
		}
	})
}

func (a *App) StorageAnalyze(includeAssets bool) (StorageReport, error) {
	if !a.storage.mu.TryLock() {
		return StorageReport{}, errors.New("正在处理存储空间，请稍后重试")
	}
	defer a.storage.mu.Unlock()
	prefs, err := a.software.preferences()
	if err != nil {
		return StorageReport{}, err
	}
	s := newStorageScan(a.ctx)
	s.report.Auto = prefs.AutoCleanStale
	if err = s.collect(a, includeAssets); err != nil {
		return StorageReport{}, err
	}
	// Do not keep a potentially very large list of library paths in memory.
	s.seen = nil
	a.storage.plan = s
	return s.report, nil
}

func (a *App) StorageAuto(enabled bool) error {
	return a.updateSoftwarePreferences(func(p *softwarePreferences) { p.AutoCleanStale = enabled })
}

// No paths from the WebView. Compare an explicit snapshot to the current
// configured roots and use a rooted file handle for each final removal.
func (s *storageScan) remove(previous *storageScan, ids []string) StorageResult {
	var result StorageResult
	s.removeSnapshots(previous, ids, &result)
	groups := map[string][]storageItem{}
	for k, old := range previous.files {
		if !slices.Contains(ids, old.id) {
			continue
		}
		now, ok := s.files[k]
		if !ok || now.id != old.id || old.source != now.source || old.info.Size() != now.info.Size() || !old.info.ModTime().Equal(now.info.ModTime()) {
			result.Skipped++
			continue
		}
		groups[now.base] = append(groups[now.base], now)
	}
	for base, files := range groups {
		if s.ctx.Err() != nil || !storageDir(base) {
			result.Skipped += len(files)
			continue
		}
		stale := files[0].id == "stale"
		legacy := files[0].id == "legacyCards"
		if stale || legacy {
			source, ok := storageOrigin(base, stale)
			if !ok || source != files[0].source || (stale && !storageMissing(source)) || (legacy && !sameModPath(source, filepath.Dir(base))) {
				result.Skipped += len(files)
				continue
			}
			// Remove thumbnail files first so a failed operation retains its owner record.
			slices.SortFunc(files, func(x, y storageItem) int { return strings.Compare(filepath.Dir(y.name), filepath.Dir(x.name)) })
		}
		root, err := os.OpenRoot(base)
		if err != nil {
			result.Skipped += len(files)
			continue
		}
		failed := false
		for _, f := range files {
			if s.ctx.Err() != nil || (stale || legacy) && failed && filepath.Dir(f.name) == "." {
				result.Skipped++
				continue
			}
			st, err := root.Lstat(f.name)
			if err != nil || storageLinked(st) || !st.Mode().IsRegular() || st.Size() != f.info.Size() || !st.ModTime().Equal(f.info.ModTime()) || root.Remove(f.name) != nil {
				failed = true
				result.Skipped++
				continue
			}
			result.Count++
			result.Bytes += st.Size()
		}
		root.Close()
		if (stale || legacy) && !failed {
			// Removing a directory is allowed only when empty. Never recurse.
			for _, dir := range []string{filepath.Join(base, "thumbnails"), base} {
				if st, err := os.Lstat(dir); err == nil && st.IsDir() && !storageLinked(st) {
					_ = os.Remove(dir)
				}
			}
		}
	}
	return result
}

func (a *App) StorageClean(token string, ids []string) (out StorageResult, err error) {
	if !a.storage.mu.TryLock() {
		return out, errors.New("存储分析尚未结束")
	}
	defer a.storage.mu.Unlock()
	old := a.storage.plan
	if old == nil || token == "" || token != old.report.Token || len(ids) == 0 {
		return out, errors.New("请重新分析后再清理")
	}
	for _, id := range ids {
		if row := old.rows[id]; row == nil || !row.Cleanable {
			return out, errors.New("该项不支持清理")
		}
	}
	ctx, end, err := a.repository.beginJob("存储空间", "清理缓存", &err)
	if err != nil {
		return out, err
	}
	defer end()
	a.library.mu.Lock()
	running := a.library.state.Running
	a.library.mu.Unlock()
	if running {
		return out, errors.New("请等待卡片扫描完成")
	}
	current := newStorageScan(ctx)
	if err = current.collect(a, false); err != nil {
		return out, err
	}
	a.storage.plan = nil
	return current.remove(old, ids), nil
}

func (a *App) scheduleStorageCleanup(ctx context.Context) {
	if ctx == nil {
		return
	}
	prefs, err := a.software.preferences()
	if err != nil || !prefs.AutoCleanStale {
		return
	}
	a.storage.mu.Lock()
	defer a.storage.mu.Unlock()
	if a.storage.timer != nil {
		a.storage.timer.Stop()
	}
	a.storage.timer = time.AfterFunc(10*time.Second, func() { a.cleanStaleCards(ctx) })
}

func (a *App) cleanStaleCards(ctx context.Context) {
	if ctx.Err() != nil || !a.storage.mu.TryLock() {
		return
	}
	defer a.storage.mu.Unlock()
	prefs, err := a.software.preferences()
	if err != nil || !prefs.AutoCleanStale {
		return
	}
	cacheDir := prefs.BrowserCache
	s := newStorageScan(ctx)
	s.browser(a, true)
	if ctx.Err() != nil || s.rows["stale"] == nil {
		return
	}
	prefs, err = a.software.preferences()
	if err != nil || !prefs.AutoCleanStale || cacheDir != prefs.BrowserCache {
		return
	}
	result := s.remove(s, []string{"stale"})
	if result.Count > 0 {
		a.logs.add("存储空间", "已清理 %d 个失效卡片缓存文件，释放 %d 字节", result.Count, result.Bytes)
	}
}
