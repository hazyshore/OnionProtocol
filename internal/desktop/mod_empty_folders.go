package desktop

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"

	"golang.org/x/sys/windows"
)

type ModEmptyFolderPlan struct {
	ID       string   `json:"id"`
	Folders  []string `json:"folders"`
	Warnings []string `json:"warnings"`
}

type modEmptyDirectory struct {
	root *modAuthorFolder
	name string
	info os.FileInfo
}
type modEmptyPreview struct {
	ModEmptyFolderPlan
	entries []modEmptyDirectory
}

// Opening the handle first captures the Windows file ID at preview time.
func modEmptyDirInfo(dir string) (os.FileInfo, error) {
	name, err := windows.UTF16PtrFromString(dir)
	if err != nil {
		return nil, err
	}
	attrs, err := windows.GetFileAttributes(name)
	if err != nil {
		return nil, err
	}
	if attrs&windows.FILE_ATTRIBUTE_DIRECTORY == 0 || attrs&(windows.FILE_ATTRIBUTE_REPARSE_POINT|windows.FILE_ATTRIBUTE_SYSTEM|windows.FILE_ATTRIBUTE_HIDDEN) != 0 {
		return nil, errors.New("非普通文件夹")
	}
	handle, err := os.Open(dir)
	if err != nil {
		return nil, err
	}
	defer handle.Close()
	return handle.Stat()
}

func protectedEmptyFolder(root *modAuthorFolder, dir string, rules ModRules) bool {
	rel, err := filepath.Rel(root.source.Root, dir)
	if err != nil || !filepath.IsLocal(rel) {
		return true
	}
	local, err := filepath.Rel(root.root, dir)
	if err != nil || !filepath.IsLocal(local) {
		return true
	}
	for _, part := range strings.Split(filepath.ToSlash(rel), "/") {
		if part != "." && strings.HasPrefix(part, ".") || authorPackDir(part) || inManagedModFolder(part) {
			return true
		}
	}
	return authorProtection(rules, root.source, rel) != "" || authorProtection(rules, root.source, local) != ""
}

// A directory with only empty descendants can be offered too. Append
// children before parents so a deselected or changed child protects its parent.
func (p *modEmptyPreview) scan(ctx context.Context, root *modAuthorFolder, dir string, rules ModRules) bool {
	if ctx.Err() != nil || protectedEmptyFolder(root, dir, rules) {
		return false
	}
	info, err := modEmptyDirInfo(dir)
	if err != nil {
		return false
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		p.Warnings = append(p.Warnings, dir+" · 无法读取，已跳过")
		return false
	}
	empty := true
	for _, entry := range entries {
		if ctx.Err() != nil {
			return false
		}
		if !entry.IsDir() || entry.Type()&(os.ModeSymlink|os.ModeIrregular) != 0 || !p.scan(ctx, root, filepath.Join(dir, entry.Name()), rules) {
			empty = false
		}
	}
	if !empty || sameModPath(dir, root.root) {
		return false
	}
	if strings.HasPrefix(root.source.Key, "mod_repository") && sameModPath(filepath.Dir(dir), root.source.Root) && (strings.EqualFold(info.Name(), "KK") || strings.EqualFold(info.Name(), "KKS")) {
		return false
	}
	p.Folders = append(p.Folders, dir)
	p.entries = append(p.entries, modEmptyDirectory{root, dir, info})
	return true
}

