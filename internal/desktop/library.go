package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

const pageSize = 48

type Card struct {
	ID       string    `json:"id"`
	Name     string    `json:"name"`
	File     string    `json:"file"`
	Root     string    `json:"root,omitempty"`
	Kind     string    `json:"kind"`
	Game     string    `json:"game"`
	Version  string    `json:"version,omitempty"`
	Bytes    int64     `json:"bytes"`
	Modified time.Time `json:"modified"`
	Width    int       `json:"width"`
	Height   int       `json:"height"`
	Tags     []string  `json:"tags,omitempty"`

	pngBytes int64
	search   string
}

type ScanStatus struct {
	Root     string   `json:"root"`
	Roots    []string `json:"roots,omitempty"`
	Revision int      `json:"revision"`
	Running  bool     `json:"running"`
	Canceled bool     `json:"canceled"`
	Cached   bool     `json:"cached"`
	Scanned  int      `json:"scanned"`
	Reused   int      `json:"reused"`
	Found    int      `json:"found"`
	Skipped  int      `json:"skipped"`
	Error    string   `json:"error,omitempty"`
	Warning  string   `json:"warning,omitempty"`
}

type BrowsePage struct {
	Cards    []Card          `json:"cards"`
	Counts   map[string]int  `json:"counts"`
	Total    int             `json:"total"`
	First    int             `json:"first"`
	Page     int             `json:"page"`
	Pages    int             `json:"pages"`
	Revision int             `json:"revision"`
	Folders  []BrowserFolder `json:"folders,omitempty"`
}

type BrowserFolder struct {
	Path  string `json:"path"`
	Count int    `json:"count"`
	Root  string `json:"root,omitempty"`
}

type indexedFile struct {
	Bytes    int64         `json:"bytes"`
	Modified time.Time     `json:"modified"`
	Card     *cardMetadata `json:"card,omitempty"`
}

type cardMetadata struct {
	Kind     string `json:"kind"`
	Game     string `json:"game,omitempty"`
	Version  string `json:"version,omitempty"`
	Width    int    `json:"width"`
	Height   int    `json:"height"`
	PNGBytes int64  `json:"pngBytes"`
	Title    string `json:"title,omitempty"`
	Nickname string `json:"nickname,omitempty"`
}

type catalog struct {
	scan         *cardScanSummary
	totalBytes   int64
	resolvedRoot string
	files        map[string]indexedFile
	byID         map[string]Card
	byName       []Card
	byDate       []Card
	bySize       []Card
	counts       map[string]int
	folders      []BrowserFolder
}

type library struct {
	mu            sync.Mutex
	state         ScanStatus
	current       *catalog // Immutable once published.
	collection    *catalog
	rootCatalogs  map[string]*catalog
	roots         []string
	pendingRoots  []string
	refreshRoots  map[string]bool
	watchContext  context.Context
	watchers      map[string]*browserRootWatch
	managed       bool
	cancel        context.CancelFunc
	scanID        int
	thumbJobs     chan struct{}
	store         indexStore
	workers       int
	folderWarning string
	logs          *runtimeLog
}

func newLibrary(profileDir string) *library {
	return &library{thumbJobs: make(chan struct{}, 3), store: indexStore{dir: profileDir}, workers: 6}
}

func (l *library) configureScan(cache string, workers int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.store.cacheDir, l.workers = cache, workers
	l.store.perFolder = true
}

func (l *library) status() ScanStatus {
	l.mu.Lock()
	defer l.mu.Unlock()
	state := l.state
	if l.managed {
		state.Roots = append([]string(nil), l.roots...)
	}
	return state
}

