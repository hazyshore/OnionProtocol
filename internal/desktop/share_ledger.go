package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

const shareLedgerSchema = `
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE holders (holder_id TEXT PRIMARY KEY, display_name TEXT NOT NULL);
CREATE TABLE holder_aliases (holder_id TEXT NOT NULL, alias_id TEXT NOT NULL, PRIMARY KEY(holder_id,alias_id));
CREATE TABLE libraries (library_id TEXT PRIMARY KEY, holder_id TEXT NOT NULL, display_name TEXT NOT NULL);
CREATE TABLE library_aliases (library_id TEXT NOT NULL, alias_id TEXT NOT NULL, PRIMARY KEY(library_id,alias_id));
CREATE TABLE mods (guid TEXT PRIMARY KEY,file_name TEXT,name TEXT,version TEXT,author TEXT,game TEXT);
CREATE TABLE mod_aliases (guid TEXT NOT NULL, alias_guid TEXT NOT NULL, PRIMARY KEY(guid,alias_guid));
CREATE TABLE ownership (guid TEXT NOT NULL,holder_id TEXT NOT NULL,library_id TEXT NOT NULL,relative_path TEXT,file_name TEXT, PRIMARY KEY(guid,holder_id,library_id));
CREATE TABLE snapshots (snapshot_id TEXT PRIMARY KEY,created_at TEXT NOT NULL,source_path TEXT,holder_id TEXT NOT NULL,library_id TEXT NOT NULL);
CREATE TABLE errors (message TEXT NOT NULL);
CREATE INDEX idx_ownership_owner ON ownership(holder_id,library_id);
CREATE INDEX idx_ownership_guid ON ownership(guid);
CREATE INDEX idx_mod_alias ON mod_aliases(alias_guid);`

type ShareLedgerRecipient struct {
	Key     string `json:"key"`
	Name    string `json:"name"`
	Missing int    `json:"missing"`
}

type ShareLedgerOwner struct {
	Key            string   `json:"key"`
	Name           string   `json:"name"`
	Library        string   `json:"library"`
	HolderID       string   `json:"holderId"`
	ModCount       int      `json:"modCount"`
	Label          string   `json:"label"`
	HolderAliases  []string `json:"-"`
	LibraryAliases []string `json:"-"`
	SnapshotID     string   `json:"-"`
	SnapshotTime   string   `json:"-"`
	SnapshotSource string   `json:"-"`
	LibraryID      string   `json:"libraryId"`
}
type ShareLedgerRow struct {
	GUID        string             `json:"guid"`
	Name        string             `json:"name"`
	Version     string             `json:"version"`
	Author      string             `json:"author"`
	Game        string             `json:"game"`
	File        string             `json:"file"`
	Relative    string             `json:"relative"`
	OtherOwners []ShareLedgerOwner `json:"otherOwners,omitempty"`
	Owners      string             `json:"owners"`
	Status      string             `json:"status"`
	aliases     map[string]bool
	ownerKeys   map[string]bool
	ownerFiles  map[string][2]string
}
type ShareLedgerView struct {
	Total      int                    `json:"total"`
	Local      int                    `json:"local"`
	Missing    int                    `json:"missing"`
	Have       int                    `json:"have"`
	Rows       []ShareLedgerRow       `json:"rows"`
	Diff       []ShareLedgerRow       `json:"diff"`
	Recipients []ShareLedgerRecipient `json:"recipients"`
	OnlyOne    int                    `json:"onlyOne"`
	Errors     []string               `json:"errors"`
	Owners     []ShareLedgerOwner     `json:"owners"`
}
type shareLedger struct {
	rows   map[string]*ShareLedgerRow
	owners map[string]ShareLedgerOwner
	errors []string
}

type ShareIdentity struct {
	HolderID       string   `json:"holder_id"`
	LibraryID      string   `json:"library_id"`
	DisplayName    string   `json:"display_name"`
	HolderAliases  []string `json:"legacy_holder_ids,omitempty"`
	LibraryAliases []string `json:"legacy_library_ids,omitempty"`
	LibraryName    string   `json:"library_name"`
}

func (a *App) shareIdentity(name string) (ShareIdentity, error) {
	path := filepath.Join(a.repository.profile, "share-identity.json")
	var id ShareIdentity
	var legacy ShareIdentity
	_ = json.Unmarshal(a.repository.legacy["share_reconcile_identity"], &legacy)
	raw, err := os.ReadFile(path)
	if err == nil {
		_ = json.Unmarshal(raw, &id)
	} else if !os.IsNotExist(err) {
		return id, err
	}
	if id.HolderID == "" || id.LibraryID == "" {
		id = legacy
	}
	if id.HolderID == "" {
		id.HolderID = "hld_" + shareID()[:16]
	}
	if id.LibraryID == "" {
		id.LibraryID = "lib_" + shareID()[:16]
	}
	if id.LibraryName == "" {
		id.LibraryName = "本机 Mod 持有记录"
	}
	if id.DisplayName == "" {
		id.DisplayName = strings.TrimSpace(os.Getenv("USERNAME"))
		if id.DisplayName == "" {
			id.DisplayName = "我的仓库"
		}
	}
	if text := strings.TrimSpace(name); text != "" {
		id.DisplayName = text
	}
	data, err := shareJSON(id)
	if err != nil {
		return id, err
	}
	if bytes.Equal(raw, data) {
		return id, nil
	}
	if err = os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return id, err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".share-identity-*")
	if err != nil {
		return id, err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(data)
	err = errors.Join(err, f.Close())
	if err != nil {
		return id, err
	}
	return id, os.Rename(f.Name(), path)
}

