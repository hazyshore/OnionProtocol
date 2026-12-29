package desktop

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"unicode"
)

const browserTagSchema = `CREATE TABLE IF NOT EXISTS resource_user_tags (
	path_key TEXT NOT NULL, path TEXT NOT NULL DEFAULT '', tag TEXT NOT NULL, updated_at REAL NOT NULL,
	PRIMARY KEY(path_key, tag));
	CREATE INDEX IF NOT EXISTS idx_resource_user_tags_tag ON resource_user_tags(tag);
	CREATE TABLE IF NOT EXISTS resource_card_ratings (
		path_key TEXT PRIMARY KEY, path TEXT NOT NULL, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5));`

type BrowserTagGroup struct {
	Name        string   `json:"name"`
	Description string   `json:"description,omitempty"`
	Tags        []string `json:"tags"`
}

type BrowserTagSettings struct {
	Shortcuts [9]string                   `json:"shortcuts"`
	Filters   map[string]BrowserTagFilter `json:"filters"`
	Recent    []string                    `json:"recent"`
	Groups    []BrowserTagGroup           `json:"groups"`
	Favorites []string                    `json:"favorites"`
	Counts    map[string]int              `json:"counts"`
	Tagged    int                         `json:"tagged"`
}

func openBrowserTagDatabase(path string, readOnly bool) (*sql.DB, error) {
	if readOnly {
		if _, err := os.Stat(path); err != nil {
			return nil, err
		}
	} else if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(path, readOnly))
	if err != nil {
		return nil, err
	}
	if !readOnly {
		if _, err := db.Exec(browserTagSchema); err != nil {
			_ = db.Close()
			return nil, err
		}
	}
	return db, nil
}

func readBrowserManualTags(database string) map[string][]string {
	db, err := openBrowserTagDatabase(database, true)
	if err != nil {
		return map[string][]string{}
	}
	defer db.Close()
	return browserTagsFromDB(db)
}

func browserTagsFromDB(db *sql.DB) map[string][]string {
	result := map[string][]string{}
	rows, err := db.Query(`SELECT path_key,tag FROM resource_user_tags ORDER BY tag COLLATE NOCASE`)
	if err != nil {
		return result
	}
	defer rows.Close()
	for rows.Next() {
		var key, tag string
		if rows.Scan(&key, &tag) == nil && tag != "" {
			result[key] = append(result[key], tag)
		}
	}
	return result
}

func (l *library) browserCardSnapshot() (*catalog, indexStore) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.browserListingLocked(), l.store
}

func (l *library) selectedBrowserCards(ids []string) ([]Card, indexStore, error) {
	catalog, store := l.browserCardSnapshot()
	if catalog == nil || len(ids) == 0 {
		return nil, store, errors.New("请先选择卡片")
	}
	seen := map[string]bool{}
	cards := make([]Card, 0, len(ids))
	for _, id := range ids {
		card, ok := catalog.cardByID(id)
		if !ok || card.Root == "" {
			return nil, store, errors.New("选择已经变化，请刷新后重新选择卡片")
		}
		key := cardBrowserPathKey(cardBrowserFullPath(card))
		if !seen[key] {
			cards = append(cards, card)
			seen[key] = true
		}
	}
	return cards, store, nil
}

func browserTagName(raw string) (string, error) {
	name := strings.TrimSpace(raw)
	if name == "" || len([]rune(name)) > 80 || strings.ContainsFunc(name, unicode.IsControl) {
		return "", errors.New("请输入有效的标签名称")
	}
	return name, nil
}

func (a *App) SetCardBrowserTag(ids []string, raw string, add bool) error {
	_, err := a.ChangeCardBrowserTags(ids, []string{raw}, add)
	return err
}

func browserTagSettingsPath(store indexStore) string {
	return filepath.Join(filepath.Dir(store.legacyResourceDatabase()), "resource_tag_settings.json")
}

func browserTagMetadata(file string) (map[string]json.RawMessage, BrowserTagSettings, error) {
	raw := map[string]json.RawMessage{}
	if err := readJSON(file, &raw); err != nil && !errors.Is(err, os.ErrNotExist) {
		return nil, BrowserTagSettings{}, fmt.Errorf("无法读取标签设置：%w", err)
	}
	if raw == nil {
		raw = map[string]json.RawMessage{}
	}
	var settings BrowserTagSettings
	_ = json.Unmarshal(raw["tag_groups"], &settings.Groups)
	_ = json.Unmarshal(raw["favorite_tags"], &settings.Favorites)
	_ = json.Unmarshal(raw["card_tag_filters"], &settings.Filters)
	_ = json.Unmarshal(raw["card_tag_shortcuts"], &settings.Shortcuts)
	settings.Counts = map[string]int{}
	return raw, settings, nil
}

