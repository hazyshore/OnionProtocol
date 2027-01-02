package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

const pluginImportantThreshold = 5

type PluginProtection struct {
	Level     string `json:"level"`
	Direct    int    `json:"direct"`
	Impact    int    `json:"impact"`
	Redundant bool   `json:"redundant"`
	Unlocked  bool   `json:"unlocked"`
}

func (p PluginProtection) locked() bool {
	return (p.Level == "core" || p.Level == "important") && !p.Redundant && !p.Unlocked
}

func corePluginGUID(guid string) bool {
	switch strings.ToLower(strings.TrimSpace(guid)) {
	case "marco.kkapi", "com.bepis.bepinex.sideloader", "com.bepis.bepinex.extendedsave":
		return true
	}
	return false
}

type pluginConsumer struct {
	record  int
	minimum string
}

func pluginSatisfies(version, minimum string) bool {
	if minimum == "" {
		return true
	}
	order, known := pluginVersionOrder(version, minimum)
	return known && order >= 0
}

func usablePlugin(p PluginRecord) bool {
	return p.Enabled && p.Compatibility != "incompatible" && p.Load != "failed" && p.Error == "" && !p.ProcessMismatch
}

func coversPluginProcesses(original, replacement PluginDeclaration) bool {
	if len(replacement.Processes) == 0 {
		return true
	}
	if len(original.Processes) == 0 {
		return false
	}
	for _, proc := range original.Processes {
		if !slices.ContainsFunc(replacement.Processes, func(name string) bool {
			return pluginProcess(name) == pluginProcess(proc)
		}) {
			return false
		}
	}
	return true
}

// Count files, not names, declarations, or paths through the dependency graph.
// An alternative provider keeps an edge alive only if it meets its minimum.
func classifyPluginProtection(rows []PluginRecord, providers map[string][]pluginProvider) {
	users := map[string][]pluginConsumer{}
	for i, p := range rows {
		if !p.Enabled {
			continue
		}
		for _, decl := range p.Declarations {
			for _, dep := range decl.Dependencies {
				if dep.Kind == "hard" && dep.GUID != "" {
					key := strings.ToLower(dep.GUID)
					users[key] = append(users[key], pluginConsumer{i, dep.Minimum})
				}
			}
		}
	}
	for i, p := range rows {
		info := PluginProtection{Level: "normal"}
		direct := map[int]bool{}
		for _, d := range p.Declarations {
			if corePluginGUID(d.GUID) {
				info.Level = "core"
			}
			for _, u := range users[strings.ToLower(d.GUID)] {
				if u.record != i {
					direct[u.record] = true
				}
			}
		}
		info.Direct = len(direct)
		if info.Level != "core" && info.Direct >= pluginImportantThreshold {
			info.Level = "important"
		}
		info.Redundant = len(p.Declarations) > 0 && allPluginDeclarationsCovered(rows, i, providers, users)
		if p.Enabled && info.Direct > 0 {
			lost := map[int]bool{i: true}
			queue := []int{i}
			for len(queue) > 0 {
				next := queue[0]
				queue = queue[1:]
				for _, decl := range rows[next].Declarations {
					key := strings.ToLower(decl.GUID)
					for _, u := range users[key] {
						if lost[u.record] || !pluginSatisfies(decl.Version, u.minimum) {
							continue
						}
						remains := slices.ContainsFunc(providers[key], func(alt pluginProvider) bool {
							return !lost[alt.record] && usablePlugin(rows[alt.record]) && pluginSatisfies(alt.version, u.minimum)
						})
						if !remains {
							lost[u.record] = true
							queue = append(queue, u.record)
						}
					}
				}
			}
			info.Impact = len(lost) - 1
		}
		rows[i].Protection = info
	}
}

// Prefer the newer valid copy and use a stable path tie-break for identical
// versions. Two copies must never both grant each other a cleanup exemption.
func allPluginDeclarationsCovered(rows []PluginRecord, index int, providers map[string][]pluginProvider, users map[string][]pluginConsumer) bool {
	p := rows[index]
	for _, d := range p.Declarations {
		key := strings.ToLower(d.GUID)
		covered := slices.ContainsFunc(providers[key], func(m pluginProvider) bool {
			alt := rows[m.record]
			if m.record == index || !usablePlugin(alt) {
				return false
			}
			if !slices.ContainsFunc(alt.Declarations, func(replacement PluginDeclaration) bool {
				return strings.EqualFold(replacement.GUID, d.GUID) && replacement.Version == m.version && coversPluginProcesses(d, replacement)
			}) {
				return false
			}
			if p.Enabled {
				order, ok := pluginVersionOrder(m.version, d.Version)
				if !ok || order < 0 || order == 0 && normalizedModKey(alt.Path) >= normalizedModKey(p.Path) {
					return false
				}
			}
			for _, u := range users[key] {
				if u.record != index && !pluginSatisfies(m.version, u.minimum) {
					return false
				}
			}
			return true
		})
		if !covered {
			return false
		}
	}
	return true
}

