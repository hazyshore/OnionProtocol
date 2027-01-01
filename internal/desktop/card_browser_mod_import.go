package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"
)

// Each window owns one immutable dependency snapshot and at most one import
// plan. The UI only returns opaque option IDs, never a destination or GUID.
type cardModSession struct {
	mu   sync.Mutex
	card Card
	info CardFocusInfo
	scan context.Context
	stop context.CancelFunc
	plan *cardModPlan
}

type CardModPreview struct {
	ID           string         `json:"id"`
	Game         string         `json:"game"`
	Destination  string         `json:"destination"`
	Groups       []CardModGroup `json:"groups"`
	Scanned      int            `json:"scanned"`
	Unrelated    int            `json:"unrelated"`
	Installed    int            `json:"installed"`
	Invalid      int            `json:"invalid"`
	Incompatible int            `json:"incompatible"`
	Limited      bool           `json:"limited"`
}

type CardModGroup struct {
	GUID       string          `json:"guid"`
	Options    []CardModOption `json:"options"`
	ReviewOnly bool            `json:"reviewOnly,omitempty"`
}
type CardModOption struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Version string `json:"version"`
	Author  string `json:"author"`
	Size    int64  `json:"size"`
	Source  string `json:"source"`
	Path    string `json:"path"`
	Target  string `json:"target"`
	Blocked string `json:"blocked,omitempty"`
}
type CardModResult struct {
	Count    int      `json:"count"`
	Warnings []string `json:"warnings"`
}
type cardModCandidate struct {
	CardModOption
	manifest modManifest
	stat     os.FileInfo
	row      CompletionRow
}
type cardModPlan struct {
	CardModPreview
	archives cardArchives
	card     Card
	dest     ModSource
	root     os.FileInfo
	indexed  bool
	files    map[string]*cardModCandidate
}

var errCardModExpired = errors.New("卡片或候选已变化，请重新查找 Mod")

func (s *cardModSession) discardLocked() {
	if s.stop != nil {
		s.stop()
	}
	if s.plan != nil {
		s.plan.archives.close()
	}
	s.plan = nil
}

func (s *cardModSession) bind(card Card, info CardFocusInfo) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.discardLocked()
	s.card, s.info = card, info
}
func (s *cardModSession) cancel(key string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if key != "" && s.info.ImportID != key {
		return
	}
	s.discardLocked()
	s.info = CardFocusInfo{}
	s.card = Card{}
}

func (a *App) CancelCardModImport(key string) { a.cardModImports.cancel(key) }
func (a *App) PreviewCardModImport(key string, paths []string, nearby bool) (CardModPreview, error) {
	return a.previewCardMods(&a.cardModImports, key, paths, nearby)
}
func (a *App) ApplyCardModImport(id string, ids []string) (CardModResult, error) {
	return a.applyCardMods(&a.cardModImports, id, ids)
}
func (a *App) CompareCardModImport(id, left, right string) (ModRecommendation, error) {
	return a.cardModImports.compare(id, left, right)
}

