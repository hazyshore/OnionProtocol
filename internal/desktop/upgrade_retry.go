package desktop

import (
	"context"
	"errors"
	"io"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

type upgradeRetry struct {
	plan UpgradePlan
}

func upgradeCachedPath(root, batchID, target string) (string, error) {
	if !upgradeBatchID.MatchString(batchID) {
		return "", errors.New("无效的下载缓存批次")
	}
	rel, err := modRelative(root, target)
	if err != nil {
		return "", err
	}
	// Never open a path supplied by a saved batch. Reconstruct the location
	// from the current, validated game target.
	return upgradeTarget(root, path.Join(upgradeHistoryDir, batchID, "staging", filepath.ToSlash(rel)), true)
}

func (item *UpgradeItem) attachCache(batch *UpgradeBatch, prior UpgradeBatchItem) {
	if !item.Safe || item.Action == "extra" || prior.Status != "cached" || len(prior.NewSHA) != 64 ||
		item.RemoteSize >= 0 && item.RemoteSize != prior.NewSize ||
		item.remote.SHA != "" && item.remote.SHA != prior.NewSHA {
		return
	}
	file, err := upgradeCachedPath(batch.Root, batch.ID, item.Target)
	if err != nil {
		return
	}
	st, err := os.Lstat(file)
	if err != nil || !st.Mode().IsRegular() || st.Size() != prior.NewSize {
		return
	}
	item.Cached, item.cacheBatch, item.cacheSHA = true, batch.ID, prior.NewSHA
}

func (item UpgradeItem) hasRemoteChecksum() bool {
	return item.remote.SHA != "" || item.remote.CRC != 0 || item.remote.contentCRC != 0
}

// Size-only ZipMods can be reused after changing nodes only within the
// exact same mirror catalog. Never use size alone across catalog revisions.
func (plan *UpgradePlan) findCached(ctx context.Context, target UpgradeGame) {
	type key struct{ guid, target string }
	wanted := map[key]*UpgradeItem{}
	for _, task := range plan.Tasks {
		for i := range task.Items {
			item := &task.Items[i]
			if item.Safe && item.Action != "extra" && (item.hasRemoteChecksum() ||
				plan.catalogSHA != "" && strings.EqualFold(filepath.Ext(item.Path), ".zipmod")) {
				wanted[key{task.ID, normalizedModKey(item.Target)}] = item
			}
		}
	}
	if len(wanted) == 0 {
		return
	}
	dir, err := upgradeTarget(target.Root, upgradeHistoryDir, true)
	if err != nil {
		return
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	cutoff := time.Now().AddDate(0, 0, -min(3650, max(1, plan.prefs.RetentionDays))).Unix()
	for _, entry := range slices.Backward(entries) {
		if ctx.Err() != nil || len(wanted) == 0 {
			return
		}
		if !entry.IsDir() || !upgradeBatchID.MatchString(entry.Name()) {
			continue
		}
		if st, err := entry.Info(); err != nil || st.ModTime().Unix() < cutoff {
			continue
		}
		batch, err := loadUpgradeBatch(target, entry.Name())
		if err != nil || int64(batch.Finished) < cutoff {
			continue
		}
		for _, prior := range batch.Items {
			if prior.Status != "cached" {
				continue
			}
			k := key{prior.GUID, normalizedModKey(prior.Target)}
			if item := wanted[k]; item != nil && (item.hasRemoteChecksum() || plan.catalogSHA == batch.CatalogSHA) {
				item.attachCache(&batch, prior)
				if item.Cached {
					delete(wanted, k)
				}
			}
		}
	}
}

func (a *App) upgradeReuse(ctx context.Context, batch *UpgradeBatch, entry *UpgradeBatchItem, item UpgradeItem, transfer *upgradeTransfer) bool {
	if item.cacheSHA == "" || item.Action == "extra" || item.RemoteSize > upgradeMaxFile || item.remote.SHA != "" && item.remote.SHA != item.cacheSHA {
		return false
	}
	source, err := upgradeCachedPath(batch.Root, item.cacheBatch, item.Target)
	if err != nil {
		return false
	}
	if _, err = upgradeBatchAsset(batch, entry.Staged); err != nil {
		return false
	}
	if err = safeModDir(batch.Root, filepath.Dir(filepath.Join(upgradeHistoryDir, batch.ID, "staging", entry.GameRel))); err != nil {
		return false
	}
	a.repository.report("正在复核已下载文件", 0, 0, item.Path)
	item.remote.SHA = item.cacheSHA
	file, err := os.Open(source)
	if err != nil {
		return false
	}
	sha, size, err := a.upgradeVerifyPayload(ctx, file, item, transfer, file, io.Discard)
	if closeErr := file.Close(); err != nil || closeErr != nil || ctx.Err() != nil {
		return false
	}
	if err = moveModNoReplace(source, entry.Staged); err != nil {
		return false
	}
	if item.RemoteTime > 0 {
		stamp := time.Unix(item.RemoteTime, 0)
		if os.Chtimes(entry.Staged, stamp, stamp) != nil {
			_ = os.Remove(entry.Staged)
			return false
		}
	}
	entry.NewSHA, entry.NewSize = sha, size
	entry.Status, entry.Journal = "staged", "verified"
	return true
}

func (a *App) rememberUpgradeRetry(plan *UpgradePlan, packs []upgradeSelectedPack, batch UpgradeBatch) {
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	a.upgrade.retry = nil
	if batch.Status == "completed" {
		return
	}
	// Use the original selection ID: a verified GUID can redirect a new
	// download to an old installation at a completely different path.
	results := make(map[string]UpgradeBatchItem, len(batch.Items))
	for _, entry := range batch.Items {
		results[entry.selectionID] = entry
	}
	next := *plan
	next.retry = true
	next.ID = shareID()
	next.Warnings = []string{}
	next.Tasks = []UpgradeTask{}
	for _, pack := range packs {
		index := slices.IndexFunc(plan.Tasks, func(task UpgradeTask) bool { return task.ID == pack.id })
		if index < 0 {
			continue
		}
		task := plan.Tasks[index]
		task.Items = nil
		for _, item := range pack.items {
			prior := results[item.ID]
			if prior.Journal == "committed" || prior.Journal == "skipped" {
				continue
			}
			item.Selected = true
			if prior.Status == "cached" {
				item.Cached = false
				item.attachCache(&batch, prior)
			}
			task.Items = append(task.Items, item)
		}
		if len(task.Items) == 0 {
			continue
		}
		next.Tasks = append(next.Tasks, task)
	}
	if len(next.Tasks) > 0 {
		a.upgrade.retry = &upgradeRetry{plan: next}
	}
}

func (a *App) UpgradeRetryPlan(game string) (UpgradePlan, error) {
	if !a.CanLeaveModRepository() {
		return UpgradePlan{}, errors.New("请等待当前操作结束")
	}
	target := a.upgradeSelectedGame(game)
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	retry := a.upgrade.retry
	if retry == nil || !target.Ready || retry.plan.Game != game || !retry.plan.matchesDestination(target) {
		return UpgradePlan{}, errors.New("没有可重试的文件，请重新检查更新")
	}
	plan := retry.plan
	a.upgrade.plan = &plan
	return plan, nil
}
