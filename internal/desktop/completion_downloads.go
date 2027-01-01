package desktop

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// Keep the latest batch intact even when a single download exceeds the usual
// history limit. Never persist cloud candidates, signed URLs or access tokens.
const completionDownloadLimit = 2000
const completionDownloadPageSize = 40

type CompletionDownloadRecord struct {
	ID           string   `json:"id"`
	Batch        string   `json:"batch"`
	SavedAt      int64    `json:"savedAt"`
	Path         string   `json:"path"`
	SHA256       string   `json:"sha256,omitempty"`
	Source       string   `json:"source"`
	GUID         string   `json:"guid"`
	Version      string   `json:"version,omitempty"`
	Dependencies []string `json:"dependencies,omitempty"`
}

type CompletionDownloadPage struct {
	Files []CompletionDownloadRecord `json:"files"`
	Total int                        `json:"total"`
}

func completionDownloadRecord(batch string, file completionDownloaded, job completionDownloadJob, report *CompletionReport) CompletionDownloadRecord {
	record := CompletionDownloadRecord{
		ID: shareID(), Batch: batch, SavedAt: time.Now().UnixMilli(), Path: file.path,
		Source: job.dest.Key, GUID: file.manifest.GUID, Version: file.manifest.Version, SHA256: file.manifest.SHA256,
	}
	if job.dest.Game == "card" || job.dest.Game == "custom" {
		record.Source = job.dest.Game
	}
	seen := map[string]bool{record.GUID: true}
	for _, req := range job.requirements {
		name := report.Rows[req.row].dependency()
		if name != "" && !seen[name] {
			seen[name] = true
			record.Dependencies = append(record.Dependencies, name)
		}
	}
	return record
}

// History is only a lookup hint. Always verify the current file before reuse.
func (a *App) completionPreviousDownloads() map[string][]string {
	if a.loadCompletionDownloads() != nil {
		return nil
	}
	paths := make(map[string][]string)
	for _, record := range a.completion.downloads {
		if record.SHA256 == "" {
			continue
		}
		key := completionDownloadKey(filepath.Dir(record.Path), record.SHA256)
		paths[key] = append(paths[key], filepath.Base(record.Path))
	}
	return paths
}

func (a *App) completionDownloadFile() string {
	return filepath.Join(a.repository.profile, "completion-downloads.json")
}

// The caller holds completion.mu. Keep a session copy for locating downloads
// even if the profile becomes read-only.
func (a *App) loadCompletionDownloads() error {
	if a.completion.downloads != nil {
		return nil
	}
	records := []CompletionDownloadRecord{}
	if err := readJSON(a.completionDownloadFile(), &records); err != nil && !errors.Is(err, os.ErrNotExist) {
		return errors.New("无法读取下载记录，请检查软件数据目录")
	}
	a.completion.downloads = records
	return nil
}

func (a *App) saveCompletionDownloads(saved []CompletionDownloadRecord) error {
	err := a.loadCompletionDownloads()
	slices.Reverse(saved)
	old := a.completion.downloads
	keep := min(len(old), max(0, completionDownloadLimit-len(saved)))
	a.completion.downloads = append(saved, old[:keep]...)
	if err != nil {
		return err
	}
	return replaceJSON(a.completionDownloadFile(), a.completion.downloads)
}

func (a *App) CompletionDownloadHistory(query string, latest bool, offset int) (CompletionDownloadPage, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	out := CompletionDownloadPage{Files: []CompletionDownloadRecord{}}
	if err := a.loadCompletionDownloads(); err != nil {
		return out, err
	}
	query = strings.ToLower(strings.TrimSpace(query))
	matches := func(value string) bool { return strings.Contains(strings.ToLower(value), query) }
	for _, record := range a.completion.downloads {
		if latest && record.Batch != a.completion.downloads[0].Batch {
			break
		}
		if query != "" && !matches(record.Path) && !matches(record.GUID) && !slices.ContainsFunc(record.Dependencies, matches) {
			continue
		}
		if out.Total >= offset && len(out.Files) < completionDownloadPageSize {
			out.Files = append(out.Files, record)
		}
		out.Total++
	}
	return out, nil
}

func (a *App) CompletionRevealDownload(id string) error {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	if err := a.loadCompletionDownloads(); err != nil {
		return err
	}
	for _, record := range a.completion.downloads {
		if record.ID != id || id == "" {
			continue
		}
		path := record.Path
		ext := strings.ToLower(filepath.Ext(path))
		if !filepath.IsAbs(path) || (ext != ".zipmod" && ext != ".zip") || !completionFileExists(path) {
			return errors.New("原位置找不到该文件，可能已移动或删除")
		}
		return showModFile(ModRow{Root: filepath.Dir(path), Path: path})
	}
	return errors.New("未找到这条下载记录，请重新打开下载记录")
}
