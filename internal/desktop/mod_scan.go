package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode"

	"golang.org/x/net/html/charset"
)

type modManifest struct {
	GUID            string              `json:"guid"`
	Name            string              `json:"name"`
	Version         string              `json:"version"`
	Author          string              `json:"author"`
	Description     string              `json:"description"`
	Game            string              `json:"game"`
	Games           []string            `json:"games,omitempty"`
	Schema          string              `json:"schema_ver"`
	Path            string              `json:"path"`
	Root            string              `json:"source_root"`
	Relative        string              `json:"relative_path"`
	File            string              `json:"file_name"`
	Size            int64               `json:"file_size"`
	Enabled         bool                `json:"enabled"`
	Aliases         []string            `json:"migration_guids"`
	Pairs           []map[string]string `json:"migration_pairs"`
	ManifestPath    string              `json:"manifest_path"`
	Bundles         int                 `json:"assetbundle_count"`
	Textures        int                 `json:"texture_file_count"`
	Thumbs          int                 `json:"thumbnail_count"`
	Text            int                 `json:"text_file_count"`
	Lists           int                 `json:"list_file_count"`
	Candidates      int                 `json:"bundle_candidate_count"`
	Entries         int                 `json:"total_entries"`
	Uncompressed    int64               `json:"total_uncompressed_size"`
	SHA256          string              `json:"sha256"`
	Shaders         []string            `json:"material_editor_shaders"`
	RuntimeShaders  []string            `json:"material_editor_shader_runtime_names"`
	Flags           []string            `json:"content_flags"`
	Evidence        []string            `json:"content_evidence"`
	MetadataVersion int                 `json:"content_profile_version"`
	CSVIssues       []map[string]any    `json:"studio_csv_issues"`
}

type modXMLElement struct {
	Name     xml.Name        `xml:"-"`
	Attrs    []xml.Attr      `xml:",any,attr"`
	Text     string          `xml:",chardata"`
	Children []modXMLElement `xml:",any"`
}

func (e *modXMLElement) UnmarshalXML(decoder *xml.Decoder, start xml.StartElement) error {
	type data modXMLElement
	if err := decoder.DecodeElement((*data)(e), &start); err != nil {
		return err
	}
	e.Name = start.Name
	return nil
}

var migrationPattern = regexp.MustCompile(`(?i)\b(?:com|org|net|jp|kk|kks|sideloader|illusionmods)[a-z0-9_.-]{5,}\b`)

