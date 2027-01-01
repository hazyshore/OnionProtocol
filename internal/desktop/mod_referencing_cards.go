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
	marks := strings.TrimSuffix(strings.Repeat("?,", len(guids)), ",")
	args := make([]any, 0, len(guids))
	for _, one := range guids {
		args = append(args, one)
	}
	out := []ModReferencingCard{}
	seen := map[string]bool{}
	rows, err := db.QueryContext(ctx, `SELECT DISTINCT c.path, c.file_type
		FROM mod_check_card_cache c,
		json_each(CASE WHEN json_valid(c.requirements_json) THEN c.requirements_json ELSE '[]' END) r
		WHERE lower(coalesce(json_extract(r.value, '$.guid'), '')) IN (`+marks+`)`, args...)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var path, kind string
		if err := rows.Scan(&path, &kind); err != nil {
			rows.Close()
			return nil, err
		}
		key := normalizedModKey(path)
		if seen[key] {
			continue
		}
		seen[key] = true
		out = append(out, ModReferencingCard{Path: path, Name: filepath.Base(path), Kind: kind})
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	v3Args := append([]any{modCardParserVersion}, args...)
	rows, err = db.QueryContext(ctx, `SELECT DISTINCT c.path_key
		FROM zipmod_v3_card_dependencies c,
		json_each(CASE WHEN json_valid(c.guids) THEN c.guids ELSE '[]' END) g
		WHERE c.parser_version=? AND lower(g.value) IN (`+marks+`)`, v3Args...)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var key string
		if err := rows.Scan(&key); err != nil {
			rows.Close()
			return nil, err
		}
		if seen[key] {
			continue
		}
		seen[key] = true
		// zipmod_v3_card_dependencies 只存小写归一化路径；显示名从磁盘取回原样大小写。
		path, name := referencingCardPath(key)
		out = append(out, ModReferencingCard{Path: path, Name: name})
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	slices.SortFunc(out, func(left, right ModReferencingCard) int {
		if order := strings.Compare(strings.ToLower(left.Name), strings.ToLower(right.Name)); order != 0 {
			return order
		}
		return strings.Compare(left.Path, right.Path)
	})
	return out, nil
}

// referencingCardPath 把 zipmod_v3_card_dependencies 的小写 path_key 还原成磁盘上的原样路径；
// 文件已不在时按原 key 回退。
func referencingCardPath(key string) (string, string) {
	name := filepath.Base(key)
	dir := filepath.Dir(key)
	entries, err := os.ReadDir(dir)
	if err != nil {
		return key, name
	}
	for _, entry := range entries {
		if strings.EqualFold(entry.Name(), name) {
			return filepath.Join(dir, entry.Name()), entry.Name()
		}
	}
	return key, name
}
