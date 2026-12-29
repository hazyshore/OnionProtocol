package desktop

import (
	"os"
	"path/filepath"
	"slices"
)

type storedSnapshot struct {
	id, revision string
	size         int64
}

// A snapshot can be rebuilt, but the shared file is never a deletion target.
func (s *storageScan) snapshots(path string) {
	st, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return
	}
	if err != nil || !storageDir(filepath.Dir(path)) || storageLinked(st) {
		s.report.Skipped++
		return
	}
	db, err := openCardIndex(path, false)
	if err != nil {
		s.report.Skipped++
		return
	}
	defer db.Close()
	rows, err := db.QueryContext(s.ctx, "SELECT root,revision,length(body) FROM card_snapshots")
	if err != nil {
		s.report.Skipped++
		return
	}
	defer rows.Close()
	items := map[string]storedSnapshot{}
	remaining := st.Size()
	for rows.Next() {
		var root string
		item := storedSnapshot{id: "cardIndex"}
		if err := rows.Scan(&root, &item.revision, &item.size); err != nil || item.size < 0 || item.size > remaining {
			s.report.Skipped++
			return
		}
		remaining -= item.size
		if storageMissing(root) {
			item.id = "stale"
		}
		items[root] = item
	}
	if rows.Err() != nil {
		s.report.Skipped++
		return
	}
	s.snapshotFile, s.snapshotsByRoot = path, items
	s.seen[storageKey(path)] = true
	for _, item := range items {
		row := s.rows[item.id]
		if row == nil {
			row = &StorageRow{ID: item.id, Group: "cache", Cleanable: true}
			s.rows[item.id] = row
		}
		row.Bytes += item.size
		row.Count++
	}
	row := s.rows["cardMeta"]
	if row == nil {
		row = &StorageRow{ID: "cardMeta", Group: "index"}
		s.rows[row.ID] = row
	}
	row.Count++
	row.Bytes += remaining
}

func (s *storageScan) removeSnapshots(old *storageScan, ids []string, result *StorageResult) {
	if len(old.snapshotsByRoot) == 0 {
		return
	}
	var selected []string
	for root, item := range old.snapshotsByRoot {
		if !slices.Contains(ids, item.id) {
			continue
		}
		if old.snapshotFile != s.snapshotFile || s.snapshotsByRoot[root] != item || item.id == "stale" && !storageMissing(root) {
			result.Skipped++
			continue
		}
		selected = append(selected, root)
	}
	if len(selected) == 0 {
		return
	}
	path := s.snapshotFile
	if _, err := os.Lstat(path); err != nil || !storageDir(filepath.Dir(path)) {
		result.Skipped += len(selected)
		return
	}
	db, err := openCardIndex(path, true)
	if err != nil {
		result.Skipped += len(selected)
		return
	}
	defer db.Close()
	tx, err := db.BeginTx(s.ctx, nil)
	if err != nil {
		result.Skipped += len(selected)
		return
	}
	defer tx.Rollback()
	var n int
	var size int64
	for _, root := range selected {
		item := old.snapshotsByRoot[root]
		res, err := tx.ExecContext(s.ctx, "DELETE FROM card_snapshots WHERE root=? AND revision=?", root, item.revision)
		if err != nil {
			result.Skipped += len(selected)
			return
		}
		if affected, _ := res.RowsAffected(); affected == 1 {
			n++
			size += item.size
		}
	}
	if tx.Commit() != nil {
		result.Skipped += len(selected)
		return
	}
	result.Count += n
	result.Bytes += size
	result.Skipped += len(selected) - n
}