func (a *App) ShareGetIdentity(name string) (ShareIdentity, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	return a.shareIdentity(name)
}

func emptyShareLedger() shareLedger {
	return shareLedger{rows: map[string]*ShareLedgerRow{}, owners: map[string]ShareLedgerOwner{}}
}

func shareLedgerOwnerKey(holder, library string) string { return holder + "|" + library }

func readShareLedgers(paths []string) (shareLedger, error) {
	ledger := emptyShareLedger()
	for _, path := range paths {
		if err := readShareLedger(path, &ledger); err != nil {
			return ledger, fmt.Errorf("%s · %w", filepath.Base(path), err)
		}
	}
	return ledger, nil
}

func readShareLedger(path string, dest *shareLedger) error {
	doc, err := readShareLedgerDocument(path)
	if err != nil {
		return err
	}
	dest.merge(doc)
	return nil
}

func readShareLedgerDocument(path string) (shareLedger, error) {
	ledger := emptyShareLedger()
	full, err := sharePath(path)
	if err != nil {
		return ledger, err
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(full, true))
	if err != nil {
		return ledger, err
	}
	defer db.Close()
	var schema string
	if err = db.QueryRow("SELECT value FROM meta WHERE key='schema'").Scan(&schema); err != nil || schema != "onion.mod_ledger.sqlite.v1" {
		return ledger, errors.New("不是可读取的 OnionProtocol Mod 账本")
	}
	holders, err := shareLedgerAliases(db, "SELECT holder_id,alias_id FROM holder_aliases")
	if err != nil {
		return ledger, err
	}
	libraries, err := shareLedgerAliases(db, "SELECT library_id,alias_id FROM library_aliases")
	if err != nil {
		return ledger, err
	}
	snapshots := map[string]ShareLedgerOwner{}
	err = shareLedgerRows(db, `SELECT coalesce(snapshot_id,''),coalesce(created_at,''),coalesce(source_path,''),holder_id,library_id FROM snapshots`, func(rows *sql.Rows) error {
		var item ShareLedgerOwner
		if err := rows.Scan(&item.SnapshotID, &item.SnapshotTime, &item.SnapshotSource, &item.HolderID, &item.LibraryID); err != nil {
			return err
		}
		key := shareLedgerOwnerKey(item.HolderID, item.LibraryID)
		if prior, ok := snapshots[key]; !ok || !shareLedgerTime(item.SnapshotTime).Before(shareLedgerTime(prior.SnapshotTime)) {
			snapshots[key] = item
		}
		return nil
	})
	if err != nil {
		return ledger, err
	}
	err = shareLedgerRows(db, `SELECT h.holder_id,h.display_name,l.library_id,l.display_name FROM libraries l JOIN holders h ON h.holder_id=l.holder_id`, func(rows *sql.Rows) error {
		var item ShareLedgerOwner
		if err := rows.Scan(&item.HolderID, &item.Name, &item.LibraryID, &item.Library); err != nil {
			return err
		}
		item.Key = shareLedgerOwnerKey(item.HolderID, item.LibraryID)
		item.HolderAliases = holders[item.HolderID]
		item.LibraryAliases = libraries[item.LibraryID]
		snapshot := snapshots[item.Key]
		item.SnapshotID, item.SnapshotTime, item.SnapshotSource = snapshot.SnapshotID, snapshot.SnapshotTime, snapshot.SnapshotSource
		if item.SnapshotSource == "" {
			item.SnapshotSource = full
		}
		ledger.owners[item.Key] = item
		return nil
	})
	if err != nil {
		return ledger, err
	}
	err = shareLedgerRows(db, `SELECT o.guid,coalesce(m.name,''),coalesce(m.version,''),coalesce(m.author,''),coalesce(m.game,''),
		coalesce(o.file_name,''),coalesce(o.relative_path,''),o.holder_id,o.library_id,coalesce(m.file_name,'')
		FROM ownership o JOIN mods m ON m.guid=o.guid ORDER BY o.guid,o.holder_id,o.library_id`, func(rows *sql.Rows) error {
		var row ShareLedgerRow
		var holder, library, file string
		if err := rows.Scan(&row.GUID, &row.Name, &row.Version, &row.Author, &row.Game, &file, &row.Relative, &holder, &library, &row.File); err != nil {
			return err
		}
		row.GUID = strings.ToLower(strings.TrimSpace(row.GUID))
		if row.GUID == "" {
			return nil
		}
		key := shareLedgerOwnerKey(holder, library)
		owner, ok := ledger.owners[key]
		if !ok {
			return nil
		}
		owner.ModCount++
		ledger.owners[key] = owner
		if ledger.rows[row.GUID] == nil {
			row.aliases = map[string]bool{}
			row.ownerKeys = map[string]bool{}
			row.ownerFiles = map[string][2]string{}
			ledger.rows[row.GUID] = &row
		}
		if file == "" {
			file = row.File
		}
		entry := ledger.rows[row.GUID]
		entry.ownerKeys[key] = true
		entry.ownerFiles[key] = [2]string{row.Relative, file}
		return nil
	})
	if err != nil {
		return ledger, err
	}
	err = shareLedgerRows(db, "SELECT guid,alias_guid FROM mod_aliases", func(rows *sql.Rows) error {
		var guid, alias string
		if err := rows.Scan(&guid, &alias); err != nil {
			return err
		}
		if row := ledger.rows[strings.ToLower(guid)]; row != nil && strings.TrimSpace(alias) != "" {
			row.aliases[strings.ToLower(strings.TrimSpace(alias))] = true
		}
		return nil
	})
	if err != nil {
		return ledger, err
	}
	err = shareLedgerRows(db, "SELECT coalesce(message,'') FROM errors", func(rows *sql.Rows) error {
		var message string
		if err := rows.Scan(&message); err != nil {
			return err
		}
		ledger.errors = append(ledger.errors, message)
		return nil
	})
	return ledger, err
}

