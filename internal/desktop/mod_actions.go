package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"unicode"

	"golang.org/x/text/unicode/norm"
)

type ModRule struct {
	Source string `json:"source_key,omitempty"`
	Game   string `json:"game,omitempty"`
	Path   string `json:"path"`
}

func (r *ModRule) UnmarshalJSON(data []byte) error {
	type rule ModRule
	var value struct {
		rule
		LegacySource string `json:"source"`
	}
	if err := json.Unmarshal(data, &value); err != nil {
		return err
	}
	*r = ModRule(value.rule)
	if r.Source == "" {
		r.Source = value.LegacySource
	}
	return nil
}

func (r *modRepository) importArchiveRules(current []ModRule, sources []ModSource) []ModRule {
	result := slices.Clone(current)
	for _, rule := range r.ruleSettings("unused").Protected {
		for _, source := range sources {
			if source.Root == "" || source.Game == "repository" {
				continue
			}
			if rule.Game != "" && rule.Game != "both" && !strings.EqualFold(rule.Game, source.Game) {
				continue
			}
			if rule.Source != "" && rule.Source != "all" && rule.Source != source.Key {
				continue
			}
			path := filepath.Clean(filepath.FromSlash(rule.Path))
			if rule.Path == "" || path == "." || !filepath.IsLocal(path) || strings.Contains(path, ":") {
				continue
			}
			if slices.ContainsFunc(result, func(old ModRule) bool { return old.Source == source.Key && sameModPath(old.Path, path) }) {
				continue
			}
			result = append(result, ModRule{Source: source.Key, Path: path})
		}
	}
	return result
}

type ModRules struct {
	Sideloader    bool      `json:"sideloader"`
	Compatibility bool      `json:"compatibility"`
	Protected     []ModRule `json:"protected"`
	CardTypes     []string  `json:"cardTypes,omitempty"`
	Workers       int       `json:"workers,omitempty"`
	SceneWorkers  int       `json:"sceneWorkers,omitempty"`
}

type ModPlanItem struct {
	ID             int    `json:"id"`
	Source         string `json:"source"`
	SourceKey      string `json:"sourceKey"`
	Name           string `json:"name"`
	GUID           string `json:"guid"`
	Author         string `json:"author"`
	Category       string `json:"category"`
	Status         string `json:"status"`
	Reason         string `json:"reason"`
	Relative       string `json:"relative"`
	Path           string `json:"path"`
	Destination    string `json:"destination"`
	Size           int64  `json:"size"`
	mtime          int64
	sourceRoot     ModSource
	manifest       modManifest
	recommendation string
	catalogMatch   bool
}

type ModPlan struct {
	OutputRoot string         `json:"outputRoot,omitempty"`
	ID         string         `json:"id"`
	Kind       string         `json:"kind"`
	Items      []ModPlanItem  `json:"items"`
	Counts     map[string]int `json:"counts"`
	Warnings   []string       `json:"warnings"`
}

type modPlan struct {
	ModPlan
	folder     *modAuthorFolder
	roots      []string
	repository string
	cards      []ModCardRoot
}
type ModActionResult struct {
	Count      int                   `json:"count"`
	Missing    int                   `json:"missing"`
	Warnings   []string              `json:"warnings"`
	Recycled   int                   `json:"recycled"`
	Sideloader *ModSideloaderCleanup `json:"sideloader,omitempty"`
}

func (r *modRepository) ruleSettings(kind string) ModRules {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.ruleSettingsLocked(kind)
}