func (l *library) restore(path string) {
	if path != "" {
		l.open(path, true)
		return
	}
	l.mu.Lock()
	store := l.store
	l.mu.Unlock()
	var settings browserSettings
	_ = readJSON(filepath.Join(store.dir, "settings.json"), &settings)
	if settings.Managed {
		_ = l.registerBrowserRoots(settings.Roots, false)
		return
	}
	if store.perFolder {
		roots := store.legacyBrowserRoots()
		if len(roots) > 0 {
			_ = l.addBrowserRoots(append(roots, settings.LastFolder))
			return
		}
	}
	folder, err := store.lastFolder()
	if err == nil {
		l.open(folder, false)
	} else if !errors.Is(err, fs.ErrNotExist) {
		l.mu.Lock()
		l.state.Warning = "无法读取上次打开的文件夹，请重新选择。"
		l.logs.add("卡片浏览器", "%s", l.state.Warning)
		l.mu.Unlock()
	}
}

func (l *library) open(path string, remember bool) {
	root, err := filepath.Abs(path)
	l.mu.Lock()
	defer l.mu.Unlock()
	if err != nil {
		l.state.Error = "无法打开此文件夹。"
		l.logs.add("卡片浏览器", "%s", l.state.Error)
		return
	}
	l.openLocked(root, remember)
}

func (l *library) openLocked(root string, remember bool) {
	if remember {
		l.folderWarning = ""
		if l.store.remember(root) != nil {
			l.folderWarning = "无法保存打开的文件夹，下次启动可能需要重新选择。"
		}
	}
	if root == l.state.Root && (l.current != nil || l.state.Running) {
		if remember {
			l.state.Warning = l.folderWarning
		}
		return
	}

	if l.cancel != nil {
		l.cancel()
		l.cancel = nil
		l.logs.add("卡片浏览器", "切换目录，已停止原目录扫描")
	}
	l.scanID++
	l.current = nil
	l.state = ScanStatus{Root: root, Revision: l.state.Revision + 1, Warning: l.folderWarning}
	l.syncBrowserWatchersLocked()
	l.logs.add("卡片浏览器", "已打开目录 %s", root)
	if l.folderWarning != "" {
		l.logs.add("卡片浏览器", "%s", l.folderWarning)
	}
	if cached := l.rootCatalogs[root]; cached != nil {
		l.current = cached
		l.state.Found = len(cached.byName)
		l.state.Cached = true
		return
	}
	if snapshot, err := l.store.loadBrowserSnapshot(root); err == nil {
		cached := buildCatalogWithFolders(root, snapshot.Files, snapshot.Folders)
		cached.scan = snapshot.Scan
		l.publishCatalogLocked(root, cached)
		l.state.Found = len(l.current.byName)
		l.state.Cached = true
		l.logs.add("卡片浏览器", "已读取上次索引，包含 %d 张卡片", l.state.Found)
		return
	}
	l.startScanLocked()
}

func (l *library) refresh() {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.state.Root != "" && !l.state.Running {
		l.startScanLocked()
	}
}

func (l *library) startScanLocked() {
	var previous map[string]indexedFile
	found := 0
	if l.current != nil {
		previous = l.current.files
		found = len(l.current.byName)
	}
	l.scanID++
	id := l.scanID
	l.state = ScanStatus{
		Root: l.state.Root, Revision: l.state.Revision + 1, Running: true,
		Found: found, Cached: l.state.Cached, Warning: l.folderWarning,
	}
	ctx, cancel := context.WithCancel(context.Background())
	l.cancel = cancel
	l.logs.add("卡片浏览器", "开始扫描 PNG 卡片")
	go l.scan(ctx, id, l.state.Root, previous, l.store, l.workers)
}

func (l *library) cancelScan() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.pendingRoots = nil
	l.refreshRoots = nil
	if l.cancel != nil {
		l.cancel()
		l.cancel = nil
		l.scanID++
		l.state.Running = false
		l.state.Canceled = true
		l.logs.add("卡片浏览器", "扫描已停止")
		l.state.Revision++
		l.state.Found = 0
		if l.current != nil {
			l.state.Found = len(l.current.byName)
		}
	}
}

