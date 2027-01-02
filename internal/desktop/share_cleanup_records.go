package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

const shareCleanupManifestName = "onion_cleanup_manifest.json"
const shareCleanupJournalName = "onion_cleanup_move_journal.jsonl"

func (a *App) shareCleanupRecordsRoot() string {
	if a.repository == nil || !filepath.IsAbs(a.repository.profile) {
		return ""
	}
	return filepath.Join(filepath.Dir(a.repository.profile), "cleanup_tasks")
}

func (a *App) shareCleanupRecordsPath(output string) string {
	root := a.shareCleanupRecordsRoot()
	if root == "" {
		return ""
	}
	resolved, err := filepath.EvalSymlinks(output)
	if err != nil {
		resolved = filepath.Clean(output)
	}
	key := sha256.Sum256([]byte(cleanupFold(resolved)))
	name := []rune(shareSafeName(filepath.Base(resolved)))
	if len(name) > 80 {
		name = name[:80]
	}
	return filepath.Join(root, fmt.Sprintf("%s_%x", string(name), key[:12]))
}

func (a *App) shareCleanupManifestPath(path string) string {
	if stat, err := os.Stat(path); err == nil && stat.IsDir() {
		base := a.shareCleanupRecordsPath(path)
		if base == "" {
			return filepath.Join(path, shareCleanupManifestName)
		}
		// New runs have independent journals. Folder restore opens the latest
		// manifest, while a specific manifest can resume any earlier run.
		runs, _ := os.ReadDir(base)
		for i := len(runs) - 1; i >= 0; i-- {
			run := runs[i]
			if !run.IsDir() || !strings.HasPrefix(run.Name(), "run-") {
				continue
			}
			manifest := filepath.Join(base, run.Name(), shareCleanupManifestName)
			if st, err := os.Lstat(manifest); err == nil && st.Mode().IsRegular() {
				return manifest
			}
		}
		records := filepath.Join(base, shareCleanupManifestName)
		if _, err = os.Stat(records); err == nil {
			return records
		}
		return filepath.Join(path, shareCleanupManifestName)
	}
	return path
}

func (a *App) initShareCleanupRecords(p *sharePlan) error {
	p.records = a.shareCleanupRecordsPath(p.Output)
	if p.records == "" {
		return errors.New("无法定位应用数据目录，不能保存整理记录")
	}
	if err := shareSeparated(p.Source, p.records); err != nil {
		return errors.New("程序的整理记录目录位于源目录内")
	}
	if err := shareSeparated(p.Output, p.records); err != nil {
		return errors.New("程序的整理记录目录位于输出目录内")
	}
	if err := os.MkdirAll(p.records, 0o700); err != nil {
		return err
	}
	p.records = filepath.Join(p.records, "run-"+time.Now().UTC().Format("20060102-150405.000000000")+"-"+p.ID)
	return os.Mkdir(p.records, 0o700)
}

func saveShareCleanupReport(p *sharePlan, r ShareResult) (string, error) {
	path := filepath.Join(p.records, "cleanup_report.txt")
	f, err := os.CreateTemp(p.records, ".onion-cleanup-report-*")
	if err != nil {
		return "", err
	}
	defer os.Remove(f.Name())
	_, err = fmt.Fprintf(f, `OnionProtocol Resource Cleanup Report
==========================================
Source: %s
Output: %s
Task records: %s
Copied: %d
Moved: %d
Source garbage recycled: %d
Empty source directories removed: %d
Skipped: %d
Mods processed: %d
  Packed raw Mod directories: %d
  Fixed redundant archive roots: %d
  Standard Mod outputs: %d
Awaiting review: %d
Errors: %d
Ignored files: %d
`, p.Source, p.Output, p.records, r.Copied, r.Moved, r.SourceGarbage, r.EmptyDirectories, r.Skipped, r.Normalized, r.Packed, r.Restructured, r.Standardized, r.Review, r.Errors, r.Ignored)
	if err == nil {
		for _, warning := range append(slices.Clone(p.Warnings), r.Warnings...) {
			_, err = fmt.Fprintln(f, "- "+warning)
			if err != nil {
				break
			}
		}
	}
	if err == nil {
		for _, item := range p.Entries {
			if item.Error != "" {
				_, err = fmt.Fprintf(f, "- %s: %s\n", item.Relative, item.Error)
				if err != nil {
					break
				}
			}
		}
	}
	err = errors.Join(err, f.Close())
	if err != nil {
		return "", err
	}
	return path, os.Rename(f.Name(), path)
}