func shareLedgerRows(db *sql.DB, query string, visit func(*sql.Rows) error) error {
	rows, err := db.Query(query)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		if err := visit(rows); err != nil {
			return err
		}
	}
	return rows.Err()
}

func shareLedgerAliases(db *sql.DB, query string) (map[string][]string, error) {
	result := map[string][]string{}
	err := shareLedgerRows(db, query, func(rows *sql.Rows) error {
		var canonical, alias string
		if err := rows.Scan(&canonical, &alias); err != nil {
			return err
		}
		if strings.TrimSpace(alias) != "" {
			result[canonical] = append(result[canonical], alias)
		}
		return nil
	})
	return result, err
}

func shareLedgerTime(raw string) time.Time {
	for _, layout := range []string{time.RFC3339Nano, "2006-01-02T15:04:05", "2006-01-02 15:04:05"} {
		if stamp, err := time.ParseInLocation(layout, raw, time.Local); err == nil {
			return stamp
		}
	}
	return time.Time{}
}

func shareIDsOverlap(first string, aliases []string, other string, otherAliases []string) bool {
	for _, a := range append([]string{first}, aliases...) {
		if strings.EqualFold(a, other) || slices.ContainsFunc(otherAliases, func(b string) bool { return strings.EqualFold(a, b) }) {
			return true
		}
	}
	return false
}

func shareSameLedgerOwner(a, b ShareLedgerOwner) bool {
	return shareIDsOverlap(a.HolderID, a.HolderAliases, b.HolderID, b.HolderAliases) &&
		shareIDsOverlap(a.LibraryID, a.LibraryAliases, b.LibraryID, b.LibraryAliases)
}

func (dst *shareLedger) merge(doc shareLedger) {
	dst.errors = append(dst.errors, doc.errors...)
	owners := make([]ShareLedgerOwner, 0, len(doc.owners))
	for _, owner := range doc.owners {
		owners = append(owners, owner)
	}
	slices.SortStableFunc(owners, func(a, b ShareLedgerOwner) int {
		if order := shareLedgerTime(a.SnapshotTime).Compare(shareLedgerTime(b.SnapshotTime)); order != 0 {
			return order
		}
		return strings.Compare(a.Key, b.Key)
	})
	byOwner := map[string][]*ShareLedgerRow{}
	for _, row := range doc.rows {
		for key := range row.ownerKeys {
			byOwner[key] = append(byOwner[key], row)
		}
	}
	for _, owner := range owners {
		var replace []string
		obsolete := false
		for key, current := range dst.owners {
			if shareSameLedgerOwner(current, owner) {
				if shareLedgerTime(owner.SnapshotTime).Before(shareLedgerTime(current.SnapshotTime)) {
					obsolete = true
					break
				}
				replace = append(replace, key)
			}
		}
		if obsolete {
			continue
		}
		for _, key := range replace {
			delete(dst.owners, key)
			for _, row := range dst.rows {
				delete(row.ownerKeys, key)
				delete(row.ownerFiles, key)
			}
		}
		dst.owners[owner.Key] = owner
		for _, source := range byOwner[owner.Key] {
			row := dst.rows[source.GUID]
			if row == nil {
				row = &ShareLedgerRow{GUID: source.GUID, aliases: map[string]bool{}, ownerKeys: map[string]bool{}, ownerFiles: map[string][2]string{}}
				dst.rows[source.GUID] = row
			}
			if source.Name != "" {
				row.Name = source.Name
			}
			if source.Version != "" {
				row.Version = source.Version
			}
			if source.Author != "" {
				row.Author = source.Author
			}
			if source.Game != "" {
				row.Game = source.Game
			}
			if source.File != "" {
				row.File = source.File
			}
			row.ownerKeys[owner.Key] = true
			row.ownerFiles[owner.Key] = source.ownerFiles[owner.Key]
			for alias := range source.aliases {
				row.aliases[alias] = true
			}
		}
		for guid, row := range dst.rows {
			if len(row.ownerKeys) == 0 {
				delete(dst.rows, guid)
			}
		}
	}
}