func (l *library) scan(ctx context.Context, id int, path string, previous map[string]indexedFile, store indexStore, workers int) {
	started := time.Now()
	progress := ScanStatus{}
	var lastLog time.Time
	publish := func() {
		l.mu.Lock()
		defer l.mu.Unlock()
		if l.scanID == id {
			l.state.Scanned, l.state.Found = progress.Scanned, progress.Found
			l.state.Reused, l.state.Skipped = progress.Reused, progress.Skipped
			if now := time.Now(); now.Sub(lastLog) >= 5*time.Second {
				l.logs.add("卡片浏览器", "已检查 %d 张 PNG，识别 %d 张卡片", progress.Scanned, progress.Found)
				lastLog = now
			}
		}
	}
	var folders []string
	legacy := readV2BrowserEntries(store.legacyResourceDatabase(), path)
	files, err := scanBrowserDirectory(ctx, path, previous, &progress, publish, func(name string) { folders = append(folders, name) }, legacy, workers)
	if ctx.Err() != nil {
		return
	}
	var result *catalog
	var target, staged string
	var saveErr error
	if err == nil {
		result = buildCatalogWithFolders(path, files, folders)
		added := 0
		for i := range result.byName {
			if previous[result.byName[i].File].Card == nil {
				added++
			}
		}
		result.scan = &cardScanSummary{Completed: time.Now().UnixMilli(), ElapsedMS: time.Since(started).Milliseconds(), Added: added}
		target = store.indexPath(path)
		snapshot := indexSnapshot{Version: indexVersion, Root: path, Files: files, Folders: folders, Scan: result.scan}
		staged, saveErr = stageJSON(target, snapshot)
		if saveErr != nil && store.perFolder && store.cacheDir == "" {
			target = store.profileIndexPath(path)
			staged, saveErr = stageJSON(target, snapshot)
		}
		if staged != "" {
			defer os.Remove(staged)
		}
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.scanID != id {
		return
	}
	l.cancel()
	l.cancel = nil
	l.state.Running = false
	l.state.Revision++
	l.state.Scanned, l.state.Reused, l.state.Skipped = progress.Scanned, progress.Reused, progress.Skipped
	if err != nil {
		l.state.Error = "无法读取此文件夹，请检查路径和访问权限。"
		l.logs.add("卡片浏览器", "扫描失败：%v", err)
		l.state.Found = 0
		if l.current != nil {
			l.state.Found = len(l.current.byName)
		}
		l.advanceBrowserRootsLocked()
		return
	}
	if saveErr == nil {
		saveErr = os.Rename(staged, target)
	}
	if saveErr != nil && l.state.Warning == "" {
		l.state.Warning = "无法保存这次的索引，下次启动可能需要重新扫描。"
	}
	if saveErr != nil {
		l.logs.add("卡片浏览器", "索引保存失败：%v", saveErr)
	}
	l.state.Found = progress.Found
	l.state.Cached = false
	l.publishCatalogLocked(path, result)
	l.logs.add("卡片浏览器", "扫描完成，检查 %d 张 PNG，识别 %d 张卡片，复用 %d 项，跳过 %d 项", progress.Scanned, progress.Found, progress.Reused, progress.Skipped)
	l.advanceBrowserRootsLocked()
}

func scanDirectory(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus, publish func(), workerCount ...int) (map[string]indexedFile, error) {
	return scanBrowserDirectory(ctx, path, previous, progress, publish, nil, nil, workerCount...)
}

func scanBrowserDirectory(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus, publish func(), folder func(string), legacy map[string]v2BrowserEntry, workerCount ...int) (map[string]indexedFile, error) {
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	files := make(map[string]indexedFile, len(previous))
	workers := 1
	if len(workerCount) > 0 {
		workers = max(1, min(8, workerCount[0]))
	}
	type candidate struct {
		name string
		info fs.FileInfo
	}
	jobs := make(chan candidate, workers)
	var group sync.WaitGroup
	var results sync.Mutex
	lastPublish := time.Now()
	parse := func(name string, info fs.FileInfo) {
		value, reused := previous[name]
		reused = reused && value.Bytes == info.Size() && value.Modified.Equal(info.ModTime())
		var parseErr error
		if !reused {
			value = indexedFile{Bytes: info.Size(), Modified: info.ModTime()}
			value.Card, parseErr = inspectCard(root, name, info)
		}
		if parseErr == nil {
			if meta := readBrowserMetadata(root, name, info, value.Card, legacy[name]); meta != nil {
				value.Card = meta
			}
		}
		results.Lock()
		defer results.Unlock()
		progress.Scanned++
		if parseErr != nil {
			progress.Skipped++
		} else {
			files[name] = value
			if reused {
				progress.Reused++
			}
			if value.Card != nil {
				progress.Found++
			}
		}
		if time.Since(lastPublish) >= 180*time.Millisecond {
			publish()
			lastPublish = time.Now()
		}
	}
	for range workers {
		group.Add(1)
		go func() {
			defer group.Done()
			for job := range jobs {
				if ctx.Err() != nil {
					return
				}
				parse(job.name, job.info)
			}
		}()
	}
	err = fs.WalkDir(root.FS(), ".", func(name string, entry fs.DirEntry, walkErr error) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if walkErr != nil {
			if name != "." && errors.Is(walkErr, fs.ErrNotExist) {
				return nil
			}
			return walkErr
		}
		const link = fs.ModeSymlink | fs.ModeIrregular
		if entry.IsDir() && strings.EqualFold(entry.Name(), ".onion_resource_cache") && name != "." {
			return fs.SkipDir
		}
		if entry.IsDir() && name != "." && folder != nil {
			folder(name)
		}
		if entry.Type()&link != 0 || entry.IsDir() || !strings.EqualFold(filepath.Ext(name), ".png") {
			return nil
		}
		info, err := entry.Info()
		if err != nil || !info.Mode().IsRegular() {
			results.Lock()
			progress.Scanned++
			progress.Skipped++
			results.Unlock()
			return nil
		}
		select {
		case jobs <- candidate{name, info}:
		case <-ctx.Done():
			return ctx.Err()
		}
		return nil
	})
	close(jobs)
	group.Wait()
	if err != nil {
		return files, err
	}
	return files, ctx.Err()
}

