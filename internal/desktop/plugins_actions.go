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

const pluginBackupDir = "OnionProtocol_Backups/Plugins"

type PluginOperationItem struct {
	Source string `json:"source_path"`
	Target string `json:"target_path"`
	Backup string `json:"backup_path"`
	Status string `json:"status"`
	Before string `json:"sha256_before"`
	After  string `json:"sha256_after"`
}
type PluginBatch struct {
	Schema        int                   `json:"schema"`
	ID            string                `json:"batch_id"`
	Operation     string                `json:"operation"`
	Game          string                `json:"game"`
	Root          string                `json:"game_root"`
	BepInEx       string                `json:"bepinex_path"`
	Created       float64               `json:"created_at"`
	Status        string                `json:"status"`
	Items         []PluginOperationItem `json:"items"`
	Errors        []string              `json:"errors"`
	Manifest      string                `json:"manifest_path"`
	Package       string                `json:"package_id"`
	FromRelease   string                `json:"from_release_id"`
	ToRelease     string                `json:"to_release_id"`
	Receipt       string                `json:"receipt_path"`
	ReceiptBackup string                `json:"receipt_backup_path"`
	ReceiptBefore string                `json:"receipt_sha256_before"`
	ReceiptAfter  string                `json:"receipt_sha256_after"`
}
type PluginActionResult struct {
	Batch     PluginBatch     `json:"batch"`
	Inventory PluginInventory `json:"inventory"`
	Skipped   []string        `json:"skipped,omitempty"`
}

func pluginHistoryPath(root, id string) (string, error) {
	if !upgradeBatchID.MatchString(id) || !filepath.IsAbs(root) {
		return "", errors.New("插件批次编号无效")
	}
	return upgradeTarget(root, path.Join(pluginBackupDir, id, "batch.json"), true)
}
func savePluginBatch(b *PluginBatch) error {
	target, err := pluginHistoryPath(b.Root, b.ID)
	if err != nil || !sameModPath(target, b.Manifest) {
		return errors.New("批次路径无效")
	}
	tmp, err := stageJSON(target, b)
	if err != nil {
		return err
	}
	defer os.Remove(tmp)
	return os.Rename(tmp, target)
}
func newPluginBatch(inv PluginInventory, operation string) (PluginBatch, error) {
	id := time.Now().Format("20060102-150405") + "-" + shareID()[:10]
	relative := filepath.FromSlash(path.Join(pluginBackupDir, id))
	if err := safeModDir(inv.root, relative); err != nil {
		return PluginBatch{}, err
	}
	target, err := pluginHistoryPath(inv.root, id)
	if err != nil {
		return PluginBatch{}, err
	}
	b := PluginBatch{Schema: 2, ID: id, Operation: operation, Game: inv.Game, Root: inv.root, BepInEx: inv.BepInEx, Created: modTimestamp(), Status: "pending", Manifest: target, Items: []PluginOperationItem{}, Errors: []string{}}
	return b, savePluginBatch(&b)
}
func pluginInside(root, file string) (string, error) {
	rel, err := modRelative(upgradeLongPath(root), upgradeLongPath(file))
	if err != nil {
		return "", err
	}
	return upgradeTarget(root, filepath.ToSlash(rel), true)
}
func pluginEnsureParent(root, file string) error {
	rel, err := filepath.Rel(root, filepath.Dir(file))
	if err != nil {
		return err
	}
	return safeModDir(root, rel)
}
func pluginDigest(ctx context.Context, file string) (string, error) {
	state, err := upgradeFileState(ctx, file, true)
	if err != nil {
		return "", err
	}
	if !state.Exists {
		return "", os.ErrNotExist
	}
	return state.SHA, nil
}
func pluginCopy(ctx context.Context, src string, dst *os.File) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	_, err = io.Copy(dst, shareReader{ctx, in})
	if err == nil {
		err = ctx.Err()
	}
	return err
}
func pluginReplace(ctx context.Context, root, src, target, expected string) error {
	if err := pluginEnsureParent(root, target); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(target), ".onion-plugin-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	err = pluginCopy(ctx, src, tmp)
	if err == nil {
		err = tmp.Sync()
	}
	if err = errors.Join(err, tmp.Close()); err != nil {
		return err
	}
	if expected == "" {
		return moveModNoReplace(tmp.Name(), target)
	}
	if sha, err := pluginDigest(ctx, target); err != nil || sha != expected {
		return errors.New("目标文件在确认后发生变化")
	}
	return os.Rename(tmp.Name(), target)
}