func (r *modRepository) ruleSettingsLocked(kind string) ModRules {
	rules := ModRules{Sideloader: true, Compatibility: true, Protected: []ModRule{}}
	if kind == "unused" {
		if r.prefs.Unused != nil {
			return normalizeModScanRules(*r.prefs.Unused)
		}
		_ = json.Unmarshal(r.legacy["unused_mod_archive_protected_paths"], &rules.Protected)
		_ = json.Unmarshal(r.legacy["unused_mod_archive_protect_sideloader_modpack"], &rules.Sideloader)
		_ = json.Unmarshal(r.legacy["mod_check_queue_parse_workers"], &rules.Workers)
		_ = json.Unmarshal(r.legacy["mod_check_queue_scene_parse_workers"], &rules.SceneWorkers)
		return normalizeModScanRules(rules)
	} else {
		if r.prefs.Author != nil {
			return *r.prefs.Author
		}
		_ = json.Unmarshal(r.legacy["author_organize_protected_paths"], &rules.Protected)
		_ = json.Unmarshal(r.legacy["author_organize_protect_sideloader_modpack"], &rules.Sideloader)
		_ = json.Unmarshal(r.legacy["author_organize_protect_compatibility_directories"], &rules.Compatibility)
	}
	return rules
}

func (r *modRepository) setSoftwareWorkerCount(group string, count int, limits [2]int) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.job != nil {
		return errors.New("请等待仓库操作结束")
	}
	rules := r.ruleSettingsLocked("unused")
	if group == "card" && count <= limits[0] {
		rules.Workers = count
	} else if group == "scene" && count <= limits[1] {
		rules.SceneWorkers = count
	} else {
		return errors.New("并发数超出当前系统上限")
	}
	previous := r.prefs.Unused
	r.prefs.Unused = &rules
	if err := r.savePreferences(); err != nil {
		r.prefs.Unused = previous
		return err
	}
	return nil
}

func validateModRules(rules ModRules) error {
	for _, rule := range rules.Protected {
		if rule.Path == "" || !filepath.IsLocal(filepath.FromSlash(rule.Path)) || strings.Contains(rule.Path, ":") || filepath.Clean(rule.Path) == "." {
			return errors.New("保护路径应为来源目录内的相对路径")
		}
	}
	return nil
}

func (r *modRepository) saveRules(kind string, rules ModRules) error {
	if err := validateModRules(rules); err != nil {
		return err
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	prior := r.prefs
	if kind == "unused" {
		rules = normalizeModScanRules(rules)
		r.prefs.Unused = &rules
	} else {
		r.prefs.Author = &rules
	}
	if err := r.savePreferences(); err != nil {
		r.prefs = prior
		return err
	}
	return nil
}

var windowsModReserved = regexp.MustCompile(`(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)`)

func cleanModName(name, fallback string, maxRunes int) string {
	name = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) || unicode.In(r, unicode.Cf, unicode.Cs) {
			return -1
		}
		if strings.ContainsRune(`<>:"/\|?*`, r) {
			return '_'
		}
		return r
	}, norm.NFKC.String(name))
	name = strings.Trim(strings.Join(strings.Fields(name), " "), " .")
	if windowsModReserved.MatchString(name) {
		name = "_" + name
	}
	runes := []rune(name)
	if len(runes) > maxRunes {
		name = strings.TrimRight(string(runes[:maxRunes]), " .")
	}
	if name == "" {
		return fallback
	}
	return name
}

func authorCategory(m modManifest) string {
	name := strings.ToLower(strings.Join([]string{m.File, m.Name, m.GUID, m.Author}, " "))
	path := strings.ToLower(strings.Join(append([]string{m.Relative, name}, m.Evidence...), "/"))
	flags := m.Flags
	if slices.Contains(flags, "uncensor_or_base") || containsModText(path, "uncensor", "unc_outline", "betterpenetration", "darkness", "fixes", "exclusive") {
		return "protected"
	}
	if slices.Contains(flags, "shader") || len(m.Shaders) > 0 || slices.Contains(strings.Fields(name), "shader") || slices.Contains(strings.Fields(name), "shaders") {
		return "Shaders"
	}
	character := slices.Contains(flags, "character_custom")
	mapResource := slices.Contains(flags, "map_resource") || strings.Contains(path, "abdata/map/")
	studio := slices.Contains(flags, "studio_item") || slices.Contains(flags, "map_or_studio")
	tokens := strings.FieldsFunc(name, func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsNumber(r) })
	animation := slices.Contains(flags, "pose_or_animation")
	for _, t := range []string{"animation", "animations", "anime", "anim", "anims", "pose", "poses"} {
		animation = animation || slices.Contains(tokens, t)
	}
	if animation {
		if character || mapResource {
			return "mixed"
		}
		return "Animations"
	}
	if mapResource {
		if character || slices.Contains(flags, "studio_item") {
			return "mixed"
		}
		return "Maps"
	}
	if studio {
		if character {
			return "mixed"
		}
		return "Studio"
	}
	if character {
		return "Characters"
	}
	return "unknown"
}

