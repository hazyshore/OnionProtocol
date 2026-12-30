package desktop

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

type ModCardRoot struct {
	Path string `json:"path"`
	Game string `json:"game"`
	Kind string `json:"kind,omitempty"`
}
type ModArchiveItem struct {
	SourceKey      string  `json:"source_key"`
	SourceLabel    string  `json:"source_label"`
	Game           string  `json:"game"`
	Root           string  `json:"mods_root"`
	Source         string  `json:"source_path"`
	Destination    string  `json:"destination_path"`
	Relative       string  `json:"relative_path"`
	Size           int64   `json:"file_size"`
	MTime          int64   `json:"mtime_ns"`
	Hash           string  `json:"sha256"`
	Status         string  `json:"status"`
	Error          string  `json:"error"`
	Archived       float64 `json:"archived_at"`
	Restored       float64 `json:"restored_at"`
	guid           string
	name           string
	version        string
	recommendation string
}
type ModArchiveBatch struct {
	ModSideloaderCleanup
	ID         string           `json:"batch_id"`
	Repository string           `json:"repository_path"`
	Created    float64          `json:"created_at"`
	Status     string           `json:"status"`
	Items      []ModArchiveItem `json:"items"`
	Manifest   string           `json:"manifest_path"`
	Warnings   []string         `json:"warnings"`
	folder     string
}

const unusedArchiveFolder = "_UnusedArchive"
const duplicateArchiveFolder = "_DuplicateArchive"

func (r *modRepository) cardRoots(extra []ModCardRoot) []ModCardRoot {
	var roots []ModCardRoot
	seen := map[string]bool{}
	add := func(root, game, kind string) {
		key := game + "\x00" + kind + "\x00" + normalizedModKey(root)
		if !filepath.IsAbs(root) || seen[key] {
			return
		}
		seen[key] = true
		roots = append(roots, ModCardRoot{Path: root, Game: game, Kind: kind})
	}
	for _, game := range []string{"kk", "kks"} {
		for _, kind := range []string{"female", "male", "coordinate", "scene"} {
			fileType := kind
			if kind == "female" || kind == "male" {
				fileType = "character"
			}
			add(r.configuredPath(game+"_"+kind), game, fileType)
		}
	}
	for _, root := range extra {
		if root.Game == "kk" || root.Game == "kks" {
			add(root.Path, root.Game, "")
		} else {
			add(root.Path, "kk", "")
			add(root.Path, "kks", "")
		}
	}
	return roots
}

type modDependencyRecord struct {
	Size   int64
	MTime  int64
	Status string
	GUIDs  []string
}

func readModDependencies(ctx context.Context, db *sql.DB) (map[string]modDependencyRecord, error) {
	result := map[string]modDependencyRecord{}
	var table int
	if err := db.QueryRowContext(ctx, `SELECT count(*) FROM sqlite_master WHERE name='unused_mod_card_dependencies'`).Scan(&table); err != nil || table == 0 {
		return result, err
	}
	rows, err := db.QueryContext(ctx, `SELECT path_key,file_size,mtime_ns,parse_status,requirements_json FROM unused_mod_card_dependencies WHERE parser_version=1`)
	if err != nil {
		return result, err
	}
	defer rows.Close()
	for rows.Next() {
		var path, raw string
		var dep modDependencyRecord
		if err := rows.Scan(&path, &dep.Size, &dep.MTime, &dep.Status, &raw); err != nil {
			return result, err
		}
		var records []struct {
			GUID string `json:"guid"`
		}
		if json.Unmarshal([]byte(raw), &records) != nil {
			continue
		}
		for _, req := range records {
			if guid := strings.ToLower(strings.TrimSpace(req.GUID)); guid != "" {
				dep.GUIDs = append(dep.GUIDs, guid)
			}
		}
		result[path] = dep
	}
	return result, rows.Err()
}

func repositoryRoot(sources []ModSource) string {
	for _, source := range sources {
		if source.Game == "repository" && source.Root != "" {
			if info, err := os.Stat(source.Root); err == nil && info.IsDir() {
				return source.Root
			}
		}
	}
	return ""
}