func makeCard(root, name string, file indexedFile) Card {
	fileName := filepath.Base(name)
	metadata := file.Card
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%d\x00%d", root, name, file.Bytes, file.Modified.UnixNano())))
	return Card{
		ID: hex.EncodeToString(sum[:16]), Name: strings.TrimSuffix(fileName, filepath.Ext(fileName)),
		File: name, Root: root, Bytes: file.Bytes, Modified: file.Modified,
		search: strings.ToLower(strings.Join([]string{name, metadata.Game, metadata.Kind, shareCardCategory(metadata.Kind), metadata.Title, metadata.Nickname}, " ")),
		Kind:   metadata.Kind, Game: metadata.Game, Version: metadata.Version,
		Width: metadata.Width, Height: metadata.Height, pngBytes: metadata.PNGBytes,
	}
}

func buildCatalog(root string, files map[string]indexedFile) *catalog {
	return buildCatalogWithFolders(root, files, nil)
}

func buildCatalogWithFolders(root string, files map[string]indexedFile, folders []string) *catalog {
	c := &catalog{files: files, byID: make(map[string]Card), counts: make(map[string]int)}
	// Legacy snapshots may use a Windows short path for a registered folder.
	// Resolve once per catalog, keeping the stored paths and card IDs intact.
	c.resolvedRoot, _ = filepath.EvalSymlinks(root)
	if c.resolvedRoot == "" {
		c.resolvedRoot = root
	}
	byFolder := map[string]int{}
	for _, folder := range folders {
		byFolder[folder] = 0
	}
	for name, file := range files {
		if file.Card == nil {
			continue
		}
		card := makeCard(root, name, file)
		c.byID[card.ID] = card
		c.byName = append(c.byName, card)
		c.totalBytes += card.Bytes
		c.counts[card.Kind]++
		if card.Game != "" {
			c.counts[card.Game]++
		}
		c.counts["all"]++
		byFolder[path.Dir(name)]++
		for parent := path.Dir(name); parent != "." && parent != "/"; parent = path.Dir(parent) {
			if _, ok := byFolder[parent]; !ok {
				byFolder[parent] = 0
			}
		}
	}
	for name, count := range byFolder {
		c.folders = append(c.folders, BrowserFolder{Path: name, Count: count})
	}
	sort.Slice(c.folders, func(i, j int) bool { return c.folders[i].Path < c.folders[j].Path })
	sortBrowserCatalog(c)
	return c
}