func (s *cardModSession) compare(id, left, right string) (ModRecommendation, error) {
	s.mu.Lock()
	plan := s.plan
	s.mu.Unlock()
	if plan == nil || plan.ID != id || left == right {
		return ModRecommendation{}, errCardModExpired
	}
	l, r := plan.files[left], plan.files[right]
	if l == nil || r == nil || l.row.GUID != r.row.GUID {
		return ModRecommendation{}, errCardModExpired
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	first, err := modEvidence(ctx, l.row.candidate.ModRow, l.Version)
	if err != nil {
		return ModRecommendation{}, err
	}
	second, err := modEvidence(ctx, r.row.candidate.ModRow, r.Version)
	if err != nil {
		return ModRecommendation{}, err
	}
	result := compareModEvidence(first, second)
	result.LeftList, result.RightList = describeChaList(first.ChaList), describeChaList(second.ChaList)
	return result, nil
}

func (a *App) cardModTarget(game string) (ModSource, error) {
	dest, err := completionTarget(a.repository, game, false)
	if err != nil || dest.Game != game || filepath.Dir(dest.Root) == dest.Root {
		return ModSource{}, fmt.Errorf("请先在软件设置中配置 %s 游戏 Mods 目录", strings.ToUpper(game))
	}
	dest.Label = strings.ToUpper(game) + " Mods"
	return dest, nil
}

func (a *App) previewCardMods(s *cardModSession, key string, paths []string, nearby bool) (CardModPreview, error) {
	var empty CardModPreview
	s.mu.Lock()
	if key == "" || key != s.info.ImportID {
		s.mu.Unlock()
		return empty, errCardModExpired
	}
	s.discardLocked()
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	s.scan, s.stop, s.plan = ctx, cancel, nil
	card, info := s.card, s.info
	s.mu.Unlock()
	defer cancel()
	if _, err := browserCardSource(card); err != nil {
		return empty, err
	}
	dest, err := a.cardModTarget(info.Game)
	if err != nil {
		return empty, err
	}
	root, err := os.Stat(dest.Root)
	if err != nil {
		return empty, err
	}
	p := &cardModPlan{card: card, dest: dest, root: root, indexed: info.Indexed, files: map[string]*cardModCandidate{}}
	retained := false
	defer func() {
		if !retained {
			p.archives.close()
		}
	}()
	paths = slices.Clone(paths)
	if len(paths) > 4096 {
		return empty, errors.New("请分批拖入 Mod")
	}
	for i, path := range paths {
		if !isCardArchive(path) {
			continue
		}
		dir, err := p.archives.unpack(ctx, a, upgradeLongPath(path), "", true)
		if err != nil {
			return empty, fmt.Errorf("%s · %w", filepath.Base(path), err)
		}
		paths[i] = dir
	}
	p.ID, p.Game, p.Destination = shareID(), info.Game, dest.Root
	// Without a game index, only an explicit search/drop requests this live check.
	var live map[string]modManifest
	if !info.Indexed {
		db, err := a.repository.connection()
		if err != nil {
			return empty, err
		}
		scan, _, err := a.repository.collectSource(ctx, db, dest, nil, false)
		if err != nil {
			return empty, err
		}
		live = scan.Index
	}
	lookup := map[string]CardFocusDependency{}
	for _, dep := range info.Mods {
		lookup[strings.ToLower(dep.GUID)] = dep
		if dep.ResolvedGUID != "" {
			lookup[dep.ResolvedGUID] = dep
		}
	}
	groups := map[string][]CardModOption{}
	// A different version of a Mod already present in the game can be
	// compared, but a missing-dependency import must never replace it.
	reviewOnly := map[string]bool{}
	gameRoot := upgradeLongPath(dest.Root)
	compareExisting := func(dep CardFocusDependency, path, source string, m modManifest, stat os.FileInfo) {
		if source == "repository" || m.Version == "" || !cardModCompatible(m, info.Game) {
			return
		}
		add := func(o CardModOption) {
			row := CompletionRow{GUID: dep.GUID, candidate: &shareCatalogMod{ModRow: ModRow{Root: filepath.Dir(o.Path), Path: o.Path}}}
			p.files[o.ID] = &cardModCandidate{CardModOption: o, row: row}
			groups[dep.GUID] = append(groups[dep.GUID], o)
		}
		for _, pack := range dep.Packages {
			if pack.Version == m.Version {
				return
			}
		}
		if !reviewOnly[dep.GUID] {
			for _, pack := range dep.Packages {
				current := upgradeLongPath(filepath.Join(pack.Folder, pack.File))
				if _, err := modRelative(gameRoot, current); err != nil {
					continue
				}
				file, err := browserTransferInfo(current)
				if err != nil || file.IsDir() {
					continue
				}
				state := "已安装"
				if !pack.Enabled {
					state = "已禁用"
				}
				add(CardModOption{ID: shareID(), Path: current, Name: pack.Name, Version: pack.Version, Size: file.Size(), Source: "installed", Blocked: state})
			}
			if len(groups[dep.GUID]) == 0 {
				return
			}
			reviewOnly[dep.GUID] = true
		}
		add(CardModOption{ID: shareID(), Path: path, Name: m.Name, Version: m.Version, Size: stat.Size(), Source: source, Author: m.Author, Blocked: "版本不同，仅供对比，不覆盖游戏文件"})
	}
	seen := map[string]bool{}
	inspect := func(path, source string) {
		if ctx.Err() != nil {
			return
		}
		path = upgradeLongPath(filepath.Clean(path))
		k := normalizedModKey(path)
		if seen[k] {
			return
		}
		seen[k] = true
		stat, err := browserTransferInfo(path)
		if err != nil || stat.IsDir() {
			p.Invalid++
			return
		}
		p.Scanned++
		f, err := os.Open(path)
		if err != nil {
			p.Invalid++
			return
		}
		m, err := inspectMod(f, stat.Size())
		f.Close()
		if err != nil {
			p.Invalid++
			return
		}
		// Auto-import only exact GUIDs or aliases explicitly declared in the
		// manifest. Do not use heuristic repairs of malformed card IDs here.
		var match *CardFocusDependency
		for _, guid := range cardModKeys(m) {
			if dep, ok := lookup[guid]; ok {
				if dep.State == "installed" || dep.State == "disabled" || dep.State == "duplicate" || live[guid].GUID != "" {
					p.Installed++
					if dep.State != "repository" {
						compareExisting(dep, path, source, m, stat)
					}
					return
				}
				if match == nil {
					match = &dep
				}
			}
		}
		if match == nil {
			p.Unrelated++
			return
		}
		if !cardModCompatible(m, info.Game) {
			p.Incompatible++
			return
		}
		if _, inside := modRelative(gameRoot, path); inside == nil || live[m.GUID].GUID != "" {
			p.Installed++
			return
		}
		file := filepath.Base(path)
		target := filepath.Join(dest.Root, completionCopyRelative(match.targetFolder, m.Author), file)
		option := CardModOption{ID: shareID(), Source: source, Path: path, Target: target, Author: m.Author, Name: m.Name, Version: m.Version, Size: stat.Size()}
		if option.Name == "" {
			option.Name = file
		}
		if _, err := os.Lstat(target); !errors.Is(err, os.ErrNotExist) {
			option.Blocked = "目标已存在或不可访问"
		}
		candidate := &shareCatalogMod{ModRow: ModRow{Path: path, Root: filepath.Dir(path), Version: m.Version, Author: m.Author}}
		row := CompletionRow{GUID: match.GUID, Game: info.Game, TargetFolder: match.targetFolder, candidate: candidate}
		if m.GUID == match.ResolvedGUID {
			row.ResolvedGUID = match.ResolvedGUID
		}
		p.files[option.ID] = &cardModCandidate{option, m, stat, row}
		groups[match.GUID] = append(groups[match.GUID], option)
	}
	for _, dep := range info.Mods {
		if dep.State != "repository" {
			continue
		}
		for _, pack := range dep.Packages {
			if pack.Enabled {
				inspect(filepath.Join(pack.Folder, pack.File), "repository")
			}
		}
	}
	if err := a.findCardModFiles(ctx, p, paths, nearby, inspect); err != nil {
		return empty, err
	}
	for _, dep := range info.Mods {
		if options := groups[dep.GUID]; len(options) > 0 {
			for i := range options {
				options[i].Path = p.archives.origin(options[i].Path)
			}
			p.Groups = append(p.Groups, CardModGroup{GUID: dep.GUID, Options: options, ReviewOnly: reviewOnly[dep.GUID]})
		}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if ctx.Err() != nil {
		return empty, ctx.Err()
	}
	if s.scan != ctx || s.info.ImportID != key {
		return empty, errCardModExpired
	}
	s.plan = p
	retained = true
	return p.CardModPreview, nil
}

func cardModKeys(m modManifest) []string { return append([]string{m.GUID}, m.Aliases...) }
func cardModCompatible(m modManifest, game string) bool {
	if previewCompatible(m, game) {
		return true
	}
	for _, label := range append([]string{m.Game}, m.Games...) {
		for _, v := range strings.FieldsFunc(label, func(c rune) bool { return c == ',' || c == ';' || c == '/' }) {
			if modGame(strings.ReplaceAll(v, " ", "")) == game {
				return true
			}
		}
	}
	return false
}

func (a *App) applyCardMods(s *cardModSession, id string, ids []string) (_ CardModResult, logErr error) {
	var out CardModResult
	s.mu.Lock()
	p := s.plan
	if p == nil || id != p.ID || len(ids) == 0 || len(ids) > len(p.files) {
		s.mu.Unlock()
		return out, errCardModExpired
	}
	s.plan = nil
	s.mu.Unlock()
	defer p.archives.close()
	ctx, done, err := a.repository.beginJob("卡片浏览器", "补全当前卡片 Mod", &logErr)
	if err != nil {
		return out, err
	}
	defer done()
	if err = a.repository.gamesClosed(); err != nil {
		return out, err
	}
	if _, err = browserCardSource(p.card); err != nil {
		return out, err
	}
	dest, err := a.cardModTarget(p.Game)
	if err != nil || !sameModPath(dest.Root, p.dest.Root) {
		return out, errCardModExpired
	}
	if root, err := os.Stat(dest.Root); err != nil || !os.SameFile(root, p.root) {
		return out, errCardModExpired
	}
	reserved := map[string]bool{}
	targets := map[string]bool{}
	for _, key := range ids {
		c := p.files[key]
		if c == nil || c.Blocked != "" || targets[normalizedModKey(c.Target)] {
			return out, errCardModExpired
		}
		targets[normalizedModKey(c.Target)] = true
		for _, guid := range cardModKeys(c.manifest) {
			if reserved[guid] {
				return out, errors.New("所选文件存在重复 GUID，请每组只选一个版本")
			}
			reserved[guid] = true
		}
	}
	// Recheck the live game directory once per confirmed batch. Never install
	// another version if a mod appeared after the preview was prepared.
	db, err := a.repository.connection()
	if err != nil {
		return out, err
	}
	var delta *modScanDelta
	if p.indexed {
		delta = &modScanDelta{}
	}
	scan, cache, err := a.repository.scanModFiles(ctx, db, dest, a.repository.report, true, delta)
	if err != nil {
		return out, err
	}
	if delta == nil || len(cache) > 0 || len(delta.removed) > 0 {
		if err = commitModSource(ctx, db, scan, cache, delta); err != nil {
			return out, err
		}
	}
	for i, key := range ids {
		c := p.files[key]
		if ctx.Err() != nil {
			out.Warnings = append(out.Warnings, "操作已取消")
			break
		}
		a.repository.report("正在补全 Mod", i+1, len(ids), c.Name)
		path, m, err := completionCopyValidated(ctx, &c.row, dest, func(stat os.FileInfo, m modManifest) error {
			if !os.SameFile(stat, c.stat) || stat.Size() != c.Size || !stat.ModTime().Equal(c.stat.ModTime()) ||
				m.GUID != c.manifest.GUID || !slices.Equal(m.Aliases, c.manifest.Aliases) || m.Author != c.Author || m.Version != c.Version || !cardModCompatible(m, p.Game) {
				return errCardModExpired
			}
			for _, guid := range cardModKeys(m) {
				if _, exists := scan.Index[guid]; exists {
					return errors.New("游戏目录已存在该 GUID，已跳过")
				}
			}
			return nil
		})
		if err != nil {
			if errors.Is(err, os.ErrExist) {
				err = errors.New("目标文件已存在，未覆盖")
			}
			out.Warnings = append(out.Warnings, c.Name+" · "+err.Error())
			continue
		}
		out.Count++
		m.Root, m.Path, m.File, m.Size, m.Enabled = dest.Root, path, filepath.Base(path), c.Size, true
		m.Relative, _ = modRelative(dest.Root, path)
		for _, guid := range cardModKeys(m) {
			scan.Index[guid] = m
		}
		if err = completionRegistered(a.repository, context.Background(), dest, path, m); err != nil {
			out.Warnings = append(out.Warnings, c.Name+" · 文件已复制，请刷新 Mod 索引："+err.Error())
		}
	}
	if out.Count > 0 {
		a.repository.mu.Lock()
		clear(a.repository.plans)
		a.repository.mu.Unlock()
		a.model.refreshPreviewMods(scan)
	}
	return out, nil
}
