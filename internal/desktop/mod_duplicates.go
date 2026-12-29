package desktop

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"slices"
	"strings"
)

type ModFingerprint struct {
	SHA256       string          `json:"sha256"`
	ZIP          string          `json:"zip"`
	Unity        string          `json:"unity"`
	Objects      int             `json:"objects"`
	Error        string          `json:"error"`
	Bundles      []ModDeepBundle `json:"bundles"`
	Entries      []modDeepEntry  `json:"entries"`
	Size         int64           `json:"size"`
	Stamp        string          `json:"stamp"`
	Uncompressed uint64          `json:"uncompressed"`
}

type ModDeepBundle struct {
	Name string `json:"name"`
	URL  string `json:"url"`
	Size int64  `json:"size"`
}

func (r *modRepository) fingerprints(ctx context.Context, files []ModDuplicateFile) ([]ModFingerprint, error) {
	return r.fingerprintsFor(ctx, files, r.setDeepSession)
}

func (r *modRepository) fingerprintsFor(ctx context.Context, files []ModDuplicateFile, setSession func(*modDeepSession)) ([]ModFingerprint, error) {
	if len(files) > 40 {
		return nil, errors.New("请减少对比文件数量")
	}
	db, err := r.connection()
	if err != nil {
		return nil, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return nil, err
	}
	results := make([]ModFingerprint, len(files))
	deep := make(map[string]modDeepInput)
	for i, file := range files {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		sourceIndex := slices.IndexFunc(sources, func(s ModSource) bool { return s.Key == file.Source })
		if sourceIndex < 0 {
			results[i].Error = "来源不可用"
			continue
		}
		root := sources[sourceIndex].Root
		r.report("正在比较 Mod 文件", i+1, len(files), filepath.Base(file.Path))
		digest, err := modDigest(ctx, file.Path, root)
		if err != nil {
			results[i].Error = err.Error()
			continue
		}
		results[i].SHA256 = digest
		opened, err := modOpenIndexed(ModRow{Root: root, Path: file.Path})
		if err != nil {
			results[i].Error = err.Error()
			continue
		}
		stat, err := opened.Stat()
		if err != nil {
			_ = opened.Close()
			results[i].Error = err.Error()
			continue
		}
		archive, err := zip.NewReader(opened, stat.Size())
		if err != nil {
			_ = opened.Close()
			results[i].Error = err.Error()
			continue
		}
		results[i].Size = stat.Size()
		results[i].Stamp = fmt.Sprint(stat.ModTime().UnixNano())
		type entry struct {
			name string
			size uint64
			crc  uint32
		}
		entries := make([]entry, 0, len(archive.File))
		id := newModPlan("deep").ID
		deep[id] = modDeepInput{ModRow: ModRow{Root: root, Path: file.Path}, Size: stat.Size(), MTime: stat.ModTime().UnixNano()}
		for index, item := range archive.File {
			if item.FileInfo().IsDir() {
				continue
			}
			name := strings.TrimLeft(strings.ToLower(strings.ReplaceAll(item.Name, `\`, "/")), "/")
			results[i].Uncompressed += item.UncompressedSize64
			entries = append(entries, entry{name, item.UncompressedSize64, item.CRC32})
			if isUnityModBundle(name) {
				part := ModDeepBundle{Name: name, Size: int64(item.UncompressedSize64)}
				if item.UncompressedSize64 <= uint64(modDeepBundleLimit) {
					part.URL = fmt.Sprintf("/mods/deep/%s/%d", id, index)
				}
				results[i].Bundles = append(results[i].Bundles, part)
			} else {
				fingerprint, err := digestModEntry(ctx, item)
				if err != nil {
					results[i].Error = err.Error()
					break
				}
				results[i].Entries = append(results[i].Entries, fingerprint)
			}
		}
		_ = opened.Close()
		slices.SortStableFunc(entries, func(a, b entry) int { return strings.Compare(a.name, b.name) })
		hash := sha256.New()
		for _, item := range entries {
			fmt.Fprintf(hash, "%s\x00%d\x00%08x\n", item.name, item.size, item.crc)
		}
		results[i].ZIP = hex.EncodeToString(hash.Sum(nil))
		var cached string
		if db.QueryRowContext(ctx, `SELECT payload FROM zipmod_duplicate_deep_analysis WHERE path_key=? AND file_size=? AND mtime_ns=? AND analyzer_version=1`, normalizedModKey(file.Path), stat.Size(), stat.ModTime().UnixNano()).Scan(&cached) == nil {
			var old struct {
				Fingerprint string `json:"logical_fingerprint"`
				Objects     int    `json:"unity_object_count"`
			}
			if json.Unmarshal([]byte(cached), &old) == nil {
				results[i].Unity, results[i].Objects = old.Fingerprint, old.Objects
			}
		}
	}
	setSession(newModDeepSession(r.profile, deep))
	return results, nil
}

func readModBatch(path, folder string, target *ModArchiveBatch) error {
	if folder != duplicateArchiveFolder {
		return readJSON(path, target)
	}
	var record struct {
		ModArchiveBatch
		Items []struct {
			ModArchiveItem
			Root           string `json:"source_root"`
			Destination    string `json:"archive_path"`
			GUID           string `json:"guid"`
			Name           string `json:"name"`
			Version        string `json:"version"`
			Recommendation string `json:"recommendation_reason"`
		} `json:"items"`
	}
	if err := readJSON(path, &record); err != nil {
		return err
	}
	*target = record.ModArchiveBatch
	for _, raw := range record.Items {
		item := raw.ModArchiveItem
		item.Root, item.Destination, item.guid, item.name, item.version = raw.Root, raw.Destination, raw.GUID, raw.Name, raw.Version
		item.recommendation = raw.Recommendation
		target.Items = append(target.Items, item)
	}
	return nil
}

func duplicateBatchPayload(batch ModArchiveBatch) map[string]any {
	items := make([]map[string]any, 0, len(batch.Items))
	for _, item := range batch.Items {
		reason := item.recommendation
		if reason == "" {
			reason = "manual"
		}
		items = append(items, map[string]any{
			"source_key": item.SourceKey, "source_label": item.SourceLabel, "game": item.Game, "source_root": item.Root, "source_path": item.Source,
			"archive_path": item.Destination, "relative_path": item.Relative, "file_size": item.Size, "mtime_ns": item.MTime, "guid": item.guid, "name": item.name,
			"version": item.version, "recommendation_reason": reason, "sha256": item.Hash, "status": item.Status, "error": item.Error, "archived_at": item.Archived, "restored_at": item.Restored,
		})
	}
	return map[string]any{"batch_id": batch.ID, "repository_path": batch.Repository, "created_at": batch.Created, "schema_version": 1, "status": batch.Status, "items": items, "manifest_path": batch.Manifest, "warnings": batch.Warnings,
		"sideloader_cache_deleted": batch.Deleted, "sideloader_cache_missing": batch.Missing, "sideloader_cache_errors": batch.Errors, "sideloader_cache_skipped_reason": batch.Skipped}
}

func (r *modRepository) archiveDuplicate(ctx context.Context, guid, path string, recommendations ...string) (ModActionResult, error) {
	result := ModActionResult{Warnings: []string{}}
	index, err := r.review(ctx)
	if err != nil {
		return result, err
	}
	group := slices.IndexFunc(index.Duplicates, func(group ModDuplicate) bool {
		return group.GUID == guid && slices.ContainsFunc(group.Files, func(file ModDuplicateFile) bool { return sameModPath(file.Path, path) })
	})
	if group < 0 {
		return result, errors.New("该 GUID 不在当前重复索引里")
	}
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
	plan := newModPlan("duplicate")
	plan.repository = repositoryRoot(sources)
	if plan.repository == "" {
		return result, errors.New("未配置可用的外部 Mod 仓库")
	}
	files := index.Duplicates[group].Files
	selected := slices.IndexFunc(files, func(record ModDuplicateFile) bool { return sameModPath(record.Path, path) })
	if selected < 0 {
		return result, errors.New("所选文件已离开重复索引")
	}
	var item ModPlanItem
	retained := false
	for i, file := range files {
		var source ModSource
		for _, s := range sources {
			if s.Key == file.Source {
				source = s
				break
			}
		}
		opened, err := modOpenIndexed(ModRow{Root: source.Root, Path: file.Path})
		if err != nil {
			continue
		}
		stat, err := opened.Stat()
		if err != nil {
			_ = opened.Close()
			continue
		}
		manifest, err := inspectMod(opened, stat.Size())
		_ = opened.Close()
		if err != nil || manifest.GUID != guid {
			continue
		}
		if i != selected {
			retained = true
			continue
		}
		if source.Game != "repository" {
			if err := r.gamesClosed(); err != nil {
				return result, err
			}
		}
		ext := strings.ToLower(filepath.Ext(file.Path))
		manifest.Enabled = ext == ".zipmod" || ext == ".zip"
		manifest.Size = stat.Size()
		item = ModPlanItem{sourceRoot: source, manifest: manifest, Path: file.Path, Size: stat.Size(), mtime: stat.ModTime().UnixNano()}
	}
	if item.Path == "" || !retained {
		return result, errors.New("无法确认归档文件与保留文件，未移动 Mod")
	}
	if len(recommendations) > 0 {
		item.recommendation = recommendations[0]
	}
	return r.archiveMods(ctx, db, plan, []ModPlanItem{item})
}