func (a *App) ModRepositoryPreviewEmptyFolders(folder string, rules ModRules) (_ ModEmptyFolderPlan, logErr error) {
	r := a.repository
	ctx, done, err := r.beginJob("Mod 仓库", "查找空文件夹", &logErr)
	if err != nil {
		return ModEmptyFolderPlan{}, err
	}
	defer done()
	r.mu.Lock()
	r.emptyFolders = nil
	r.mu.Unlock()
	if err = validateModRules(rules); err != nil {
		return ModEmptyFolderPlan{}, err
	}
	rules.Sideloader, rules.Compatibility = true, true
	sources, err := a.ModRepositorySources()
	if err != nil {
		return ModEmptyFolderPlan{}, err
	}
	var roots []string
	if folder != "" {
		roots = []string{folder}
	} else {
		for _, s := range sources {
			if dir := r.configuredPath(s.Key); dir != "" {
				roots = append(roots, dir)
			}
		}
	}
	if len(roots) == 0 {
		return ModEmptyFolderPlan{}, errors.New("请先选择要扫描的文件夹")
	}
	p := &modEmptyPreview{ModEmptyFolderPlan: ModEmptyFolderPlan{ID: shareID(), Folders: []string{}}}
	seen := map[string]bool{}
	for i, dir := range roots {
		scope, e := r.resolveAuthorFolder(dir, sources)
		if e != nil {
			if folder != "" {
				return ModEmptyFolderPlan{}, e
			}
			p.Warnings = append(p.Warnings, dir+" · "+e.Error())
			continue
		}
		key := normalizedModKey(scope.root)
		if insideAuthorPack(scope.root) || inManagedModFolder(scope.root) {
			p.Warnings = append(p.Warnings, scope.root+" · 已保留受保护的目录")
			continue
		}
		if seen[key] {
			continue
		}
		seen[key] = true
		r.report("查找空文件夹", i, len(roots), scope.root)
		p.scan(ctx, scope, scope.root, rules)
		if ctx.Err() != nil {
			return ModEmptyFolderPlan{}, ctx.Err()
		}
	}
	r.mu.Lock()
	r.emptyFolders = p
	r.mu.Unlock()
	return p.ModEmptyFolderPlan, nil
}

func (d modEmptyDirectory) remove() error {
	rel, err := modRelative(d.root.root, d.name)
	if err != nil {
		return err
	}
	dir, err := upgradeTarget(d.root.root, rel, false)
	if err != nil {
		return err
	}
	info, err := modEmptyDirInfo(dir)
	if err != nil || !os.SameFile(info, d.info) {
		return errors.New("目录已变化")
	}
	f, err := os.Open(dir)
	if err != nil {
		return err
	}
	_, err = f.Readdirnames(1)
	f.Close()
	if !errors.Is(err, io.EOF) {
		return errors.New("目录不为空或无法读取")
	}
	ptr, err := windows.UTF16PtrFromString(dir)
	if err != nil {
		return err
	}
	// Directory-only operation: Windows refuses a nonempty directory even
	// if a new file arrived between rechecking the contents and this call.
	return windows.RemoveDirectory(ptr)
}

func (a *App) ModRepositoryRemoveEmptyFolders(id string, ids []int) (_ ModActionResult, logErr error) {
	r := a.repository
	ctx, done, err := r.beginJob("Mod 仓库", "清理空文件夹", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	r.mu.Lock()
	p := r.emptyFolders
	if p != nil && p.ID == id {
		r.emptyFolders = nil
	}
	r.mu.Unlock()
	if p == nil || p.ID != id || len(ids) == 0 {
		return ModActionResult{}, errors.New("请重新预览并选择空文件夹")
	}
	sources, err := a.ModRepositorySources()
	if err != nil {
		return ModActionResult{}, err
	}
	selected := map[int]bool{}
	checked := map[*modAuthorFolder]bool{}
	for _, i := range ids {
		if i < 0 || i >= len(p.entries) || selected[i] {
			return ModActionResult{}, errors.New("空文件夹选择无效")
		}
		selected[i] = true
		root := p.entries[i].root
		if checked[root] {
			continue
		}
		now, e := r.resolveAuthorFolder(root.root, sources)
		if e != nil || !os.SameFile(now.info, root.info) || now.source.Key != root.source.Key || !sameModPath(now.source.Root, root.source.Root) {
			return ModActionResult{}, errors.New("来源目录已变更，请重新预览")
		}
		if root.source.Game != "repository" {
			if e = r.gamesClosed(); e != nil {
				return ModActionResult{}, e
			}
		}
		checked[root] = true
	}
	result := ModActionResult{Warnings: []string{}}
	for i, d := range p.entries {
		if !selected[i] {
			continue
		}
		if ctx.Err() != nil {
			return result, ctx.Err()
		}
		r.report("清理空文件夹", result.Count+len(result.Warnings), len(ids), d.name)
		if e := d.remove(); e != nil {
			result.Warnings = append(result.Warnings, fmt.Sprintf("%s · %v", d.name, e))
			continue
		}
		result.Count++
	}
	return result, nil
}
