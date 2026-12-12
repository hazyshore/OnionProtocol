package desktop

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type ArchiveQueueEntry struct {
	Path      string `json:"path"`
	Name      string `json:"name"`
	Directory bool   `json:"directory"`
	Relative  string `json:"relative,omitempty"`
	Size      *int64 `json:"size,omitempty"`
}

func archiveModeValid(mode string) bool { return mode == "unpack" || mode == "pack" }

func (a *App) ArchivePreviewEntries(mode string, paths []string) ([]ArchiveQueueEntry, error) {
	return archivePreviewEntries(mode, paths)
}

func archivePreviewEntries(mode string, paths []string) ([]ArchiveQueueEntry, error) {
	if !archiveModeValid(mode) {
		return nil, errors.New("未知的队列")
	}
	items := make([]ArchiveQueueEntry, 0, len(paths))
	seen := map[string]bool{}
	appendEntry := func(path, relative string, dir bool, info fs.FileInfo) {
		key := normalizedModKey(path)
		if !seen[key] {
			seen[key] = true
			item := ArchiveQueueEntry{Path: path, Name: filepath.Base(path), Directory: dir, Relative: relative}
			if !dir && info != nil {
				size := info.Size()
				item.Size = &size
			}
			items = append(items, item)
		}
	}
	for _, path := range paths {
		resolved, err := sharePath(path)
		if err != nil {
			continue
		}
		info, err := os.Stat(resolved)
		if err != nil || mode == "pack" && !info.IsDir() || !info.IsDir() && !info.Mode().IsRegular() {
			continue
		}
		if mode != "unpack" || !info.IsDir() {
			appendEntry(resolved, "", info.IsDir(), info)
			continue
		}
		err = filepath.WalkDir(resolved, func(path string, entry fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if entry.Type().IsRegular() && (archiveFileCandidate(entry.Name()) || filepath.Ext(entry.Name()) == "" && archiveSignature(path)) && !archiveProtectedInput(path) {
				relative, err := filepath.Rel(resolved, filepath.Dir(path))
				if err != nil {
					return err
				}
				info, _ := entry.Info()
				appendEntry(path, relative, false, info)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	return items, nil
}

func (a *App) ArchiveChooseEntries(mode string, folder bool) ([]ArchiveQueueEntry, error) {
	if !archiveModeValid(mode) || mode == "pack" && !folder {
		return nil, errors.New("请选择适合当前队列的项目")
	}
	<-a.ready
	if folder {
		title := "选择待解包文件夹"
		if mode == "pack" {
			title = "选择待打包文件夹"
		}
		path, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: title})
		if err != nil || path == "" {
			return nil, err
		}
		return archivePreviewEntries(mode, []string{path})
	}
	paths, err := a.openMultipleFilesDialog(runtime.OpenDialogOptions{Title: "选择待解包文件",
		Filters: []runtime.FileFilter{
			{DisplayName: "压缩包和媒体文件", Pattern: "*.zip;*.rar;*.7z;*.001;*.jpg;*.jpeg;*.png;*.gif;*.bmp;*.mp4;*.mp3;*.wav;*.avi"},
			{DisplayName: "所有文件", Pattern: "*.*"},
		}})
	if err != nil {
		return nil, err
	}
	return archivePreviewEntries(mode, paths)
}