func pluginEnabledName(name string) string {
	lower := strings.ToLower(name)
	if strings.HasSuffix(lower, ".dll.disabled") {
		return name[:len(name)-len(".disabled")]
	}
	if strings.HasSuffix(lower, ".dl_") {
		return name[:len(name)-4] + ".dll"
	}
	return name
}
func (a *App) PluginChange(game, operation string, ids []string, configs, confirm bool) (_ PluginActionResult, logErr error) {
	a.stopPluginStartupScans()
	ctx, done, err := a.repository.beginJob("插件管理器", "处理所选插件", &logErr)
	if err != nil {
		return PluginActionResult{}, err
	}
	defer done()
	if !slices.Contains([]string{"enable", "disable", "archive"}, operation) {
		return PluginActionResult{}, errors.New("插件操作无效")
	}
	inv := a.PluginInventory(game)
	var skipped []string
	// Launcher options and profiles must apply as a unit, so only skip
	// protected files for multi-selection in the manager.
	if operation != "enable" && len(ids) > 1 {
		locked := make(map[string]string)
		for _, p := range inv.Records {
			if p.Protection.locked() && (p.Enabled || operation == "archive") {
				locked[p.ID] = p.Relative
			}
		}
		ids = slices.DeleteFunc(slices.Clone(ids), func(id string) bool {
			if path, ok := locked[id]; ok {
				pluginAddText(&skipped, path)
				return true
			}
			return false
		})
		if len(ids) == 0 {
			return PluginActionResult{}, errors.New("所选插件均受保护，未修改任何文件")
		}
	}
	result, err := a.changePlugins(ctx, inv, operation, ids, configs, confirm)
	result.Skipped = skipped
	return result, err
}

// Caller owns the repository job for the whole operation.
func (a *App) changePlugins(ctx context.Context, inv PluginInventory, operation string, ids []string, configs, confirm bool) (PluginActionResult, error) {
	if !slices.Contains([]string{"enable", "disable", "archive", "profile"}, operation) || len(ids) == 0 {
		return PluginActionResult{}, errors.New("插件操作无效")
	}
	if !inv.Scanned {
		return PluginActionResult{}, errors.New("请先扫描插件")
	}
	if err := a.repository.gamesClosed(); err != nil {
		return PluginActionResult{}, err
	}
	byID := map[string]PluginRecord{}
	for _, p := range inv.Records {
		byID[p.ID] = p
	}
	var records []PluginRecord
	seen := map[string]bool{}
	for _, id := range ids {
		p, ok := byID[id]
		if !ok {
			return PluginActionResult{}, errors.New("插件列表已更新，请重新选择")
		}
		if seen[id] {
			continue
		}
		seen[id] = true
		if operation == "enable" && p.Enabled || operation == "disable" && !p.Enabled {
			continue
		}
		if (operation == "archive" || p.Enabled) && p.Protection.locked() {
			return PluginActionResult{}, protectedPluginError(p)
		}
		if (operation == "archive" || p.Enabled) && len(p.UsedBy) > 0 && !confirm {
			return PluginActionResult{}, errors.New("所选 DLL 仍被其他插件使用，请确认后继续")
		}
		file, err := pluginInside(inv.BepInEx, p.Path)
		if err != nil {
			return PluginActionResult{}, err
		}
		actual, err := upgradeFileState(ctx, file, true)
		if err != nil || actual != p.snapshot {
			return PluginActionResult{}, errors.New("插件文件已变化，请重新扫描")
		}
		records = append(records, p)
	}
	if len(records) == 0 {
		return PluginActionResult{}, errors.New("所选插件已处于目标状态")
	}
	if operation != "enable" {
		if err := checkPluginInventory(ctx, inv); err != nil {
			return PluginActionResult{}, err
		}
	}
	var retained map[string]bool
	if operation == "archive" && configs {
		retained = retainedPluginConfigs(inv.Records, records)
	}
	b, err := newPluginBatch(inv, operation)
	if err != nil {
		return PluginActionResult{}, err
	}
	move := func(src, target, sha string) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if current, err := pluginDigest(ctx, src); err != nil || current != sha {
			return errors.New("源文件已变化，请重新扫描")
		}
		item := PluginOperationItem{Source: src, Target: target, Status: "pending", Before: sha, After: sha}
		if operation == "archive" {
			item.Target, item.Backup = "", target
		}
		b.Items = append(b.Items, item)
		if err := savePluginBatch(&b); err != nil {
			return err
		}
		if err := pluginEnsureParent(inv.root, target); err != nil {
			return err
		}
		if err := moveModNoReplace(src, target); err != nil {
			return err
		}
		b.Items[len(b.Items)-1].Status = "completed"
		return savePluginBatch(&b)
	}
	var opErr error
	for i, p := range records {
		a.repository.report("正在处理插件文件", i, len(records), p.File)
		if operation == "archive" {
			opErr = move(p.Path, filepath.Join(filepath.Dir(b.Manifest), "files", filepath.FromSlash(p.Relative)), p.snapshot.SHA)
			if opErr == nil && configs {
				for _, cfg := range p.Configs {
					if retained[strings.ToLower(filepath.ToSlash(cfg))] {
						continue
					}
					src, e := upgradeTarget(inv.BepInEx, cfg, false)
					if e != nil {
						opErr = e
						break
					}
					sha, e := pluginDigest(ctx, src)
					if errors.Is(e, os.ErrNotExist) {
						continue
					}
					if e != nil {
						opErr = e
						break
					}
					opErr = move(src, filepath.Join(filepath.Dir(b.Manifest), "files", filepath.FromSlash(cfg)), sha)
					if opErr != nil {
						break
					}
				}
			}
		} else {
			name := pluginEnabledName(p.File)
			if p.Enabled {
				name = name[:len(name)-4] + ".dl_"
			}
			dst, e := pluginInside(inv.BepInEx, filepath.Join(filepath.Dir(p.Path), name))
			if e != nil {
				opErr = e
			} else {
				opErr = move(p.Path, dst, p.snapshot.SHA)
			}
		}
		if opErr != nil {
			break
		}
	}
	return a.finishPluginAction(ctx, inv, &b, opErr)
}

