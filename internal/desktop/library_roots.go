package desktop

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// Return only roots newly registered by this call, after path resolution and
// deduplication. Other browser windows may have registered them meanwhile.
func (a *App) AddCardFolders(paths []string) (int, error) {
	<-a.ready
	added, err := a.library.addBrowserRootsWithCount(paths)
	if err == nil {
		a.scheduleStorageCleanup(a.ctx)
	}
	return added, err
}

type CardBrowserGameFolder struct {
	CompletionCardSource
	Available bool `json:"available"`
}

// Use custom character directories first. Older profiles may only have a game root.
func (a *App) CardBrowserGameFolders() []CardBrowserGameFolder {
	folders := make([]CardBrowserGameFolder, 0, 4)
	for _, source := range a.CompletionCardSources() {
		game, kind, _ := strings.Cut(source.Key, "_")
		if kind != "female" && kind != "male" {
			continue
		}
		if source.Path == "" {
			if root := a.repository.configuredPath(game + "_root"); filepath.IsAbs(root) {
				source.Path = filepath.Join(root, "UserData", "chara", kind)
			}
		}
		entry := CardBrowserGameFolder{CompletionCardSource: source}
		if filepath.IsAbs(source.Path) {
			if path, err := filepath.EvalSymlinks(source.Path); err == nil && readableSettingsDirectory(path) {
				entry.Path, entry.Available = path, true
			}
		}
		folders = append(folders, entry)
	}
	return folders
}

func (a *App) RemoveCardBrowserRoot(root string) error { return a.library.removeBrowserRoot(root) }

func (a *App) ReorderCardBrowserRoots(source, before string) error {
	return a.PlaceCardBrowserRoot(source, before, false)
}

func (a *App) PlaceCardBrowserRoot(source, destination string, after bool) error {
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	from, to := browserRootIndex(l.roots, source), browserRootIndex(l.roots, destination)
	if from < 0 || to < 0 {
		return errors.New("没有找到要调整顺序的根目录")
	}
	if from == to {
		return nil
	}
	roots := append([]string(nil), l.roots...)
	moved := roots[from]
	roots = slices.Delete(roots, from, from+1)
	if from < to {
		to--
	}
	if after {
		to++
	}
	roots = slices.Insert(roots, to, moved)
	file := filepath.Join(l.store.dir, "settings.json")
	if err := replaceJSON(file, browserSettings{LastFolder: l.state.Root, Roots: roots, Managed: true}); err != nil {
		return err
	}
	l.roots = roots
	l.rebuildCardCollectionLocked()
	l.state.Revision++
	return nil
}

func (a *App) CreateCardBrowserFolder(parent, raw string) error {
	name := strings.TrimSpace(raw)
	if name == "" || name != cleanModName(name, "", 120) || !filepath.IsLocal(name) {
		return errors.New("请输入有效的文件夹名称")
	}
	directory, err := a.library.browserDestination(parent)
	if err != nil {
		return err
	}
	target := filepath.Join(directory, name)
	if err := os.Mkdir(target, 0o700); err != nil {
		return err
	}
	a.library.refreshBrowserPaths([]string{target})
	return nil
}

func (a *App) EditCardBrowserFolder(key, raw string, remove bool) (_ string, logErr error) {
	directory, err := a.library.browserDestination(key)
	if err != nil {
		return "", err
	}
	state := a.library.status()
	roots := state.Roots
	if len(roots) == 0 {
		roots = []string{state.Root}
	}
	for _, root := range roots {
		if _, err := modRelative(directory, root); sameModPath(directory, root) || err == nil {
			return "", errors.New("此文件夹是已登记的浏览器根目录或包含根目录，请先移出对应根目录")
		}
	}
	_, finish, err := a.repository.beginJob("卡片浏览器", "修改文件夹", &logErr)
	if err != nil {
		return "", err
	}
	defer finish()
	a.cardBrowserOps.mu.Lock()
	defer a.cardBrowserOps.mu.Unlock()
	var target string
	if remove {
		recycle := a.cardBrowserOps.recycle
		if recycle == nil {
			recycle = recycleModFile
		}
		if err := recycle(directory); err != nil {
			return "", err
		}
	} else {
		name := strings.TrimSpace(raw)
		if name == "" || name != cleanModName(name, "", 120) || !filepath.IsLocal(name) {
			return "", errors.New("请输入有效的文件夹名称")
		}
		target = filepath.Join(filepath.Dir(directory), name)
		if target == directory {
			return target, nil
		}
		if sameModPath(directory, target) {
			original, originalErr := os.Stat(directory)
			existing, targetErr := os.Stat(target)
			if originalErr != nil || targetErr != nil || !os.SameFile(original, existing) {
				return "", errors.New("目标文件夹已存在")
			}
			err = os.Rename(directory, target)
		} else {
			err = moveModNoReplace(directory, target)
		}
		if err != nil {
			return "", err
		}
	}
	a.library.refreshBrowserPaths([]string{directory, target})
	if err := a.syncCardBrowserFolderTags(directory, target); err != nil {
		a.logs.add("卡片浏览器", "文件夹已处理，标签同步失败：%v", err)
	}
	if err := a.updateBrowserFolderPreferences(directory, target); err != nil {
		a.logs.add("卡片浏览器", "文件夹已处理，收藏或标记同步失败：%v", err)
	}
	action := "rename"
	if remove {
		action = "delete"
	}
	_ = a.saveCardBrowserHistory(CardBrowserOperationResult{Action: action, Count: 1, Date: modTimestamp()})
	return target, nil
}