func authorPartition(relative, key string) (string, string) {
	parts := strings.Split(filepath.ToSlash(relative), "/")
	if strings.HasPrefix(key, "mod_repository") && len(parts) > 1 && (strings.EqualFold(parts[0], "kk") || strings.EqualFold(parts[0], "kks")) {
		return parts[0], strings.ToLower(parts[1])
	}
	return "", strings.ToLower(parts[0])
}

func blockedByRule(rules ModRules, source ModSource, relative string) string {
	path := strings.ToLower(filepath.ToSlash(relative))
	for _, rule := range rules.Protected {
		if rule.Source != "" && rule.Source != "all" && rule.Source != source.Key {
			continue
		}
		if rule.Game != "" && rule.Game != "both" && !strings.EqualFold(rule.Game, source.Game) {
			continue
		}
		prefix := strings.Trim(strings.ToLower(strings.ReplaceAll(rule.Path, `\`, "/")), "/")
		if prefix != "" && (path == prefix || strings.HasPrefix(path, prefix+"/")) {
			return rule.Path
		}
	}
	return ""
}

func modPathsOverlap(a, b string) bool {
	if a == "" || b == "" {
		return false
	}
	if real, err := filepath.EvalSymlinks(a); err == nil {
		a = real
	}
	if real, err := filepath.EvalSymlinks(b); err == nil {
		b = real
	}
	if sameModPath(a, b) {
		return true
	}
	_, errA := modRelative(a, b)
	_, errB := modRelative(b, a)
	return errA == nil || errB == nil
}

func operationSources(sources []ModSource) error {
	for _, repo := range sources {
		if repo.Game != "repository" {
			continue
		}
		for _, game := range sources {
			if game.Game != "repository" && modPathsOverlap(repo.Root, game.Root) {
				return fmt.Errorf("%s 不能与 %s 相同或互相包含", repo.Label, game.Label)
			}
		}
	}
	return nil
}

func sourceManifests(ctx context.Context, db *sql.DB, s ModSource, includeDuplicates bool) ([]modManifest, error) {
	rows, err := db.QueryContext(ctx, `SELECT payload FROM zipmod_global_index WHERE source_key=? AND guid=primary_guid AND source_root=? COLLATE NOCASE ORDER BY relative_path`, s.Key, s.Root)
	if err != nil {
		return nil, err
	}
	var mods []modManifest
	seen := map[string]bool{}
	for rows.Next() {
		var raw string
		var m modManifest
		if err := rows.Scan(&raw); err != nil {
			rows.Close()
			return nil, err
		}
		if json.Unmarshal([]byte(raw), &m) == nil && m.Path != "" && !seen[normalizedModKey(m.Path)] {
			mods = append(mods, m)
			seen[normalizedModKey(m.Path)] = true
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	if includeDuplicates {
		var raw string
		if err := db.QueryRowContext(ctx, `SELECT duplicates FROM zipmod_global_sources WHERE source_key=? AND source_root=? COLLATE NOCASE`, s.Key, s.Root).Scan(&raw); err != nil && !errors.Is(err, sql.ErrNoRows) {
			return nil, err
		}
		var duplicates []modManifest
		_ = json.Unmarshal([]byte(raw), &duplicates)
		for _, m := range duplicates {
			if m.Path != "" && !seen[normalizedModKey(m.Path)] {
				mods = append(mods, m)
				seen[normalizedModKey(m.Path)] = true
			}
		}
	}
	return mods, nil
}

func newModPlan(kind string) modPlan {
	var nonce [12]byte
	_, _ = rand.Read(nonce[:])
	return modPlan{ModPlan: ModPlan{ID: hex.EncodeToString(nonce[:]), Kind: kind, Items: []ModPlanItem{}, Counts: map[string]int{}, Warnings: []string{}}}
}

func (plan *modPlan) append(item ModPlanItem) {
	item.ID = len(plan.Items)
	plan.Items = append(plan.Items, item)
	plan.Counts[item.Status]++
}

func (r *modRepository) storePlan(plan modPlan) ModPlan {
	r.mu.Lock()
	defer r.mu.Unlock()
	for id, previous := range r.plans {
		if previous.Kind == plan.Kind {
			delete(r.plans, id)
		}
	}
	r.plans[plan.ID] = plan
	return plan.ModPlan
}

func modPlanFromManifest(m modManifest, s ModSource) ModPlanItem {
	item := ModPlanItem{Source: s.Label, SourceKey: s.Key, Name: m.Name, GUID: m.GUID, Author: m.Author, Relative: m.Relative, Path: m.Path, Size: m.Size, sourceRoot: s, manifest: m}
	file, err := modOpenIndexed(ModRow{Root: s.Root, Path: m.Path})
	var info os.FileInfo
	if err == nil {
		info, err = file.Stat()
		_ = file.Close()
	}
	switch {
	case errors.Is(err, os.ErrNotExist):
		item.Reason = "原路径下找不到文件，可能已移动、改名或删除"
	case errors.Is(err, os.ErrPermission):
		item.Reason = "无法访问文件，请检查读取权限或文件占用"
	case err != nil:
		item.Reason = "无法读取文件，请检查来源目录和文件路径"
	case !info.Mode().IsRegular():
		item.Reason = "原路径指向的不是普通文件"
	default:
		item.Size = info.Size()
		item.mtime = info.ModTime().UnixNano()
		return item
	}
	item.Status = "index_error"
	return item
}

func inManagedModFolder(path string) bool {
	return slices.ContainsFunc(strings.Split(filepath.ToSlash(path), "/"), func(part string) bool {
		return strings.EqualFold(part, "_DuplicateArchive") || strings.EqualFold(part, "_UnusedArchive") || strings.EqualFold(part, "OnionProtocol_Backups")
	})
}

func authorProtection(rules ModRules, source ModSource, relative string) string {
	_, top := authorPartition(relative, source.Key)
	switch {
	case inManagedModFolder(relative):
		return "已在归档或整理目录"
	case rules.Sideloader && insideAuthorPack(relative):
		return "保留 Sideloader Modpack 目录"
	case rules.Compatibility && slices.Contains([]string{"additionalposes", "basisandshaders", "kk_-exclusivesanduncensors", "kk_-extramaps", "betterpenetration", "darkness", "forcharactersloading", "forstudioscenesloading"}, top):
		return "保留兼容目录"
	case blockedByRule(rules, source, relative) != "":
		return "命中自定义保护路径"
	}
	return ""
}

func authorPlanItem(m modManifest, s ModSource, rules ModRules, paths authorPackPaths) ModPlanItem {
	item := modPlanFromManifest(m, s)
	item.Category = authorCategory(m)
	if item.Status == "index_error" {
		return item
	}
	item.Status = "movable"
	switch protection := authorProtection(rules, s, m.Relative); {
	case protection != "":
		item.Status, item.Reason = "protected", protection
	case item.Category == "protected":
		item.Status, item.Reason = "protected", "兼容性资源"
	case item.Category == "mixed" || item.Category == "unknown":
		item.Status, item.Reason = "unknown", "混合资源或无法确定类别"
	case !m.Enabled:
		item.Status, item.Reason = "protected", "保留禁用的 Mod"
	default:
		item.Destination, item.Reason = paths.destination(m, s, item.Category, item.Size)
		item.catalogMatch = item.Destination != "" && item.Reason != ""
		switch {
		case item.Destination == "":
			item.Status = "unknown"
		case sameModPath(item.Destination, item.Path):
			item.Status, item.Reason, item.Destination = "protected", "已在目标目录", ""
		default:
			rel, err := modRelative(s.Root, item.Destination)
			if err != nil || blockedByRule(rules, s, rel) != "" {
				item.Status, item.Reason, item.Destination = "protected", "目标目录受到保护", ""
			}
		}
	}
	return item
}

func (r *modRepository) makeAuthorPlan(ctx context.Context, rules ModRules) (ModPlan, error) {
	plan := newModPlan("author")
	db, err := r.connection()
	if err != nil {
		return plan.ModPlan, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return plan.ModPlan, err
	}
	if err := operationSources(sources); err != nil {
		return plan.ModPlan, err
	}
	paths := r.authorPackPaths(ctx)
	seen := map[string]bool{}
	for _, s := range sources {
		if s.Root == "" || seen[normalizedModKey(s.Root)] {
			continue
		}
		seen[normalizedModKey(s.Root)] = true
		mods, err := sourceManifests(ctx, db, s, true)
		if err != nil {
			return plan.ModPlan, err
		}
		for i, m := range mods {
			if ctx.Err() != nil {
				return plan.ModPlan, ctx.Err()
			}
			if i%25 == 0 {
				r.report("正在生成整理预览", i+1, len(mods), m.File)
			}
			plan.append(authorPlanItem(m, s, rules, paths))
		}
	}
	if len(plan.Items) == 0 {
		return plan.ModPlan, errors.New("请先建立全局索引")
	}
	return r.storePlan(plan), nil
}

type modMissingRecord struct {
	GUID string `json:"guid"`
	Game string `json:"game"`
	Card string `json:"card_name"`
}

func loadModMissingList(path string) ([]modMissingRecord, []string, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, nil, err
	}
	defer file.Close()
	raw, err := io.ReadAll(io.LimitReader(file, 16<<20))
	if err != nil {
		return nil, nil, err
	}
	raw = bytes.TrimPrefix(bytes.TrimSpace(raw), []byte{0xef, 0xbb, 0xbf})
	if len(raw) > 0 && raw[0] == '{' {
		var wrapped map[string]json.RawMessage
		if err := json.Unmarshal(raw, &wrapped); err != nil {
			return nil, nil, err
		}
		raw = wrapped["items"]
		if len(raw) == 0 {
			raw = wrapped["missing"]
		}
		if len(raw) == 0 {
			var schema string
			_ = json.Unmarshal(wrapped["schema"], &schema)
			if schema == "onion.missing_mod_export.v1" {
				raw = wrapped["mods"]
			}
		}
	}
	var values []json.RawMessage
	if err := json.Unmarshal(raw, &values); err != nil {
		return nil, nil, err
	}
	var records []modMissingRecord
	var warnings []string
	seen := map[modMissingRecord]bool{}
	for i, v := range values {
		var fields map[string]json.RawMessage
		if json.Unmarshal(v, &fields) != nil {
			warnings = append(warnings, fmt.Sprintf("第 %d 项不是对象", i+1))
			continue
		}
		get := func(keys ...string) string {
			for _, key := range keys {
				if value := modConfigString(fields, key); value != "" {
					return value
				}
			}
			return ""
		}
		guid, game, card := strings.ToLower(get("guid")), strings.ToUpper(get("game", "游戏")), get("card_name", "卡片名", "卡片")
		if game == "" || game == "KOIKATSU" {
			game = "KK"
		}
		if card == "" {
			card = "-"
		}
		if guid == "" || game != "KK" && game != "KKS" {
			warnings = append(warnings, fmt.Sprintf("第 %d 项缺少 GUID 或游戏无效", i+1))
			continue
		}
		record := modMissingRecord{guid, game, card}
		if !seen[record] {
			seen[record] = true
			records = append(records, record)
		}
	}
	if len(records) == 0 {
		return nil, warnings, errors.New("清单中没有可用的 Mod 记录")
	}
	return records, warnings, nil
}

func guidModCandidates(guid string) []string {
	guid = strings.ToLower(strings.TrimSpace(guid))
	if guid == "" {
		return nil
	}
	result := []string{guid}
	stripped := strings.TrimSpace(strings.TrimLeft(guid, "!&"))
	if stripped != guid && stripped != "" {
		result = append(result, stripped)
		if rs := []rune(stripped); len(rs) > 1 {
			result = append(result, string(rs[1:]))
		}
	}
	if rs := []rune(guid); len(rs) > 1 {
		result = append(result, string(rs[1:]))
	}
	return result
}

func (r *modRepository) exportList(ctx context.Context, source, target string) (ModActionResult, error) {
	result := ModActionResult{Warnings: []string{}}
	if sameModPath(source, target) {
		return result, errors.New("压缩包不能覆盖缺失清单")
	}
	records, warnings, err := loadModMissingList(source)
	if err != nil {
		return result, err
	}
	result.Warnings = append(result.Warnings, warnings...)
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	var found []ModRow
	var missing []modMissingRecord
	seen := map[string]bool{}
	for _, record := range records {
		if ctx.Err() != nil {
			return result, ctx.Err()
		}
		keys := []string{"kk_mods", "mod_repository", "mod_repository_2", "kks_mods"}
		if record.Game == "KKS" {
			keys[0], keys[3] = keys[3], keys[0]
		}
		var hit ModRow
		for _, key := range keys {
			for _, guid := range guidModCandidates(record.GUID) {
				err := db.QueryRowContext(ctx, `SELECT path,source_root,file_name FROM zipmod_global_index WHERE source_key=? AND guid=?`, key, guid).Scan(&hit.Path, &hit.Root, &hit.File)
				if err == nil {
					break
				}
				if !errors.Is(err, sql.ErrNoRows) {
					return result, err
				}
			}
			if hit.Path != "" {
				break
			}
		}
		if hit.Path == "" {
			missing = append(missing, record)
			continue
		}
		if file, err := modOpenIndexed(hit); err != nil {
			missing = append(missing, record)
			continue
		} else {
			_ = file.Close()
		}
		key := normalizedModKey(hit.Path)
		if !seen[key] {
			seen[key] = true
			found = append(found, hit)
		}
	}
	result.Missing = len(missing)
	if len(found) == 0 {
		return result, errors.New("当前索引中没有找到清单里的 Mod")
	}
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return result, err
	}
	temp, err := os.CreateTemp(filepath.Dir(target), ".mods-export-*.zip")
	if err != nil {
		return result, err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	output := zip.NewWriter(temp)
	used := map[string]bool{}
	entries := []map[string]string{}
	for i, m := range found {
		if ctx.Err() != nil {
			return result, ctx.Err()
		}
		r.report("正在导出压缩包", i+1, len(found), m.File)
		file, err := modOpenIndexed(m)
		if err != nil {
			result.Warnings = append(result.Warnings, err.Error())
			continue
		}
		fileName := cleanModName(filepath.Base(m.Path), "mod.zipmod", 200)
		entryName := "mods/" + fileName
		for index := 2; used[strings.ToLower(entryName)]; index++ {
			ext := filepath.Ext(fileName)
			entryName = fmt.Sprintf("mods/%s__%d%s", strings.TrimSuffix(fileName, ext), index, ext)
		}
		writer, err := output.CreateHeader(&zip.FileHeader{Name: entryName, Method: zip.Deflate})
		if err == nil {
			_, err = io.Copy(writer, &modContextReader{ctx: ctx, reader: file})
		}
		_ = file.Close()
		if err != nil {
			return result, err
		}
		used[strings.ToLower(entryName)] = true
		entries = append(entries, map[string]string{"file": entryName, "file_name": m.File, "source_path": m.Path})
		result.Count++
	}
	writeJSON := func(name string, value any) error {
		writer, err := output.Create(name)
		if err != nil {
			return err
		}
		return json.NewEncoder(writer).Encode(value)
	}
	if len(missing) > 0 {
		if err := writeJSON("still_missing_mod_guid_list.json", missing); err != nil {
			return result, err
		}
	}
	if err := writeJSON("export_report.json", map[string]any{"source_list": source, "record_count": len(records), "unique_mod_file_count": len(found), "packed_count": result.Count, "still_missing_count": len(missing), "exported_files": entries, "still_missing": missing, "warnings": result.Warnings, "errors": []string{}}); err != nil {
		return result, err
	}
	if err := output.Close(); err != nil {
		return result, err
	}
	if err := temp.Sync(); err != nil {
		return result, err
	}
	if err := temp.Close(); err != nil {
		return result, err
	}
	return result, os.Rename(temp.Name(), target)
}

type modContextReader struct {
	ctx    context.Context
	reader io.Reader
}

func (r *modContextReader) Read(p []byte) (int, error) {
	if err := r.ctx.Err(); err != nil {
		return 0, err
	}
	return r.reader.Read(p)
}

func (r *modRepository) clearIndex(ctx context.Context) (int, error) {
	db, err := r.connection()
	if err != nil {
		return 0, err
	}
	// A portable V3 launch may only know the roots from the imported index.
	// Keep those paths when the user clears that index.
	sources, err := r.sources(ctx, db)
	if err != nil {
		return 0, err
	}
	r.mu.Lock()
	var discovered []string
	for _, source := range sources {
		if source.Root == "" || modConfigString(r.legacy, source.Key) != "" {
			continue
		}
		if _, exists := r.prefs.Paths[source.Key]; !exists {
			r.prefs.Paths[source.Key] = source.Root
			discovered = append(discovered, source.Key)
		}
	}
	if len(discovered) > 0 {
		if err = r.savePreferences(); err != nil {
			for _, key := range discovered {
				delete(r.prefs.Paths, key)
			}
		}
	}
	r.mu.Unlock()
	if err != nil {
		return 0, err
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	rows, err := tx.QueryContext(ctx, `SELECT DISTINCT thumbnail_path FROM zipmod_thumbnail_cache WHERE thumbnail_path<>''`)
	if err != nil {
		return 0, err
	}
	var cached []string
	for rows.Next() {
		var file string
		if err := rows.Scan(&file); err != nil {
			rows.Close()
			return 0, err
		}
		cached = append(cached, file)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return 0, err
	}
	rows.Close()
	count := 0
	for _, table := range []string{"zipmod_cache", "zipmod_global_index", "zipmod_global_sources", "zipmod_global_compatibility", "zipmod_duplicate_deep_analysis", "zipmod_thumbnail_cache", "zipmod_v3_deep_comparison"} {
		deleted, err := tx.ExecContext(ctx, `DELETE FROM `+table)
		if err != nil {
			return 0, err
		}
		n, _ := deleted.RowsAffected()
		count += int(n)
	}
	if err := tx.Commit(); err != nil {
		return 0, err
	}
	root := filepath.Join(filepath.Dir(r.indexFile()), "zipmod_thumbnails")
	if cache, err := os.OpenRoot(root); err == nil {
		defer cache.Close()
		for _, file := range cached {
			if rel, err := modRelative(root, file); err == nil {
				_ = cache.Remove(rel)
			}
		}
	}
	if files, err := os.ReadDir(r.unityCache()); err == nil {
		for _, file := range files {
			if !file.IsDir() && filepath.Ext(file.Name()) == ".png" {
				_ = os.Remove(filepath.Join(r.unityCache(), file.Name()))
			}
		}
	}
	return count, nil
}
