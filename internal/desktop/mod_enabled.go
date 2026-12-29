package desktop

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// Use the same transition for the confirmation preview and the actual rename.
// Legacy .zipmodzip files are enabled as standard .zipmod packages.
func modToggleFile(row ModRow) string {
	for _, part := range strings.Split(filepath.ToSlash(row.Relative), "/") {
		if strings.EqualFold(part, unusedArchiveFolder) || strings.EqualFold(part, duplicateArchiveFolder) || strings.EqualFold(part, "OnionProtocol_Backups") {
			return ""
		}
	}
	ext := filepath.Ext(row.File)
	next := map[string]string{
		".zipmod": ".zi_mod", ".zi_mod": ".zipmod", ".zipmodzip": ".zipmod",
		".zip": ".zi_", ".zi_": ".zip",
	}[strings.ToLower(ext)]
	if next == "" || row.Enabled == (next == ".zipmod" || next == ".zip") {
		return ""
	}
	return strings.TrimSuffix(row.File, ext) + next
}

func (a *App) ModRepositorySetEnabled(id, expectedPath string, enabled bool) (_ string, logErr error) {
	action := "禁用 Mod"
	if enabled {
		action = "启用 Mod"
	}
	r := a.repository
	ctx, done, err := r.beginJob("Mod 仓库", action, &logErr)
	if err != nil {
		return "", err
	}
	defer done()
	row, err := r.find(ctx, id)
	if err != nil || row.Path != expectedPath || row.Enabled == enabled || filepath.Base(row.Path) != row.File {
		return "", errors.New("文件或启用状态已变化，请刷新列表后重试")
	}
	name := modToggleFile(row)
	if name == "" {
		return "", errors.New("归档文件或未识别的文件后缀无法切换状态")
	}
	db, err := r.connection()
	if err != nil {
		return "", err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return "", err
	}
	index := slices.IndexFunc(sources, func(s ModSource) bool {
		return s.Key == row.SourceKey && sameModPath(s.Root, row.Root)
	})
	rel, err := modRelative(row.Root, row.Path)
	if err != nil || index < 0 || !sameModPath(rel, row.Relative) {
		return "", errors.New("Mod 来源已变化，请重新建立全局索引")
	}
	source := sources[index]
	if source.Key == "kk_mods" || source.Key == "kks_mods" {
		if err := r.gamesClosed(); err != nil {
			return "", err
		}
	}
	root, err := filepath.EvalSymlinks(row.Root)
	if err != nil {
		return "", err
	}
	resolved, err := filepath.EvalSymlinks(row.Path)
	if err != nil || !sameModPath(resolved, filepath.Join(root, rel)) {
		return "", errors.New("原文件已移动或路径经过链接，请检查文件位置并重新建立全局索引")
	}
	file, err := modOpenIndexed(row)
	if err != nil {
		return "", err
	}
	stat, err := file.Stat()
	if err != nil || !stat.Mode().IsRegular() || stat.Size() != row.Size {
		file.Close()
		return "", errors.New("文件已变化，请重新建立全局索引")
	}
	manifest, err := inspectMod(file, stat.Size())
	file.Close()
	if err != nil || !strings.EqualFold(manifest.GUID, row.Primary) {
		return "", errors.New("文件与索引中的 Mod 不匹配，请重新建立全局索引")
	}
	if err := ctx.Err(); err != nil {
		return "", err
	}
	target := filepath.Join(filepath.Dir(row.Path), name)
	if err := moveModNoReplace(row.Path, target); err != nil {
		if errors.Is(err, os.ErrExist) {
			return "", fmt.Errorf("已存在同名文件 %s，未覆盖任何文件", name)
		}
		return "", fmt.Errorf("无法修改文件后缀：%w", err)
	}
	// Reconcile aliases, duplicate winners and compatibility data in one
	// transaction. Revert the rename if scanning or committing fails.
	r.report("正在更新 Mod 索引", 0, 0, name)
	changed := map[string]bool{rel: true, filepath.Join(filepath.Dir(rel), name): true}
	notice, err := r.refreshModSource(ctx, db, source, changed, true)
	if err != nil {
		if undo := moveModNoReplace(target, row.Path); undo != nil {
			return "", fmt.Errorf("索引更新失败，无法恢复原文件名，请检查 %s：%w", target, undo)
		}
		return "", fmt.Errorf("已恢复原文件名，索引更新失败：%w", err)
	}
	if notice.scan != nil {
		a.model.refreshPreviewMods(*notice.scan)
	}
	return source.Game, nil
}
