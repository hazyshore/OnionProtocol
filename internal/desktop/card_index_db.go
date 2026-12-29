package desktop

import (
	"bytes"
	"compress/zlib"
	"database/sql"
	"encoding/binary"
	"errors"
	"hash/crc32"
	"io"
	"os"
	"path/filepath"
)

// Disposable snapshots only. User tags, ratings and folder marks have their
// own storage and must never be part of a snapshot replacement or cleanup.
const cardIndexMax = 512 << 20

const cardIndexSchema = `
PRAGMA auto_vacuum=FULL;
CREATE TABLE IF NOT EXISTS card_snapshots (
 root TEXT PRIMARY KEY, revision TEXT NOT NULL, body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS legacy_scans (
 folder TEXT PRIMARY KEY, manifest BLOB NOT NULL
);`

func (s indexStore) mergedPath() string {
	return filepath.Join(s.browserCacheDir(), "card-index-v3.sqlite3")
}

func openCardIndex(path string, create bool) (*sql.DB, error) {
	st, err := os.Lstat(path)
	if err == nil {
		if !st.Mode().IsRegular() || storageLinked(st) {
			return nil, errors.New("卡片索引路径不是普通文件")
		}
	} else if !create || !os.IsNotExist(err) {
		return nil, err
	} else if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(path, !create))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if create {
		if _, err = db.Exec(cardIndexSchema); err != nil {
			db.Close()
			return nil, err
		}
	}
	return db, nil
}

func packCardSnapshot(s indexSnapshot) ([]byte, error) {
	raw, err := encodeBrowserBinary(s, 0)
	if err != nil {
		return nil, err
	}
	if len(raw) > cardIndexMax {
		return nil, errors.New("卡片索引超过大小限制")
	}
	var b bytes.Buffer
	w, err := zlib.NewWriterLevel(&b, zlib.BestSpeed)
	if err != nil {
		return nil, err
	}
	if _, err = w.Write(raw); err != nil {
		return nil, err
	}
	if err = w.Close(); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

func unpackCardSnapshot(root string, b []byte) (indexSnapshot, error) {
	var empty indexSnapshot
	r, err := zlib.NewReader(bytes.NewReader(b))
	if err != nil {
		return empty, err
	}
	defer r.Close()
	raw, err := io.ReadAll(io.LimitReader(r, cardIndexMax+1))
	if err != nil {
		return empty, err
	}
	if len(raw) > cardIndexMax || len(raw) < len(browserBinaryMagic)+4 || !bytes.HasPrefix(raw, []byte(browserBinaryMagic)) {
		return empty, errors.New("卡片索引格式无效")
	}
	payload := raw[:len(raw)-4]
	if crc32.Checksum(payload, browserCRC) != binary.LittleEndian.Uint32(raw[len(payload):]) {
		return empty, errors.New("卡片索引校验失败")
	}
	snapshot, ok := decodeBrowserTable(payload[len(browserBinaryMagic):])
	if !ok {
		return empty, errors.New("卡片索引已损坏")
	}
	return snapshot, snapshot.validate(root)
}

func (s indexStore) mergedSnapshot(root string) (indexSnapshot, error) {
	db, err := openCardIndex(s.mergedPath(), false)
	if err != nil {
		return indexSnapshot{}, err
	}
	defer db.Close()
	var body []byte
	if err = db.QueryRow("SELECT body FROM card_snapshots WHERE root=?", root).Scan(&body); err != nil {
		return indexSnapshot{}, err
	}
	return unpackCardSnapshot(root, body)
}

// Compression happens before taking the library lock. The publication is a
// single SQLite transaction after the scan ID has been checked.
func (s indexStore) publishSnapshot(root string, data []byte) error {
	db, err := openCardIndex(s.mergedPath(), true)
	if err != nil {
		return err
	}
	defer db.Close()
	_, err = db.Exec("INSERT OR REPLACE INTO card_snapshots(root,revision,body) VALUES(?,?,?)", root, shareID(), data)
	return err
}