func parseModManifest(raw []byte) (modManifest, error) {
	m := modManifest{MetadataVersion: 5}
	decoder := xml.NewDecoder(bytes.NewReader(raw))
	decoder.CharsetReader = charset.NewReaderLabel
	var root modXMLElement
	if err := decoder.Decode(&root); err != nil {
		return m, err
	}
	var elements []modXMLElement
	var walk func(modXMLElement)
	walk = func(node modXMLElement) {
		elements = append(elements, node)
		for _, child := range node.Children {
			walk(child)
		}
	}
	walk(root)
	text := func(names ...string) string {
		for _, el := range elements {
			if slices.Contains(names, strings.ToLower(el.Name.Local)) {
				return strings.TrimSpace(el.Text)
			}
		}
		return ""
	}
	attr := func(names ...string) string {
		for _, el := range elements {
			for _, a := range el.Attrs {
				if slices.Contains(names, strings.ToLower(a.Name.Local)) {
					return strings.TrimSpace(a.Value)
				}
			}
		}
		return ""
	}
	first := func(values ...string) string {
		for _, value := range values {
			if value != "" {
				return value
			}
		}
		return ""
	}
	m.GUID = strings.ToLower(first(text("guid"), attr("guid")))
	if m.GUID == "" {
		return m, errors.New("Manifest 缺少 GUID")
	}
	m.Name = first(text("name"), attr("name"))
	m.Version = first(text("version"), attr("version"))
	m.Author = first(text("author"), text("creator"), attr("author", "creator"))
	m.Description = first(text("description", "desc"), attr("description", "desc"))
	m.Game = first(text("game", "games"), attr("game", "games"))
	for _, el := range elements {
		if strings.EqualFold(el.Name.Local, "game") && strings.TrimSpace(el.Text) != "" {
			m.Games = append(m.Games, strings.TrimSpace(el.Text))
		}
	}
	m.Schema = first(attr("schema-ver", "schemaver"), text("schema-ver", "schemaver"))
	pairs := map[string]bool{}
	for _, el := range elements {
		tag := strings.ToLower(el.Name.Local)
		if tag == "kk_uncensorselector" && !slices.Contains(m.Flags, "selector_body") {
			for _, child := range el.Children {
				if strings.EqualFold(child.Name.Local, "body") {
					m.Flags = append(m.Flags, "selector_body")
					break
				}
			}
		}
		if tag == "shader" {
			for _, a := range el.Attrs {
				if strings.EqualFold(a.Name.Local, "name") && strings.TrimSpace(a.Value) != "" {
					m.Shaders = append(m.Shaders, strings.TrimSpace(a.Value))
				}
			}
		}
		values := make(map[string]string)
		migration := strings.Contains(tag, "migration") || strings.Contains(strings.ToLower(el.Text), "guidold")
		blob := el.Text
		for _, a := range el.Attrs {
			key := strings.NewReplacer("-", "", "_", "").Replace(strings.ToLower(a.Name.Local))
			values[key] = strings.TrimSpace(a.Value)
			blob += " " + a.Value
			migration = migration || key == "guidold" || key == "oldguid"
		}
		if !migration {
			continue
		}
		old := first(values["guidold"], values["oldguid"], values["old"])
		target := strings.ToLower(first(values["guidnew"], values["newguid"], values["new"], m.GUID))
		kind := first(values["migrationtype"], values["type"])
		olds := []string{old}
		if old == "" {
			olds = migrationPattern.FindAllString(blob, -1)
			kind = "fallback"
		}
		for _, alias := range olds {
			alias = strings.ToLower(strings.Trim(strings.TrimSpace(alias), " .,;:'\"[]{}()<>/\\"))
			if alias == "" || alias == m.GUID || pairs[alias+"\x00"+target+"\x00"+kind] {
				continue
			}
			pairs[alias+"\x00"+target+"\x00"+kind] = true
			m.Pairs = append(m.Pairs, map[string]string{"guidOld": alias, "guidNew": target, "migrationType": kind})
			if target == m.GUID && !slices.Contains(m.Aliases, alias) {
				m.Aliases = append(m.Aliases, alias)
			}
		}
	}
	slices.Sort(m.Aliases)
	return m, nil
}

func isModArchive(name string) bool {
	switch strings.ToLower(filepath.Ext(name)) {
	case ".zipmod", ".zip", ".zipmodzip", ".zi_mod", ".zi_":
		return true
	}
	return false
}

