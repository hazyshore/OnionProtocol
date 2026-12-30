package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Resolve actions against a freshly loaded batch. Clients never supply a path.
type UpgradeHistoryFile struct {
	ID       string `json:"id"`
	Path     string `json:"path"`
	Relative string `json:"relative"`
	Author   string `json:"author"`
	GUID     string `json:"guid"`
	Action   string `json:"action"`
	Status   string `json:"status"`
	Size     int64  `json:"size"`
	Message  string `json:"message"`
	Reveal   bool   `json:"reveal"`
	Recycle  bool   `json:"recycle"`
	Restore  bool   `json:"restore"`
}

type UpgradeFileResult struct {
	Count     int      `json:"count"`
	Issues    []string `json:"issues"`
	Cancelled bool     `json:"cancelled"`
}

func upgradeReadModInfo(item *UpgradeBatchItem, file string) {
	if item.ModGUID != "" && item.ModAuthor != "" || !isModArchive(strings.TrimSuffix(strings.ToLower(item.Target), ".disabled")) {
		return
	}
	f, err := os.Open(file)
	if err != nil {
		return
	}
	defer f.Close()
	if st, err := f.Stat(); err == nil && st.Mode().IsRegular() {
		if m, e := inspectMod(f, st.Size()); e == nil {
			item.ModGUID, item.ModAuthor = m.GUID, m.Author
		}
	}
}

func upgradeHistoryID(batch *UpgradeBatch, i int) string {
	it := batch.Items[i]
	return fmt.Sprintf("%x", sha256.Sum256([]byte(fmt.Sprintf("%s\x00%d\x00%s\x00%s\x00%s\x00%s\x00%s\x00%s\x00%s\x00%s", batch.ID, i, it.Target, it.Backup, it.Action, it.Status, it.Journal, it.NewSHA, it.OldSHA, it.GameRel))))
}

func (a *App) upgradeFileBatch(game, id string) (UpgradeGame, UpgradeBatch, error) {
	if game != "kk" && game != "kks" {
		return UpgradeGame{}, UpgradeBatch{}, errors.New("请选择 KK 或 KKS")
	}
	target := a.upgradeSelectedGame(game)
	if !target.Ready {
		return target, UpgradeBatch{}, errors.New("请先配置下载目录")
	}
	b, err := loadUpgradeBatch(target, id)
	return target, b, err
}

func upgradeRecyclableMod(target UpgradeGame, file string) bool {
	if !isModArchive(strings.TrimSuffix(strings.ToLower(file), ".disabled")) {
		return false
	}
	for _, root := range []string{filepath.Join(target.Root, "mods"), target.Mods} {
		if _, err := modRelative(upgradeLongPath(root), file); err == nil {
			return true
		}
	}
	return false
}

func upgradeHistoryBackup(batch *UpgradeBatch, it *UpgradeBatchItem, file string) string {
	if it.Backup == "" {
		return ""
	}
	rel, err := modRelative(batch.Root, file)
	if err != nil {
		return ""
	}
	backup, err := upgradeBatchAsset(batch, it.Backup)
	if err != nil || !sameModPath(backup, filepath.Join(filepath.Dir(batch.Manifest), "backup", rel)) {
		return ""
	}
	return backup
}

func upgradeInstalled(it *UpgradeBatchItem) bool {
	return (it.Action == "new" || it.Action == "update") && it.Journal == "committed" && it.Status == "applied" && len(it.NewSHA) == 64
}

func upgradeHasOriginal(it *UpgradeBatchItem) bool {
	if len(it.OldSHA) != 64 {
		return false
	}
	if it.Action == "extra" {
		return it.Journal == "committed" && it.Status == "backed_up"
	}
	return it.Action == "update" && (upgradeInstalled(it) || it.Journal == "recycled" && it.Status == "recycled" || it.Journal == "committed" && it.Status == "restore_conflict" && len(it.NewSHA) == 64)
}

func upgradeHistoryRow(target UpgradeGame, batch *UpgradeBatch, i int) UpgradeHistoryFile {
	it := &batch.Items[i]
	row := UpgradeHistoryFile{ID: upgradeHistoryID(batch, i), Action: it.Action, Status: it.Status, Relative: it.GameRel, Size: it.NewSize, Message: it.Error, Author: it.ModAuthor, GUID: it.ModGUID}
	if row.Relative == "" {
		row.Relative = it.Path
	}
	if it.Action == "extra" {
		row.Size = it.OldSize
	}
	file, err := upgradeBatchTarget(batch, it)
	if err != nil {
		row.Message = err.Error()
		return row
	}
	row.Path = file
	current, e := upgradeFileState(context.Background(), file, false)
	if e != nil {
		row.Message = e.Error()
		return row
	}
	active := upgradeInstalled(it)
	row.Reveal = current.Exists
	row.Recycle = active && current.Exists && current.Size == it.NewSize && upgradeRecyclableMod(target, file)
	if active && !current.Exists {
		row.Message = "文件已移动或不存在"
	}
	if active && current.Exists && current.Size != it.NewSize {
		row.Message = "本地文件已修改"
	}
	var infoPath string
	if row.Reveal && (active || it.Status == "applied" && it.Journal == "") {
		infoPath = file
	}
	if upgradeHasOriginal(it) {
		backup := upgradeHistoryBackup(batch, it, file)
		if backup != "" && completionFileExists(backup) {
			row.Restore = true
			if it.Action == "extra" {
				infoPath = backup
			}
		} else if row.Message == "" {
			row.Message = "备份不可用"
		}
	}
	// Backfill metadata lazily for pre-existing journals, without rewriting
	// historical batch.json just because the user viewed the list.
	if infoPath != "" && it.ModGUID == "" {
		upgradeReadModInfo(it, infoPath)
		row.Author, row.GUID = it.ModAuthor, it.ModGUID
	}
	return row
}

