package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/csv"
	"encoding/json"
	"io"
	"path"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/japanese"
	"golang.org/x/text/encoding/unicode"
)

type completionIndexedMod struct {
	shareCatalogMod
	Size    int64
	Shaders []string
	Aliases []string
}

type completionSourceIndex struct {
	byGUID          map[string]completionIndexedMod
	mods            []completionIndexedMod
	duplicates      []completionIndexedMod
	migration       completionMigrations
	migrationOwners []modManifest
}

type completionCatalog map[string]*completionSourceIndex

func (a *App) completionCatalog(ctx context.Context, shaders bool) (completionCatalog, error) {
	return a.completionCatalogFor(ctx, shaders, nil)
}

// A card preview only needs its own GUIDs. Keep the full catalog for the
// completion workflow, which also needs to discover shader providers.
func (a *App) completionCatalogFor(ctx context.Context, shaders bool, keys []string) (completionCatalog, error) {
	db, err := a.repository.connection()
	if err != nil {
		return nil, err
	}
	sources, err := a.repository.sources(ctx, db)
	if err != nil {
		return nil, err
	}
	roots := map[string]string{}
	for _, source := range sources {
		roots[source.Key] = source.Root
	}
	out := completionCatalog{}
	sourceRows, err := db.QueryContext(ctx, `SELECT source_key,source_root,duplicates FROM zipmod_global_sources`)
	if err != nil {
		return nil, err
	}
	for sourceRows.Next() {
		var key, root, raw string
		if err = sourceRows.Scan(&key, &root, &raw); err != nil {
			sourceRows.Close()
			return nil, err
		}
		if roots[key] == "" || !sameModPath(root, roots[key]) {
			continue
		}
		index := &completionSourceIndex{byGUID: map[string]completionIndexedMod{}}
		out[key] = index
		var duplicates []modManifest
		_ = json.Unmarshal([]byte(raw), &duplicates)
		index.migrationOwners = duplicates
		for _, m := range duplicates {
			if m.Root != "" && !sameModPath(root, m.Root) {
				continue
			}
			name := m.Name
			if name == "" {
				name = m.File
			}
			row := ModRow{GUID: m.GUID, Primary: m.GUID, Name: name, Author: m.Author, Version: m.Version, File: m.File, Path: m.Path, Relative: m.Relative, Root: root, Enabled: m.Enabled}
			index.duplicates = append(index.duplicates, completionIndexedMod{shareCatalogMod{Source: key, ModRow: row, Game: m.Game}, m.Size, m.Shaders, m.Aliases})
		}
	}
	err = sourceRows.Err()
	sourceRows.Close()
	if err != nil {
		return nil, err
	}
	keys, err = a.loadCompletionMigrations(ctx, db, sources, out, keys)
	if err != nil {
		return nil, err
	}
	projection := "''"
	if shaders {
		projection = `CASE WHEN json_valid(payload) THEN coalesce(json_extract(payload, '$.material_editor_shaders'),'') ELSE '' END`
	}
	query := `SELECT source_key,guid,primary_guid,name,author,version,file_name,path,relative_path,source_root,game,enabled,file_size,` + projection + ` FROM zipmod_global_index`
	var args []any
	if keys != nil {
		raw, err := json.Marshal(keys)
		if err != nil {
			return nil, err
		}
		query += " WHERE guid IN (SELECT value FROM json_each(?))"
		args = append(args, string(raw))
	}
	rows, err := db.QueryContext(ctx, query+" ORDER BY source_key,guid", args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	seen := map[string]bool{}
	for rows.Next() {
		var m completionIndexedMod
		var shaderJSON string
		if err = rows.Scan(&m.Source, &m.GUID, &m.Primary, &m.Name, &m.Author, &m.Version, &m.File, &m.Path, &m.Relative, &m.Root, &m.Game, &m.Enabled, &m.Size, &shaderJSON); err != nil {
			return nil, err
		}
		index := out[m.Source]
		if index == nil || !sameModPath(m.Root, roots[m.Source]) {
			continue
		}
		if m.Name == "" {
			m.Name = m.File
		}
		if shaderJSON != "" {
			_ = json.Unmarshal([]byte(shaderJSON), &m.Shaders)
		}
		index.byGUID[m.GUID] = m
		key := m.Source + "\x00" + normalizedModKey(m.Path)
		if shaders && !seen[key] {
			index.mods = append(index.mods, m)
			seen[key] = true
		}
	}
	return out, rows.Err()
}

func (c completionCatalog) candidates(keys []string, aliases bool, sources ...string) []completionIndexedMod {
	current := map[string]bool{}
	var result []completionIndexedMod
	add := func(m completionIndexedMod, matched string) {
		if m.Primary != matched && (!aliases || c[m.Source].migration.typed[matched]) {
			return
		}
		key := normalizedModKey(m.Path)
		if seen, exists := current[key]; exists && seen {
			return
		}
		stat, err := completionStat(m.Path)
		if err != nil || m.Size > 0 && stat != m.Size {
			return
		}
		current[key] = true
		result = append(result, m)
	}
	// V2 merges the two repositories by GUID, then checks other versions.
	for _, key := range keys {
		for _, source := range sources {
			if index := c[source]; index != nil {
				if m, ok := index.byGUID[key]; ok {
					add(m, key)
				}
			}
		}
	}
	for _, source := range sources {
		if index := c[source]; index != nil {
			for _, m := range index.duplicates {
				if slices.Contains(keys, m.Primary) {
					add(m, m.Primary)
				} else if aliases {
					for _, alias := range m.Aliases {
						if slices.Contains(keys, alias) {
							add(m, alias)
						}
					}
				}
			}
		}
	}
	return result
}

type completionListKey struct{ Category, Slot int }

func completionResolveRepository(req completionRequirement, candidates []completionIndexedMod, lists map[string]map[completionListKey]bool) (completionIndexedMod, string, string) {
	if len(candidates) == 0 {
		return completionIndexedMod{}, "not_found", "索引没有对应的 GUID"
	}
	first := candidates[0]
	if len(candidates) == 1 {
		return first, "available", "唯一 GUID 命中"
	}
	category, ec := strconv.Atoi(req.Category)
	slot, es := strconv.Atoi(req.Slot)
	if ec == nil && es == nil {
		for _, mod := range candidates {
			key := normalizedModKey(mod.Path)
			entries, ok := lists[key]
			if !ok {
				entries = completionModList(mod)
				lists[key] = entries
			}
			if entries[completionListKey{category, slot}] {
				return mod, "available", "通过分类和槽位确认仓库版本"
			}
		}
		return first, "guid_only", "多个仓库版本的 GUID 相同，未找到匹配的分类和槽位"
	}
	return first, "guid_only", "多个仓库版本的 GUID 相同，卡片缺少分类或槽位"
}

func completionModList(mod completionIndexedMod) map[completionListKey]bool {
	entries := map[completionListKey]bool{}
	file, err := modOpenIndexed(mod.ModRow)
	if err != nil {
		return entries
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return entries
	}
	archive, err := zip.NewReader(file, info.Size())
	if err != nil {
		return entries
	}
	for _, member := range archive.File {
		name := strings.ToLower(strings.ReplaceAll(member.Name, "\\", "/"))
		studio := strings.Contains(name, "abdata/studio/info/") && strings.HasPrefix(path.Base(name), "itemlist_")
		character := strings.Contains(name, "abdata/list/characustom") || strings.Contains(name, "/list/characustom")
		if !strings.HasSuffix(name, ".csv") || (!studio && !character) || member.UncompressedSize64 > 32<<20 {
			continue
		}
		input, err := member.Open()
		if err != nil {
			continue
		}
		raw, err := io.ReadAll(io.LimitReader(input, 32<<20+1))
		input.Close()
		if err == nil && len(raw) <= 32<<20 {
			completionCSVList(raw, name, studio, entries)
		}
	}
	return entries
}

// Some Sideloader lists use UTF-16. Check the BOM before falling back
// to Shift JIS so preview and dependency checks see the same slot IDs.
func decodeModList(raw []byte) []byte {
	if bytes.HasPrefix(raw, []byte{0xff, 0xfe}) || bytes.HasPrefix(raw, []byte{0xfe, 0xff}) {
		if len(raw)%2 != 0 {
			return nil
		}
		decoded, err := unicode.UTF16(unicode.LittleEndian, unicode.ExpectBOM).NewDecoder().Bytes(raw)
		if err != nil {
			return nil
		}
		return decoded
	}
	if !utf8.Valid(raw) {
		raw, _ = japanese.ShiftJIS.NewDecoder().Bytes(raw)
	}
	return bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})
}