func (a *App) RefreshCardBrowserRoot(key string) error {
	root, _, encoded := strings.Cut(key, "|")
	if !encoded {
		a.library.refresh()
		return nil
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	index := browserRootIndex(l.roots, root)
	if index < 0 || l.state.Running {
		return errors.New("请先选择根文件夹并等待当前扫描结束")
	}
	root = l.roots[index]
	if !sameModPath(l.state.Root, root) {
		l.openLocked(root, false)
	}
	if !l.state.Running {
		l.startScanLocked()
	}
	return nil
}

func browserRootIndex(roots []string, root string) int {
	return slices.IndexFunc(roots, func(value string) bool { return sameModPath(value, root) })
}

func (l *library) addBrowserRoots(paths []string) error {
	_, err := l.addBrowserRootsWithCount(paths)
	return err
}

func (l *library) addBrowserRootsWithCount(paths []string) (int, error) {
	var roots []string
	var invalid bool
	for _, received := range paths {
		if !filepath.IsAbs(received) {
			invalid = true
			continue
		}
		resolved, err := filepath.EvalSymlinks(received)
		if err != nil {
			invalid = true
			continue
		}
		stat, err := os.Stat(resolved)
		if err != nil || !stat.IsDir() {
			invalid = true
			continue
		}
		roots = append(roots, filepath.Clean(resolved))
	}
	if len(roots) == 0 && invalid {
		return 0, errors.New("请选择能够访问的卡片文件夹")
	}
	return l.registerBrowserRoots(roots, true)
}

func (l *library) registerBrowserRoots(paths []string, save bool) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	old := l.roots
	if !l.managed && l.state.Root != "" {
		old = []string{l.state.Root}
	}
	roots := append([]string(nil), old...)
	for _, root := range paths {
		if filepath.IsAbs(root) && browserRootIndex(roots, root) < 0 {
			roots = append(roots, root)
		}
	}
	if save && l.store.dir != "" {
		if err := replaceJSON(filepath.Join(l.store.dir, "settings.json"), browserSettings{
			LastFolder: l.state.Root, Roots: roots, Managed: true,
		}); err != nil {
			return 0, err
		}
	}
	if !l.managed {
		l.managed = true
		l.rootCatalogs = map[string]*catalog{}
		if l.current != nil && l.state.Root != "" {
			l.rootCatalogs[l.state.Root] = l.current
		}
	}
	l.roots = roots
	for _, root := range paths {
		index := browserRootIndex(l.roots, root)
		if index < 0 {
			continue
		}
		root = l.roots[index]
		if l.rootCatalogs[root] == nil && !(l.state.Running && sameModPath(root, l.state.Root)) && browserRootIndex(l.pendingRoots, root) < 0 {
			l.pendingRoots = append(l.pendingRoots, root)
		}
	}
	l.syncBrowserWatchersLocked()
	l.rebuildCardCollectionLocked()
	l.state.Revision++
	l.advanceBrowserRootsLocked()
	return len(roots) - len(old), nil
}

func (l *library) advanceBrowserRootsLocked() {
	if !l.managed && !l.state.Running && l.refreshRoots[l.state.Root] {
		delete(l.refreshRoots, l.state.Root)
		l.startScanLocked()
	}
	for l.managed && !l.state.Running && len(l.pendingRoots) != 0 {
		root := l.pendingRoots[0]
		l.pendingRoots = l.pendingRoots[1:]
		l.openLocked(root, false)
		if l.refreshRoots[root] && !l.state.Running {
			l.startScanLocked()
		}
		delete(l.refreshRoots, root)
	}
}

func (l *library) refreshBrowserPaths(paths []string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if !l.managed {
		if l.state.Root != "" {
			l.queueBrowserRefreshLocked(l.state.Root)
		}
		return
	}
	for _, root := range l.roots {
		for _, path := range paths {
			if path == "" {
				continue
			}
			if _, err := modRelative(root, path); err == nil || sameModPath(root, path) {
				l.queueBrowserRefreshLocked(root)
				break
			}
		}
	}
}

