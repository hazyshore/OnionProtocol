package desktop

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
)

type StorageOptimization struct {
	Merged    int   `json:"merged"`
	Folders   int   `json:"folders"`
	Databases int   `json:"databases"`
	Skipped   int   `json:"skipped"`
	Reclaimed int64 `json:"reclaimed"`
}

func checkStorageDB(ctx context.Context, db *sql.DB) error {
	var result string
	if err := db.QueryRowContext(ctx, "PRAGMA quick_check").Scan(&result); err != nil {
		return err
	}
	if result != "ok" {
		return errors.New("索引库未通过完整性检查")
	}
	return nil
}

func storageDatabaseBytes(path string) int64 {
	var n int64
	for _, ext := range []string{"", "-wal", "-shm"} {
		if st, err := os.Stat(path + ext); err == nil {
			n += st.Size()
		}
	}
	return n
}

// Use SQLite's own atomic VACUUM and locking. Never replace an open file,
// remove WAL files by hand or delete rows from the shared databases.
func compactStorageDB(ctx context.Context, path, table string, out *StorageOptimization) error {
	st, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil || !st.Mode().IsRegular() || storageLinked(st) || !storageDir(filepath.Dir(path)) {
		return errors.New("索引库路径不可访问或为链接")
	}
	before := storageDatabaseBytes(path)
	db, err := sql.Open("sqlite", modSQLiteDSN(path, false)+"&mode=rw")
	if err != nil {
		return err
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	var ok int
	if err = db.QueryRowContext(ctx, "SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?", table).Scan(&ok); err != nil {
		return err
	}
	if ok != 1 {
		return errors.New("无法确认索引库类型")
	}
	if err = checkStorageDB(ctx, db); err != nil {
		return err
	}
	checkpoint := func() error {
		var busy, log, done int
		if err := db.QueryRowContext(ctx, "PRAGMA wal_checkpoint(TRUNCATE)").Scan(&busy, &log, &done); err != nil {
			return err
		}
		if busy != 0 {
			return errors.New("数据库正在使用，请稍后重试")
		}
		return nil
	}
	if err = checkpoint(); err != nil {
		return err
	}
	if _, err = db.ExecContext(ctx, "VACUUM"); err != nil {
		return err
	}
	if _, err = db.ExecContext(ctx, "PRAGMA optimize"); err != nil {
		return err
	}
	if err = checkpoint(); err != nil {
		return err
	}
	if err = checkStorageDB(ctx, db); err != nil {
		return err
	}
	if err = db.Close(); err != nil {
		return err
	}
	out.Databases++
	out.Reclaimed += before - storageDatabaseBytes(path)
	return nil
}

func (a *App) StorageOptimize() (out StorageOptimization, err error) {
	if !a.storage.mu.TryLock() {
		return out, errors.New("正在分析存储空间，请稍后重试")
	}
	defer a.storage.mu.Unlock()
	ctx, end, err := a.repository.beginJob("存储空间", "合并索引与压缩数据库", &err)
	if err != nil {
		return out, err
	}
	defer end()
	a.library.mu.Lock()
	running, store := a.library.state.Running, a.library.store
	a.library.mu.Unlock()
	if running {
		return out, errors.New("请等待卡片扫描完成")
	}
	if !store.perFolder {
		return out, errors.New("卡片缓存目录尚未初始化")
	}
	a.storage.plan = nil
	for _, item := range []struct{ path, table string }{
		{store.legacyResourceDatabase(), "resource_user_tags"},
		{a.repository.indexFile(), "zipmod_global_index"},
	} {
		if err = compactStorageDB(ctx, item.path, item.table, &out); err != nil {
			return out, fmt.Errorf("%s 优化未完成：%w", filepath.Base(item.path), err)
		}
	}
	err = mergeCardIndexes(ctx, store, &out)
	return out, err
}
