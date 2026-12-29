package desktop

import (
	"bytes"
	"errors"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type ShareQueueCard struct {
	Path string `json:"path"`
	Name string `json:"name"`
	Kind string `json:"kind"`
	Game string `json:"game"`
}

func (a *App) ShareChooseFiles(purpose string) ([]string, error) {
	<-a.ready
	var title string
	var filters []runtime.FileFilter
	switch purpose {
	case "cards":
		title = "选择要加入分享队列的卡片"
		filters = []runtime.FileFilter{{DisplayName: "PNG 卡片", Pattern: "*.png"}}
	case "baseline":
		title = "选择 G大整合 GUID JSON"
		filters = []runtime.FileFilter{{DisplayName: "JSON 文件", Pattern: "*.json"}}
	case "package":
		title = "选择 OnionProtocol 分享包"
		filters = []runtime.FileFilter{{DisplayName: "ZIP 分享包", Pattern: "*.zip"}}
	case "ledger":
		title = "导入 Mod 账本"
		filters = []runtime.FileFilter{{DisplayName: "OnionProtocol 账本", Pattern: "*.opledger"}}
	case "cleanup":
		title = "打开整理清单"
		filters = []runtime.FileFilter{{DisplayName: "整理清单", Pattern: "*.json"}}
	default:
		return nil, errors.New("无法识别的文件选择方式")
	}
	options := runtime.OpenDialogOptions{Title: title, Filters: filters}
	if purpose == "cleanup" && a.repository != nil {
		if dir := a.shareCleanupRecordsRoot(); storageDir(dir) {
			options.DefaultDirectory = dir
		}
	}
	if purpose == "cards" || purpose == "ledger" {
		return a.openMultipleFilesDialog(options)
	}
	path, err := a.openFileDialog(options)
	if err != nil || path == "" {
		return nil, err
	}
	return []string{path}, nil
}

func (a *App) ShareChooseFolder(title string) (string, error) {
	<-a.ready
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: title})
}

func (a *App) ShareOpenFolder(path string) error {
	path = strings.Trim(strings.TrimSpace(path), "\"")
	if path == "" {
		return errors.New("请先选择文件夹")
	}
	absolute, err := filepath.Abs(path)
	if err != nil {
		return err
	}
	info, err := os.Stat(absolute)
	if err != nil || !info.IsDir() {
		return errors.New("文件夹不存在或无法访问")
	}
	system, err := windows.GetWindowsDirectory()
	if err != nil {
		return err
	}
	command := exec.Command(filepath.Join(system, "explorer.exe"), absolute)
	if err := command.Start(); err != nil {
		return err
	}
	return command.Process.Release()
}

func (a *App) ShareFindImportSource(paths []string) (string, error) {
	for _, path := range paths {
		info, err := os.Stat(path)
		if err == nil && (info.IsDir() || info.Mode().IsRegular() && strings.EqualFold(filepath.Ext(path), ".zip")) {
			return filepath.Clean(path), nil
		}
	}
	return "", errors.New("请拖入 ZIP 分享包或分类文件夹")
}

// ShareInspectQueue only reads PNG metadata from paths selected in the UI.
func (a *App) ShareInspectQueue(paths []string) []ShareQueueCard {
	cards := []ShareQueueCard{}
	seen := map[string]bool{}
	inspect := func(root *os.Root, base, relative string, info fs.FileInfo) {
		if !info.Mode().IsRegular() || !strings.EqualFold(filepath.Ext(relative), ".png") {
			return
		}
		path := filepath.Join(base, filepath.FromSlash(relative))
		key := strings.ToLower(path)
		if seen[key] {
			return
		}
		seen[key] = true
		meta, err := inspectCard(root, relative, info)
		if err == nil && meta != nil {
			cards = append(cards, ShareQueueCard{Path: path, Name: filepath.Base(path), Kind: meta.Kind, Game: meta.Game})
		}
	}
	for _, selected := range paths {
		path, err := filepath.Abs(selected)
		if err != nil {
			continue
		}
		info, err := os.Stat(path)
		if err != nil {
			continue
		}
		if !info.IsDir() {
			root, err := os.OpenRoot(filepath.Dir(path))
			if err == nil {
				inspect(root, filepath.Dir(path), filepath.Base(path), info)
				root.Close()
			}
			continue
		}
		root, err := os.OpenRoot(path)
		if err != nil {
			continue
		}
		_ = fs.WalkDir(root.FS(), ".", func(relative string, entry fs.DirEntry, err error) error {
			if err == nil && entry.IsDir() && strings.EqualFold(entry.Name(), ".onion_resource_cache") {
				return fs.SkipDir
			}
			if err == nil && !entry.IsDir() && strings.EqualFold(filepath.Ext(relative), ".png") {
				if stat, err := entry.Info(); err == nil {
					inspect(root, path, relative, stat)
				}
			}
			return nil
		})
		root.Close()
	}
	return cards
}

func (a *App) ShareCardThumbnail(path string) ([]byte, error) {
	root, err := os.OpenRoot(filepath.Dir(path))
	if err != nil {
		return nil, err
	}
	defer root.Close()
	name := filepath.Base(path)
	file, err := root.Open(name)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	meta, err := inspectCard(root, name, info)
	if err != nil {
		return nil, err
	}
	if meta == nil || meta.PNGBytes > maxPreviewSize || int64(meta.Width) > maxImagePixels/int64(meta.Height) {
		return nil, nil
	}
	var preview bytes.Buffer
	if err := encodeThumbnail(&preview, io.NewSectionReader(file, 0, meta.PNGBytes)); err != nil {
		return nil, err
	}
	return preview.Bytes(), nil
}