func (r *modRepository) makeUnusedPlan(ctx context.Context, rules ModRules, extra []ModCardRoot) (ModPlan, error) {
	plan := newModPlan("unused")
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
	plan.repository = repositoryRoot(sources)
	if plan.repository == "" {
		return plan.ModPlan, errors.New("未配置可用的外部 Mod 仓库")
	}
	plan.cards = r.cardRoots(extra)
	used, complete, warnings, err := r.cardCoverage(ctx, db, plan.cards, rules)
	if err != nil {
		return plan.ModPlan, err
	}
	plan.Warnings = append(plan.Warnings, warnings...)
	for _, source := range sources {
		if source.Game == "repository" || source.Root == "" {
			continue
		}
		mods, err := sourceManifests(ctx, db, source, true)
		if err != nil {
			return plan.ModPlan, err
		}
		for i, m := range mods {
			if ctx.Err() != nil {
				return plan.ModPlan, ctx.Err()
			}
			if i%50 == 0 {
				r.report("判定 Mod 引用", i+1, len(mods), m.File)
			}
			item := modPlanFromManifest(m, source)
			classifyUnused(&item, rules, used[source.Game], complete[source.Game])
			plan.append(item)
		}
	}
	if len(plan.Items) == 0 {
		return plan.ModPlan, errors.New("请先建立游戏 Mods 的全局索引")
	}
	return r.storePlan(plan), nil
}

func classifyUnused(item *ModPlanItem, rules ModRules, used map[string]bool, complete bool) {
	m := item.manifest
	_, top := authorPartition(m.Relative, item.sourceRoot.Key)
	item.Category = authorCategory(m)
	switch {
	case item.Status == "index_error":
		return
	case blockedByRule(rules, item.sourceRoot, m.Relative) != "":
		item.Status, item.Reason = "protected", "命中自定义保护路径"
	case rules.Sideloader && (top == "sideloader modpack" || strings.HasPrefix(top, "sideloader modpack - ")):
		item.Status, item.Reason = "protected", "Sideloader Modpack 目录受保护"
	case slices.Contains([]string{"_duplicatearchive", "_unusedarchive", "basisandshaders", "additionalposes", "forstudioscenesloading"}, top) || item.Category != "Characters" && item.Category != "unknown" || containsModText(top, "uncensor", "animation", "materialeditor", "shader", "extramap", "fixes", "exclusive"):
		item.Status, item.Reason = "protected", "特殊资源受保护"
	case used[m.GUID] || slices.ContainsFunc(m.Aliases, func(s string) bool { return used[s] }):
		item.Status, item.Reason = "referenced", "卡片依赖中已发现引用"
	case !complete:
		item.Status, item.Reason = "unknown", "所选卡片范围的依赖记录不完整"
	case item.Category != "Characters":
		item.Status, item.Reason = "unknown", "无法确认是角色或服装资源"
	default:
		item.Status, item.Reason = "unreferenced", "所选卡片范围未发现引用"
	}
}