// Unlock grants live in this App only and never follow a replacement DLL.
type pluginUnlockKey struct{ game, path, hash string }

func unlockKey(game string, r PluginRecord) pluginUnlockKey {
	return pluginUnlockKey{game, normalizedModKey(r.Path), r.SHA256}
}

func (a *App) PluginSetUnlocked(game, id string, unlocked bool) (_ PluginInventory, logErr error) {
	a.stopPluginStartupScans()
	ctx, end, err := a.repository.beginJob("插件管理器", "调整插件保护", &logErr)
	if err != nil {
		return PluginInventory{}, err
	}
	defer end()
	inv := a.PluginInventory(game)
	index := slices.IndexFunc(inv.Records, func(p PluginRecord) bool { return p.ID == id })
	if !inv.Scanned || index < 0 {
		return PluginInventory{}, errors.New("插件列表已更新，请重新选择")
	}
	p := inv.Records[index]
	if !p.Protection.locked() && !p.Protection.Unlocked {
		return inv, errors.New("此插件无需解锁")
	}
	if current, err := upgradeFileState(ctx, p.Path, true); err != nil || current != p.snapshot {
		return inv, errors.New("插件文件已变化，请重新扫描")
	}
	a.plugins.mu.Lock()
	defer a.plugins.mu.Unlock()
	current := a.plugins.inventories[game]
	if len(current.Records) <= index || current.Records[index].ID != id {
		return inv, errors.New("插件列表已更新，请重新选择")
	}
	if unlocked {
		if a.plugins.unlocked == nil {
			a.plugins.unlocked = map[pluginUnlockKey]bool{}
		}
		a.plugins.unlocked[unlockKey(game, p)] = true
	} else {
		delete(a.plugins.unlocked, unlockKey(game, p))
	}
	current.Records = slices.Clone(current.Records)
	current.Records[index].Protection.Unlocked = unlocked
	a.plugins.inventories[game] = current
	return current, nil
}

func protectedPluginError(p PluginRecord) error {
	return fmt.Errorf("插件受保护，请先在插件详情中临时解锁：%s", p.File)
}

// A cached dependency graph cannot authorize a removal if other DLLs changed
// since the scan, particularly the replacement for a redundant version.
func checkPluginInventory(ctx context.Context, inv PluginInventory) error {
	paths, err := pluginDiscover(ctx, inv.BepInEx, []string{".", "plugins", "patchers"})
	if err != nil {
		return err
	}
	stale := errors.New("插件目录已变化，请重新扫描")
	if len(paths) != len(inv.Records) {
		return stale
	}
	known := map[string]upgradeFile{}
	verify := map[string]bool{}
	for _, r := range inv.Records {
		known[normalizedModKey(r.Path)] = r.snapshot
		if r.Enabled && len(r.Duplicates) > 0 {
			verify[normalizedModKey(r.Path)] = true
		}
	}
	for _, path := range paths {
		if err := ctx.Err(); err != nil {
			return err
		}
		key := normalizedModKey(path)
		record, ok := known[key]
		state, err := upgradeFileState(ctx, path, verify[key])
		if !ok || err != nil || !state.Exists || record.Size != state.Size || record.MTime != state.MTime || verify[key] && state.SHA != record.SHA {
			return stale
		}
	}
	return nil
}

// A shared config must stay with any copy that is not being archived.
func retainedPluginConfigs(rows, archived []PluginRecord) map[string]bool {
	taking := map[string]bool{}
	for _, r := range archived {
		taking[r.ID] = true
	}
	keep := map[string]bool{}
	for _, r := range rows {
		if !taking[r.ID] {
			for _, cfg := range r.Configs {
				keep[strings.ToLower(filepath.ToSlash(cfg))] = true
			}
		}
	}
	return keep
}