type cleanupDuplicateKey struct {
	group string
	size  int64
}
type cleanupDuplicate struct {
	path       string
	digest     string
	normalized bool
}
type cleanupDuplicates map[cleanupDuplicateKey][]cleanupDuplicate

func (d cleanupDuplicates) find(ctx context.Context, item *ShareEntry) (string, error) {
	if !item.file.info.Mode().IsRegular() {
		return "", nil
	}
	key := cleanupDuplicateKey{strings.ToLower(item.SourceGroup), item.Bytes}
	candidates := d[key]
	if len(candidates) == 0 {
		return "", nil
	}
	if item.SHA256 == "" {
		f, err := item.file.open()
		if err != nil {
			return "", err
		}
		hash, err := shareFileHash(shareStream(ctx, f, "compare", "", item.Bytes))
		f.Close()
		if err != nil {
			return "", err
		}
		item.SHA256 = fmt.Sprintf("%x", hash)
	}
	for i, candidate := range candidates {
		if candidate.digest == "" {
			target, err := shareSingleFile(candidate.path)
			if err != nil {
				continue
			}
			input, err := target.open()
			if err != nil {
				continue
			}
			hash, err := shareFileHash(shareStream(ctx, input, "compare", filepath.Base(candidate.path), target.info.Size()))
			input.Close()
			if err != nil {
				return "", err
			}
			candidate.digest = fmt.Sprintf("%x", hash)
			candidates[i] = candidate
		}
		if candidate.digest == item.SHA256 {
			if !candidate.normalized || item.normalize {
				return candidate.path, nil
			}
		}
	}
	return "", nil
}

func (d cleanupDuplicates) remember(item *ShareEntry) {
	if item.Target == "" || !item.file.info.Mode().IsRegular() {
		return
	}
	key := cleanupDuplicateKey{strings.ToLower(item.SourceGroup), item.Bytes}
	d[key] = append(d[key], cleanupDuplicate{item.Target, item.SHA256, item.normalize})
}

func rememberCleanupParents(sourceRoot, file string, dirs map[string]bool) {
	for directory := filepath.Dir(file); !sameModPath(directory, sourceRoot); directory = filepath.Dir(directory) {
		relative, err := modRelative(sourceRoot, directory)
		if err != nil {
			break
		}
		dirs[relative] = true
	}
}

func pruneShareMovedDirectories(p *sharePlan, directories map[string]bool, r *ShareResult) {
	if !p.options.Move || len(directories) == 0 {
		return
	}
	handle, err := os.OpenRoot(p.Source)
	if err != nil {
		r.Warnings = append(r.Warnings, err.Error())
		return
	}
	defer handle.Close()
	order := shareZipProjectionKeys(directories)
	slices.SortStableFunc(order, func(a, b string) int { return len(b) - len(a) })
	for _, dir := range order {
		stat, err := handle.Lstat(dir)
		if err != nil || !stat.IsDir() || stat.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			continue
		}
		children, err := fs.ReadDir(handle.FS(), filepath.ToSlash(dir))
		if err != nil {
			continue
		}
		for _, child := range children {
			if child.Type().IsRegular() && cleanupEqual(child.Name(), p.options.GarbageNames) {
				path := filepath.Join(p.Source, dir, child.Name())
				if err := recycleModFile(path); err != nil {
					r.Warnings = append(r.Warnings, fmt.Sprintf("%s：%v", path, err))
				} else {
					r.SourceGarbage++
				}
			}
		}
		if err = handle.Remove(dir); err == nil {
			r.EmptyDirectories++
		}
	}
}