func inspectMod(file *os.File, size int64) (modManifest, error) {
	var m modManifest
	archive, err := zip.NewReader(file, size)
	if err != nil {
		return m, err
	}
	var manifest *zip.File
	for _, entry := range archive.File {
		name := strings.ReplaceAll(entry.Name, `\`, "/")
		if !strings.HasSuffix(strings.ToLower(name), "manifest.xml") {
			continue
		}
		if manifest == nil || (!strings.Contains(name, "/") && strings.Contains(strings.ReplaceAll(manifest.Name, `\`, "/"), "/")) || (strings.Contains(name, "/") == strings.Contains(strings.ReplaceAll(manifest.Name, `\`, "/"), "/") && len(name) < len(manifest.Name)) {
			manifest = entry
		}
	}
	if manifest == nil || manifest.UncompressedSize64 > 2<<20 {
		return m, errors.New("无可读的 manifest.xml")
	}
	reader, err := manifest.Open()
	if err != nil {
		return m, err
	}
	raw, err := io.ReadAll(io.LimitReader(reader, 2<<20+1))
	_ = reader.Close()
	if err != nil || len(raw) > 2<<20 {
		return m, errors.New("无法读取 manifest.xml")
	}
	m, err = parseModManifest(raw)
	if err != nil {
		return m, err
	}
	m.ManifestPath = manifest.Name
	flag := func(value, name string) {
		if !slices.Contains(m.Flags, value) {
			m.Flags = append(m.Flags, value)
		}
		if len(m.Evidence) < 32 && !slices.Contains(m.Evidence, name) {
			m.Evidence = append(m.Evidence, name)
		}
	}
	for _, entry := range archive.File {
		if entry.FileInfo().IsDir() {
			continue
		}
		name := strings.ToLower(strings.ReplaceAll(entry.Name, `\`, "/"))
		ext := filepath.Ext(name)
		m.Entries++
		m.Uncompressed += int64(entry.UncompressedSize64)
		switch ext {
		case ".unity3d", ".assetbundle", ".bundle", ".assets":
			m.Bundles++
		case ".png", ".jpg", ".jpeg", ".tga", ".bmp", ".dds", ".webp", ".psd":
			m.Textures++
			if strings.Contains(name, "thumb") || strings.Contains(name, "preview") || strings.Contains(name, "icon") {
				m.Thumbs++
			}
		case ".txt", ".csv", ".xml", ".json", ".bytes", ".ini", ".cfg", ".yaml", ".yml":
			m.Text++
		case "":
			if containsModText(name, "abdata/", "chara/", "studio/", "map/", "custom/", "h/", "sound/", "list/") {
				m.Candidates++
			}
		}
		if containsModText(name, "list", "characustom") {
			m.Lists++
		}
		if strings.HasPrefix(name, "abdata/chara/") || containsModText(name, "characustom", "/chara/") {
			flag("character_custom", name)
		}
		if strings.HasPrefix(name, "abdata/map/") || strings.HasPrefix(name, "map/") {
			flag("map_resource", name)
		}
		if strings.HasPrefix(name, "abdata/studio/") || strings.HasPrefix(name, "studio/") || strings.HasPrefix(filepath.Base(name), "itemlist_") {
			flag("studio_item", name)
		}
		for _, part := range strings.Split(name, "/") {
			if slices.Contains([]string{"animation", "animations", "anime", "anim", "anims", "pose", "poses"}, part) {
				flag("pose_or_animation", name)
			}
			if part == "shader" || strings.HasSuffix(part, "shaders") {
				flag("shader", name)
			}
		}
		if containsModText(name, "uncensor", "uncensorselector") {
			flag("uncensor_or_base", name)
		}
		if ext == ".csv" && strings.HasPrefix(filepath.Base(name), "itemlist_") {
			m.CSVIssues = append(m.CSVIssues, modStudioIssues(entry)...)
		}
	}
	if len(m.Shaders) > 0 {
		flag("shader", "manifest.xml")
	}
	slices.Sort(m.Flags)
	return m, nil
}

func containsModText(text string, words ...string) bool {
	for _, word := range words {
		if strings.Contains(text, word) {
			return true
		}
	}
	return false
}

type modScanSource struct {
	Source     ModSource
	Index      map[string]modManifest
	Duplicates []modManifest
	Bad        []string
	Warnings   []string
}

type modFileCache struct {
	MTime    float64
	Size     int64
	OK       bool
	Payload  string
	Relative string
}

func rawModJSON(value any) string { data, _ := json.Marshal(value); return string(data) }

func normalizedModKey(path string) string { return strings.ToLower(filepath.Clean(path)) }

func modTimestamp() float64 { return float64(time.Now().UnixNano()) / 1e9 }

func (r *modRepository) build(ctx context.Context) (int, error) {
	db, err := r.connection()
	if err != nil {
		return 0, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return 0, err
	}
	total := 0
	visited := map[string]bool{}
	for _, s := range sources {
		if s.Root == "" || visited[normalizedModKey(s.Root)] {
			continue
		}
		visited[normalizedModKey(s.Root)] = true
		if err := ctx.Err(); err != nil {
			return total, err
		}
		report, cache, err := r.scanSource(ctx, db, s, r.report)
		if err != nil {
			return total, fmt.Errorf("%s：%w", s.Label, err)
		}
		if err := saveModSource(ctx, db, report, cache); err != nil {
			return total, err
		}
		total += len(report.Index)
	}
	if len(visited) == 0 {
		return 0, errors.New("请先在软件设置中配置游戏 Mods 或外部 Mod 仓库目录")
	}
	return total, nil
}

func (r *modRepository) scanSource(ctx context.Context, db *sql.DB, source ModSource, progress func(string, int, int, string)) (modScanSource, map[string]modFileCache, error) {
	return r.collectSource(ctx, db, source, progress, true)
}

// A live preview needs the resolved manifests, but never writes the library
// cache. Use the directory listing's file metadata on that read-only path.
func (r *modRepository) collectSource(ctx context.Context, db *sql.DB, source ModSource, progress func(string, int, int, string), save bool) (modScanSource, map[string]modFileCache, error) {
	return r.scanModFiles(ctx, db, source, progress, save, nil)
}

// Automatic refresh shares the scanner's ordering, alias resolution and
// compatibility checks. Only changed rows need a SQLite write.
type modScanDelta struct {
	force                    map[string]bool
	removed                  []string
	added, replaced, invalid int
}

func (r *modRepository) scanModFiles(ctx context.Context, db *sql.DB, source ModSource, progress func(string, int, int, string), save bool, delta *modScanDelta) (modScanSource, map[string]modFileCache, error) {
	result := modScanSource{Source: source, Index: make(map[string]modManifest), Bad: []string{}, Warnings: []string{}, Duplicates: []modManifest{}}
	root, err := os.OpenRoot(source.Root)
	if err != nil {
		return result, nil, err
	}
	defer root.Close()
	if progress != nil {
		progress("正在收集 Mod 文件", 0, 0, source.Label)
	}
	old := make(map[string]modFileCache)
	rows, err := db.QueryContext(ctx, `SELECT path,mtime,size,ok,payload FROM zipmod_cache WHERE root=?`, normalizedModKey(source.Root))
	if err != nil {
		return result, nil, err
	}
	for rows.Next() {
		var path string
		var info modFileCache
		if err := rows.Scan(&path, &info.MTime, &info.Size, &info.OK, &info.Payload); err != nil {
			rows.Close()
			return result, nil, err
		}
		old[path] = info
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return result, nil, err
	}
	rows.Close()
	type archiveEntry struct {
		path  string
		entry fs.DirEntry
	}
	var paths []archiveEntry
	err = fs.WalkDir(root.FS(), ".", func(path string, entry fs.DirEntry, walkErr error) error {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if walkErr != nil {
			return walkErr
		}
		if entry.IsDir() && (strings.EqualFold(entry.Name(), "_DuplicateArchive") || strings.EqualFold(entry.Name(), "OnionProtocol_Backups")) {
			return fs.SkipDir
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) == 0 && !entry.IsDir() && isModArchive(entry.Name()) {
			paths = append(paths, archiveEntry{path, entry})
		}
		return nil
	})
	if err != nil {
		return result, nil, err
	}
	var cache map[string]modFileCache
	if save {
		cache = make(map[string]modFileCache, len(paths))
	}
	for index, item := range paths {
		path := item.path
		if ctx.Err() != nil {
			return result, nil, ctx.Err()
		}
		if progress != nil && (index%25 == 0 || index+1 == len(paths)) {
			progress("建立全局索引", index+1, len(paths), source.Label+" · "+filepath.Base(path))
		}
		rel := filepath.FromSlash(path)
		absolute := filepath.Join(source.Root, rel)
		key := normalizedModKey(absolute)
		if strings.ContainsFunc(rel, func(r rune) bool { return unicode.IsControl(r) || unicode.In(r, unicode.Cf) }) {
			result.Bad = append(result.Bad, "路径含不可见字符："+rel)
		}
		var stat fs.FileInfo
		if save && delta == nil {
			stat, err = root.Stat(rel)
		} else {
			stat, err = item.entry.Info()
		}
		if err != nil {
			if delta != nil {
				return result, nil, err
			}
			result.Bad = append(result.Bad, rel+"："+err.Error())
			continue
		}
		current := modFileCache{Relative: rel, MTime: float64(stat.ModTime().UnixNano()) / 1e9, Size: stat.Size()}
		var info modManifest
		prev, found := old[key]
		delete(old, key)
		reuse := found && prev.MTime == current.MTime && prev.Size == current.Size && (delta == nil || !delta.force[key])
		cached := reuse && prev.OK && json.Unmarshal([]byte(prev.Payload), &info) == nil && info.MetadataVersion >= 5 && info.GUID != ""
		if cached {
			current.OK = true
		} else {
			file, openErr := root.Open(rel)
			parseErr := openErr
			if openErr == nil {
				info, parseErr = inspectMod(file, stat.Size())
				_ = file.Close()
			}
			if parseErr != nil {
				result.Bad = append(result.Bad, rel+"："+parseErr.Error())
				if save {
					current.Payload = rawModJSON(map[string]string{"reason": parseErr.Error()})
					if delta != nil {
						if reuse && !prev.OK && current.Payload == prev.Payload {
							continue
						}
						delta.invalid++
					}
					cache[key] = current
				}
				continue
			}
			current.OK = true
		}
		info.Path, info.Root, info.Relative, info.File, info.Size = absolute, source.Root, rel, stat.Name(), stat.Size()
		ext := strings.ToLower(filepath.Ext(info.File))
		info.Enabled = ext == ".zipmod" || ext == ".zip"
		if info.Name == "" {
			info.Name = strings.TrimSuffix(info.File, filepath.Ext(info.File))
		}
		if save && (delta == nil || !cached) {
			current.Payload = rawModJSON(info)
			cache[key] = current
			if delta != nil {
				if found {
					delta.replaced++
				} else {
					delta.added++
				}
			}
		}
		if _, exists := result.Index[info.GUID]; exists {
			result.Duplicates = append(result.Duplicates, info)
			continue
		}
		result.Index[info.GUID] = info
		for _, alias := range info.Aliases {
			if _, exists := result.Index[alias]; !exists {
				result.Index[alias] = info
			}
		}
	}
	if delta != nil {
		for path := range old {
			delta.removed = append(delta.removed, path)
		}
	}
	return result, cache, nil
}

func saveModSource(ctx context.Context, db *sql.DB, scan modScanSource, cache map[string]modFileCache) error {
	return commitModSource(ctx, db, scan, cache, nil)
}

func commitModSource(ctx context.Context, db *sql.DB, scan modScanSource, cache map[string]modFileCache, delta *modScanDelta) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	s := scan.Source
	now := modTimestamp()
	rootKey := normalizedModKey(s.Root)
	if delta == nil {
		if _, err = tx.ExecContext(ctx, `DELETE FROM zipmod_cache WHERE root=?`, rootKey); err != nil {
			return err
		}
	} else {
		for _, path := range delta.removed {
			if _, err = tx.ExecContext(ctx, `DELETE FROM zipmod_cache WHERE root=? AND path=?`, rootKey, path); err != nil {
				return err
			}
		}
	}
	writeCache, err := tx.PrepareContext(ctx, `INSERT OR REPLACE INTO zipmod_cache(root,path,relative_path,mtime,size,ok,payload,updated_at) VALUES(?,?,?,?,?,?,?,?)`)
	if err != nil {
		return err
	}
	defer writeCache.Close()
	for path, item := range cache {
		if _, err = writeCache.ExecContext(ctx, rootKey, path, item.Relative, item.MTime, item.Size, item.OK, item.Payload, now); err != nil {
			return err
		}
	}
	var unchanged map[string]bool
	if delta == nil {
		if _, err = tx.ExecContext(ctx, `DELETE FROM zipmod_global_index WHERE source_key=?`, s.Key); err != nil {
			return err
		}
	} else {
		unchanged, err = reconcileModGUIDs(ctx, tx, scan, cache)
		if err != nil {
			return err
		}
	}
	writeIndex, err := tx.PrepareContext(ctx, `INSERT INTO zipmod_global_index(source_key,guid,primary_guid,name,version,author,description,game,schema_ver,path,relative_path,file_name,file_size,enabled,source_root,migration_guids,manifest_path,assetbundle_count,texture_file_count,thumbnail_count,text_file_count,list_file_count,bundle_candidate_count,total_entries,total_uncompressed_size,sha256,payload,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`)
	if err != nil {
		return err
	}
	defer writeIndex.Close()
	for alias, m := range scan.Index {
		if unchanged[alias] {
			continue
		}
		if _, err = writeIndex.ExecContext(ctx, s.Key, alias, m.GUID, m.Name, m.Version, m.Author, m.Description, m.Game, m.Schema, m.Path, m.Relative, m.File, m.Size, m.Enabled, m.Root, rawModJSON(m.Aliases), m.ManifestPath, m.Bundles, m.Textures, m.Thumbs, m.Text, m.Lists, m.Candidates, m.Entries, m.Uncompressed, m.SHA256, rawModJSON(m), now); err != nil {
			return err
		}
	}
	if _, err = tx.ExecContext(ctx, `INSERT OR REPLACE INTO zipmod_global_sources(source_key,source_label,game,source_root,source_root_key,total_valid,duplicate_count,bad_file_count,warnings,duplicates,bad_files,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`, s.Key, s.Label, s.Game, s.Root, rootKey, len(scan.Index), len(scan.Duplicates), len(scan.Bad), rawModJSON(scan.Warnings), rawModJSON(scan.Duplicates), rawModJSON(scan.Bad), now); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `INSERT OR REPLACE INTO zipmod_global_compatibility(source_key,payload,updated_at) VALUES(?,?,?)`, s.Key, rawModJSON(compatibilityForScan(scan)), now); err != nil {
		return err
	}
	return tx.Commit()
}
