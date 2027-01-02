package desktop

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// ModReferencingCard 一张引用了某 Mod 的卡片（反查结果行）。
type ModReferencingCard struct {
	Path string `json:"path"`
	Name string `json:"name"`
	Kind string `json:"kind"`
}

// ModRepositoryReferencingCards 反查「引用该 Mod 的卡片」。
//
// 数据源是两张「检查卡片」写下的依赖缓存，不现场扫描卡片：
//   - mod_check_card_cache（Mod 缺失补全 → 检查卡片）——有原始路径与卡片类型
//   - zipmod_v3_card_dependencies（Mod 仓库 → 整理 → 未使用 Mod 检查卡片）——只有归一化路径
//
// 两张表都查不到 → 返回空列表（前端提示未发现引用）。
func (a *App) ModRepositoryReferencingCards(guid string) ([]ModReferencingCard, error) {
	key := strings.ToLower(strings.TrimSpace(guid))
	if key == "" {
		return nil, errors.New("缺少 GUID")
	}
	db, err := a.repository.connection()
	if err != nil {
		return nil, err
	}
	return modReferencingCards(context.Background(), db, key)
}

// modReferencingGUIDs 该 Mod 在索引里可匹配的全部 GUID：自身 + 主 GUID + 迁移 GUID（旧名）。
func modReferencingGUIDs(ctx context.Context, db *sql.DB, guid string) ([]string, error) {
	seen := map[string]bool{guid: true}
	guids := []string{guid}
	rows, err := db.QueryContext(ctx, `SELECT guid, primary_guid, migration_guids FROM zipmod_global_index
		WHERE lower(guid)=? OR lower(primary_guid)=?`, guid, guid)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	add := func(value string) {
		value = strings.ToLower(strings.TrimSpace(value))
		if value == "" || seen[value] {
			return
		}
		seen[value] = true
		guids = append(guids, value)
	}
	for rows.Next() {
		var name, primary, migrations string
		if err := rows.Scan(&name, &primary, &migrations); err != nil {
			return nil, err
		}
		add(name)
		add(primary)
		var aliases []string
		if json.Unmarshal([]byte(migrations), &aliases) == nil {
			for _, alias := range aliases {
				add(alias)
			}
		}
	}
	return guids, rows.Err()
}

func modReferencingCards(ctx context.Context, db *sql.DB, guid string) ([]ModReferencingCard, error) {
	guids, err := modReferencingGUIDs(ctx, db, guid)
	if err != nil {
		return nil, err
	}
	// Keep the two cache formats separate. EXISTS stops at the first matching
	// dependency; legacy or malformed entries must not abort the whole query.
	rows, err := db.QueryContext(ctx, `WITH wanted AS (SELECT value FROM json_each(?))
		SELECT path_key,path,file_type,file_size,mtime_ns FROM mod_check_card_cache c
		WHERE parser_version=CASE WHEN file_type='scene' THEN ? ELSE ? END
		AND EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(c.requirements_json) THEN c.requirements_json ELSE '[]' END) r
			WHERE CASE WHEN r.type='object' THEN lower(r.value->>'guid') END IN (SELECT value FROM wanted))
		UNION ALL
		SELECT path_key,path_key,'',file_size,mtime_ns FROM zipmod_v3_card_dependencies c
		WHERE parser_version=? AND EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(c.guids) THEN c.guids ELSE '[]' END) g
			WHERE lower(g.value) IN (SELECT value FROM wanted))`,
		rawModJSON(guids), completionCacheVersion("scene"), completionCardCacheVersion, modCardParserVersion)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	type match struct {
		key, path, kind string
		size, mtime     int64
	}
	var matches []match
	for rows.Next() {
		var m match
		if err := rows.Scan(&m.key, &m.path, &m.kind, &m.size, &m.mtime); err != nil {
			return nil, err
		}
		matches = append(matches, m)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	// Only use current cache records. As in the scanners, a moved or edited
	// card must be checked again before it can confirm a reference.
	out := []ModReferencingCard{}
	seen := map[string]bool{}
	names := map[string]map[string]string{}
	for _, m := range matches {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		key := normalizedModKey(m.key)
		if seen[key] || !filepath.IsAbs(m.path) || !strings.EqualFold(filepath.Ext(m.path), ".png") {
			continue
		}
		info, err := os.Stat(m.path)
		if err != nil || !info.Mode().IsRegular() || info.Size() != m.size || info.ModTime().UnixNano() != m.mtime {
			continue
		}
		seen[key] = true
		seen[normalizedModKey(m.path)] = true
		if m.kind == "" {
			// V3 stores lowercase keys only. Enumerate each directory at most once.
			dir := filepath.Dir(m.path)
			if names[dir] == nil {
				names[dir] = make(map[string]string)
				entries, _ := os.ReadDir(dir)
				for _, entry := range entries {
					names[dir][strings.ToLower(entry.Name())] = entry.Name()
				}
			}
			if name := names[dir][filepath.Base(key)]; name != "" {
				m.path = filepath.Join(dir, name)
			}
		}
		out = append(out, ModReferencingCard{Path: m.path, Name: filepath.Base(m.path), Kind: m.kind})
	}
	slices.SortFunc(out, func(left, right ModReferencingCard) int {
		if order := strings.Compare(strings.ToLower(left.Name), strings.ToLower(right.Name)); order != 0 {
			return order
		}
		return strings.Compare(left.Path, right.Path)
	})
	return out, nil
}
