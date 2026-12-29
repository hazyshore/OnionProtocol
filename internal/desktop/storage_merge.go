package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"reflect"
)

const (
	oldSnapshot = "onion-v3-card-index.json"
	oldSidecar  = "onion-v3-card-index.bin"
	oldManifest = "scan_manifest.json"
)

type mergedSource struct {
	dir, name string
	digest    [32]byte
}

func readIndexSource(dir, name string, limit int64) ([]byte, error) {
	st, err := os.Lstat(filepath.Join(dir, name))
	if err != nil {
		return nil, err
	}
	if storageLinked(st) || !st.Mode().IsRegular() || st.Size() > limit {
		return nil, errors.New("忽略未知索引文件")
	}
	f, err := os.Open(filepath.Join(dir, name))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || int64(len(b)) != st.Size() {
		return nil, errors.New("索引已变化")
	}
	return b, nil
}

// These small V2 manifests have no user data beside them. Keep their exact
// contents, including dirty markers that have no source path, for recovery.
func isolatedManifest(dir string) []byte {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	for _, entry := range entries {
		switch entry.Name() {
		case oldManifest:
		case "thumbnails":
			sub := filepath.Join(dir, "thumbnails")
			if !storageDir(sub) {
				return nil
			}
			if files, err := os.ReadDir(sub); err != nil || len(files) > 0 {
				return nil
			}
		default:
			return nil
		}
	}
	b, err := readIndexSource(dir, oldManifest, 1<<20)
	if err != nil {
		return nil
	}
	var m struct {
		Index struct {
			Version int
			Dirty   bool
			Why     string `json:"dirty_reason"`
			Folder  string
			Updated float64 `json:"updated_at"`
		} `json:"resource_index"`
	}
	if json.Unmarshal(b, &m) != nil {
		return nil
	}
	if m.Index.Version == 2 {
		if _, ok := storageOrigin(dir, true); ok {
			return b
		}
	} else if m.Index.Dirty && m.Index.Why == "folder-diff" && m.Index.Updated > 0 && m.Index.Folder == "" {
		return b
	}
	return nil
}

func mergeSnapshot(tx *sql.Tx, dir string) ([]mergedSource, error) {
	raw, err := readIndexSource(dir, oldSnapshot, 128<<20)
	if err != nil {
		return nil, nil
	}
	var snap indexSnapshot
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&snap) != nil || dec.Decode(new(any)) != io.EOF || snap.validate(snap.Root) != nil {
		return nil, nil
	}
	if origin, valid := storageOrigin(dir, true); !valid || !sameModPath(origin, snap.Root) {
		return nil, nil
	}
	body, err := packCardSnapshot(snap)
	if err != nil {
		return nil, err
	}
	// Never replace a newer scan with an old loose file.
	if _, err = tx.Exec("INSERT OR IGNORE INTO card_snapshots(root,revision,body) VALUES(?,?,?)", snap.Root, shareID(), body); err != nil {
		return nil, err
	}
	var stored []byte
	if err = tx.QueryRow("SELECT body FROM card_snapshots WHERE root=?", snap.Root).Scan(&stored); err != nil {
		return nil, err
	}
	got, err := unpackCardSnapshot(snap.Root, stored)
	if err != nil || !reflect.DeepEqual(got, snap) {
		return nil, nil
	}
	sources := []mergedSource{{dir, oldSnapshot, sha256.Sum256(raw)}}
	if b, err := readIndexSource(dir, oldSidecar, int64(len(raw))); err == nil {
		if side, ok := readBrowserBinary(filepath.Join(dir, oldSnapshot), raw); ok && reflect.DeepEqual(side, snap) {
			sources = append(sources, mergedSource{dir, oldSidecar, sha256.Sum256(b)})
		}
	}
	return sources, nil
}

// Never delete a directory tree. Remove only verified, unchanged input files
// after their transaction is durable and SQLite has checked the result.
func (m mergedSource) retire() bool {
	if !storageDir(m.dir) {
		return false
	}
	r, err := os.OpenRoot(m.dir)
	if err != nil {
		return false
	}
	defer r.Close()
	st, err := r.Lstat(m.name)
	if err != nil || !st.Mode().IsRegular() || storageLinked(st) || st.Size() > 128<<20 {
		return false
	}
	f, err := r.Open(m.name)
	if err != nil {
		return false
	}
	h := sha256.New()
	n, err := io.Copy(h, io.LimitReader(f, st.Size()+1))
	f.Close()
	if err != nil || n != st.Size() || !bytes.Equal(m.digest[:], h.Sum(nil)) {
		return false
	}
	if r.Remove(m.name) != nil {
		return false
	}
	if m.name == oldManifest {
		if st, err := r.Lstat("thumbnails"); err == nil && st.IsDir() && !storageLinked(st) {
			_ = r.Remove("thumbnails")
		}
	}
	return true
}

func mergeCardIndexes(ctx context.Context, s indexStore, out *StorageOptimization) error {
	parent := filepath.Join(s.browserCacheDir(), "resource_browser_folders")
	if _, err := os.Lstat(parent); os.IsNotExist(err) {
		return nil
	}
	if !storageDir(parent) {
		return errors.New("卡片缓存位置不可访问或为链接")
	}
	entries, err := os.ReadDir(parent)
	if err != nil {
		return err
	}
	db, err := openCardIndex(s.mergedPath(), true)
	if err != nil {
		return err
	}
	defer db.Close()
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var saved []mergedSource
	for _, entry := range entries {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		dir := filepath.Join(parent, entry.Name())
		if !entry.IsDir() || !storageFolder.MatchString(entry.Name()) || !storageDir(dir) {
			continue
		}
		if b := isolatedManifest(dir); b != nil {
			if _, err = tx.Exec("INSERT OR IGNORE INTO legacy_scans(folder,manifest) VALUES(?,?)", entry.Name(), b); err != nil {
				return err
			}
			var read []byte
			if err = tx.QueryRow("SELECT manifest FROM legacy_scans WHERE folder=?", entry.Name()).Scan(&read); err != nil {
				return err
			}
			if bytes.Equal(read, b) {
				saved = append(saved, mergedSource{dir, oldManifest, sha256.Sum256(b)})
			}
			continue
		}
		files, err := mergeSnapshot(tx, dir)
		if err != nil {
			return err
		}
		saved = append(saved, files...)
	}
	if err = tx.Commit(); err != nil {
		return err
	}
	if err = checkStorageDB(ctx, db); err != nil {
		return err
	}
	for _, file := range saved {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if !file.retire() {
			out.Skipped++
			continue
		}
		if file.name != oldSidecar {
			out.Merged++
		}
		if storageDir(file.dir) && os.Remove(file.dir) == nil {
			out.Folders++
		}
	}
	return nil
}
