package desktop

import (
	"cmp"
	"context"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf16"
)

// Keep the preview's live game selection separate from the library's persistent
// index. Installing a new archive shouldn't require rebuilding the library.
type previewModIndex struct {
	sync.Mutex
	root      string
	stamp     time.Time
	until     time.Time
	catalog   *previewCatalog
	migration bool
}

func (a *App) previewMods(ctx context.Context, game, root string) (*previewCatalog, error) {
	if root == "" {
		return nil, nil
	}
	idx := &a.model.kkIndex
	if game == "kks" {
		idx = &a.model.kksIndex
	}
	enabled := previewMigrationEnabled(a.repository.configuredPath(game + "_root"))
	idx.Lock()
	defer idx.Unlock()
	st, err := os.Stat(root)
	if err != nil {
		return nil, err
	}
	if idx.root == root && idx.migration == enabled && idx.stamp.Equal(st.ModTime()) && time.Now().Before(idx.until) {
		return idx.catalog, nil
	}
	db, err := a.repository.connection()
	if err != nil {
		return nil, err
	}
	scan, _, err := a.repository.collectSource(ctx, db, ModSource{Root: root, Game: game, Key: game + "_mods"}, nil, false)
	if err != nil {
		return nil, err
	}
	catalog := makePreviewCatalog(scan, enabled)
	idx.root, idx.stamp, idx.until, idx.catalog, idx.migration = root, st.ModTime(), time.Now().Add(45*time.Second), catalog, enabled
	return catalog, nil
}

func selectPreviewMods(scan modScanSource) map[string]ModRow {
	return makePreviewCatalog(scan, true).entries
}
func previewCompatible(m modManifest, game string) bool {
	if m.Game == "" && len(m.Games) == 0 {
		return true
	}
	accept := func(label string) bool {
		label = strings.ToLower(strings.TrimSpace(label))
		if game == "kks" {
			return label == "koikatsu sunshine" || label == "koikatu sunshine" || label == "コイカツ sunshine" || label == "kks"
		}
		return label == "koikatsu" || label == "koikatu" || label == "コイカツ" || label == "kk"
	}
	return accept(m.Game) || slices.ContainsFunc(m.Games, accept)
}
func previewArchiveAllowed(m modManifest, src ModSource) bool {
	if !m.Enabled || m.GUID == "" || !sameModPath(m.Root, src.Root) {
		return false
	}
	if previewCompatible(m, src.Game) {
		return true
	}
	if len(m.Games) != 0 {
		return false
	}
	m.Games = readPreviewManifest(m).Games
	return previewCompatible(m, src.Game)
}
func previewModRow(m modManifest) ModRow {
	return ModRow{GUID: m.GUID, Root: m.Root, Relative: m.Relative, Path: m.Path, File: m.File, Enabled: true, Version: m.Version, Size: m.Size}
}
func makePreviewCatalog(scan modScanSource, enabled bool) *previewCatalog {
	c := &previewCatalog{rules: map[previewID]previewID{}}
	candidates := map[string][]modManifest{}
	add := func(m modManifest) {
		if !previewArchiveAllowed(m, scan.Source) {
			return
		}
		candidates[m.GUID] = append(candidates[m.GUID], m)
	}
	for key, m := range scan.Index {
		if key == m.GUID {
			add(m)
		}
	}
	for _, m := range scan.Duplicates {
		add(m)
	}
	entries := make(map[string]ModRow, len(candidates))
	for id, group := range candidates {
		m := preferredKKMod(group)
		if enabled && len(m.Pairs) > 0 {
			c.addRules(id, readPreviewManifest(m))
		}
		entries[id] = previewModRow(m)
		// Only pass enabled candidates to the reader. The actual category
		// and texture must be confirmed in the archive's character list.
		hint := strings.ToLower(m.GUID + " " + m.File + " " + m.Name + " " + strings.Join(m.Evidence, " "))
		if strings.Contains(hint, "filter_") || containsModText(strings.ToLower(m.File+" "+m.Name), "filter", " lut", "滤镜", "フィルタ") {
			c.filterSources = append(c.filterSources, entries[id])
		}
		if m.Lists > 0 && (containsModText(hint, "ramp", "shadow", "陰影", "阴影") || m.Size <= 128<<10 && m.Bundles > 0) {
			c.rampSources = append(c.rampSources, modelFields{"path": m.Path, "guid": m.GUID, "size": m.Size})
		}
	}
	slices.SortFunc(c.rampSources, func(a, b modelFields) int { return strings.Compare(a["guid"].(string), b["guid"].(string)) })
	c.entries = entries
	// Older indices can contain untyped aliases. Never promote a typed
	// migration into a whole-package alias or use a disabled owner's aliases.
	if enabled {
		for alias, m := range scan.Index {
			if _, ok := entries[alias]; !ok && len(m.Pairs) == 0 && m.Enabled {
				if row, ok := entries[m.GUID]; ok {
					entries[alias] = row
				}
			}
		}
	}
	return c
}