func (l *library) queueBrowserRefreshLocked(root string) {
	if l.refreshRoots == nil {
		l.refreshRoots = map[string]bool{}
	}
	if l.managed && browserRootIndex(l.pendingRoots, root) < 0 {
		l.pendingRoots = append(l.pendingRoots, root)
	}
	l.refreshRoots[root] = true
	l.advanceBrowserRootsLocked()
}

func (l *library) removeBrowserRoot(target string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	index := browserRootIndex(l.roots, target)
	if index < 0 {
		return errors.New("此文件夹不在卡片浏览器中")
	}
	root := l.roots[index]
	roots := append([]string(nil), l.roots...)
	roots = slices.Delete(roots, index, index+1)
	if err := replaceJSON(filepath.Join(l.store.dir, "settings.json"), browserSettings{Roots: roots, Managed: true}); err != nil {
		return err
	}
	l.roots = roots
	l.syncBrowserWatchersLocked()
	l.pendingRoots = slices.DeleteFunc(l.pendingRoots, func(value string) bool { return sameModPath(value, root) })
	delete(l.refreshRoots, root)
	delete(l.rootCatalogs, root)
	l.state.Revision++
	if sameModPath(root, l.state.Root) {
		if l.cancel != nil {
			l.cancel()
			l.cancel = nil
			l.scanID++
		}
		l.state = ScanStatus{Revision: l.state.Revision}
		l.current = nil
		l.draft = nil
		if len(roots) > 0 {
			l.openLocked(roots[0], false)
		}
	}
	l.rebuildCardCollectionLocked()
	l.advanceBrowserRootsLocked()
	return nil
}

func (l *library) publishCatalogLocked(root string, value *catalog) {
	l.current = value
	if l.managed {
		l.rootCatalogs[root] = value
		l.rebuildCardCollectionLocked()
	}
}

func (l *library) visibleCatalogLocked() *catalog {
	if l.managed {
		return l.collection
	}
	return l.current
}

func (l *library) browserListingLocked() *catalog {
	if l.draft != nil {
		return l.draft.view
	}
	return l.visibleCatalogLocked()
}

func cardBrowserFullPath(card Card) string {
	return filepath.Join(card.Root, filepath.FromSlash(card.File))
}

func cardBrowserPathKey(path string) string {
	return strings.ToLower(filepath.ToSlash(filepath.Clean(path)))
}

func (l *library) rebuildCardCollectionLocked() {
	l.collection = l.combineBrowserRootsLocked(nil)
	if l.draft != nil {
		l.draft.view = l.combineBrowserRootsLocked(l.draft.root)
	}
}

func (l *library) combineBrowserRootsLocked(draft *catalog) *catalog {
	lookup := func(root string) *catalog {
		if draft != nil && root == l.state.Root {
			return draft
		}
		return l.rootCatalogs[root]
	}
	// A single root already has all three sorted lists. Only the folder
	// labels differ in the managed view. Keep published data immutable.
	if len(l.roots) == 1 {
		root := l.roots[0]
		if source := lookup(root); source != nil {
			view := *source
			view.folders = slices.Clone(source.folders)
			for i := range view.folders {
				view.folders[i].Root = root
			}
			return &view
		}
	}
	combined := &catalog{counts: map[string]int{}}
	seen := map[string]bool{}
	for _, root := range l.roots {
		catalog := lookup(root)
		if catalog == nil {
			continue
		}
		if catalog.queue != nil {
			combined.queue = catalog.queue
		}
		for _, folder := range catalog.folders {
			folder.Root = root
			combined.folders = append(combined.folders, folder)
		}
		for _, card := range catalog.byName {
			combined.byName = append(combined.byName, card)
			key := cardBrowserPathKey(filepath.Join(catalog.resolvedRoot, filepath.FromSlash(card.File)))
			if seen[key] {
				continue
			}
			seen[key] = true
			combined.totalBytes += card.Bytes
			combined.counts["all"]++
			combined.counts[card.Kind]++
			if card.Game != "" {
				combined.counts[card.Game]++
			}
		}
	}
	sortBrowserCatalog(combined)
	return combined
}

func (s indexStore) legacyResourceDatabase() string {
	if !s.perFolder {
		return filepath.Join(s.dir, "resource_browser_cache.sqlite3")
	}
	return filepath.Join(filepath.Dir(s.dir), "cache", "resource_browser_cache.sqlite3")
}

func (s indexStore) legacyBrowserRoots() []string {
	db, err := openBrowserTagDatabase(s.legacyResourceDatabase(), true)
	if err != nil {
		return nil
	}
	defer db.Close()
	rows, err := db.Query(`SELECT root_path FROM resource_index_roots ORDER BY updated_at DESC, root_path`)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var roots []string
	for rows.Next() {
		var root string
		if rows.Scan(&root) == nil && filepath.IsAbs(root) {
			roots = append(roots, root)
		}
	}
	return roots
}