func (r *modRepository) applyPlan(ctx context.Context, id string, ids []int) (ModActionResult, error) {
	result := ModActionResult{Warnings: []string{}}
	r.mu.Lock()
	plan, exists := r.plans[id]
	delete(r.plans, id)
	r.mu.Unlock()
	if !exists {
		return result, errors.New("请重新生成预览")
	}
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return result, err
	}
	if plan.folder != nil {
		folder, err := r.resolveAuthorFolder(plan.folder.root, sources)
		if err != nil || !sameModPath(folder.root, plan.folder.root) || !os.SameFile(folder.info, plan.folder.info) || folder.source.Key != plan.folder.source.Key ||
			!sameModPath(folder.source.Root, plan.folder.source.Root) {
			return result, errors.New("所选文件夹或来源已变更，请重新生成预览")
		}
		sources = []ModSource{folder.source}
	} else if err := operationSources(sources); err != nil {
		return result, err
	}
	var items []ModPlanItem
	for _, item := range plan.Items {
		if plan.Kind == "author" && item.Status == "movable" || plan.Kind == "unused" && item.Status == "unreferenced" && slices.Contains(ids, item.ID) {
			items = append(items, item)
		}
	}
	if len(items) == 0 {
		return result, errors.New("没有选中可移动的 Mod")
	}
	if slices.ContainsFunc(items, func(item ModPlanItem) bool { return item.sourceRoot.Game != "repository" }) {
		if err := r.gamesClosed(); err != nil {
			return result, err
		}
	}
	for _, item := range items {
		if !slices.ContainsFunc(sources, func(source ModSource) bool {
			return source.Key == item.sourceRoot.Key && sameModPath(source.Root, item.sourceRoot.Root)
		}) {
			return result, errors.New("来源路径已变更，请重新生成预览")
		}
	}
	if plan.Kind == "unused" {
		if !sameModPath(repositoryRoot(sources), plan.repository) {
			return result, errors.New("归档仓库已变更，请重新生成预览")
		}
		used, complete, _, err := r.cardCoverage(ctx, db, plan.cards, r.ruleSettings("unused"))
		if err != nil {
			return result, err
		}
		for _, item := range items {
			classifyUnused(&item, r.ruleSettings("unused"), used[item.sourceRoot.Game], complete[item.sourceRoot.Game])
			if item.Status != "unreferenced" {
				return result, errors.New("卡片引用范围已变更，请重新扫描")
			}
		}
		return r.archiveMods(ctx, db, plan, items)
	}
	for i, item := range items {
		if ctx.Err() != nil {
			return result, ctx.Err()
		}
		r.report("按作者名整理 Mod", i+1, len(items), item.manifest.File)
		recycled, err := r.recycleOrganizedDuplicate(ctx, db, item, item.sourceRoot.Root)
		if recycled {
			result.Recycled++
		}
		if err != nil {
			result.Warnings = append(result.Warnings, filepath.Base(item.Path)+"："+err.Error())
			continue
		}
		if recycled {
			continue
		}
		dest, err := uniqueModTarget(item.Destination)
		if err == nil && item.catalogMatch && !sameModPath(dest, item.Destination) {
			err = errors.New("官方目标路径已有不同文件，已保留原件")
		}
		if err == nil {
			err = moveIndexedMod(ctx, db, item, item.sourceRoot, item.sourceRoot, item.Path, dest)
		}
		if err != nil {
			result.Warnings = append(result.Warnings, filepath.Base(item.Path)+"："+err.Error())
			continue
		}
		result.Count++
	}
	return result, nil
}

func uniqueModTarget(target string) (string, error) {
	ext := filepath.Ext(target)
	stem := strings.TrimSuffix(target, ext)
	for i := 0; i < 10000; i++ {
		candidate := target
		if i > 0 {
			candidate = fmt.Sprintf("%s (%d)%s", stem, i, ext)
		}
		if _, err := os.Lstat(candidate); errors.Is(err, fs.ErrNotExist) {
			return candidate, nil
		} else if err != nil {
			return "", err
		}
	}
	return "", errors.New("找不到可用的目标文件名")
}

func safeModDir(root, rel string) error {
	if !filepath.IsLocal(rel) {
		return errors.New("目标目录无效")
	}
	handle, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer handle.Close()
	if rel == "." {
		return nil
	}
	current := "."
	for _, part := range strings.Split(filepath.ToSlash(rel), "/") {
		current = filepath.Join(current, part)
		info, err := handle.Lstat(current)
		if errors.Is(err, fs.ErrNotExist) {
			if err = handle.Mkdir(current, 0o700); err == nil {
				continue
			}
			if !errors.Is(err, fs.ErrExist) {
				return err
			}
			info, err = handle.Lstat(current)
		}
		if err != nil {
			return err
		}
		if !info.IsDir() || info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("目标目录包含链接或非目录路径")
		}
	}
	return nil
}

