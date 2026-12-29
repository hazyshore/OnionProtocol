package desktop

import (
	"context"
	"errors"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

func (a *App) ModRepositoryBrowse(query string, showDefault bool) (ModPreview, error) {
	return a.repository.preview(context.Background(), query, showDefault)
}

func (a *App) ModRepositoryBrowsePage(query ModBrowseQuery) (ModBrowsePage, error) {
	return a.repository.browsePage(context.Background(), query)
}

func (a *App) ModRepositorySources() ([]ModSource, error) {
	db, err := a.repository.connection()
	if err != nil {
		return nil, err
	}
	return a.repository.sources(context.Background(), db)
}

func (a *App) ModRepositoryChooseSource(key string) (string, error) {
	<-a.ready
	if !slices.Contains([]string{"kk_mods", "kks_mods", "mod_repository", "mod_repository_2"}, key) {
		return "", errors.New("来源无效")
	}
	path, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择 Mod 来源目录"})
	if err != nil || path == "" {
		return path, err
	}
	if err := a.repository.setConfiguredPath(key, path); err != nil {
		return "", err
	}
	return path, nil
}

func (r *modRepository) setConfiguredPath(key, path string) error {
	return r.setConfiguredPaths(map[string]string{key: path})
}

func (r *modRepository) setConfiguredPaths(paths map[string]string) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.job != nil {
		return errors.New("请等待仓库操作结束")
	}
	old := maps.Clone(r.prefs.Paths)
	maps.Copy(r.prefs.Paths, paths)
	if err := r.savePreferences(); err != nil {
		r.prefs.Paths = old
		return err
	}
	for id := range r.plans {
		delete(r.plans, id)
	}
	for key, path := range paths {
		r.logs.add("软件设置", "已更新目录 %s · %s", key, path)
	}
	r.reloadModWatchLocked()
	return nil
}

func (a *App) ModRepositorySetThumbnails(show bool) error {
	r := a.repository
	r.mu.Lock()
	defer r.mu.Unlock()
	prior := r.prefs.Thumbnails
	r.prefs.Thumbnails = &show
	if err := r.savePreferences(); err != nil {
		r.prefs.Thumbnails = prior
		return err
	}
	return nil
}

func (a *App) ModRepositoryReveal(id string) error {
	return a.repository.reveal(context.Background(), id)
}

func (a *App) ModRepositoryRevealFromSource(key, path string) error {
	sources, err := a.ModRepositorySources()
	if err != nil {
		return err
	}
	for _, source := range sources {
		if source.Key == key {
			return showModFile(ModRow{Root: source.Root, Path: path})
		}
	}
	return errors.New("来源无效")
}

func (a *App) ModRepositoryProgress() ModProgress {
	a.repository.mu.Lock()
	defer a.repository.mu.Unlock()
	return a.repository.progress
}

func (a *App) ModRepositoryCancel() {
	a.repository.mu.Lock()
	defer a.repository.mu.Unlock()
	if a.repository.job != nil {
		a.repository.job()
	}
}

func (a *App) CanLeaveModRepository() bool {
	a.repository.mu.Lock()
	defer a.repository.mu.Unlock()
	return a.repository.job == nil || a.repository.autoIndex
}

func (a *App) ModRepositoryBuild() (_ int, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "建立全局索引", &logErr)
	if err != nil {
		return 0, err
	}
	defer done()
	count, err := a.repository.build(ctx)
	if err == nil {
		a.logs.add("Mod 仓库", "全局索引已更新，包含 %d 个 Mod", count)
	}
	return count, err
}

func (a *App) ModRepositoryReview() (ModReview, error) {
	return a.repository.review(context.Background())
}

func (a *App) ModRepositoryReviewSummary() ([]ModCompatibility, error) {
	return a.repository.reviewSummary(context.Background())
}

func (a *App) ModRepositoryDigest(files []ModDuplicateFile) (_ []string, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "比较文件指纹", &logErr)
	if err != nil {
		return nil, err
	}
	defer done()
	sources, err := a.ModRepositorySources()
	if err != nil {
		return nil, err
	}
	if len(files) > 40 {
		return nil, errors.New("请减少对比文件数量")
	}
	results := make([]string, len(files))
	for i, file := range files {
		for _, source := range sources {
			if source.Key != file.Source {
				continue
			}
			a.repository.report("正在比较 Mod 文件", i+1, len(files), filepath.Base(file.Path))
			if hash, err := modDigest(ctx, file.Path, source.Root); err == nil {
				results[i] = hash
			} else {
				results[i] = err.Error()
			}
			break
		}
	}
	return results, ctx.Err()
}