func (a *App) ShareLoadLedgers(paths []string) (ShareLedgerView, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ledger, err := readShareLedgers(paths)
	if err != nil {
		return ShareLedgerView{}, err
	}
	a.share.ledgerPaths = slices.Clone(paths)
	return ledger.view(), nil
}

func shareOwnerLabel(owner ShareLedgerOwner) string {
	name := owner.Name
	if name == "" {
		name = owner.HolderID
	}
	if owner.Library != "" {
		name += "/" + owner.Library
	}
	return name + "(" + shareShortLedgerID(owner.HolderID) + ")"
}

func shareShortLedgerID(id string) string {
	if i := strings.LastIndex(id, "_"); i >= 0 {
		id = id[i+1:]
	}
	if id == "" {
		return "-"
	}
	return strings.ToUpper(id[:min(len(id), 8)])
}

func (l shareLedger) view() ShareLedgerView {
	view := ShareLedgerView{Total: len(l.rows), Rows: []ShareLedgerRow{}, Diff: []ShareLedgerRow{},
		Owners: []ShareLedgerOwner{}, Recipients: []ShareLedgerRecipient{}, Errors: slices.Clone(l.errors)}
	for _, owner := range l.owners {
		if owner.ModCount == 0 {
			continue
		}
		owner.Label = fmt.Sprintf("%s - %d 个 Mod", shareOwnerLabel(owner), owner.ModCount)
		view.Owners = append(view.Owners, owner)
	}
	slices.SortFunc(view.Owners, func(a, b ShareLedgerOwner) int {
		return strings.Compare(strings.ToLower(a.Name+"/"+a.Library), strings.ToLower(b.Name+"/"+b.Library))
	})
	for _, entry := range l.rows {
		row := *entry
		var labels []string
		for key := range row.ownerKeys {
			labels = append(labels, shareOwnerLabel(l.owners[key]))
		}
		slices.Sort(labels)
		if len(labels) == 1 {
			view.OnlyOne++
		}
		row.Owners = strings.Join(labels[:min(len(labels), 5)], "、")
		if len(labels) > 5 {
			row.Owners += fmt.Sprintf(" 等 %d 人", len(labels))
		}
		if row.Name == "" {
			row.Name = row.File
		}
		if row.Name == "" {
			row.Name = row.GUID
		}
		row.Status = "账本记录"
		view.Rows = append(view.Rows, row)
	}
	slices.SortFunc(view.Rows, func(a, b ShareLedgerRow) int {
		return strings.Compare(a.Name+"\x00"+a.File+"\x00"+a.GUID, b.Name+"\x00"+b.File+"\x00"+b.GUID)
	})
	return view
}

func (a *App) shareOwnerGUIDs(owner string) (map[string]bool, error) {
	out := map[string]bool{}
	if owner == "" {
		return out, nil
	}
	ledger, err := readShareLedgers(a.share.ledgerPaths)
	if err != nil {
		return nil, err
	}
	if _, ok := ledger.owners[owner]; !ok {
		return nil, errors.New("所选账本接收方已不可用")
	}
	for guid, row := range ledger.rows {
		if row.ownerKeys[owner] {
			out[guid] = true
			for alias := range row.aliases {
				out[alias] = true
			}
		}
	}
	return out, nil
}

func (a *App) shareLocalLedger() (map[string]ShareLedgerRow, map[string]shareCatalogMod, error) {
	catalog, err := a.shareCatalog()
	if err != nil {
		return nil, nil, err
	}
	local := map[string]ShareLedgerRow{}
	files := map[string]shareCatalogMod{}
	for guid, mods := range catalog.guid {
		for _, m := range mods {
			if m.Primary == "" {
				continue
			}
			key := strings.ToLower(m.Primary)
			row, ok := local[key]
			if !ok {
				row = ShareLedgerRow{GUID: m.Primary, Name: m.Name, Author: m.Author, Version: m.Version, Game: m.Game, File: m.File, Relative: m.Relative, aliases: map[string]bool{}}
			}
			if _, ok := files[key]; !ok || files[key].GUID != files[key].Primary && m.GUID == m.Primary {
				files[key] = m
			}
			if guid != key {
				row.aliases[guid] = true
			}
			local[key] = row
		}
	}
	if len(local) == 0 {
		return nil, nil, errors.New("请先在 Mod 仓库建立全局索引")
	}
	return local, files, nil
}

