package desktop

import (
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

const indexVersion = 1

type indexStore struct {
	dir       string
	cacheDir  string
	perFolder bool
}

type browserSettings struct {
	LastFolder string   `json:"lastFolder"`
	Roots      []string `json:"roots,omitempty"`
	Managed    bool     `json:"managed,omitempty"`
}

type indexSnapshot struct {
	Version int                    `json:"version"`
	Root    string                 `json:"root"`
	Files   map[string]indexedFile `json:"files"`
	Folders []string               `json:"folders,omitempty"`
	Scan    *cardScanSummary       `json:"scan,omitempty"`
}

type cardScanSummary struct {
	Completed int64 `json:"completed"`
	ElapsedMS int64 `json:"elapsedMs"`
	Added     int   `json:"added"`
}

func (s indexStore) lastFolder() (string, error) {
	var settings browserSettings
	err := readJSON(filepath.Join(s.dir, "settings.json"), &settings)
	if err == nil && !filepath.IsAbs(settings.LastFolder) {
		err = errors.New("last folder must be an absolute path")
	}
	return settings.LastFolder, err
}

func (s indexStore) remember(root string) error {
	path := filepath.Join(s.dir, "settings.json")
	temp, err := stageJSON(path, browserSettings{LastFolder: root})
	if err != nil {
		return err
	}
	defer os.Remove(temp)
	return os.Rename(temp, path)
}

func (s indexStore) browserCacheDir() string {
	if s.cacheDir != "" {
		return s.cacheDir
	}
	return filepath.Join(s.dir, "cache")
}

func (s indexStore) indexPath(root string) string {
	if s.perFolder {
		canonical, err := filepath.EvalSymlinks(root)
		if err != nil {
			canonical = root
		}
		sum := sha1.Sum([]byte(canonical))
		name := strings.Trim(indexFolderSafe.ReplaceAllString(filepath.Base(canonical), "_"), "._-")
		name = upgradeFirst(name, "folder")
		return filepath.Join(s.browserCacheDir(), "resource_browser_folders", name+"_"+hex.EncodeToString(sum[:8]), "onion-v3-card-index.json")
	}
	return s.profileIndexPath(root)
}

var indexFolderSafe = regexp.MustCompile(`[^0-9A-Za-z._-]+`)

func (s indexStore) profileIndexPath(root string) string {
	sum := sha256.Sum256([]byte(root))
	dir := s.dir
	if s.cacheDir != "" {
		dir = filepath.Join(s.cacheDir, "OnionProtocol.V3")
	}
	return filepath.Join(dir, "indexes", hex.EncodeToString(sum[:])+".json")
}

func (s indexStore) load(root string) (map[string]indexedFile, error) {
	snapshot, err := s.loadBrowserSnapshot(root)
	return snapshot.Files, err
}

func (s indexStore) loadBrowserSnapshot(root string) (indexSnapshot, error) {
	return s.readBrowserSnapshot(root, false)
}

func (s indexStore) readBrowserSnapshot(root string, warm bool) (indexSnapshot, error) {
	if s.perFolder {
		if snapshot, err := s.mergedSnapshot(root); err == nil {
			return snapshot, nil
		}
	}
	path := s.indexPath(root)
	data, err := os.ReadFile(path)
	if s.perFolder && errors.Is(err, fs.ErrNotExist) {
		path = s.profileIndexPath(root)
		data, err = os.ReadFile(path)
	}
	if err != nil {
		return indexSnapshot{}, err
	}
	if snapshot, ok := readBrowserBinary(path, data); ok && snapshot.validate(root) == nil {
		return snapshot, nil
	}
	var snapshot indexSnapshot
	if err := json.Unmarshal(data, &snapshot); err != nil {
		return indexSnapshot{}, err
	}
	if err := snapshot.validate(root); err != nil {
		return indexSnapshot{}, err
	}
	if warm && !s.perFolder && len(snapshot.Files) >= browserBinaryMin {
		// Existing V3 users get the fast path on the next open without
		// having to rescan. Published snapshots are immutable.
		go warmBrowserBinary(path, snapshot, data)
	}
	return snapshot, nil
}

func (snapshot indexSnapshot) validate(root string) error {
	if snapshot.Version != indexVersion || snapshot.Root != root || snapshot.Files == nil {
		return errors.New("incompatible card index")
	}
	for name, file := range snapshot.Files {
		if !fs.ValidPath(name) || strings.ContainsAny(name, `\:`) ||
			!strings.EqualFold(filepath.Ext(name), ".png") || file.Bytes < 0 || file.Modified.IsZero() {
			return errors.New("invalid card index entry")
		}
		if card := file.Card; card != nil && (card.Width <= 0 || card.Height <= 0 || card.PNGBytes <= 0 || card.PNGBytes >= file.Bytes) {
			return errors.New("invalid indexed card preview")
		}
	}
	for _, folder := range snapshot.Folders {
		if !fs.ValidPath(folder) || strings.ContainsAny(folder, `\:`) {
			return errors.New("invalid indexed folder")
		}
	}
	return nil
}

func readJSON(path string, target any) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	return json.Unmarshal(data, target)
}

// The caller owns the staged file and commits it only if the scan is still current.
func stageJSON(path string, value any) (string, error) {
	return stageIndexFile(path, func(temp *os.File) error { return json.NewEncoder(temp).Encode(value) })
}

func stageIndexFile(path string, write func(*os.File) error) (string, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return "", err
	}
	return stageInExistingDir(path, ".pending-*.json", write)
}

func stageInExistingDir(path, pattern string, write func(*os.File) error) (string, error) {
	temp, err := os.CreateTemp(filepath.Dir(path), pattern)
	if err != nil {
		return "", err
	}
	name := temp.Name()
	if err = write(temp); err == nil {
		err = temp.Sync()
	}
	if closeErr := temp.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		_ = os.Remove(name)
		return "", err
	}
	return name, nil
}

func replaceJSON(path string, value any) error {
	staged, err := stageJSON(path, value)
	if err != nil {
		return err
	}
	defer os.Remove(staged)
	return os.Rename(staged, path)
}