func moveIndexedMod(ctx context.Context, db *sql.DB, item ModPlanItem, from, to ModSource, source, target string) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	file, err := modOpenIndexed(ModRow{Root: from.Root, Path: source})
	if err != nil {
		return err
	}
	stat, err := file.Stat()
	_ = file.Close()
	if err != nil {
		return err
	}
	if !stat.Mode().IsRegular() || stat.Size() != item.Size || item.mtime != 0 && item.mtime != stat.ModTime().UnixNano() {
		return errors.New("文件自预览以来已改变")
	}
	fromRel, err := modRelative(from.Root, source)
	if err != nil {
		return err
	}
	rel, err := modRelative(to.Root, target)
	if err != nil {
		return err
	}
	if err := safeModDir(to.Root, filepath.Dir(rel)); err != nil {
		return err
	}
	resolvedRoot, err := filepath.EvalSymlinks(from.Root)
	if err != nil {
		return err
	}
	if resolved, err := filepath.EvalSymlinks(source); err != nil || !sameModPath(resolved, filepath.Join(resolvedRoot, fromRel)) {
		return errors.New("来源文件经过链接或已经变化")
	}
	if err := moveModNoReplace(source, target); err != nil {
		return err
	}
	if _, err := os.Lstat(source); !errors.Is(err, fs.ErrNotExist) {
		if err == nil {
			_ = os.Remove(target)
			return errors.New("文件仍在原位置，移动未完成")
		}
		return fmt.Errorf("无法确认文件是否已移出原目录：%w", err)
	}
	if err := updateModPath(db, item.manifest, from, to, source, target, rel); err != nil {
		if undo := moveModNoReplace(target, source); undo != nil {
			return fmt.Errorf("更新索引失败，文件已移动至 %s，恢复失败：%w", target, undo)
		}
		return err
	}
	return nil
}

func updateModPath(db *sql.DB, manifest modManifest, from, to ModSource, source, target, relative string) error {
	if from.Key == "" && to.Key == "" {
		// A standalone author folder is never added to the shared index.
		return nil
	}
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	now := modTimestamp()
	manifest.Path, manifest.Root, manifest.Relative, manifest.File = target, to.Root, relative, filepath.Base(target)
	payload := rawModJSON(manifest)
	fromDuplicates, err := selectModDuplicates(tx, from.Key)
	if err != nil {
		return err
	}
	movedDuplicate := slices.IndexFunc(fromDuplicates, func(m modManifest) bool { return sameModPath(m.Path, source) })
	if from.Key == to.Key {
		if _, err = tx.Exec(`UPDATE zipmod_global_index SET path=?,file_name=?,relative_path=?,payload=?,updated_at=? WHERE source_key=? AND path=?`, target, manifest.File, relative, payload, now, from.Key, source); err != nil {
			return err
		}
		if movedDuplicate >= 0 {
			fromDuplicates[movedDuplicate] = manifest
		}
	} else {
		if _, err = tx.Exec(`DELETE FROM zipmod_global_index WHERE source_key=? AND path=?`, from.Key, source); err != nil {
			return err
		}
		if movedDuplicate >= 0 {
			fromDuplicates = slices.Delete(fromDuplicates, movedDuplicate, movedDuplicate+1)
		}
		if from.Key != "" && manifest.GUID != "" {
			var exists int
			if err := tx.QueryRow(`SELECT count(*) FROM zipmod_global_index WHERE source_key=? AND primary_guid=?`, from.Key, manifest.GUID).Scan(&exists); err != nil {
				return err
			}
			if exists == 0 {
				replacement := slices.IndexFunc(fromDuplicates, func(m modManifest) bool { return m.GUID == manifest.GUID })
				if replacement >= 0 {
					if err := insertMovedMod(tx, from, fromDuplicates[replacement], now); err != nil {
						return err
					}
					fromDuplicates = slices.Delete(fromDuplicates, replacement, replacement+1)
				}
			}
		}
		if to.Key != "" {
			if _, err = tx.Exec(`INSERT OR IGNORE INTO zipmod_global_sources(source_key,source_label,game,source_root,source_root_key,updated_at) VALUES(?,?,?,?,?,?)`, to.Key, to.Label, to.Game, to.Root, normalizedModKey(to.Root), now); err != nil {
				return err
			}
			var existing int
			if err := tx.QueryRow(`SELECT count(*) FROM zipmod_global_index WHERE source_key=? AND guid=?`, to.Key, manifest.GUID).Scan(&existing); err != nil {
				return err
			}
			if existing > 0 {
				duplicates, err := selectModDuplicates(tx, to.Key)
				if err != nil {
					return err
				}
				duplicates = append(duplicates, manifest)
				if err := updateModDuplicates(tx, to.Key, duplicates); err != nil {
					return err
				}
			} else if err := insertMovedMod(tx, to, manifest, now); err != nil {
				return err
			}
		}
	}
	if err := updateModDuplicates(tx, from.Key, fromDuplicates); err != nil {
		return err
	}
	if _, err = tx.Exec(`DELETE FROM zipmod_cache WHERE path=?`, normalizedModKey(source)); err != nil {
		return err
	}
	if _, err = tx.Exec(`UPDATE zipmod_global_sources SET total_valid=(SELECT count(*) FROM zipmod_global_index WHERE source_key=zipmod_global_sources.source_key),updated_at=? WHERE source_key IN (?,?)`, now, from.Key, to.Key); err != nil {
		return err
	}
	return tx.Commit()
}