func shareIdentityOwner(identity ShareIdentity) ShareLedgerOwner {
	return ShareLedgerOwner{Key: shareLedgerOwnerKey(identity.HolderID, identity.LibraryID), HolderID: identity.HolderID,
		LibraryID: identity.LibraryID, Name: identity.DisplayName, Library: identity.LibraryName,
		HolderAliases: identity.HolderAliases, LibraryAliases: identity.LibraryAliases}
}

func shareLedgerRecipients(ledger shareLedger, local map[string]ShareLedgerRow, identity ShareIdentity) []ShareLedgerRecipient {
	me := shareIdentityOwner(identity)
	recipients := map[string]ShareLedgerRecipient{}
	owned := map[string]map[string]bool{}
	for _, owner := range ledger.owners {
		if shareIDsOverlap(owner.HolderID, owner.HolderAliases, me.HolderID, me.HolderAliases) {
			continue
		}
		recipients[owner.HolderID] = ShareLedgerRecipient{Key: owner.HolderID, Name: owner.Name + "（" + shareShortLedgerID(owner.HolderID) + "）"}
		if owned[owner.HolderID] == nil {
			owned[owner.HolderID] = map[string]bool{}
		}
	}
	for guid, row := range ledger.rows {
		for key := range row.ownerKeys {
			set := owned[ledger.owners[key].HolderID]
			if set == nil {
				continue
			}
			set[guid] = true
			for alias := range row.aliases {
				set[alias] = true
			}
		}
	}
	out := make([]ShareLedgerRecipient, 0, len(recipients))
	for holder, person := range recipients {
		set := owned[holder]
		for guid, row := range local {
			present := set[guid]
			for alias := range row.aliases {
				present = present || set[alias]
			}
			if !present {
				person.Missing++
			}
		}
		out = append(out, person)
	}
	slices.SortFunc(out, func(a, b ShareLedgerRecipient) int {
		return strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name))
	})
	return out
}

func shareLedgerCompare(ledger shareLedger, local map[string]ShareLedgerRow, identity ShareIdentity) ShareLedgerView {
	view := ledger.view()
	view.Local = len(local)
	peer := map[string]bool{}
	me := shareIdentityOwner(identity)
	for i := range view.Rows {
		row := &view.Rows[i]
		for key := range row.ownerKeys {
			owner := ledger.owners[key]
			if !shareSameLedgerOwner(owner, me) {
				row.OtherOwners = append(row.OtherOwners, owner)
			}
		}
		slices.SortFunc(row.OtherOwners, func(a, b ShareLedgerOwner) int { return strings.Compare(a.Name+a.Key, b.Name+b.Key) })
		guid := strings.ToLower(row.GUID)
		hasPeer := len(row.OtherOwners) > 0
		if hasPeer {
			peer[guid] = true
		}
		_, owns := local[guid]
		switch {
		case owns && hasPeer:
			row.Status = "已持有"
		case owns:
			row.Status = "我有"
		case hasPeer:
			row.Status = "我缺"
			view.Missing++
			view.Diff = append(view.Diff, *row)
		}
	}
	for guid, row := range local {
		if !peer[guid] {
			row.Status, row.Owners = "我有", "我"
			view.Have++
			view.Diff = append(view.Diff, row)
		}
	}
	slices.SortFunc(view.Diff, func(a, b ShareLedgerRow) int { return strings.Compare(a.Status+a.GUID, b.Status+b.GUID) })
	view.Recipients = shareLedgerRecipients(ledger, local, identity)
	return view
}

func (a *App) ShareAnalyzeLedger(name string) (ShareLedgerView, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	if len(a.share.ledgerPaths) == 0 {
		return ShareLedgerView{}, errors.New("请先导入账本")
	}
	identity, err := a.shareIdentity(name)
	if err != nil {
		return ShareLedgerView{}, err
	}
	ledger, err := readShareLedgers(a.share.ledgerPaths)
	if err != nil {
		return ShareLedgerView{}, err
	}
	local, _, err := a.shareLocalLedger()
	if err != nil {
		return ShareLedgerView{}, err
	}
	return shareLedgerCompare(ledger, local, identity), nil
}