func (a *App) finishPluginAction(ctx context.Context, inv PluginInventory, b *PluginBatch, opErr error) (PluginActionResult, error) {
	return a.finishPluginActionWithInventory(ctx, inv, b, opErr, nil)
}

func (a *App) finishPluginActionWithInventory(ctx context.Context, inv PluginInventory, b *PluginBatch, opErr error, verified *PluginInventory) (PluginActionResult, error) {
	b.Status = "completed"
	if opErr != nil {
		b.Status = "rolled_back"
		b.Errors = append(b.Errors, opErr.Error())
		pluginRestoreItems(context.Background(), b)
		pluginRestoreReceipt(context.Background(), b)
		if len(b.Errors) > 1 || slices.ContainsFunc(b.Items, func(item PluginOperationItem) bool { return item.Status != "restored" }) {
			b.Status = "partial"
		}
	}
	if err := savePluginBatch(b); err != nil {
		return PluginActionResult{Batch: *b}, errors.Join(opErr, err)
	}
	a.logPluginBatch(b)
	a.clearPluginGameCache(inv)
	if verified != nil && opErr == nil {
		return PluginActionResult{Batch: *b, Inventory: *verified}, nil
	}
	a.plugins.mu.Lock()
	delete(a.plugins.inventories, inv.Game)
	a.plugins.mu.Unlock()
	if ctx.Err() != nil {
		return PluginActionResult{Batch: *b, Inventory: a.PluginInventory(inv.Game)}, nil
	}
	next, err := a.scanPluginInventory(ctx, inv.Game)
	if err != nil {
		b.Errors = append(b.Errors, "重新扫描失败："+err.Error())
	}
	return PluginActionResult{Batch: *b, Inventory: next}, nil
}

func (a *App) clearPluginGameCache(inv PluginInventory) {
	if a.repository.gamesClosed() == nil && strings.EqualFold(filepath.Base(inv.BepInEx), "BepInEx") {
		_ = removeModGameCache(inv.BepInEx)
	}
}

func (a *App) logPluginBatch(b *PluginBatch) {
	states := map[string]string{"completed": "已完成", "rolled_back": "已回滚", "partial": "部分完成", "restored": "已恢复"}
	a.logs.add("插件管理器", "批次 %s · %s · %d 项", b.ID, upgradeFirst(states[b.Status], b.Status), len(b.Items))
	for _, message := range b.Errors[:min(len(b.Errors), 3)] {
		a.logs.add("插件管理器", "%s", message)
	}
}