func selectModDuplicates(tx *sql.Tx, source string) ([]modManifest, error) {
	var raw string
	if err := tx.QueryRow(`SELECT duplicates FROM zipmod_global_sources WHERE source_key=?`, source).Scan(&raw); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil, nil
		}
		return nil, err
	}
	var result []modManifest
	if err := json.Unmarshal([]byte(raw), &result); err != nil {
		return nil, err
	}
	return result, nil
}

func updateModDuplicates(tx *sql.Tx, source string, duplicates []modManifest) error {
	if source == "" {
		return nil
	}
	if duplicates == nil {
		duplicates = []modManifest{}
	}
	_, err := tx.Exec(`UPDATE zipmod_global_sources SET duplicates=?,duplicate_count=? WHERE source_key=?`, rawModJSON(duplicates), len(duplicates), source)
	return err
}

func insertMovedMod(tx *sql.Tx, source ModSource, m modManifest, now float64) error {
	payload := rawModJSON(m)
	for _, guid := range append([]string{m.GUID}, m.Aliases...) {
		if guid == "" {
			continue
		}
		if _, err := tx.Exec(`INSERT OR IGNORE INTO zipmod_global_index(source_key,guid,primary_guid,name,version,author,description,game,schema_ver,path,relative_path,file_name,file_size,enabled,source_root,migration_guids,manifest_path,assetbundle_count,texture_file_count,thumbnail_count,text_file_count,list_file_count,bundle_candidate_count,total_entries,total_uncompressed_size,sha256,payload,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`, source.Key, guid, m.GUID, m.Name, m.Version, m.Author, m.Description, m.Game, m.Schema, m.Path, m.Relative, m.File, m.Size, m.Enabled, m.Root, rawModJSON(m.Aliases), m.ManifestPath, m.Bundles, m.Textures, m.Thumbs, m.Text, m.Lists, m.Candidates, m.Entries, m.Uncompressed, m.SHA256, payload, now); err != nil {
			return err
		}
	}
	return nil
}