// Validate the final set as a whole. This permits an upgrade across filenames
// and bundled dependencies, without letting a replacement remove a provider.
func validatePluginTransition(before []PluginRecord, removed map[string]bool, added []PluginRecord) error {
	var keep []PluginRecord
	for _, p := range before {
		if !removed[normalizedModKey(p.Path)] {
			keep = append(keep, p)
		}
	}
	after := append(keep, added...)
	previous := pluginProviders(before)
	next := pluginProviders(after)
	satisfies := func(rows []PluginRecord, providers []pluginProvider, minVersion string, enabled bool) bool {
		return slices.ContainsFunc(providers, func(m pluginProvider) bool {
			p := rows[m.record]
			return (!enabled || p.Enabled) && p.Error == "" && !p.ProcessMismatch && pluginSatisfies(m.version, minVersion)
		})
	}
	for _, p := range before {
		if !removed[normalizedModKey(p.Path)] || !p.Protection.locked() {
			continue
		}
		for _, d := range p.Declarations {
			if !satisfies(after, next[strings.ToLower(d.GUID)], "", p.Enabled) {
				return protectedPluginError(p)
			}
		}
	}
	for i, p := range after {
		if !p.Enabled {
			continue
		}
		for _, d := range p.Declarations {
			for _, dep := range d.Dependencies {
				if dep.Kind != "hard" {
					continue
				}
				key := strings.ToLower(dep.GUID)
				if satisfies(after, next[key], dep.Minimum, true) {
					continue
				}
				// Do not make an unrelated, already missing dependency block repairs.
				if i < len(keep) && !satisfies(before, previous[key], dep.Minimum, true) {
					continue
				}
				return fmt.Errorf("操作后无法满足硬依赖：%s → %s", p.File, dep.GUID)
			}
		}
	}
	return nil
}

func (plan *PluginInstallPlan) checkProtection(inv PluginInventory, items []PluginInstallItem) error {
	removed := map[string]bool{}
	var added []PluginRecord
	owned := map[string]bool{}
	for _, item := range plan.Items {
		if plan.Cloud && item.stage != "" {
			owned[normalizedModKey(item.Target)] = true
		}
	}
	for _, p := range plan.adoption {
		if !owned[normalizedModKey(p.Path)] {
			removed[normalizedModKey(p.Path)] = true
		}
	}
	for _, o := range plan.obsolete {
		removed[normalizedModKey(o.path)] = true
	}
	for _, item := range items {
		if !item.Supported {
			continue
		}
		if item.previous.Path != "" {
			removed[normalizedModKey(item.previous.Path)] = true
		}
		removed[normalizedModKey(item.Target)] = true
		if item.candidate != nil {
			p := *item.candidate
			p.Enabled = strings.EqualFold(filepath.Ext(item.Target), ".dll")
			added = append(added, p)
		}
	}
	return validatePluginTransition(inv.Records, removed, added)
}

// Inspect the verified pre-install backups before reversing a batch. Recovery
// of a failed write still uses pluginRestoreItems directly, without this guard.
func (a *App) checkPluginRestore(ctx context.Context, inv PluginInventory, b *PluginBatch) error {
	if !slices.ContainsFunc(b.Items, func(item PluginOperationItem) bool { return item.Status != "restored" && pluginDLL(item.Source) }) {
		return nil
	}
	current := a.PluginInventory(inv.Game)
	if current.Scanned {
		if err := checkPluginInventory(ctx, current); err != nil {
			return err
		}
	} else {
		var err error
		current, err = a.scanPluginInventory(ctx, inv.Game)
		if err != nil {
			return err
		}
	}
	root, err := os.MkdirTemp("", "onion-restore-check-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(root)
	removed := map[string]bool{}
	var paths []string
	for _, item := range b.Items {
		if item.Status == "restored" || !pluginDLL(item.Source) {
			continue
		}
		file, err := pluginInside(inv.BepInEx, item.Source)
		if err != nil {
			return err
		}
		state, err := upgradeFileState(ctx, file, true)
		if err != nil {
			return err
		}
		if state.Exists && state.SHA == item.Before {
			continue
		}
		if state.Exists && (b.Operation == "archive" || state.SHA != item.After) {
			return errors.New("保留确认后修改的文件")
		}
		removed[normalizedModKey(file)] = true
		if item.Backup == "" {
			if item.Before != "" {
				return errors.New("缺少原文件备份")
			}
			continue
		}
		src, err := pluginInside(filepath.Dir(b.Manifest), item.Backup)
		if err != nil {
			return err
		}
		dst := filepath.Join(root, fmt.Sprint(len(paths)), filepath.Base(file))
		if err = pluginEnsureParent(root, dst); err != nil {
			return err
		}
		if err = shareWriteNew(dst, func(out *os.File) error { return pluginCopy(ctx, src, out) }); err != nil {
			return err
		}
		if hash, e := pluginDigest(ctx, dst); e != nil || item.Before != "" && hash != item.Before {
			return errors.New("备份缺失或内容已变化")
		}
		paths = append(paths, dst)
	}
	if len(paths) > 0 {
		if err = pluginStageReferenceAssemblies(ctx, inv.BepInEx, root); err != nil {
			return err
		}
	}
	restored, err := a.pluginMetadata(ctx, root, paths)
	if err != nil {
		return err
	}
	pluginGraph(restored, inv.Game)
	return validatePluginTransition(current.Records, removed, restored)
}