func (a *App) CardBrowserTags() (BrowserTagSettings, error) {
	catalog, store := a.library.browserCardSnapshot()
	_, settings, err := browserTagMetadata(browserTagSettingsPath(store))
	if err != nil {
		return BrowserTagSettings{}, err
	}
	if catalog != nil {
		database := store.legacyResourceDatabase()
		tags := readBrowserManualTags(database)
		if len(tags) == 0 {
			return settings, nil
		}
		seen := map[string]bool{}
		for _, card := range catalog.byName {
			key := cardBrowserPathKey(cardBrowserFullPath(card))
			if seen[key] || len(tags[key]) == 0 {
				continue
			}
			seen[key] = true
			settings.Tagged++
			for _, name := range tags[key] {
				settings.Counts[name]++
			}
		}
		if db, err := openBrowserTagDatabase(database, true); err == nil {
			defer db.Close()
			if rows, err := db.Query("SELECT tag FROM resource_user_tags GROUP BY tag ORDER BY max(updated_at) DESC, tag"); err == nil {
				defer rows.Close()
				for rows.Next() && len(settings.Recent) < 12 {
					var tag string
					if rows.Scan(&tag) == nil && settings.Counts[tag] > 0 {
						settings.Recent = append(settings.Recent, tag)
					}
				}
			}
		}
	}
	return settings, nil
}

