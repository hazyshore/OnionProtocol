package desktop

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"slices"
)

type CardBrowserFolderMark struct {
	Path       string `json:"path"`
	Favorite   bool   `json:"favorite,omitempty"`
	TextColor  string `json:"text_color,omitempty"`
	Background string `json:"bg_color,omitempty"`
}

type CardBrowserFolderPreferences struct {
	Marks  map[string]CardBrowserFolderMark `json:"marks"`
	Recent []string                         `json:"recent"`
}

var browserFolderColor = regexp.MustCompile(`^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$`)

func browserFolderMarksPath(store indexStore, root string) string {
	if root != "" && store.perFolder {
		return filepath.Join(filepath.Dir(store.indexPath(root)), "resource_tags.json")
	}
	return filepath.Join(filepath.Dir(store.legacyResourceDatabase()), "resource_tags.json")
}

// Read a legacy file only until the first edit saves a central copy.
// In particular, clearing the final mark must not bring old favorites back.
func browserReadFolderMarks(path string, root string) (map[string]json.RawMessage, map[string]CardBrowserFolderMark, error) {
	payload := map[string]json.RawMessage{}
	err := readJSON(path, &payload)
	if errors.Is(err, os.ErrNotExist) && root != "" {
		legacy := filepath.Join(root, ".onion_resource_cache", "resource_tags.json")
		if st, e := os.Lstat(legacy); e == nil && st.Mode().IsRegular() && !storageLinked(st) && storageDir(filepath.Dir(legacy)) {
			err = readJSON(legacy, &payload)
		}
	}
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return nil, nil, err
	}
	marks := map[string]CardBrowserFolderMark{}
	if raw := payload["folder_marks"]; len(raw) > 0 {
		if err := json.Unmarshal(raw, &marks); err != nil {
			return nil, nil, err
		}
	}
	return payload, marks, nil
}

func browserWriteFolderMarks(path string, payload map[string]json.RawMessage, marks map[string]CardBrowserFolderMark) error {
	raw, err := json.Marshal(marks)
	if err != nil {
		return err
	}
	if payload == nil {
		payload = map[string]json.RawMessage{}
	}
	if _, exists := payload["tags_by_path"]; !exists {
		legacy := map[string]json.RawMessage{}
		for key, value := range payload {
			if filepath.IsAbs(filepath.FromSlash(key)) && len(value) > 0 && value[0] == '[' {
				legacy[key] = value
			}
		}
		tags, err := json.Marshal(legacy)
		if err != nil {
			return err
		}
		payload["tags_by_path"] = tags
	}
	payload["folder_marks"] = raw
	return replaceJSON(path, payload)
}

func browserRecentFile(store indexStore) string {
	return filepath.Join(filepath.Dir(store.legacyResourceDatabase()), "card_manage_recent_folders.json")
}

func browserReadRecent(store indexStore) ([]string, error) {
	var raw json.RawMessage
	if err := readJSON(browserRecentFile(store), &raw); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return []string{}, nil
		}
		return nil, err
	}
	var values struct {
		Folders []string `json:"folders"`
	}
	var err error
	if len(raw) != 0 && raw[0] == '[' {
		err = json.Unmarshal(raw, &values.Folders)
	} else {
		err = json.Unmarshal(raw, &values)
	}
	return values.Folders, err
}

func browserWriteRecent(store indexStore, folders []string) error {
	return replaceJSON(browserRecentFile(store), map[string][]string{"folders": folders})
}

func browserFolderRoot(state ScanStatus, path string) string {
	if len(state.Roots) == 0 {
		return state.Root
	}
	var match string
	for _, root := range state.Roots {
		_, err := modRelative(root, path)
		if (sameModPath(root, path) || err == nil) && len(root) > len(match) {
			match = root
		}
	}
	return match
}

func (a *App) CardBrowserFolders() CardBrowserFolderPreferences {
	a.browserFoldersMu.Lock()
	defer a.browserFoldersMu.Unlock()
	state := a.library.status()
	_, store := a.library.browserCardSnapshot()
	result := CardBrowserFolderPreferences{Marks: map[string]CardBrowserFolderMark{}, Recent: []string{}}
	files := []string{browserFolderMarksPath(store, "")}
	legacy := map[string]string{}
	roots := state.Roots
	if len(roots) == 0 && state.Root != "" {
		roots = []string{state.Root}
	}
	for _, root := range roots {
		path := browserFolderMarksPath(store, root)
		if !slices.Contains(files, path) {
			files = append(files, path)
			legacy[path] = root
		}
	}
	for _, file := range files {
		_, marks, _ := browserReadFolderMarks(file, legacy[file])
		for key, mark := range marks {
			if mark.Path == "" {
				mark.Path = filepath.FromSlash(key)
			}
			if !filepath.IsAbs(mark.Path) {
				continue
			}
			result.Marks[cardBrowserPathKey(mark.Path)] = mark
		}
	}
	paths, _ := browserReadRecent(store)
	for _, path := range paths {
		if filepath.IsAbs(path) {
			if info, err := os.Stat(path); err == nil && info.IsDir() {
				result.Recent = append(result.Recent, path)
			}
		}
	}
	return result
}

