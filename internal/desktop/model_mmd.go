package desktop

import (
	"crypto/rand"
	"errors"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// WebView receives relative names and a random handle, never a filesystem
// path that can be passed back to the host to open arbitrary files.
type mmdMedia struct {
	Path                 string `json:"path"`
	Size                 int64  `json:"size"`
	root, relative, mime string
	modified             int64
}

type MMDSelection struct {
	Token string     `json:"token"`
	Files []mmdMedia `json:"files"`
}

var mmdTypes = map[string]string{
	".vmd": "application/octet-stream", ".wav": "audio/wav", ".mp3": "audio/mpeg",
	".ogg": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac",
}

func (a *App) ModelChooseMMD(kind string) (MMDSelection, error) {
	m := &a.model
	m.Lock()
	id := m.id
	m.Unlock()
	if id == "" {
		return MMDSelection{}, errors.New("请先载入角色")
	}
	filters := []runtime.FileFilter{{DisplayName: "VMD 动作", Pattern: "*.vmd"}, {DisplayName: "配乐", Pattern: "*.wav;*.mp3;*.ogg;*.m4a;*.aac;*.flac"}}
	var paths []string
	var path string
	var err error
	switch kind {
	case "folder":
		path, err = a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择 MMD 舞蹈文件夹"})
	case "motion":
		paths, err = a.openMultipleFilesDialog(runtime.OpenDialogOptions{Title: "选择 MMD 动作或配乐", Filters: []runtime.FileFilter{{DisplayName: "MMD 文件", Pattern: filters[0].Pattern + ";" + filters[1].Pattern}}})
	case "face", "shots":
		path, err = a.openFileDialog(runtime.OpenDialogOptions{Title: "选择 VMD 文件", Filters: filters[:1]})
	case "music":
		path, err = a.openFileDialog(runtime.OpenDialogOptions{Title: "选择配乐", Filters: filters[1:]})
	default:
		return MMDSelection{}, errors.New("未知的 MMD 文件类型")
	}
	if path != "" {
		paths = []string{path}
	}
	if err != nil || len(paths) == 0 {
		return MMDSelection{}, err
	}
	return a.prepareMMD(id, kind == "folder", paths)
}

func (a *App) prepareMMD(id string, folder bool, paths []string) (MMDSelection, error) {
	var files []mmdMedia
	visited := 0
	for _, path := range paths {
		root := filepath.Dir(path)
		if folder {
			root = path
		}
		err := filepath.WalkDir(path, func(name string, entry fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			visited++
			rel, err := filepath.Rel(root, name)
			if err != nil {
				return err
			}
			if visited > 20000 || strings.Count(rel, string(filepath.Separator)) > 31 {
				return errors.New("文件夹过大，请选择一首舞蹈所在的子文件夹")
			}
			if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
				return nil
			}
			if entry.IsDir() {
				if !folder {
					return filepath.SkipDir
				}
				return nil
			}
			mime := mmdTypes[strings.ToLower(filepath.Ext(name))]
			if mime == "" || !entry.Type().IsRegular() {
				return nil
			}
			if len(files) >= 512 {
				return errors.New("媒体文件过多，请选择单个舞蹈文件夹")
			}
			info, err := entry.Info()
			if err != nil {
				return err
			}
			files = append(files, mmdMedia{Path: filepath.ToSlash(rel), Size: info.Size(), root: root, relative: rel, mime: mime, modified: info.ModTime().UnixNano()})
			return nil
		})
		if err != nil {
			return MMDSelection{}, err
		}
	}
	if len(files) == 0 {
		return MMDSelection{}, errors.New("没有找到 VMD 或音乐文件")
	}
	m := &a.model
	m.Lock()
	defer m.Unlock()
	if id == "" || id != m.id {
		return MMDSelection{}, errors.New("角色已切换，请重新选择 MMD 文件")
	}
	if m.mmd == nil {
		m.mmd = make(map[string][]mmdMedia)
	}
	token := rand.Text()
	m.mmd[token] = files
	return MMDSelection{token, files}, nil
}

func (a *App) ModelReleaseMMD(token string) {
	a.model.Lock()
	defer a.model.Unlock()
	delete(a.model.mmd, token)
}

func (a *App) modelMMDMedia(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	i, err := strconv.Atoi(q.Get("i"))
	a.model.Lock()
	files := a.model.mmd[q.Get("token")]
	a.model.Unlock()
	if err != nil || i < 0 || i >= len(files) {
		http.NotFound(w, r)
		return
	}
	item := files[i]
	limit := int64(256 << 20)
	if strings.EqualFold(filepath.Ext(item.Path), ".vmd") {
		limit = 64 << 20
	}
	if item.Size < 1 || item.Size > limit {
		http.NotFound(w, r)
		return
	}
	f, err := os.OpenInRoot(item.root, item.relative)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() != item.Size || info.ModTime().UnixNano() != item.modified {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", item.mime)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	http.ServeContent(w, r, item.Path, info.ModTime(), f)
}