func modDigest(ctx context.Context, path, root string) (string, error) {
	file, err := modOpenIndexed(ModRow{Root: root, Path: path})
	if err != nil {
		return "", err
	}
	defer file.Close()
	hash := sha256.New()
	if _, err := io.Copy(hash, &modContextReader{ctx: ctx, reader: file}); err != nil {
		return "", err
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

func saveModBatch(batch ModArchiveBatch) error {
	dir, err := modRelative(batch.Repository, filepath.Dir(batch.Manifest))
	if err != nil {
		return err
	}
	if err := safeModDir(batch.Repository, dir); err != nil {
		return err
	}
	value := any(batch)
	if batch.folder == duplicateArchiveFolder {
		value = duplicateBatchPayload(batch)
	}
	stage, err := stageJSON(batch.Manifest, value)
	if err != nil {
		return err
	}
	defer os.Remove(stage)
	return os.Rename(stage, batch.Manifest)
}

func (r *modRepository) archiveMods(ctx context.Context, db *sql.DB, plan modPlan, items []ModPlanItem) (ModActionResult, error) {
	result := ModActionResult{Warnings: []string{}}
	id := time.Now().Format("20060102-150405") + "-" + plan.ID[:8]
	folder := unusedArchiveFolder
	if plan.Kind == "duplicate" {
		folder = duplicateArchiveFolder
	}
	batch := ModArchiveBatch{ID: id, Repository: plan.repository, Created: modTimestamp(), Status: "pending", Manifest: filepath.Join(plan.repository, folder, "_batches", id+".json"), Warnings: []string{}, folder: folder}
	dest := ModSource{Key: "mod_repository", Label: "Mod 仓库", Game: "repository", Root: plan.repository}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return result, err
	}
	for _, s := range sources {
		if sameModPath(s.Root, dest.Root) && s.Game == "repository" {
			dest = s
			break
		}
	}
	if folder == duplicateArchiveFolder {
		dest.Key = ""
	}
	for _, item := range items {
		from := item.sourceRoot
		rel, err := modRelative(from.Root, item.Path)
		if err != nil {
			return result, err
		}
		partition := strings.ToUpper(from.Game)
		if folder == duplicateArchiveFolder {
			partition = from.Key
		}
		batch.Items = append(batch.Items, ModArchiveItem{SourceKey: from.Key, SourceLabel: from.Label, Game: from.Game, Root: from.Root, Source: item.Path, Destination: filepath.Join(plan.repository, folder, partition, id, rel), Relative: rel, Size: item.Size, MTime: item.mtime, Status: "pending", guid: item.manifest.GUID, name: item.manifest.Name, version: item.manifest.Version, recommendation: item.recommendation})
	}
	if err := saveModBatch(batch); err != nil {
		return result, err
	}
	for i := range batch.Items {
		if ctx.Err() != nil {
			batch.Status = "cancelled"
			return r.finishArchive(result, batch, sources)
		}
		item := &batch.Items[i]
		r.report("归档选中 Mod", i+1, len(batch.Items), filepath.Base(item.Source))
		hash, err := modDigest(ctx, item.Source, item.Root)
		if err == nil {
			item.Hash = hash
			if err := saveModBatch(batch); err != nil {
				return result, err
			}
			err = moveIndexedMod(ctx, db, items[i], items[i].sourceRoot, dest, item.Source, item.Destination)
		}
		if err != nil {
			item.Status, item.Error = "failed", err.Error()
			result.Warnings = append(result.Warnings, err.Error())
		} else {
			item.Status, item.Archived = "archived", modTimestamp()
			result.Count++
		}
		if err := saveModBatch(batch); err != nil {
			return result, err
		}
	}
	batch.Status = "complete"
	if len(result.Warnings) > 0 {
		batch.Status = "partial"
	}
	return r.finishArchive(result, batch, sources)
}

func (r *modRepository) archiveHistory(ctx context.Context) ([]ModArchiveBatch, error) {
	return r.historyFor(ctx, unusedArchiveFolder)
}

func (r *modRepository) historyFor(ctx context.Context, folder string) ([]ModArchiveBatch, error) {
	result := []ModArchiveBatch{}
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return result, err
	}
	root := repositoryRoot(sources)
	if root == "" {
		return result, errors.New("外部仓库目录不可用")
	}
	dir := filepath.Join(root, folder, "_batches")
	files, err := os.ReadDir(dir)
	if errors.Is(err, fs.ErrNotExist) {
		return result, nil
	}
	if err != nil {
		return result, err
	}
	for _, file := range files {
		if file.IsDir() || file.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || filepath.Ext(file.Name()) != ".json" {
			continue
		}
		var batch ModArchiveBatch
		path := filepath.Join(dir, file.Name())
		if err := readModBatch(path, folder, &batch); err == nil && sameModPath(batch.Repository, root) && batch.ID == strings.TrimSuffix(file.Name(), ".json") {
			batch.Manifest = path
			batch.folder = folder
			result = append(result, batch)
		}
	}
	slices.SortFunc(result, func(a, b ModArchiveBatch) int {
		if a.Created > b.Created {
			return -1
		}
		if a.Created < b.Created {
			return 1
		}
		return 0
	})
	return result, nil
}