func (a *App) RememberCardBrowserFolder(encoded string) error {
	folder, err := a.library.browserDestination(encoded)
	if err != nil {
		return err
	}
	a.browserFoldersMu.Lock()
	defer a.browserFoldersMu.Unlock()
	_, store := a.library.browserCardSnapshot()
	paths, err := browserReadRecent(store)
	if err != nil {
		return err
	}
	if len(paths) > 0 && sameModPath(paths[0], folder) {
		return nil
	}
	paths = slices.DeleteFunc(paths, func(path string) bool { return sameModPath(path, folder) })
	paths = append([]string{folder}, paths...)
	return browserWriteRecent(store, paths[:min(30, len(paths))])
}

func (a *App) SetCardBrowserFolderMark(encoded, action, value string) error {
	if !slices.Contains([]string{"favorite", "unfavorite", "background", "clear"}, action) ||
		(action == "favorite" || action == "background") && !browserFolderColor.MatchString(value) {
		return errors.New("文件夹标记无效")
	}
	folder, err := a.library.browserDestination(encoded)
	if err != nil {
		return err
	}
	a.browserFoldersMu.Lock()
	defer a.browserFoldersMu.Unlock()
	root := browserFolderRoot(a.library.status(), folder)
	_, store := a.library.browserCardSnapshot()
	key := cardBrowserPathKey(folder)
	file := browserFolderMarksPath(store, root)
	global := browserFolderMarksPath(store, "")
	// V2 stores marks either in the opened root's cache or in its global metadata.
	for _, path := range []string{file, global} {
		if path == global {
			root = ""
		}
		payload, marks, err := browserReadFolderMarks(path, root)
		if err != nil {
			return err
		}
		if _, exists := marks[key]; path == global && global != file && !exists {
			break
		}
		if marks == nil {
			marks = map[string]CardBrowserFolderMark{}
		}
		mark := marks[key]
		mark.Path = folder
		switch action {
		case "favorite":
			mark.Favorite, mark.TextColor = true, value
		case "unfavorite":
			mark.Favorite, mark.TextColor = false, ""
		case "background":
			mark.Background = value
		case "clear":
			mark.TextColor, mark.Background = "", ""
		}
		if !mark.Favorite && mark.TextColor == "" && mark.Background == "" {
			delete(marks, key)
		} else {
			marks[key] = mark
		}
		if err := browserWriteFolderMarks(path, payload, marks); err != nil {
			return err
		}
		if file == global {
			break
		}
	}
	a.library.mu.Lock()
	a.library.state.Revision++
	a.library.mu.Unlock()
	return nil
}

func (a *App) updateBrowserFolderPreferences(source, target string) error {
	a.browserFoldersMu.Lock()
	defer a.browserFoldersMu.Unlock()
	state := a.library.status()
	_, store := a.library.browserCardSnapshot()
	sourceRoot, targetRoot := browserFolderRoot(state, source), browserFolderRoot(state, target)
	original := browserFolderMarksPath(store, sourceRoot)
	destination := browserFolderMarksPath(store, targetRoot)
	global := browserFolderMarksPath(store, "")
	rebase := func(path string) (string, bool) {
		if sameModPath(source, path) {
			return target, true
		}
		rel, err := modRelative(source, path)
		if err != nil {
			return path, false
		}
		if target == "" {
			return "", true
		}
		return filepath.Join(target, rel), true
	}
	files := []string{original}
	if global != original {
		files = append(files, global)
	}
	for _, file := range files {
		if file == global {
			sourceRoot = ""
		}
		payload, marks, err := browserReadFolderMarks(file, sourceRoot)
		if err != nil {
			return err
		}
		moved := map[string]CardBrowserFolderMark{}
		changed := false
		for key, mark := range marks {
			replacement, match := rebase(upgradeFirst(mark.Path, filepath.FromSlash(key)))
			if !match {
				continue
			}
			changed = true
			delete(marks, key)
			if replacement != "" {
				mark.Path = replacement
				moved[cardBrowserPathKey(replacement)] = mark
			}
		}
		if !changed {
			continue
		}
		if file == original && destination != original && len(moved) != 0 {
			next, dest, err := browserReadFolderMarks(destination, targetRoot)
			if err != nil {
				return err
			}
			for key, mark := range dest {
				if _, exists := moved[key]; !exists {
					moved[key] = mark
				}
			}
			if err := browserWriteFolderMarks(destination, next, moved); err != nil {
				return err
			}
		} else {
			for key, mark := range moved {
				marks[key] = mark
			}
		}
		if err := browserWriteFolderMarks(file, payload, marks); err != nil {
			return err
		}
	}
	recent, err := browserReadRecent(store)
	if err != nil {
		return err
	}
	next := make([]string, 0, len(recent))
	changed := false
	for _, path := range recent {
		replacement, match := rebase(path)
		changed = changed || match
		if replacement != "" && browserRootIndex(next, replacement) < 0 {
			next = append(next, replacement)
		}
	}
	if changed {
		return browserWriteRecent(store, next)
	}
	return nil
}