func (a *App) UpgradeHistoryFiles(game, id string) ([]UpgradeHistoryFile, error) {
	target, batch, err := a.upgradeFileBatch(game, id)
	if err != nil {
		return nil, err
	}
	out := make([]UpgradeHistoryFile, 0, len(batch.Items))
	for i := range batch.Items {
		out = append(out, upgradeHistoryRow(target, &batch, i))
	}
	return out, nil
}

func (a *App) UpgradeRevealHistoryFile(game, id, key string) error {
	_, batch, err := a.upgradeFileBatch(game, id)
	if err != nil {
		return err
	}
	for i := range batch.Items {
		if upgradeHistoryID(&batch, i) != key {
			continue
		}
		file, err := upgradeBatchTarget(&batch, &batch.Items[i])
		if err != nil {
			return err
		}
		if !completionFileExists(file) {
			return errors.New("文件已移动或不存在")
		}
		return showModFile(ModRow{Root: batch.Root, Path: file})
	}
	return errors.New("批次记录已变化，请重新打开更新记录")
}

func (a *App) UpgradeManageFiles(game, id, action string, keys []string) (_ UpgradeFileResult, logErr error) {
	result := UpgradeFileResult{Issues: []string{}}
	if len(keys) == 0 || (action != "restore" && action != "recycle") || (action == "restore" && len(keys) != 1) {
		return result, errors.New("请选择有效的批次文件")
	}
	ctx, finish, err := a.beginUpgradeJob("处理升级文件", &logErr)
	if err != nil {
		return result, err
	}
	defer finish()
	target, batch, err := a.upgradeFileBatch(game, id)
	if err != nil {
		return result, err
	}
	if !target.repositoryDestination() {
		if err = a.repository.gamesClosed(); err != nil {
			return result, err
		}
	}
	wanted := map[string]bool{}
	for _, k := range keys {
		wanted[k] = true
	}
	var indices []int
	for i := range batch.Items {
		if !wanted[upgradeHistoryID(&batch, i)] {
			continue
		}
		row := upgradeHistoryRow(target, &batch, i)
		if action == "restore" && !row.Restore || action == "recycle" && !row.Recycle {
			return result, fmt.Errorf("%s 无法执行此操作，请刷新更新记录", row.Relative)
		}
		indices = append(indices, i)
	}
	if len(indices) != len(keys) {
		return result, errors.New("选择重复或批次记录已变化，请刷新更新记录")
	}
	a.upgrade.mu.Lock()
	a.upgrade.plan, a.upgrade.retry = nil, nil
	a.upgrade.mu.Unlock()
	for pos, i := range indices {
		if ctx.Err() != nil {
			result.Cancelled = true
			break
		}
		item := &batch.Items[i]
		a.repository.report("正在处理升级文件", pos, len(indices), item.Path)
		err = a.upgradeChangeFile(ctx, target, &batch, item, action)
		if err != nil {
			if ctx.Err() != nil {
				result.Cancelled = true
				break
			}
			result.Issues = append(result.Issues, item.Path+" · "+err.Error())
			continue
		}
		result.Count++
		if err = saveUpgradeBatch(&batch); err != nil {
			result.Issues = append(result.Issues, "文件已处理，记录保存失败 · "+err.Error())
			break
		}
	}
	if result.Count > 0 {
		previous := len(batch.Warnings)
		a.upgradeRefreshChanges(target, &batch)
		result.Issues = append(result.Issues, batch.Warnings[previous:]...)
		if len(batch.Warnings) > previous {
			if err := saveUpgradeBatch(&batch); err != nil {
				result.Issues = append(result.Issues, err.Error())
			}
		}
	}
	return result, nil
}

func (a *App) upgradeChangeFile(ctx context.Context, target UpgradeGame, batch *UpgradeBatch, it *UpgradeBatchItem, action string) error {
	file, err := upgradeBatchTarget(batch, it)
	if err != nil {
		return err
	}
	switch action {
	case "restore":
		if !upgradeHasOriginal(it) || upgradeHistoryBackup(batch, it, file) == "" {
			return errors.New("找不到对应的升级备份")
		}
		if err := upgradeRestoreItem(ctx, batch, it); err != nil {
			return err
		}
		it.Status, it.Journal, it.Error = "restored", "restored", ""
	case "recycle":
		if !upgradeInstalled(it) || !upgradeRecyclableMod(target, file) {
			return errors.New("仅可移入本批次已安装的 Mod 文件")
		}
		state, err := upgradeFileState(ctx, file, true)
		if err != nil {
			return err
		}
		if !state.Exists || state.SHA != it.NewSHA {
			return errors.New("文件已移动或内容已改变，已保留当前文件")
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		recycle := a.repository.recycleFile
		if recycle == nil {
			recycle = recycleModFile
		}
		if err := recycle(file); err != nil {
			return err
		}
		it.Status, it.Journal, it.Error = "recycled", "recycled", ""
	default:
		return errors.New("文件操作无效")
	}
	return nil
}