func (a *App) ShareExportLedger(path, name string) (_ ShareResult, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	task := a.logs.start("分享整理导入", "导出 Mod 账本")
	defer task.finish(context.Background(), &logErr)
	identity, err := a.shareIdentity(name)
	if err != nil {
		return ShareResult{}, err
	}
	ledger, err := readShareLedgers(a.share.ledgerPaths)
	if err != nil {
		return ShareResult{}, err
	}
	local, _, err := a.shareLocalLedger()
	if err != nil {
		return ShareResult{}, err
	}
	owner := shareIdentityOwner(identity)
	owner.SnapshotID = "idx_" + shareID()[:16]
	owner.SnapshotTime = time.Now().Format(time.RFC3339Nano)
	owner.ModCount = len(local)
	ownLedger := emptyShareLedger()
	ownLedger.owners[owner.Key] = owner
	for guid, row := range local {
		entry := row
		entry.ownerKeys = map[string]bool{owner.Key: true}
		entry.ownerFiles = map[string][2]string{owner.Key: {row.Relative, row.File}}
		ownLedger.rows[guid] = &entry
	}
	ledger.merge(ownLedger)
	output, err := sharePath(path)
	if err != nil {
		return ShareResult{}, err
	}
	err = writeShareLedger(output, ledger)
	return ShareResult{Output: output, Mods: len(local)}, err
}

func writeShareLedger(path string, ledger shareLedger) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".onion-ledger-*")
	if err != nil {
		return err
	}
	tmp := f.Name()
	defer os.Remove(tmp)
	if err = f.Close(); err != nil {
		return err
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(tmp, false))
	if err != nil {
		return err
	}
	err = writeShareLedgerData(db, ledger)
	err = errors.Join(err, db.Close())
	if err != nil {
		return err
	}
	return moveModNoReplace(tmp, path)
}