func loadPluginBatch(inv PluginInventory, id string) (PluginBatch, error) {
	target, err := pluginHistoryPath(inv.root, id)
	if err != nil {
		return PluginBatch{}, err
	}
	st, err := os.Stat(target)
	if err != nil || !st.Mode().IsRegular() || st.Size() > 32<<20 {
		return PluginBatch{}, errors.New("找不到插件批次")
	}
	var b PluginBatch
	if err = readJSON(target, &b); err != nil {
		return b, err
	}
	if b.ID != id || b.Game != inv.Game || !sameModPath(upgradeLongPath(b.Root), inv.root) || !sameModPath(upgradeLongPath(b.BepInEx), inv.BepInEx) {
		return b, errors.New("批次与当前游戏路径不符")
	}
	b.Root, b.BepInEx, b.Manifest = inv.root, inv.BepInEx, target
	return b, nil
}
func (a *App) PluginHistory(game string) ([]PluginBatch, error) {
	inv, err := a.pluginLocation(game)
	if err != nil {
		return nil, err
	}
	out := []PluginBatch{}
	dir, err := upgradeTarget(inv.root, pluginBackupDir, true)
	if err != nil {
		return nil, err
	}
	files, err := os.ReadDir(dir)
	if errors.Is(err, os.ErrNotExist) {
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	for _, entry := range files {
		if entry.IsDir() {
			if row, err := loadPluginBatch(inv, entry.Name()); err == nil {
				out = append(out, row)
			}
		}
	}
	slices.SortFunc(out, func(x, y PluginBatch) int {
		if x.Created < y.Created {
			return 1
		}
		if x.Created > y.Created {
			return -1
		}
		return strings.Compare(y.ID, x.ID)
	})
	return out, nil
}
func (a *App) PluginRestore(game, id string) (_ PluginActionResult, logErr error) {
	a.stopPluginStartupScans()
	ctx, done, err := a.repository.beginJob("插件管理器", "恢复插件批次", &logErr)
	if err != nil {
		return PluginActionResult{}, err
	}
	defer done()
	inv, err := a.pluginLocation(game)
	if err != nil {
		return PluginActionResult{}, err
	}
	if err = a.repository.gamesClosed(); err != nil {
		return PluginActionResult{}, err
	}
	b, err := loadPluginBatch(inv, id)
	if err != nil {
		return PluginActionResult{}, err
	}
	return a.restorePluginBatch(ctx, inv, &b)
}
func (a *App) restorePluginBatch(ctx context.Context, inv PluginInventory, b *PluginBatch) (PluginActionResult, error) {
	if !slices.Contains([]string{"archive", "install", "version_switch"}, b.Operation) {
		return PluginActionResult{}, errors.New("此批次不支持恢复")
	}
	if err := a.checkPluginRestore(ctx, inv, b); err != nil {
		return PluginActionResult{}, err
	}
	oldErrors := len(b.Errors)
	pluginRestoreItems(ctx, b)
	if ctx.Err() == nil {
		pluginRestoreReceipt(ctx, b)
	}
	b.Status = "restored"
	if len(b.Errors) > oldErrors {
		b.Status = "partial"
	}
	if ctx.Err() != nil {
		b.Status = "partial"
	}
	if err := savePluginBatch(b); err != nil {
		return PluginActionResult{}, err
	}
	a.logPluginBatch(b)
	a.clearPluginGameCache(inv)
	a.plugins.mu.Lock()
	delete(a.plugins.inventories, inv.Game)
	a.plugins.mu.Unlock()
	next, err := a.scanPluginInventory(ctx, inv.Game)
	if err != nil {
		b.Errors = append(b.Errors, err.Error())
	}
	return PluginActionResult{Batch: *b, Inventory: next}, nil
}

func pluginRestoreItems(ctx context.Context, b *PluginBatch) {
	for i := len(b.Items) - 1; i >= 0; i-- {
		if ctx.Err() != nil {
			break
		}
		p := &b.Items[i]
		if p.Status == "restored" {
			continue
		}
		if err := pluginRestoreItem(ctx, b, p); err != nil {
			p.Status = "restore_conflict"
			b.Errors = append(b.Errors, filepath.Base(p.Source)+" · "+err.Error())
		} else {
			p.Status = "restored"
		}
	}
}
func pluginRestoreItem(ctx context.Context, b *PluginBatch, p *PluginOperationItem) error {
	src, err := pluginInside(b.BepInEx, p.Source)
	if err != nil {
		return err
	}
	state, err := upgradeFileState(ctx, src, true)
	if err != nil {
		return err
	}
	if state.Exists && p.Before != "" && state.SHA == p.Before {
		return nil
	}
	moveFrom := p.Backup
	toggle := b.Operation == "enable" || b.Operation == "disable" || b.Operation == "profile"
	if toggle {
		moveFrom, err = pluginInside(b.BepInEx, p.Target)
	} else if p.Backup != "" {
		moveFrom, err = pluginInside(filepath.Dir(b.Manifest), p.Backup)
	}
	if err != nil {
		return err
	}
	if b.Operation == "archive" || toggle {
		if state.Exists {
			return errors.New("原位置已有文件")
		}
		if sha, err := pluginDigest(ctx, moveFrom); err != nil || p.Before != "" && sha != p.Before {
			return errors.New("备份缺失或内容已变化")
		}
		if err := pluginEnsureParent(b.Root, src); err != nil {
			return err
		}
		return moveModNoReplace(moveFrom, src)
	}
	if state.Exists && (p.After == "" || state.SHA != p.After) {
		return errors.New("保留确认后修改的文件")
	}
	if moveFrom != "" {
		if sha, err := pluginDigest(ctx, moveFrom); err != nil || p.Before != "" && sha != p.Before {
			return errors.New("备份缺失或内容已变化")
		}
		return pluginReplace(ctx, b.Root, moveFrom, src, state.SHA)
	}
	if !state.Exists {
		return nil
	}
	if p.Before != "" {
		return errors.New("缺少原文件备份")
	}
	return os.Remove(src)
}