func (a *App) ModRepositoryClear() (_ int, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "清理索引", &logErr)
	if err != nil {
		return 0, err
	}
	defer done()
	return a.repository.clearIndex(ctx)
}

func (a *App) ModRepositoryExport() (_ ModActionResult, logErr error) {
	<-a.ready
	var result ModActionResult
	source, err := a.openFileDialog(runtime.OpenDialogOptions{Title: "选择缺失 Mod 清单", Filters: []runtime.FileFilter{{DisplayName: "JSON 清单", Pattern: "*.json"}}})
	if err != nil || source == "" {
		return result, err
	}
	target, err := a.saveFileDialog(runtime.SaveDialogOptions{Title: "保存 Mod 压缩包", DefaultDirectory: filepath.Dir(source), DefaultFilename: strings.TrimSuffix(filepath.Base(source), filepath.Ext(source)) + "_mods.zip", Filters: []runtime.FileFilter{{DisplayName: "ZIP 压缩包", Pattern: "*.zip"}}})
	if err != nil || target == "" {
		return result, err
	}
	if !strings.EqualFold(filepath.Ext(target), ".zip") {
		target = strings.TrimSuffix(target, filepath.Ext(target)) + ".zip"
	}
	ctx, done, err := a.repository.beginJob("Mod 仓库", "导出 Mod 压缩包", &logErr)
	if err != nil {
		return result, err
	}
	defer done()
	return a.repository.exportList(ctx, source, target)
}

func (a *App) ModRepositoryChooseFolder() (string, error) {
	<-a.ready
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择文件夹"})
}

func (a *App) ModRepositoryRules(kind string) ModRules { return a.repository.ruleSettings(kind) }

func (a *App) ModRepositoryImportArchiveRules(current []ModRule) ([]ModRule, error) {
	sources, err := a.ModRepositorySources()
	if err != nil {
		return nil, err
	}
	return a.repository.importArchiveRules(current, sources), nil
}

func (a *App) ModRepositoryPlan(kind string, rules ModRules, extra []ModCardRoot) (_ ModPlan, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "生成 Mod 整理预览", &logErr)
	if err != nil {
		return ModPlan{}, err
	}
	defer done()
	if kind != "author" && kind != "unused" {
		return ModPlan{}, errors.New("操作类型无效")
	}
	if kind == "unused" && slices.ContainsFunc(rules.CardTypes, func(kind string) bool { return !slices.Contains(modCardTypes, kind) }) {
		return ModPlan{}, errors.New("卡片类型无效")
	}
	for _, source := range extra {
		if stat, err := os.Stat(source.Path); err != nil || !stat.IsDir() {
			return ModPlan{}, errors.New("附加卡片目录不可用")
		}
	}
	if err := a.repository.saveRules(kind, rules); err != nil {
		return ModPlan{}, err
	}
	if kind == "author" {
		return a.repository.makeAuthorPlan(ctx, rules)
	}
	return a.repository.makeUnusedPlan(ctx, rules, extra)
}

func (a *App) ModRepositoryApply(plan string, selected []int) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "应用 Mod 整理计划", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	return a.repository.applyPlan(ctx, plan, selected)
}

func (a *App) ModRepositoryHistory() ([]ModArchiveBatch, error) {
	return a.repository.archiveHistory(context.Background())
}

func (a *App) ModRepositoryRestore(batch string) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "恢复归档", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	return a.repository.restoreArchive(ctx, batch)
}

func (a *App) ModRepositoryFingerprints(files []ModDuplicateFile) (_ []ModFingerprint, logErr error) {
	return a.modFingerprintsFor(files, a.repository.setDeepSession)
}

func (a *App) modFingerprintsFor(files []ModDuplicateFile, setSession func(*modDeepSession)) (_ []ModFingerprint, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "计算 Mod 指纹", &logErr)
	if err != nil {
		return nil, err
	}
	defer done()
	return a.repository.fingerprintsFor(ctx, files, setSession)
}

func (a *App) ModRepositoryArchiveDuplicate(guid, path string) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "归档重复 Mod", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	return a.repository.archiveDuplicate(ctx, guid, path)
}

func (a *App) ModRepositoryDuplicateHistory() ([]ModArchiveBatch, error) {
	return a.repository.historyFor(context.Background(), duplicateArchiveFolder)
}

func (a *App) ModRepositoryRestoreDuplicate(batch string) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "恢复重复项归档", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	return a.repository.restoreHistory(ctx, batch, duplicateArchiveFolder)
}
