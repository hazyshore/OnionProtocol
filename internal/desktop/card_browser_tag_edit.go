package desktop

import (
	"database/sql"
	"errors"
	"slices"
	"sync"
)

// Changes are recorded only for affected rows, so undo of a mixed selection
// preserves tags that were already there. Tokens are private to the initiating UI.
type BrowserTagDelta struct {
	ID    string `json:"id"`
	Tag   string `json:"tag"`
	stamp float64
}
type BrowserTagResult struct {
	Token    string            `json:"token,omitempty"`
	Changed  int               `json:"changed"`
	Added    bool              `json:"added"`
	Before   int               `json:"before"`
	Revision int               `json:"revision"`
	Delta    []BrowserTagDelta `json:"delta,omitempty"`
}
type browserTagEdit struct {
	token, database string
	add             bool
	rows            []BrowserTagDelta
}
type browserTagHistory struct {
	sync.Mutex
	edits []browserTagEdit
}

func (a *App) ChangeCardBrowserTags(ids, names []string, add bool) (BrowserTagResult, error) {
	var result BrowserTagResult
	var tags []string
	for _, raw := range names {
		name, err := browserTagName(raw)
		if err != nil {
			return result, err
		}
		if !slices.Contains(tags, name) {
			tags = append(tags, name)
		}
	}
	if len(tags) == 0 {
		return result, errors.New("请输入标签名称")
	}
	l := a.library
	h := &l.tagHistory
	h.Lock()
	defer h.Unlock()
	result.Before = l.status().Revision
	cards, store, err := l.selectedBrowserCards(ids)
	if err != nil {
		return result, err
	}
	edit := browserTagEdit{database: store.legacyResourceDatabase(), token: shareID(), add: add}
	db, err := openBrowserTagDatabase(edit.database, false)
	if err != nil {
		return result, err
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		return result, err
	}
	defer tx.Rollback()
	query := "DELETE FROM resource_user_tags WHERE path_key=? AND tag=? RETURNING updated_at"
	if add {
		query = "INSERT OR IGNORE INTO resource_user_tags(path_key,path,tag,updated_at) VALUES(?,?,?,?)"
	}
	stmt, err := tx.Prepare(query)
	if err != nil {
		return result, err
	}
	defer stmt.Close()
	stamp := modTimestamp()
	for _, card := range cards {
		path := cardBrowserFullPath(card)
		key := cardBrowserPathKey(path)
		for _, tag := range tags {
			row := BrowserTagDelta{ID: card.ID, Tag: tag, stamp: stamp}
			if add {
				r, err := stmt.Exec(key, path, tag, stamp)
				if err != nil {
					return result, err
				}
				n, err := r.RowsAffected()
				if err != nil {
					return result, err
				}
				if n == 0 {
					continue
				}
			} else {
				err := stmt.QueryRow(key, tag).Scan(&row.stamp)
				if errors.Is(err, sql.ErrNoRows) {
					continue
				}
				if err != nil {
					return result, err
				}
			}
			edit.rows = append(edit.rows, row)
		}
	}
	if err := tx.Commit(); err != nil {
		return result, err
	}
	if len(edit.rows) > 0 {
		result.Token = edit.token
		h.edits = append(h.edits, edit)
		// Keep a bounded history even after repeated whole-library operations.
		total := 0
		for i := len(h.edits) - 1; i >= 0; i-- {
			total += len(h.edits[i].rows)
			if i < len(h.edits)-1 && (total > 200000 || len(h.edits)-i > 20) {
				h.edits = slices.Delete(h.edits, 0, i+1)
				break
			}
		}
	}
	return l.finishTagEdit(result, edit.rows, add), nil
}

func (l *library) finishTagEdit(result BrowserTagResult, rows []BrowserTagDelta, add bool) BrowserTagResult {
	result.Changed = len(rows)
	result.Added = add
	// Avoid sending the entire selection back through Wails for bulk edits.
	if len(rows) <= 256 {
		result.Delta = rows
	}
	l.mu.Lock()
	if len(rows) > 0 {
		l.state.Revision++
	}
	result.Revision = l.state.Revision
	l.mu.Unlock()
	return result
}

func (a *App) UndoCardBrowserTags(token string) (BrowserTagResult, error) {
	var result BrowserTagResult
	l := a.library
	h := &l.tagHistory
	h.Lock()
	defer h.Unlock()
	i := slices.IndexFunc(h.edits, func(e browserTagEdit) bool { return e.token == token })
	if i < 0 {
		return result, errors.New("这次标签操作已过期")
	}
	edit := h.edits[i]
	result.Before = l.status().Revision
	catalog, store := l.browserCardSnapshot()
	if catalog == nil || store.legacyResourceDatabase() != edit.database {
		return result, errors.New("卡片库已切换，无法撤销")
	}
	db, err := openBrowserTagDatabase(edit.database, false)
	if err != nil {
		return result, err
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		return result, err
	}
	defer tx.Rollback()
	query := "INSERT OR IGNORE INTO resource_user_tags(path_key,tag,updated_at,path) VALUES(?,?,?,?)"
	if edit.add {
		query = "DELETE FROM resource_user_tags WHERE path_key=? AND tag=? AND updated_at=?"
	}
	stmt, err := tx.Prepare(query)
	if err != nil {
		return result, err
	}
	defer stmt.Close()
	for _, row := range edit.rows {
		card, ok := catalog.cardByID(row.ID)
		if !ok {
			return result, errors.New("卡片已变化，未执行撤销")
		}
		path := cardBrowserFullPath(card)
		args := []any{cardBrowserPathKey(path), row.Tag, row.stamp}
		if !edit.add {
			args = append(args, path)
		}
		r, err := stmt.Exec(args...)
		if err != nil {
			return result, err
		}
		if n, err := r.RowsAffected(); err != nil || n != 1 {
			return result, errors.New("标签已被更改，未执行撤销")
		}
	}
	if err := tx.Commit(); err != nil {
		return result, err
	}
	h.edits = slices.Delete(h.edits, i, i+1)
	return l.finishTagEdit(result, edit.rows, !edit.add), nil
}

// Native drags from another window arrive as absolute paths, not IDs.
// Resolve the entire drop against this catalog before allowing any writes.
func (a *App) CardBrowserTagTargets(paths []string) ([]string, error) {
	catalog, _ := a.library.browserCardSnapshot()
	if catalog == nil || len(paths) == 0 || len(paths) > browserTransferLimit {
		return nil, errors.New("请拖入卡片浏览器中的卡片")
	}
	wanted := make(map[string]bool, len(paths))
	for _, path := range paths {
		wanted[cardBrowserPathKey(path)] = true
	}
	ids := make([]string, 0, len(wanted))
	for i := range catalog.byName {
		card := &catalog.byName[i]
		key := cardBrowserPathKey(cardBrowserFullPath(*card))
		if wanted[key] {
			ids = append(ids, card.ID)
			delete(wanted, key)
			if len(wanted) == 0 {
				return ids, nil
			}
		}
	}
	return nil, errors.New("拖入的文件未全部收录到卡片库，未修改标签")
}
