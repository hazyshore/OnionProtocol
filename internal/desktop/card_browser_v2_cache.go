package desktop

import (
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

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

func readBrowserMetadata(root *os.Root, name string, info fs.FileInfo, metadata *cardMetadata, legacy v2BrowserEntry) *cardMetadata {
	if legacy.Size > 0 && legacy.Size == info.Size() && legacy.Modified == info.ModTime().UnixNano() && slices.Contains([]string{"character", "coordinate", "scene"}, legacy.Kind) {
		if metadata == nil && legacy.Width > 0 && legacy.Height > 0 {
			if file, err := root.Open(name); err == nil {
				png, pngBytes, extra := scenePNGRange(file, info.Size())
				_ = file.Close()
				if png && extra > 0 {
					metadata = &cardMetadata{Kind: legacy.Kind, Game: legacy.Game, Width: legacy.Width, Height: legacy.Height, PNGBytes: pngBytes}
				}
			}
		}
		if metadata != nil {
			updated := *metadata
			updated.Title, updated.Nickname = legacy.Name, legacy.Nickname
			return &updated
		}
	}
	if metadata != nil && metadata.Kind == "character" && metadata.Title == "" {
		file := shareInputFile{root: root.Name(), rel: name, info: info}
		if title := strings.TrimSpace(shareCharacterDisplayName(file, metadata)); title != "" {
			updated := *metadata
			updated.Title = title
			return &updated
		}
	}
	return metadata
}
