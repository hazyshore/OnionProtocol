package desktop

import (
	"context"
	"database/sql"
	"encoding/json"
	"maps"
	"path/filepath"
	"slices"
	"strings"
)

// Character and coordinate records now retain every UAR slot per GUID.
// Studio records are GUID-only, so their existing caches remain valid.
const completionCardCacheVersion = 3

func completionCacheVersion(kind string) int {
	if kind == "scene" {
		return 2
	}
	return completionCardCacheVersion
}

type completionCacheRecord struct {
	key, path, kind string
	size, mtime     int64
	requirements    map[string]completionRequirement
	shaders         map[string]completionShader
}

func readCompletionCache(ctx context.Context, db *sql.DB, file shareInputFile, meta *cardMetadata) (completionCacheRecord, bool) {
	path := file.path()
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		resolved = path
	}
	record := completionCacheRecord{
		key: normalizedModKey(resolved), path: path, kind: meta.Kind,
		size: file.info.Size(), mtime: file.info.ModTime().UnixNano(),
	}
	var reqJSON, shaderJSON string
	err = db.QueryRowContext(ctx, `SELECT requirements_json, shaders_json FROM mod_check_card_cache
		WHERE path_key=? AND file_size=? AND mtime_ns=? AND file_type=? AND parser_version=?`,
		record.key, record.size, record.mtime, record.kind, completionCacheVersion(record.kind)).Scan(&reqJSON, &shaderJSON)
	if err != nil {
		return record, false
	}
	var requirements []completionRequirement
	var shaders []completionShader
	if json.Unmarshal([]byte(reqJSON), &requirements) != nil || json.Unmarshal([]byte(shaderJSON), &shaders) != nil {
		return record, false
	}
	record.requirements = make(map[string]completionRequirement, len(requirements))
	record.shaders = make(map[string]completionShader, len(shaders))
	for _, req := range requirements {
		if req.GUID != "" {
			record.requirements[req.GUID] = req
		}
	}
	for _, shader := range shaders {
		if shader.Name != "" {
			record.shaders[strings.ToLower(shader.Name)] = shader
		}
	}
	return record, true
}

func writeCompletionCache(ctx context.Context, db *sql.DB, records []completionCacheRecord) error {
	if len(records) == 0 {
		return nil
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	stmt, err := tx.PrepareContext(ctx, `INSERT INTO mod_check_card_cache(path_key,path,file_size,mtime_ns,file_type,parser_version,requirements_json,shaders_json,updated_at)
		VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(path_key) DO UPDATE SET path=excluded.path,file_size=excluded.file_size,mtime_ns=excluded.mtime_ns,
		file_type=excluded.file_type,parser_version=excluded.parser_version,requirements_json=excluded.requirements_json,shaders_json=excluded.shaders_json,updated_at=excluded.updated_at
		WHERE mod_check_card_cache.parser_version<=excluded.parser_version`)
	if err != nil {
		return err
	}
	defer stmt.Close()
	for _, record := range records {
		reqs := make([]completionRequirement, 0, len(record.requirements))
		shaders := make([]completionShader, 0, len(record.shaders))
		for _, guid := range slices.Sorted(maps.Keys(record.requirements)) {
			reqs = append(reqs, record.requirements[guid])
		}
		for _, name := range slices.Sorted(maps.Keys(record.shaders)) {
			shader := record.shaders[name]
			if shader.Samples == nil {
				shader.Samples = []string{}
			}
			shaders = append(shaders, shader)
		}
		if _, err = stmt.ExecContext(ctx, record.key, record.path, record.size, record.mtime, record.kind, completionCacheVersion(record.kind),
			rawModJSON(reqs), rawModJSON(shaders), modTimestamp()); err != nil {
			return err
		}
	}
	return tx.Commit()
}