func (r *modRepository) restoreArchive(ctx context.Context, id string) (ModActionResult, error) {
	return r.restoreHistory(ctx, id, unusedArchiveFolder)
}

func (r *modRepository) restoreHistory(ctx context.Context, id, folder string) (ModActionResult, error) {
	result := ModActionResult{Warnings: []string{}}
	history, err := r.historyFor(ctx, folder)
	if err != nil {
		return result, err
	}
	index := slices.IndexFunc(history, func(batch ModArchiveBatch) bool { return batch.ID == id })
	if index < 0 {
		return result, errors.New("没有找到这个归档批次")
	}
	batch := history[index]
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return result, err
	}
	if err := operationSources(sources); err != nil {
		return result, err
	}
	if err := r.gamesClosed(); err != nil {
		return result, err
	}
	for i := range batch.Items {
		if ctx.Err() != nil {
			batch.Status = "restore_cancelled"
			return r.finishArchive(result, batch, sources)
		}
		item := &batch.Items[i]
		if !slices.Contains([]string{"archived", "restore_failed", "restore_conflict", "pending"}, item.Status) {
			continue
		}
		idx := slices.IndexFunc(sources, func(s ModSource) bool { return s.Key == item.SourceKey && sameModPath(s.Root, item.Root) })
		if idx < 0 {
			result.Warnings = append(result.Warnings, "来源目录已变更："+item.Source)
			continue
		}
		from := ModSource{Key: "mod_repository", Label: "Mod 仓库", Game: "repository", Root: batch.Repository}
		if cached := slices.IndexFunc(sources, func(s ModSource) bool { return s.Game == "repository" && sameModPath(s.Root, batch.Repository) }); cached >= 0 {
			from = sources[cached]
		}
		partition := strings.ToUpper(item.Game)
		if folder == duplicateArchiveFolder {
			partition = item.SourceKey
			from.Key = ""
		}
		expected := filepath.Join(batch.Repository, folder, partition, batch.ID, item.Relative)
		if !sameModPath(expected, item.Destination) || !filepath.IsLocal(item.Relative) {
			result.Warnings = append(result.Warnings, "归档路径不一致："+item.Destination)
			continue
		}
		r.report("恢复归档批次", i+1, len(batch.Items), filepath.Base(item.Source))
		if _, err := os.Lstat(item.Source); err == nil {
			item.Status = "restore_conflict"
			result.Warnings = append(result.Warnings, "原位置已有文件："+item.Source)
			continue
		}
		hash, err := modDigest(ctx, item.Destination, from.Root)
		if err != nil || item.Hash == "" || !strings.EqualFold(hash, item.Hash) {
			item.Status = "restore_failed"
			result.Warnings = append(result.Warnings, "归档文件校验失败："+item.Destination)
			continue
		}
		file, err := modOpenIndexed(ModRow{Path: item.Destination, Root: from.Root})
		if err != nil {
			return result, err
		}
		manifest, err := inspectMod(file, item.Size)
		_ = file.Close()
		if err != nil {
			item.Status = "restore_failed"
			result.Warnings = append(result.Warnings, err.Error())
			continue
		}
		manifest.Size = item.Size
		ext := strings.ToLower(filepath.Ext(item.Source))
		manifest.Enabled = ext == ".zipmod" || ext == ".zip"
		if err := moveIndexedMod(ctx, db, ModPlanItem{Size: item.Size, manifest: manifest}, from, sources[idx], item.Destination, item.Source); err != nil {
			item.Status = "restore_failed"
			result.Warnings = append(result.Warnings, err.Error())
			continue
		}
		item.Status, item.Restored = "restored", modTimestamp()
		result.Count++
		if err := saveModBatch(batch); err != nil {
			return result, err
		}
	}
	batch.Status = "restored"
	if len(result.Warnings) > 0 {
		batch.Status = "restore_partial"
	}
	return r.finishArchive(result, batch, sources)
}
