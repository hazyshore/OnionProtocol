package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path"
	"path/filepath"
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
	Rating   int       `json:"rating,omitempty"`

	job      *browserJob
	gender   string
	pngBytes int64
	search   string
}

type ScanStatus struct {
	Root        string         `json:"root"`
	Roots       []string       `json:"roots,omitempty"`
	Revision    int            `json:"revision"`
	Running     bool           `json:"running"`
	Canceled    bool           `json:"canceled"`
	Cached      bool           `json:"cached"`
	Scanned     int            `json:"scanned"`
	Reused      int            `json:"reused"`
	Found       int            `json:"found"`
	Discovering bool           `json:"discovering,omitempty"`
	Candidates  int            `json:"candidates,omitempty"`
	Recognized  map[string]int `json:"recognized,omitempty"`
	Skipped     int            `json:"skipped"`
	Error       string         `json:"error,omitempty"`
	Warning     string         `json:"warning,omitempty"`
}

type BrowsePage struct {
	GenderPending bool            `json:"genderPending,omitempty"`
	Cards         []Card          `json:"cards"`
	Counts        map[string]int  `json:"counts"`
	Total         int             `json:"total"`
	First         int             `json:"first"`
	Page          int             `json:"page"`
	Pages         int             `json:"pages"`
	Revision      int             `json:"revision"`
	Folders       []BrowserFolder `json:"folders,omitempty"`
	// Layout runs are triples of exclusive end index, width and height.
	Layout []int         `json:"layout,omitempty"`
	Scenes int           `json:"scenes,omitempty"`
	Strip  *BrowserStrip `json:"strip,omitempty"`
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
	Gender   string `json:"gender,omitempty"`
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
	needsGender  bool
	queue        *browserScan
	scan         *cardScanSummary
	totalBytes   int64
	resolvedRoot string
	files        map[string]indexedFile
	byID         map[string]int
	byName       []Card
	byDate       func() []int
	bySize       func() []int
	counts       map[string]int
	folders      []BrowserFolder
}

