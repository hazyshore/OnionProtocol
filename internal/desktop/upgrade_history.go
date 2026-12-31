package desktop

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

var upgradeBatchID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,96}$`)

func upgradeBatchPath(root, id string) (string, error) {
	if !upgradeBatchID.MatchString(id) || !filepath.IsAbs(root) {
		return "", errors.New("批次编号无效")
	}
	return upgradeTarget(root, path.Join(upgradeHistoryDir, id, "batch.json"), true)
}

func loadUpgradeBatch(target UpgradeGame, id string) (UpgradeBatch, error) {
	manifest, err := upgradeBatchPath(target.Root, id)
	if err != nil {
		return UpgradeBatch{}, err
	}
	stat, err := os.Lstat(manifest)
	if err != nil {
		return UpgradeBatch{}, err
	}
	if !stat.Mode().IsRegular() || stat.Size() > 64<<20 {
		return UpgradeBatch{}, errors.New("批次记录文件无效")
	}
	var batch UpgradeBatch
	if err = readJSON(manifest, &batch); err != nil {
		return UpgradeBatch{}, err
	}
	if batch.SourceKey != "" && target.SourceKey != "" && batch.SourceKey != target.SourceKey || batch.ID != id || !strings.EqualFold(batch.Game, target.Game) || !sameModPath(upgradeLongPath(batch.Root), target.Root) {
		return UpgradeBatch{}, errors.New("批次与当前下载目录不符")
	}
	batch.Root, batch.Manifest = target.Root, manifest
	batch.Recoverable = batch.Schema >= 2 && slices.ContainsFunc(batch.Items, upgradeCanResume)
	return batch, nil
}

func upgradeCanResume(item UpgradeBatchItem) bool {
	switch item.Journal {
	case "verified", "backup_planned", "backup_complete", "replace_planned", "extra_move_planned":
		return item.Action == "extra" || item.NewSHA != ""
	}
	return false
}

func (a *App) UpgradeHistory(game string) ([]UpgradeBatch, error) {
	target := a.upgradeSelectedGame(game)
	result := []UpgradeBatch{}
	if (game != "kk" && game != "kks") || !target.Ready {
		return result, nil
	}
	dir, err := upgradeTarget(target.Root, upgradeHistoryDir, true)
	if err != nil {
		return nil, err
	}
	files, err := os.ReadDir(dir)
	if errors.Is(err, os.ErrNotExist) {
		return result, nil
	}
	if err != nil {
		return nil, err
	}
	slices.Reverse(files)
	for _, entry := range files {
		if !entry.IsDir() {
			continue
		}
		if batch, err := loadUpgradeBatch(target, entry.Name()); err == nil {
			result = append(result, batch)
		}
	}
	if a.CanLeaveModRepository() {
		a.upgradePruneStaging(target.Root, result, a.upgradePrefs().RetentionDays)
	}
	for i := range result {
		_, result[i].HasStaging = a.upgradeDisposableStaging(result[i])
	}
	return result, nil
}

func (a *App) UpgradeManageBatch(game, id, action string) (_ UpgradeBatch, logErr error) {
	if (game != "kk" && game != "kks") || !slices.Contains([]string{"restore", "resume", "cleanup"}, action) {
		return UpgradeBatch{}, errors.New("批次操作无效")
	}
	ctx, finish, err := a.beginUpgradeJob("处理升级批次", &logErr)
	if err != nil {
		return UpgradeBatch{}, err
	}
	defer finish()
	target := a.upgradeSelectedGame(game)
	if !target.Ready {
		return UpgradeBatch{}, errors.New("请先配置下载目录")
	}
	batch, err := loadUpgradeBatch(target, id)
	if err != nil {
		return batch, err
	}
	if action == "cleanup" {
		a.stopUpgradeSeedsUnder(filepath.Dir(batch.Manifest))
		return batch, upgradeRemoveBatch(ctx, target.Root, id)
	}
	if !target.repositoryDestination() {
		if err := a.repository.gamesClosed(); err != nil {
			return batch, err
		}
	}
	if action == "resume" && !batch.Recoverable {
		return batch, errors.New("批次没有可继续提交的文件")
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan = nil
	a.upgrade.mu.Unlock()
	if action == "resume" {
		return a.upgradeResume(ctx, target, batch)
	}
	return a.upgradeRestore(ctx, target, batch)
}

func (a *App) upgradeRestore(ctx context.Context, target UpgradeGame, batch UpgradeBatch) (UpgradeBatch, error) {
	var restored, failed int
	batch.Status = "restoring"
	for i := len(batch.Items) - 1; i >= 0; i-- {
		item := &batch.Items[i]
		if err := ctx.Err(); err != nil {
			break
		}
		if item.Journal == "rolled_back" || item.Journal == "staging" || item.Journal == "verified" || item.Journal == "skipped" ||
			item.Status == "restored" || (item.Status == "recycled" && item.Action == "new") {
			continue
		}
		a.repository.report("正在恢复升级备份", len(batch.Items)-i, len(batch.Items), item.Path)
		if err := upgradeRestoreItem(ctx, &batch, item); err != nil {
			item.Status, item.Error = "restore_conflict", err.Error()
			batch.Errors = append(batch.Errors, item.Path+" · "+item.Error)
			failed++
		} else {
			item.Status, item.Journal, item.Error = "restored", "restored", ""
			restored++
		}
		if err := saveUpgradeBatch(&batch); err != nil {
			return batch, err
		}
	}
	batch.Status = "restored"
	if failed > 0 {
		batch.Status = "partial"
	}
	if ctx.Err() != nil {
		batch.Status = "cancelled"
	}
	batch.Recoverable = slices.ContainsFunc(batch.Items, upgradeCanResume)
	batch.Finished = modTimestamp()
	if restored > 0 {
		a.upgradeRefreshChanges(target, &batch)
	}
	return batch, saveUpgradeBatch(&batch)
}

func (a *App) upgradeResume(ctx context.Context, target UpgradeGame, batch UpgradeBatch) (UpgradeBatch, error) {
	groups := map[string][]int{}
	var order []string
	for i, item := range batch.Items {
		if _, ok := groups[item.GUID]; !ok {
			order = append(order, item.GUID)
		}
		groups[item.GUID] = append(groups[item.GUID], i)
	}
	var completed, failed int
	batch.Status = "resuming"
	for _, guid := range order {
		if ctx.Err() != nil {
			break
		}
		indices := groups[guid]
		if slices.ContainsFunc(indices, func(i int) bool { return batch.Items[i].Journal == "staging" }) {
			batch.Errors = append(batch.Errors, guid+" · 下载未完成，请重新检查更新")
			failed++
			continue
		}
		var committed []int
		for i, index := range indices {
			if ctx.Err() != nil {
				break
			}
			item := &batch.Items[index]
			if !upgradeCanResume(*item) {
				continue
			}
			a.repository.report("正在继续提交更新", i, len(indices), item.Path)
			if err := upgradeCommitItem(ctx, &batch, item); err != nil {
				failed++
				item.Error = err.Error()
				batch.Errors = append(batch.Errors, item.Path+" · "+item.Error)
				for _, recent := range slices.Backward(committed) {
					prior := &batch.Items[recent]
					if err := upgradeRestoreItem(context.Background(), &batch, prior); err == nil {
						prior.Status, prior.Journal = "rolled_back", "rolled_back"
					} else {
						prior.Status, prior.Error = "rollback_conflict", err.Error()
					}
				}
				break
			}
			committed = append(committed, index)
			completed++
		}
	}
	batch.Status = "completed"
	if failed > 0 || slices.ContainsFunc(batch.Items, func(i UpgradeBatchItem) bool {
		return i.Status == "failed" || i.Status == "cached"
	}) {
		batch.Status = "partial"
	}
	if ctx.Err() != nil {
		batch.Status = "cancelled"
	}
	batch.Recoverable = slices.ContainsFunc(batch.Items, upgradeCanResume)
	batch.Finished = modTimestamp()
	if completed > 0 {
		a.upgradeRefreshChanges(target, &batch)
	}
	return batch, saveUpgradeBatch(&batch)
}

func upgradeRemoveBatch(ctx context.Context, root, id string) error {
	manifest, err := upgradeBatchPath(root, id)
	if err != nil {
		return err
	}
	dir := filepath.Dir(manifest)
	relative, err := modRelative(root, dir)
	if err != nil {
		return err
	}
	return upgradeRemoveTree(ctx, root, relative, manifest)
}

func upgradeRemoveTree(ctx context.Context, root, relative, manifest string) error {
	dir, err := upgradeTarget(root, filepath.ToSlash(relative), true)
	if err != nil {
		return err
	}
	if _, err := modRelative(root, dir); err != nil {
		return err
	}
	handle, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer handle.Close()
	var entries []string
	err = fs.WalkDir(handle.FS(), filepath.ToSlash(relative), func(p string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("备份目录包含链接")
		}
		entries = append(entries, p)
		return nil
	})
	if err != nil {
		return err
	}
	// Keep the journal until all of its files have been removed.
	for _, entry := range slices.Backward(entries) {
		file := filepath.FromSlash(entry)
		if sameModPath(filepath.Join(root, file), manifest) || sameModPath(filepath.Join(root, file), dir) {
			continue
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := handle.Remove(file); err != nil {
			return err
		}
	}
	if manifest != "" {
		if err := handle.Remove(filepath.Join(relative, "batch.json")); err != nil {
			return err
		}
	}
	return handle.Remove(relative)
}

var upgradeCacheFilename = regexp.MustCompile(`^[a-f0-9]{64}(\.[A-Za-z0-9_-]{1,16})?(\.aria2)?$`)

// Only a terminal journal can release staging. Derive the path from the
// validated batch ID, never from an editable path stored in batch.json.
func (a *App) upgradeDisposableStaging(batch UpgradeBatch) (string, bool) {
	if batch.Recoverable || batch.Finished <= 0 || !upgradeBatchID.MatchString(batch.ID) ||
		!slices.Contains([]string{"completed", "cancelled", "failed", "partial", "restored"}, batch.Status) ||
		a.activeUpgradeSeed(filepath.Dir(batch.Manifest)) {
		return "", false
	}
	rel := path.Join(upgradeHistoryDir, batch.ID, "staging")
	staging, err := upgradeTarget(batch.Root, rel, true)
	if err != nil || batch.Staging != "" && !sameModPath(upgradeLongPath(batch.Staging), staging) {
		return "", false
	}
	st, err := os.Lstat(staging)
	return filepath.FromSlash(rel), err == nil && st.IsDir()
}

// UpgradeClearStaging only accepts the set of batches from the confirmation
// dialog. Never delete rollback backups, batch records or installed files.
func (a *App) UpgradeClearStaging(game string, ids []string) (_ int, logErr error) {
	if (game != "kk" && game != "kks") || len(ids) == 0 {
		return 0, errors.New("请先选择待清理的升级批次")
	}
	ctx, finish, err := a.beginUpgradeJob("清理下载暂存", &logErr)
	if err != nil {
		return 0, err
	}
	defer finish()
	target := a.upgradeSelectedGame(game)
	if !target.Ready {
		return 0, errors.New("请先配置下载目录")
	}
	var count int
	for _, id := range ids {
		if err := ctx.Err(); err != nil {
			return count, err
		}
		batch, err := loadUpgradeBatch(target, id)
		if err != nil {
			return count, err
		}
		rel, ok := a.upgradeDisposableStaging(batch)
		if !ok {
			continue
		}
		a.repository.report("正在清理下载暂存", count, len(ids), id)
		if err := upgradeRemoveTree(ctx, target.Root, rel, ""); err != nil {
			return count, fmt.Errorf("已清理 %d 个批次，%s 清理失败：%w", count, id, err)
		}
		count++
	}
	return count, nil
}

func (a *App) upgradePruneStaging(root string, batches []UpgradeBatch, days int) {
	cutoff := time.Now().Add(-time.Duration(min(3650, max(1, days))) * 24 * time.Hour)
	for _, batch := range batches {
		if time.Unix(int64(batch.Finished), 0).Before(cutoff) {
			if rel, ok := a.upgradeDisposableStaging(batch); ok {
				_ = upgradeRemoveTree(context.Background(), root, rel, "")
			}
		}
	}
	cache, err := upgradeTarget(root, path.Join(upgradeHistoryDir, ".downloads"), true)
	if err != nil {
		return
	}
	buckets, err := os.ReadDir(cache)
	if err != nil {
		return
	}
	for _, bucket := range buckets {
		if !bucket.IsDir() || len(bucket.Name()) != 2 {
			continue
		}
		dir, err := upgradeTarget(root, path.Join(upgradeHistoryDir, ".downloads", bucket.Name()), true)
		if err != nil {
			continue
		}
		files, err := os.ReadDir(dir)
		if err != nil {
			continue
		}
		for _, file := range files {
			if !file.Type().IsRegular() || !upgradeCacheFilename.MatchString(file.Name()) || !strings.HasPrefix(file.Name(), bucket.Name()) {
				continue
			}
			if stat, err := file.Info(); err == nil && stat.ModTime().Before(cutoff) {
				_ = os.Remove(filepath.Join(dir, file.Name()))
			}
		}
		_ = os.Remove(dir)
	}
}

func (a *App) upgradeRefreshIndex(target UpgradeGame, batch *UpgradeBatch) error {
	if !filepath.IsAbs(target.Mods) {
		return nil
	}
	changed := slices.ContainsFunc(batch.Items, func(item UpgradeBatchItem) bool {
		member := strings.TrimSuffix(strings.ToLower(item.Target), ".disabled")
		_, err := modRelative(upgradeLongPath(target.Mods), upgradeLongPath(item.Target))
		return err == nil && isModArchive(member)
	})
	if !changed {
		return nil
	}
	stat, err := os.Stat(target.Mods)
	if err != nil || !stat.IsDir() {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	db, err := a.repository.connection()
	if err != nil {
		return err
	}
	a.repository.report("正在刷新共用 Mod 索引", 0, 0, "")
	source := target.indexSource()
	scan, cache, err := a.repository.scanSource(ctx, db, source, a.repository.report)
	if err != nil {
		return fmt.Errorf("无法扫描游戏 Mods：%w", err)
	}
	return saveModSource(ctx, db, scan, cache)
}