func writeShareLedgerData(db *sql.DB, ledger shareLedger) error {
	tx, err := db.BeginTx(context.Background(), nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.Exec(shareLedgerSchema); err != nil {
		return err
	}
	now := time.Now().Format(time.RFC3339)
	if _, err = tx.Exec("INSERT INTO meta VALUES ('schema','onion.mod_ledger.sqlite.v1'),('created_at',?),('updated_at',?)", now, now); err != nil {
		return err
	}
	for _, owner := range ledger.owners {
		if _, err = tx.Exec("INSERT OR IGNORE INTO holders VALUES (?,?)", owner.HolderID, owner.Name); err != nil {
			return err
		}
		if _, err = tx.Exec("INSERT OR IGNORE INTO libraries VALUES (?,?,?)", owner.LibraryID, owner.HolderID, owner.Library); err != nil {
			return err
		}
		for _, alias := range owner.HolderAliases {
			if _, err = tx.Exec("INSERT OR IGNORE INTO holder_aliases VALUES (?,?)", owner.HolderID, alias); err != nil {
				return err
			}
		}
		for _, alias := range owner.LibraryAliases {
			if _, err = tx.Exec("INSERT OR IGNORE INTO library_aliases VALUES (?,?)", owner.LibraryID, alias); err != nil {
				return err
			}
		}
		if owner.SnapshotID == "" {
			owner.SnapshotID = "idx_" + shareID()[:16]
		}
		if owner.SnapshotTime == "" {
			owner.SnapshotTime = now
		}
		if _, err = tx.Exec("INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?,?)", owner.SnapshotID, owner.SnapshotTime, owner.SnapshotSource, owner.HolderID, owner.LibraryID); err != nil {
			return err
		}
	}
	for _, message := range ledger.errors {
		if _, err = tx.Exec("INSERT INTO errors VALUES (?)", message); err != nil {
			return err
		}
	}
	modStmt, err := tx.Prepare("INSERT INTO mods VALUES (?,?,?,?,?,?)")
	if err != nil {
		return err
	}
	defer modStmt.Close()
	ownerStmt, err := tx.Prepare("INSERT OR IGNORE INTO ownership VALUES (?,?,?,?,?)")
	if err != nil {
		return err
	}
	defer ownerStmt.Close()
	aliasStmt, err := tx.Prepare("INSERT INTO mod_aliases VALUES (?,?)")
	if err != nil {
		return err
	}
	defer aliasStmt.Close()
	for _, row := range ledger.rows {
		if _, err = modStmt.Exec(row.GUID, row.File, row.Name, row.Version, row.Author, row.Game); err != nil {
			return err
		}
		for key := range row.ownerKeys {
			owner := ledger.owners[key]
			file := row.ownerFiles[key]
			if _, err = ownerStmt.Exec(row.GUID, owner.HolderID, owner.LibraryID, file[0], file[1]); err != nil {
				return err
			}
		}
		for alias := range row.aliases {
			if _, err = aliasStmt.Exec(row.GUID, alias); err != nil {
				return err
			}
		}
	}
	return tx.Commit()
}

func (a *App) ShareExportLedgerReport(path, name string) (_ ShareResult, logErr error) {
	task := a.logs.start("分享整理导入", "导出账本对账报告")
	defer task.finish(context.Background(), &logErr)
	view, err := a.ShareAnalyzeLedger(name)
	if err != nil {
		return ShareResult{}, err
	}
	var buf strings.Builder
	fmt.Fprintf(&buf, "Mod 账本对账结果\n总账本 %d 项\n我的 Mod %d 项\n我缺 %d 项\n我有 %d 项\n", view.Total, view.Local, view.Missing, view.Have)
	for _, row := range view.Diff {
		fmt.Fprintf(&buf, "%s\t%s\t%s\t%s\n", row.Status, row.GUID, row.Name, row.Owners)
	}
	return ShareResult{Output: path, Mods: len(view.Diff)}, shareWriteNew(path, func(f *os.File) error { _, err := f.WriteString(buf.String()); return err })
}

type ShareMissingOptions struct {
	Owners  []string `json:"owners"`
	Mode    string   `json:"mode"`
	Minimum int      `json:"minimum"`
	Top     int      `json:"top"`
}

type shareMissingRecord struct {
	GUID      string   `json:"guid"`
	Name      string   `json:"name"`
	Version   string   `json:"version"`
	File      string   `json:"file_name"`
	Archive   string   `json:"archive_path"`
	People    []string `json:"missing_people"`
	Size      int64    `json:"size"`
	LocalPath string   `json:"local_path"`
	Exists    bool     `json:"file_exists"`
}

func shareMissingPayload(records []shareMissingRecord, people []string) map[string]any {
	byPerson := map[string][]shareMissingRecord{}
	written := 0
	for _, record := range records {
		if record.Archive != "" {
			written++
		}
		for _, person := range record.People {
			byPerson[person] = append(byPerson[person], record)
		}
	}
	return map[string]any{"schema": "onion.missing_mod_export.v1", "created_at": time.Now().Format(time.RFC3339),
		"mod_count": len(records), "file_count": written, "people": people, "mods": records, "by_person": byPerson}
}

type shareMissingItem struct {
	guid  string
	names []string
}

type ShareMissingPreview struct {
	Total     int                  `json:"total"`
	Available int                  `json:"available"`
	Bytes     int64                `json:"bytes"`
	Rows      []shareMissingRecord `json:"rows"`
}

func (a *App) planShareMissing(ctx context.Context, name string, options ShareMissingOptions) ([]shareMissingItem, []string, map[string]shareCatalogMod, error) {
	if len(options.Owners) == 0 {
		return nil, nil, nil, nil
	}
	identity, err := a.shareIdentity(name)
	if err != nil {
		return nil, nil, nil, err
	}
	ledger, err := readShareLedgers(a.share.ledgerPaths)
	if err != nil {
		return nil, nil, nil, err
	}
	local, files, err := a.shareLocalLedger()
	if err != nil {
		return nil, nil, nil, err
	}
	var items []shareMissingItem
	owned := map[string]map[string]bool{}
	selected := map[string]bool{}
	for _, key := range options.Owners {
		if owner, ok := ledger.owners[key]; ok {
			key = owner.HolderID
		}
		selected[key] = true
	}
	recipients := map[string]ShareLedgerOwner{}
	for _, owner := range ledger.owners {
		if selected[owner.HolderID] && !shareIDsOverlap(owner.HolderID, owner.HolderAliases, identity.HolderID, identity.HolderAliases) {
			recipients[owner.HolderID] = owner
			if owned[owner.HolderID] == nil {
				owned[owner.HolderID] = map[string]bool{}
			}
		}
	}
	peopleNames := map[string]string{}
	nameCounts := map[string]int{}
	for key := range owned {
		nameCounts[recipients[key].Name]++
	}
	for key := range owned {
		owner := recipients[key]
		label := owner.Name
		if nameCounts[label] > 1 {
			label += "（" + shareShortLedgerID(owner.HolderID) + "）"
		}
		peopleNames[key] = label
	}
	for guid, row := range ledger.rows {
		for key := range row.ownerKeys {
			if set := owned[ledger.owners[key].HolderID]; set != nil {
				set[guid] = true
				for alias := range row.aliases {
					set[alias] = true
				}
			}
		}
	}
	for guid, row := range local {
		if err := ctx.Err(); err != nil {
			return nil, nil, nil, err
		}
		entry := shareMissingItem{guid: guid}
		for key, guids := range owned {
			present := guids[guid]
			for alias := range row.aliases {
				present = present || guids[alias]
			}
			if !present {
				entry.names = append(entry.names, peopleNames[key])
			}
		}
		if len(entry.names) >= max(1, options.Minimum) {
			slices.Sort(entry.names)
			items = append(items, entry)
		}
	}
	slices.SortFunc(items, func(a, b shareMissingItem) int {
		if n := len(b.names) - len(a.names); n != 0 {
			return n
		}
		return strings.Compare(a.guid, b.guid)
	})
	if options.Top > 0 && options.Top < len(items) {
		items = items[:options.Top]
	}
	var people []string
	for _, person := range peopleNames {
		people = append(people, person)
	}
	slices.Sort(people)
	return items, people, files, nil
}

func (a *App) SharePreviewMissing(name string, options ShareMissingOptions) (ShareMissingPreview, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	result := ShareMissingPreview{Rows: []shareMissingRecord{}}
	items, _, files, err := a.planShareMissing(context.Background(), name, options)
	if err != nil {
		return result, err
	}
	result.Total = len(items)
	for _, item := range items {
		mod := files[item.guid]
		record := shareMissingRecord{GUID: item.guid, Name: mod.Name, Version: mod.Version, File: mod.File, People: item.names, LocalPath: mod.Path}
		if st, err := os.Lstat(mod.Path); err == nil && st.Mode().IsRegular() {
			record.Exists, record.Size = true, st.Size()
			result.Available++
			result.Bytes += st.Size()
		}
		if len(result.Rows) < 2000 {
			result.Rows = append(result.Rows, record)
		}
	}
	return result, nil
}

func (a *App) ShareExportMissing(path, name string, options ShareMissingOptions) (_ ShareResult, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ctx, done := a.share.begin("导出账本补齐文件", &logErr)
	defer done()
	items, people, files, err := a.planShareMissing(ctx, name, options)
	if err != nil {
		return ShareResult{}, err
	}
	if len(items) == 0 {
		return ShareResult{}, errors.New("此范围内没有可补齐的 Mod")
	}
	output, err := sharePath(path)
	if err != nil {
		return ShareResult{}, err
	}
	result := ShareResult{Output: output, Warnings: []string{}}
	build := func(writer *zip.Writer, subset []shareMissingItem, people []string) ([]shareMissingRecord, error) {
		records := []shareMissingRecord{}
		used := map[string]bool{}
		for _, item := range subset {
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			mod := files[item.guid]
			record := shareMissingRecord{GUID: item.guid, Name: mod.Name, Version: mod.Version, File: mod.File, People: item.names, LocalPath: mod.Path}
			f, err := modOpenIndexed(mod.ModRow)
			if err != nil {
				if writer != nil {
					if len(result.Warnings) < 40 {
						result.Warnings = append(result.Warnings, item.guid+" · 本机文件未找到")
					}
				}
			} else {
				if st, err := f.Stat(); err == nil {
					record.Exists, record.Size = true, st.Size()
				}
				if writer != nil {
					record.Archive = shareUniqueArc(used, "mods/"+filepath.Base(mod.Path))
					err = shareZipFile(writer, record.Archive, shareReader{ctx, f})
					result.Mods++
				}
				f.Close()
				if err != nil {
					return nil, err
				}
			}
			records = append(records, record)
		}
		if writer == nil {
			return records, nil
		}
		data, err := shareJSON(shareMissingPayload(records, people))
		if err != nil {
			return nil, err
		}
		if err = shareZipFile(writer, "按人缺失清单.json", bytes.NewReader(data)); err != nil {
			return nil, err
		}
		var report bytes.Buffer
		report.WriteString("\ufeff")
		rows := csv.NewWriter(&report)
		_ = rows.Write([]string{"GUID", "名称", "版本", "文件名", "缺失人数", "缺失的人", "包内路径"})
		for _, record := range records {
			_ = rows.Write([]string{record.GUID, record.Name, record.Version, record.File, strconv.Itoa(len(record.People)), strings.Join(record.People, "、"), record.Archive})
		}
		rows.Flush()
		if err = rows.Error(); err != nil {
			return nil, err
		}
		if err = shareZipFile(writer, "缺失统计.csv", &report); err != nil {
			return nil, err
		}
		written := 0
		for _, record := range records {
			if record.Archive != "" {
				written++
			}
		}
		readme := fmt.Sprintf("OnionProtocol Mod 补齐包\n选择人员：%s\n清单 Mod：%d 个\n已写入文件：%d 个\n本机文件未找到：%d 个\n\n具体缺失项请查看 缺失统计.csv 或 按人缺失清单.json。\n",
			strings.Join(people, "、"), len(records), written, len(records)-written)
		return records, shareZipFile(writer, "README.txt", strings.NewReader(readme))
	}
	switch options.Mode {
	case "manifest":
		records, e := build(nil, items, people)
		if e != nil {
			return result, e
		}
		result.Mods = len(records)
		err = shareWriteNew(output, func(f *os.File) error {
			return json.NewEncoder(f).Encode(shareMissingPayload(records, people))
		})
	case "person":
		created := 0
		for _, person := range people {
			var subset []shareMissingItem
			for _, item := range items {
				if slices.Contains(item.names, person) {
					subset = append(subset, shareMissingItem{item.guid, []string{person}})
				}
			}
			if len(subset) == 0 {
				continue
			}
			target, e := uniqueModTarget(filepath.Join(output, shareSafeName(person)+"_Mod补齐.zip"))
			if e != nil {
				return result, e
			}
			if e = shareZip(target, func(writer *zip.Writer) error { _, e := build(writer, subset, []string{person}); return e }); e != nil {
				if errors.Is(e, context.Canceled) {
					result.Cancelled = true
					return result, nil
				}
				result.Warnings = append(result.Warnings, filepath.Base(target)+" · "+e.Error())
				continue
			}
			created++
		}
		if created == 0 {
			return result, errors.New("没有生成补齐包")
		}
	default:
		err = shareZip(output, func(writer *zip.Writer) error { _, e := build(writer, items, people); return e })
	}
	return result, err
}
