package desktop

import (
	"errors"
	"slices"
)

type upgradeRetry struct {
	plan UpgradePlan
}

func (a *App) rememberUpgradeRetry(plan *UpgradePlan, packs []upgradeSelectedPack, batch UpgradeBatch) {
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	a.upgrade.retry = nil
	if batch.Status == "completed" {
		return
	}
	committed := map[string]int{}
	for _, item := range batch.Items {
		if item.Journal == "committed" && (item.Status == "applied" || item.Status == "backed_up") {
			committed[item.GUID]++
		}
	}
	next := *plan
	next.ID = shareID()
	next.Warnings = []string{}
	next.Tasks = []UpgradeTask{}
	for _, pack := range packs {
		if committed[pack.id] == len(pack.items) {
			continue
		}
		index := slices.IndexFunc(plan.Tasks, func(task UpgradeTask) bool { return task.ID == pack.id })
		if index < 0 {
			continue
		}
		task := plan.Tasks[index]
		task.Items = slices.Clone(pack.items)
		for i := range task.Items {
			task.Items[i].Selected = true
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
	target := a.upgradeGame(game)
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	retry := a.upgrade.retry
	if retry == nil || !target.Ready || retry.plan.Game != game || !sameModPath(target.Root, retry.plan.Root) {
		return UpgradePlan{}, errors.New("没有可重试的文件，请重新检查更新")
	}
	plan := retry.plan
	a.upgrade.plan = &plan
	return plan, nil
}