func completionCSVList(raw []byte, name string, studio bool, entries map[completionListKey]bool) {
	reader := csv.NewReader(bytes.NewReader(decodeModList(raw)))
	reader.FieldsPerRecord, reader.LazyQuotes = -1, true
	var rows [][]string
	for row, err := reader.Read(); err != io.EOF; row, err = reader.Read() {
		if err != nil {
			return
		}
		for i, cell := range row {
			row[i] = strings.Trim(strings.TrimSpace(cell), "\ufeff")
		}
		if slices.ContainsFunc(row, func(cell string) bool { return cell != "" }) {
			rows = append(rows, row)
		}
	}
	if len(rows) == 0 {
		return
	}
	field := func(row []string, i int) string {
		if i < 0 || i >= len(row) {
			return ""
		}
		return row[i]
	}
	if studio && slices.ContainsFunc(rows[0], func(s string) bool {
		return s == "管理番号" || s == "バンドルパス" || strings.EqualFold(s, "bundle path")
	}) {
		id := slices.IndexFunc(rows[0], func(s string) bool { return s == "管理番号" || strings.EqualFold(s, "id") })
		category := slices.IndexFunc(rows[0], func(s string) bool { return s == "中間項目" || strings.EqualFold(s, "category") })
		fallback := -1
		for _, part := range strings.Split(strings.TrimSuffix(path.Base(name), ".csv"), "_") {
			if n, err := strconv.Atoi(part); err == nil && n >= 0 {
				fallback = n
			}
		}
		for _, row := range rows[1:] {
			slot, err := strconv.Atoi(field(row, id))
			cat, errCategory := strconv.Atoi(field(row, category))
			if errCategory != nil {
				cat = fallback
			}
			if err == nil && slot >= 0 {
				entries[completionListKey{cat, slot}] = true
			}
		}
		return
	}
	if len(rows) < 4 {
		return
	}
	header := slices.IndexFunc(rows, func(row []string) bool { return strings.EqualFold(row[0], "id") })
	if header < 0 {
		return
	}
	category, err := strconv.Atoi(rows[0][0])
	if err != nil {
		category = -1
	}
	for _, row := range rows[header+1:] {
		if slot, err := strconv.Atoi(row[0]); err == nil && slot >= 0 {
			entries[completionListKey{category, slot}] = true
		}
	}
}

func (c completionCatalog) shaderProviders(sources ...string) map[string][]completionIndexedMod {
	out := map[string][]completionIndexedMod{}
	var mods []completionIndexedMod
	for _, source := range sources {
		if index := c[source]; index != nil {
			mods = append(mods, index.mods...)
			mods = append(mods, index.duplicates...)
		}
	}
	seen := map[string]bool{}
	for _, mod := range mods {
		key := normalizedModKey(mod.Path)
		if seen[key] {
			continue
		}
		seen[key] = true
		shaders := mod.Shaders
		if len(shaders) == 0 && len(mods) <= 80 {
			if f, err := modOpenIndexed(mod.ModRow); err == nil {
				if stat, err := f.Stat(); err == nil {
					if manifest, err := inspectMod(f, stat.Size()); err == nil {
						shaders = manifest.Shaders
					}
				}
				f.Close()
			}
		}
		for _, shader := range shaders {
			name := strings.ToLower(strings.TrimSpace(shader))
			if name != "" {
				out[name] = append(out[name], mod)
			}
		}
	}
	return out
}