type library struct {
	tagHistory    browserTagHistory
	mu            sync.Mutex
	state         ScanStatus
	current       *catalog      // Immutable once published.
	draft         *browserDraft // Never persisted or included in completed library totals.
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
	thumbCache    browserThumbnailCache
	focusWindows  map[int]*browserFocusJob
	browseCache   *browserMatches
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
	if l.draft != nil {
		state.Candidates = len(l.draft.root.byName)
		state.Discovering = l.draft.root.queue != nil && l.draft.root.queue.previewOnly
	}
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
		_, _ = l.registerBrowserRoots(settings.Roots, false)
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
	l.draft = nil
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
	if snapshot, err := l.store.readBrowserSnapshot(root, true); err == nil {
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
		l.state.Recognized = nil
		l.draft = nil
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
			if l.draft != nil {
				l.state.Recognized = maps.Clone(progress.Recognized)
			}
			if now := time.Now(); now.Sub(lastLog) >= 5*time.Second {
				l.logs.add("卡片浏览器", "已检查 %d 张 PNG，识别 %d 张卡片", progress.Scanned, progress.Found)
				lastLog = now
			}
		}
	}
	var folders []string
	prepare := func(queue *browserScan) map[string]v2BrowserEntry {
		if previous == nil && len(queue.jobs) > pageSize && ctx.Err() == nil {
			progress.Recognized = make(map[string]int)
			l.publishDraft(id, path, queue.catalog(path, folders))
		}
		if ctx.Err() != nil {
			return nil
		}
		return readV2BrowserEntries(store.legacyResourceDatabase(), path)
	}
	var preview func(*browserScan)
	l.mu.Lock()
	if previous == nil && (l.collection == nil || len(l.collection.byName) == 0) {
		preview = func(batch *browserScan) {
			if first := batch.catalog(path, nil); len(first.byName) > 0 {
				l.publishDraft(id, path, first)
			}
		}
	}
	l.mu.Unlock()
	files, err := scanBrowserWithPreview(ctx, path, previous, &progress, publish, func(name string) { folders = append(folders, name) }, prepare, preview, workers)
	if ctx.Err() != nil {
		return
	}
	var result *catalog
	var target, staged, fast string
	var packed []byte
	var saveErr error
	if err == nil {
		result = buildCatalogWithFolders(path, files, folders)
		if ctx.Err() != nil {
			return
		}
		added := 0
		for i := range result.byName {
			if previous[result.byName[i].File].Card == nil {
				added++
			}
		}
		result.scan = &cardScanSummary{Completed: time.Now().UnixMilli(), ElapsedMS: time.Since(started).Milliseconds(), Added: added}
		snapshot := indexSnapshot{Version: indexVersion, Root: path, Files: files, Folders: folders, Scan: result.scan}
		if store.perFolder {
			packed, saveErr = packCardSnapshot(snapshot)
		} else {
			target = store.indexPath(path)
			staged, fast, saveErr = stageBrowserIndex(target, snapshot)
		}
		if staged != "" {
			defer os.Remove(staged)
			if fast != "" {
				defer os.Remove(fast)
			}
		}
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.scanID != id {
		return
	}
	l.cancel()
	l.cancel = nil
	l.draft = nil
	l.state.Recognized = nil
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
	if saveErr == nil && store.perFolder {
		saveErr = store.publishSnapshot(path, packed)
	} else if saveErr == nil {
		saveErr = os.Rename(staged, target)
		if saveErr == nil && fast != "" {
			_ = os.Rename(fast, browserBinaryPath(target))
		}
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
	l.logs.add("卡片浏览器", "扫描完成，检查 %d 张 PNG，识别 %d 张卡片，复用 %d 项，跳过 %d 项，用时 %d 毫秒", progress.Scanned, progress.Found, progress.Reused, progress.Skipped, time.Since(started).Milliseconds())
	l.advanceBrowserRootsLocked()
}

func scanDirectory(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus, publish func(), workerCount ...int) (map[string]indexedFile, error) {
	return scanBrowserDirectory(ctx, path, previous, progress, publish, nil, nil, workerCount...)
}

func makeCard(root, name string, file indexedFile) Card {
	fileName := filepath.Base(name)
	metadata := file.Card
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%d\x00%d", root, name, file.Bytes, file.Modified.UnixNano())))
	card := Card{
		ID: hex.EncodeToString(sum[:16]), Name: strings.TrimSuffix(fileName, filepath.Ext(fileName)),
		File: name, Root: root, Bytes: file.Bytes, Modified: file.Modified,
	}
	return card.withMetadata(metadata)
}

func (card Card) withMetadata(metadata *cardMetadata) Card {
	card.gender = metadata.Gender
	card.Kind, card.Game, card.Version = metadata.Kind, metadata.Game, metadata.Version
	card.Width, card.Height, card.pngBytes = metadata.Width, metadata.Height, metadata.PNGBytes
	if metadata == waitingPNG {
		card.search = strings.ToLower(card.File)
	} else {
		card.search = strings.ToLower(strings.Join([]string{card.File, metadata.Game, metadata.Kind, shareCardCategory(metadata.Kind), metadata.Title, metadata.Nickname}, " "))
	}
	return card
}

func buildCatalog(root string, files map[string]indexedFile) *catalog {
	return buildCatalogWithFolders(root, files, nil)
}

func buildCatalogWithFolders(root string, files map[string]indexedFile, folders []string) *catalog {
	c := &catalog{files: files, counts: make(map[string]int)}
	count := 0
	for _, file := range files {
		if file.Card != nil {
			count++
		}
	}
	c.byName = make([]Card, 0, count)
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
		if card.Kind == "character" && card.gender == "" {
			c.needsGender = true
		}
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

// Only keep the case-folded sort keys while building the catalog.
type browserNameOrder struct {
	cards []Card
	keys  []string
}

func (o browserNameOrder) Len() int { return len(o.cards) }
func (o browserNameOrder) Swap(i, j int) {
	o.cards[i], o.cards[j] = o.cards[j], o.cards[i]
	o.keys[i], o.keys[j] = o.keys[j], o.keys[i]
}
func (o browserNameOrder) Less(i, j int) bool {
	if o.keys[i] != o.keys[j] {
		return o.keys[i] < o.keys[j]
	}
	a, b := o.cards[i], o.cards[j]
	return filepath.Join(a.Root, a.File) < filepath.Join(b.Root, b.File)
}

func browserOrder(cards []Card, less func(a, b *Card) bool) func() []int {
	return sync.OnceValue(func() []int {
		order := make([]int, len(cards))
		for i := range order {
			order[i] = i
		}
		sort.SliceStable(order, func(i, j int) bool { return less(&cards[order[i]], &cards[order[j]]) })
		return order
	})
}

func sortBrowserCatalog(c *catalog) {
	keys := make([]string, len(c.byName))
	for i := range c.byName {
		keys[i] = strings.ToLower(c.byName[i].Name)
	}
	sort.Sort(browserNameOrder{c.byName, keys})
	c.byID = make(map[string]int, len(c.byName))
	for i := range c.byName {
		c.byID[c.byName[i].ID] = i
	}
	c.byDate = browserOrder(c.byName, func(a, b *Card) bool { return a.Modified.After(b.Modified) })
	c.bySize = browserOrder(c.byName, func(a, b *Card) bool { return a.Bytes > b.Bytes })
}

func (c *catalog) cardByID(id string) (Card, bool) {
	if c == nil {
		return Card{}, false
	}
	i, ok := c.byID[id]
	if !ok {
		return Card{}, false
	}
	card := c.byName[i].resolved()
	return card, card.job == nil && shareIsCard(card.Kind)
}

func (l *library) browse(query, filter, sortBy string, page int) BrowsePage {
	return l.browseFolder(query, filter, sortBy, page, "", false)
}

type browserQuery struct {
	query, filter, sortBy, folder string
	recursive                     bool
	revision                      int
	db, wal                       time.Time
}

type browserMatches struct {
	ratings map[string]int
	key     browserQuery
	indices []int
	tags    map[string][]string
	layout  []int
	scenes  int
}

func browserTagTime(name string) time.Time {
	if info, err := os.Stat(name); err == nil {
		return info.ModTime()
	}
	return time.Time{}
}

func (l *library) browseFolder(query, filter, sortBy string, page int, folder string, recursive bool) BrowsePage {
	return l.browseWindow(query, filter, sortBy, page, folder, recursive, false)
}

func (l *library) browseWindow(query, filter, sortBy string, page int, folder string, recursive, stream bool) BrowsePage {
	l.mu.Lock()
	genderPending := false
	if parseBrowserTagFilter(filter).Gender != "" {
		genderPending = l.ensureBrowserGenderLocked(folder)
	}
	c, revision, store := l.browserListingLocked(), l.state.Revision, l.store
	result := l.browseCache
	l.mu.Unlock()
	response := BrowsePage{Cards: []Card{}, Counts: map[string]int{}, Page: 1, Pages: 1, Revision: revision}
	response.GenderPending = genderPending
	if c == nil {
		return response
	}
	key := browserQuery{query: query, filter: filter, sortBy: sortBy, folder: folder, recursive: recursive, revision: revision}
	db := store.legacyResourceDatabase()
	if store.dir != "" {
		key.db, key.wal = browserTagTime(db), browserTagTime(db+"-wal")
	}
	// Only retain the active query. Page one starts a fresh view, including
	// tag edits, while jumps and scrolling slice the same immutable result.
	if page == 1 || result == nil || result.key != key {
		var tags map[string][]string
		var ratings map[string]int
		if store.dir != "" {
			tags, ratings = browserAnnotations(db)
		}
		result = c.filterBrowserCards(key, tags, ratings)
		l.mu.Lock()
		if revision == l.state.Revision {
			l.browseCache = result
		}
		l.mu.Unlock()
	}
	response.Counts = c.counts
	if page == 1 {
		response.Folders = c.folders
		response.Layout, response.Scenes = result.layout, result.scenes
		if stream && (len(result.indices) > pageSize || c.queue != nil) {
			response.Strip = c.strip(result)
		}
	}
	response.Total = len(result.indices)
	response.Pages = max(1, (response.Total+pageSize-1)/pageSize)
	response.Page = max(1, min(page, response.Pages))
	start := (response.Page - 1) * pageSize
	response.First = start + 1
	for _, index := range result.indices[start:min(start+pageSize, response.Total)] {
		card := c.byName[index].resolved()
		if len(result.tags)+len(result.ratings) > 0 {
			pathKey := cardBrowserPathKey(cardBrowserFullPath(card))
			card.Tags = result.tags[pathKey]
			card.Rating = result.ratings[pathKey]
		}
		response.Cards = append(response.Cards, card)
	}
	return response
}

func (c *catalog) filterBrowserCards(key browserQuery, tags map[string][]string, ratings map[string]int) *browserMatches {
	sortBy, filter := key.sortBy, key.filter
	result := &browserMatches{key: key, tags: tags, ratings: ratings, indices: make([]int, 0, len(c.byName))}
	var ordered []int
	if sortBy == "modified" || sortBy == "modified-asc" {
		ordered = c.byDate()
	} else if sortBy == "size" || sortBy == "size-asc" {
		ordered = c.bySize()
	}
	reverse := sortBy == "modified-asc" || sortBy == "size-asc" || sortBy == "name-desc"
	root, rel, hasRoot := strings.Cut(key.folder, "|")
	if !hasRoot {
		root, rel = "", key.folder
	}
	terms := strings.Fields(strings.ToLower(key.query))
	tagFilter := parseBrowserTagFilter(filter)
	isTag := tagFilter.active()
	seen := map[string]bool{}
	for index := range c.byName {
		if reverse {
			index = len(c.byName) - 1 - index
		}
		if ordered != nil {
			index = ordered[index]
		}
		card := c.byName[index]
		if card.job != nil && (len(terms) > 0 || filter != "all") {
			card = card.resolved()
		}
		if !tagFilter.acceptsCard(card) {
			continue
		}
		if hasRoot && !sameModPath(root, card.Root) {
			continue
		}
		if rel != "" {
			parent := path.Dir(card.File)
			if parent != rel && !(key.recursive && (rel == "." || strings.HasPrefix(parent, rel+"/"))) {
				continue
			}
		}
		var cardTags []string
		if tagFilter.Rating != "" || len(tags) != 0 && (isTag || len(terms) > 0) {
			k := cardBrowserPathKey(cardBrowserFullPath(card))
			if !tagFilter.acceptsRating(ratings[k]) {
				continue
			}
			cardTags = tags[k]
		}
		if isTag && !tagFilter.matches(cardTags) {
			continue
		}
		found := true
		search := card.search
		if len(terms) > 0 && len(cardTags) > 0 {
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
				pathKey := strings.ToLower(card.File)
				if c.resolvedRoot == "" {
					pathKey = cardBrowserPathKey(cardBrowserFullPath(card))
				}
				if seen[pathKey] {
					continue
				}
				seen[pathKey] = true
			}
			result.indices = append(result.indices, index)
			if card.Kind == "scene" {
				result.scenes++
			}
			n := len(result.layout)
			if n >= 3 && result.layout[n-2] == card.Width && result.layout[n-1] == card.Height {
				result.layout[n-3]++
			} else {
				result.layout = append(result.layout, len(result.indices), card.Width, card.Height)
			}
		}
	}
	return result
}