// Rank installed packages once per GUID. A repository is an archive,
// so try the same ranking over all candidates for the requested list row.
func rankPreviewMods(group []modManifest) {
	if len(group) < 2 {
		return
	}
	unversioned := slices.ContainsFunc(group, func(m modManifest) bool { return strings.TrimSpace(m.Version) == "" })
	stamps := map[string]time.Time{}
	if unversioned {
		for _, m := range group {
			if st, e := os.Lstat(m.Path); e == nil && st.Mode().IsRegular() {
				stamps[m.Path] = st.ModTime()
			}
		}
	}
	slices.SortStableFunc(group, func(a, b modManifest) int {
		if unversioned {
			if n := stamps[b.Path].Compare(stamps[a.Path]); n != 0 {
				return n
			}
		} else {
			if n := previewVersionCompare(b.Version, a.Version); n != 0 {
				return n
			}
			length := func(s string) int { return len(utf16.Encode([]rune(filepath.Clean(s)))) }
			if n := cmp.Compare(length(b.Path), length(a.Path)); n != 0 {
				return n
			}
		}
		return strings.Compare(filepath.Clean(a.Path), filepath.Clean(b.Path))
	})
}
func preferredKKMod(group []modManifest) modManifest {
	rankPreviewMods(group)
	return group[0]
}

func previewVersionParts(value string) []string {
	value = strings.TrimLeft(strings.TrimSpace(value), "VvRr ")
	var tokens []string
	var lastDigit bool
	start := 0
	for i, ch := range value {
		if strings.ContainsRune(". -,_", ch) {
			tokens = append(tokens, value[start:i])
			start = i + 1
			continue
		}
		digit := unicode.IsDigit(ch)
		if i > start && digit != lastDigit {
			tokens = append(tokens, value[start:i])
			start = i
		}
		lastDigit = digit
	}
	return append(tokens, value[start:])
}

func previewVersionCompare(a, b string) int {
	x, y := previewVersionParts(a), previewVersionParts(b)
	part := func(parts []string, i int) string {
		if i >= len(parts) || parts[i] == "" {
			return "0"
		}
		return parts[i]
	}
	for i := 0; i < max(len(x), len(y)); i++ {
		p, q := part(x, i), part(y, i)
		v, e1 := strconv.ParseInt(p, 10, 32)
		w, e2 := strconv.ParseInt(q, 10, 32)
		if e1 == nil && e2 == nil {
			if v != w {
				return cmp.Compare(v, w)
			}
			continue
		}
		if e1 == nil {
			if v == 0 {
				return -1
			}
			p = strconv.FormatInt(v, 10)
		}
		if e2 == nil {
			if w == 0 {
				return 1
			}
			q = strconv.FormatInt(w, 10)
		}
		if p != q {
			return strings.Compare(p, q)
		}
	}
	return 0
}