func (a *App) SetCardBrowserTagGroup(previous string, group BrowserTagGroup) error {
	if group.Name != "" {
		name, err := browserTagName(group.Name)
		if err != nil {
			return err
		}
		group.Name = name
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	file := browserTagSettingsPath(l.store)
	raw, settings, err := browserTagMetadata(file)
	if err != nil {
		return err
	}
	i := slices.IndexFunc(settings.Groups, func(value BrowserTagGroup) bool { return value.Name == previous })
	if group.Name == "" {
		if i < 0 {
			return errors.New("未找到标签分组")
		}
		settings.Groups = slices.Delete(settings.Groups, i, i+1)
	} else {
		if duplicate := slices.IndexFunc(settings.Groups, func(value BrowserTagGroup) bool { return value.Name == group.Name }); duplicate >= 0 && duplicate != i {
			return errors.New("已有同名标签分组")
		}
		if i < 0 {
			settings.Groups = append(settings.Groups, group)
		} else {
			settings.Groups[i] = group
		}
	}
	raw["tag_groups"], err = json.Marshal(settings.Groups)
	if err != nil {
		return err
	}
	if err := replaceJSON(file, raw); err != nil {
		return err
	}
	l.state.Revision++
	return nil
}

func (a *App) SetCardBrowserFavoriteTag(rawName string, favorite bool) error {
	name, err := browserTagName(rawName)
	if err != nil {
		return err
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	file := browserTagSettingsPath(l.store)
	raw, settings, err := browserTagMetadata(file)
	if err != nil {
		return err
	}
	i := slices.Index(settings.Favorites, name)
	if favorite && i < 0 {
		settings.Favorites = append(settings.Favorites, name)
	} else if !favorite && i >= 0 {
		settings.Favorites = slices.Delete(settings.Favorites, i, i+1)
	}
	raw["favorite_tags"], err = json.Marshal(settings.Favorites)
	if err != nil {
		return err
	}
	if err := replaceJSON(file, raw); err != nil {
		return err
	}
	l.state.Revision++
	return nil
}

func (a *App) EditCardBrowserTag(previous, raw string) error {
	old, err := browserTagName(previous)
	if err != nil {
		return err
	}
	var name string
	if strings.TrimSpace(raw) != "" {
		name, err = browserTagName(raw)
		if err != nil {
			return err
		}
	}
	if old == name {
		return nil
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	file := browserTagSettingsPath(l.store)
	rawSettings, settings, err := browserTagMetadata(file)
	if err != nil {
		return err
	}
	db, err := openBrowserTagDatabase(l.store.legacyResourceDatabase(), false)
	if err != nil {
		return err
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if name != "" {
		if _, err := tx.Exec(`INSERT OR IGNORE INTO resource_user_tags(path_key,path,tag,updated_at)
			SELECT path_key,path,?,? FROM resource_user_tags WHERE tag=?`, name, modTimestamp(), old); err != nil {
			return err
		}
	}
	if _, err := tx.Exec(`DELETE FROM resource_user_tags WHERE tag=?`, old); err != nil {
		return err
	}
	var alternateIndex int
	err = tx.QueryRow(`SELECT count(*) FROM sqlite_master WHERE type='table' AND name='resource_index_entry_tags'`).Scan(&alternateIndex)
	if err != nil {
		return err
	}
	if alternateIndex != 0 {
		if name != "" {
			if _, err := tx.Exec(`INSERT OR IGNORE INTO resource_index_entry_tags(path_key,tag,source)
				SELECT path_key,?,source FROM resource_index_entry_tags WHERE tag=? AND source='manual'`, name, old); err != nil {
				return err
			}
		}
		if _, err := tx.Exec(`DELETE FROM resource_index_entry_tags WHERE tag=? AND source='manual'`, old); err != nil {
			return err
		}
	}
	changed := false
	replaceTag := func(values []string) []string {
		out := make([]string, 0, len(values))
		for _, tag := range values {
			if tag == old {
				changed = true
				tag = name
			}
			if tag != "" && !slices.Contains(out, tag) {
				out = append(out, tag)
			}
		}
		return out
	}
	settings.Favorites = replaceTag(settings.Favorites)
	occupied := slices.Contains(settings.Shortcuts[:], name)
	for i, tag := range settings.Shortcuts {
		if tag == old {
			changed = true
			settings.Shortcuts[i] = ""
			if !occupied {
				settings.Shortcuts[i] = name
			}
		}
	}
	for i := range settings.Groups {
		settings.Groups[i].Tags = replaceTag(settings.Groups[i].Tags)
	}
	for label, filter := range settings.Filters {
		// Deleting a referenced tag must not silently broaden saved searches.
		if name == "" {
			continue
		}
		filter.Include = replaceTag(filter.Include)
		filter.Exclude = replaceTag(filter.Exclude)
		settings.Filters[label] = filter
	}
	if !changed {
		if err := tx.Commit(); err != nil {
			return err
		}
		l.state.Revision++
		return nil
	}
	previousSettings := make(map[string]json.RawMessage, len(rawSettings))
	for key, value := range rawSettings {
		previousSettings[key] = value
	}
	rawSettings["card_tag_shortcuts"], _ = json.Marshal(settings.Shortcuts)
	rawSettings["card_tag_filters"], _ = json.Marshal(settings.Filters)
	rawSettings["tag_groups"], _ = json.Marshal(settings.Groups)
	rawSettings["favorite_tags"], _ = json.Marshal(settings.Favorites)
	if err := replaceJSON(file, rawSettings); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return errors.Join(err, replaceJSON(file, previousSettings))
	}
	l.state.Revision++
	return nil
}

func (a *App) syncCardBrowserFolderTags(source, target string) error {
	return a.updateCardBrowserFolderTags(source, target, false)
}

func (a *App) updateCardBrowserFolderTags(source, target string, keepSource bool) error {
	_, store := a.library.browserCardSnapshot()
	path := store.legacyResourceDatabase()
	if _, err := os.Stat(path); errors.Is(err, os.ErrNotExist) {
		return nil
	}
	db, err := openBrowserTagDatabase(path, false)
	if err != nil {
		return err
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	prefix := cardBrowserPathKey(source) + "/"
	rows, err := tx.Query(`SELECT path_key,path,tag,0 FROM resource_user_tags WHERE substr(path_key,1,length(?1))=?1
		UNION ALL SELECT path_key,path,'',rating FROM resource_card_ratings WHERE substr(path_key,1,length(?1))=?1`, prefix)
	if err != nil {
		return err
	}
	type record struct {
		key, path, tag string
		rating         int
	}
	var records []record
	for rows.Next() {
		var item record
		if err := rows.Scan(&item.key, &item.path, &item.tag, &item.rating); err != nil {
			rows.Close()
			return err
		}
		records = append(records, item)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return err
	}
	for _, item := range records {
		if !keepSource && item.rating != 0 {
			if _, err := tx.Exec(`DELETE FROM resource_card_ratings WHERE path_key=?`, item.key); err != nil {
				return err
			}
		} else if !keepSource {
			if _, err := tx.Exec(`DELETE FROM resource_user_tags WHERE path_key=? AND tag=?`, item.key, item.tag); err != nil {
				return err
			}
		}
		if target == "" {
			continue
		}
		rel, err := modRelative(source, item.path)
		if err != nil {
			rel = filepath.FromSlash(strings.TrimPrefix(item.key, prefix))
		}
		if !filepath.IsLocal(rel) || rel == "." {
			return errors.New("标签包含无效相对路径")
		}
		updated := filepath.Join(target, rel)
		if item.rating != 0 {
			if _, err := tx.Exec(`INSERT OR REPLACE INTO resource_card_ratings(path_key,path,rating) VALUES(?,?,?)`, cardBrowserPathKey(updated), updated, item.rating); err != nil {
				return err
			}
			continue
		}
		if _, err := tx.Exec(`INSERT OR IGNORE INTO resource_user_tags(path_key,path,tag,updated_at) VALUES(?,?,?,?)`, cardBrowserPathKey(updated), updated, item.tag, modTimestamp()); err != nil {
			return err
		}
	}
	return tx.Commit()
}

// A fixed slot survives filter and recent-tag changes. Empty slots are
// filled by the UI from favorites and recent tags for this session.
func (a *App) SetCardBrowserTagShortcut(key int, rawName string) error {
	if key < 1 || key > 9 {
		return errors.New("请选择 1 到 9 的快捷键")
	}
	name := ""
	if rawName != "" {
		var err error
		name, err = browserTagName(rawName)
		if err != nil {
			return err
		}
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	path := browserTagSettingsPath(l.store)
	raw, settings, err := browserTagMetadata(path)
	if err != nil {
		return err
	}
	for i, tag := range settings.Shortcuts {
		if tag == name {
			settings.Shortcuts[i] = ""
		}
	}
	settings.Shortcuts[key-1] = name
	raw["card_tag_shortcuts"], err = json.Marshal(settings.Shortcuts)
	if err != nil {
		return err
	}
	if err := replaceJSON(path, raw); err != nil {
		return err
	}
	l.state.Revision++
	return nil
}