func sortBrowserCatalog(c *catalog) {
	sort.Slice(c.byName, func(i, j int) bool {
		left, right := strings.ToLower(c.byName[i].Name), strings.ToLower(c.byName[j].Name)
		if left == right {
			return filepath.Join(c.byName[i].Root, c.byName[i].File) < filepath.Join(c.byName[j].Root, c.byName[j].File)
		}
		return left < right
	})
	c.byDate = append([]Card(nil), c.byName...)
	sort.SliceStable(c.byDate, func(i, j int) bool { return c.byDate[i].Modified.After(c.byDate[j].Modified) })
	c.bySize = append([]Card(nil), c.byName...)
	sort.SliceStable(c.bySize, func(i, j int) bool { return c.bySize[i].Bytes > c.bySize[j].Bytes })
}

func (l *library) browse(query, filter, sortBy string, page int) BrowsePage {
	return l.browseFolder(query, filter, sortBy, page, "", false)
}

func (l *library) browseFolder(query, filter, sortBy string, page int, folder string, recursive bool) BrowsePage {
	l.mu.Lock()
	c, revision, store := l.visibleCatalogLocked(), l.state.Revision, l.store
	l.mu.Unlock()
	response := BrowsePage{Cards: []Card{}, Counts: map[string]int{}, Page: 1, Pages: 1, Revision: revision}
	if c == nil {
		return response
	}
	response.Counts = c.counts
	if page == 1 {
		response.Folders = c.folders
	}
	ordered := c.byName
	if sortBy == "modified" || sortBy == "modified-asc" {
		ordered = c.byDate
	} else if sortBy == "size" || sortBy == "size-asc" {
		ordered = c.bySize
	}
	reverse := sortBy == "modified-asc" || sortBy == "size-asc" || sortBy == "name-desc"
	root, rel, hasRoot := strings.Cut(folder, "|")
	if !hasRoot {
		root, rel = "", folder
	}
	terms := strings.Fields(strings.ToLower(query))
	tags := map[string][]string{}
	if store.dir != "" {
		tags = readBrowserManualTags(store.legacyResourceDatabase())
	}
	tag, isTag := strings.CutPrefix(filter, "tag:")
	matches := make([]int, 0, len(ordered))
	seen := map[string]bool{}
	for index := range ordered {
		if reverse {
			index = len(ordered) - 1 - index
		}
		card := ordered[index]
		cardTags := tags[cardBrowserPathKey(cardBrowserFullPath(card))]
		if isTag && !slices.Contains(cardTags, tag) || !isTag && filter != "all" && filter != card.Kind && filter != card.Game {
			continue
		}
		if hasRoot && !sameModPath(root, card.Root) {
			continue
		}
		if rel != "" {
			parent := path.Dir(card.File)
			if parent != rel && !(recursive && (rel == "." || strings.HasPrefix(parent, rel+"/"))) {
				continue
			}
		}
		found := true
		search := card.search
		if len(cardTags) > 0 {
			search += " " + strings.ToLower(strings.Join(cardTags, " "))
		}
		for _, term := range terms {
			if !strings.Contains(search, term) {
				found = false
				break
			}
		}
		if found {
			if !hasRoot && card.Root != "" {
				key := cardBrowserPathKey(cardBrowserFullPath(card))
				if seen[key] {
					continue
				}
				seen[key] = true
			}
			matches = append(matches, index)
		}
	}
	response.Total = len(matches)
	response.Pages = max(1, (len(matches)+pageSize-1)/pageSize)
	response.Page = max(1, min(page, response.Pages))
	start := (response.Page - 1) * pageSize
	response.First = start + 1
	for _, index := range matches[start:min(start+pageSize, len(matches))] {
		card := ordered[index]
		card.Tags = tags[cardBrowserPathKey(cardBrowserFullPath(card))]
		response.Cards = append(response.Cards, card)
	}
	return response
}
