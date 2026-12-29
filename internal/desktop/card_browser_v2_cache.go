package desktop

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// Old V3 snapshots are still useful immediately. Upgrade only the requested
// roots, in the existing background scan queue, the first time gender is used.
func (l *library) ensureBrowserGenderLocked(folder string) bool {
	root, _, scoped := strings.Cut(folder, "|")
	pending := false
	check := func(name string, c *catalog) {
		if c == nil || !c.needsGender || name == "" || scoped && !sameModPath(root, name) {
			return
		}
		if l.state.Canceled || l.state.Error != "" && sameModPath(l.state.Root, name) {
			return
		}
		pending = true
		if l.refreshRoots[name] || l.state.Running && sameModPath(l.state.Root, name) {
			return
		}
		l.queueBrowserRefreshLocked(name)
	}
	if l.managed {
		for _, name := range l.roots {
			check(name, l.rootCatalogs[name])
		}
	} else {
		check(l.state.Root, l.current)
	}
	return pending
}

type v2BrowserEntry struct {
	Size, Modified             int64
	Kind, Game, Name, Nickname string
	Width, Height              int
}

func readV2BrowserEntries(database, root string) map[string]v2BrowserEntry {
	result := map[string]v2BrowserEntry{}
	db, err := openBrowserTagDatabase(database, true)
	if err != nil {
		return result
	}
	defer db.Close()
	rows, err := db.Query(`SELECT rel_path,file_size,mtime_ns,file_type,game,name,nickname,width,height
		FROM resource_index_entries WHERE root_key=?`, cardBrowserPathKey(root))
	if err != nil {
		return result
	}
	defer rows.Close()
	for rows.Next() {
		var path string
		var value v2BrowserEntry
		if rows.Scan(&path, &value.Size, &value.Modified, &value.Kind, &value.Game, &value.Name, &value.Nickname, &value.Width, &value.Height) == nil {
			path = filepath.ToSlash(path)
			if fs.ValidPath(path) {
				result[path] = value
			}
		}
	}
	return result
}

func (v v2BrowserEntry) matches(info fs.FileInfo) bool {
	return v.Size > 0 && v.Size == info.Size() && v.Modified == info.ModTime().UnixNano() &&
		slices.Contains([]string{"character", "coordinate", "scene"}, v.Kind)
}

func readBrowserMetadata(root *os.Root, name string, info fs.FileInfo, cached *cardMetadata, reused bool, legacy v2BrowserEntry) (*cardMetadata, error) {
	hasLegacy := legacy.matches(info)
	backfill := reused && cached != nil && cached.Kind == "character" && cached.Gender == ""
	if reused && !backfill {
		// Published entries are immutable. Merge updated V2 names on a copy,
		// and don't reopen unchanged characters whose name was already empty.
		if !hasLegacy {
			return cached, nil
		}
		if cached != nil {
			updated := *cached
			updated.Title, updated.Nickname = legacy.Name, legacy.Nickname
			return &updated, nil
		}
		if legacy.Width <= 0 || legacy.Height <= 0 {
			return nil, nil
		}
	}
	file, err := root.Open(name)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	// The file may have changed since the directory was enumerated, e.g.
	// while priority was given to another part of the library.
	current, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if !current.Mode().IsRegular() || current.Size() != info.Size() || !current.ModTime().Equal(info.ModTime()) {
		return nil, errors.New("卡片在扫描期间已更改")
	}
	var meta *cardMetadata
	if backfill {
		updated := *cached
		meta = &updated
	} else if !reused {
		meta, err = inspectOpenCard(file, info.Size(), cardProbeBytes)
		if err != nil {
			return nil, err
		}
	}
	if hasLegacy {
		if meta == nil && legacy.Width > 0 && legacy.Height > 0 {
			if png, pngBytes, extra := scenePNGRange(file, info.Size()); png && extra > 0 {
				meta = &cardMetadata{Kind: legacy.Kind, Game: legacy.Game, Width: legacy.Width, Height: legacy.Height, PNGBytes: pngBytes}
			}
		}
		if meta != nil {
			meta.Title, meta.Nickname = legacy.Name, legacy.Nickname
		}
	}
	if meta != nil && meta.Kind == "character" {
		title, gender := characterNameAndGender(io.NewSectionReader(file, meta.PNGBytes, info.Size()-meta.PNGBytes))
		meta.Gender = gender
		if !hasLegacy && !backfill {
			meta.Title = title
		}
	}
	return meta, nil
}
