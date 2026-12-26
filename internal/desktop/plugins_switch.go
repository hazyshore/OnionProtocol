package desktop

import (
	"context"
	"errors"
	"fmt"
	"maps"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

type pluginReceiptFile struct {
	Path    string `json:"path"`
	SHA     string `json:"sha256"`
	Size    int64  `json:"size"`
	Entry   bool   `json:"entrypoint"`
	Enabled bool   `json:"enabled"`
}
type pluginReceipt struct {
	Schema    int                 `json:"schema"`
	Package   string              `json:"package_id"`
	Release   string              `json:"release_id"`
	Version   string              `json:"version"`
	Channel   string              `json:"channel"`
	GUIDs     []string            `json:"guids"`
	Artifact  string              `json:"artifact_sha256"`
	Files     []pluginReceiptFile `json:"installed_files"`
	Batch     string              `json:"operation_batch_id"`
	Installed float64             `json:"installed_at"`
}

func pluginReceiptPath(root, pkg string) (string, error) {
	if !pluginCloudIdentifier(pkg) {
		return "", errors.New("插件包编号无效")
	}
	safe := pluginFilesystemID(pkg)
	if strings.Trim(safe, "._-") == "" {
		return "", errors.New("插件包编号无效")
	}
	return upgradeTarget(root, path.Join(pluginBackupDir, "receipts", safe+".json"), true)
}
func readPluginReceipt(root, pkg string) (*pluginReceipt, error) {
	file, err := pluginReceiptPath(root, pkg)
	if err != nil {
		return nil, err
	}
	stat, err := os.Stat(file)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil || !stat.Mode().IsRegular() || stat.Size() > 4<<20 {
		return nil, errors.New("插件安装记录文件无效")
	}
	var receipt pluginReceipt
	if err = readJSON(file, &receipt); err != nil || receipt.Schema != 1 || receipt.Package != pkg {
		return nil, errors.New("插件安装记录损坏")
	}
	return &receipt, nil
}

var pluginDocumentation = regexp.MustCompile(`(?i)(?:^|[-_. ])(?:license|licence|readme|notice|copying|copyright|changelog|changes|authors)(?:$|[-_. ])`)

func pluginDocFile(file string) bool {
	return slices.Contains([]string{"", ".txt", ".md", ".markdown", ".rst", ".rtf"}, strings.ToLower(filepath.Ext(file))) && pluginDocumentation.MatchString(filepath.Base(file))
}

// Some catalogs list only dependencies outside the package. A dependency on
// another verified declaration may be omitted, but any listed kind must match.
func pluginSwitchDependencies(candidates []PluginRecord, versions map[string]string, listed []pluginCloudDependency) ([]pluginCloudDependency, error) {
	type dependencyKey struct{ guid, kind string }
	expected := map[dependencyKey]bool{}
	listedGUIDs := map[string]bool{}
	for _, dep := range listed {
		guid := strings.ToLower(dep.GUID)
		listedGUIDs[guid] = true
		expected[dependencyKey{guid, strings.ToLower(upgradeFirst(dep.Kind, "hard"))}] = true
	}
	actual := map[dependencyKey]bool{}
	dependencies := slices.Clone(listed)
	for _, candidate := range candidates {
		for _, decl := range candidate.Declarations {
			if decl.GUID == "" {
				continue
			}
			for _, dep := range decl.Dependencies {
				if dep.GUID == "" {
					continue
				}
				guid, kind := strings.ToLower(dep.GUID), strings.ToLower(dep.Kind)
				bundled := versions[guid] != "" && !strings.EqualFold(decl.GUID, dep.GUID)
				if bundled && !listedGUIDs[guid] && (kind == "hard" || kind == "soft") {
					// Keep the DLL's minimum version for the installation checks.
					dependencies = append(dependencies, pluginCloudDependency{GUID: dep.GUID, Kind: kind, Minimum: dep.Minimum})
					continue
				}
				actual[dependencyKey{guid, kind}] = true
			}
		}
	}
	if !maps.Equal(actual, expected) {
		return nil, errors.New("DLL 实际依赖 GUID 或依赖类型与云端清单不符")
	}
	return dependencies, nil
}

func (a *App) preparePluginSwitch(ctx context.Context, inv PluginInventory, plan *PluginInstallPlan, candidates []PluginRecord, release PluginCloudRelease) error {
	plan.TargetVersion = release.Version
	versions := map[string]string{}
	var guids, processes []string
	for _, candidate := range candidates {
		for _, decl := range candidate.Declarations {
			if decl.GUID == "" {
				continue
			}
			key := strings.ToLower(decl.GUID)
			if old, found := versions[key]; found && old != decl.Version {
				return errors.New("包内同 GUID 的声明版本不同")
			}
			versions[key] = decl.Version
			pluginAddText(&guids, key)
			for _, p := range decl.Processes {
				pluginAddText(&processes, strings.ToLower(p))
			}
		}
	}
	if !pluginSameTextSet(guids, release.GUIDs) {
		return errors.New("DLL 实际声明与云端签名 GUID 不符")
	}
	for guid, want := range release.GUIDVersions {
		if versions[strings.ToLower(guid)] != want {
			return errors.New("云端版本与 DLL 实际声明不符")
		}
	}
	if len(release.GUIDVersions) == 0 && !slices.ContainsFunc(guids, func(guid string) bool { return versions[guid] == release.Version }) {
		return errors.New("云端版本与 DLL 实际声明不符")
	}
	dependencies, err := pluginSwitchDependencies(candidates, versions, release.Dependencies)
	if err != nil {
		return err
	}
	if !pluginSameTextSet(processes, release.Processes) {
		return errors.New("DLL 实际进程限制与云端清单不符")
	}

	receiptPath, err := pluginReceiptPath(inv.root, release.Package)
	if err != nil {
		return err
	}
	plan.receiptState, err = upgradeFileState(ctx, receiptPath, true)
	if err != nil {
		return err
	}
	receipt, err := readPluginReceipt(inv.root, release.Package)
	if err != nil {
		return err
	}
	plan.receipt = receipt
	isExpected := func(guid string) bool { return slices.Contains(guids, strings.ToLower(guid)) }
	adopted := map[string]bool{}
	installedVersion := ""
	installedVersions := map[string]string{}
	for _, record := range inv.Records {
		if !slices.ContainsFunc(pluginGUIDs(record), isExpected) {
			continue
		}
		plan.adoption = append(plan.adoption, record)
		adopted[normalizedModKey(record.Path)] = true
		installedVersion = upgradeFirst(installedVersion, record.Version)
		for _, d := range record.Declarations {
			if isExpected(d.GUID) && d.Version != "" {
				installedVersions[strings.ToLower(d.GUID)] = d.Version
			}
		}
	}
	plan.Action = "install"
	if receipt != nil {
		installedVersion = receipt.Version
	}
	if len(release.GUIDVersions) > 0 && len(plan.adoption) > 0 {
		plan.Action = "switch"
		if len(installedVersions) == len(release.GUIDVersions) && !slices.ContainsFunc(guids, func(guid string) bool { return installedVersions[guid] != versions[guid] }) {
			plan.Action = "reinstall"
		}
	} else {
		plan.Action = pluginReleaseAction(installedVersion, release.Version)
	}
	if receipt == nil && len(adopted) > 0 {
		pluginAddText(&plan.Warnings, "会先备份当前手动安装的同 GUID 插件，再将其纳入云端版本管理。")
	}
	owned := map[string]pluginReceiptFile{}
	if receipt != nil {
		for _, f := range receipt.Files {
			rel, err := pluginSignedRelative(f.Path)
			if err != nil || !pluginValidSHA(f.SHA) {
				return errors.New("插件安装记录包含无效路径或哈希")
			}
			owned[strings.ToLower(rel)] = f
		}
	}
	targets := map[string]bool{}
	for i := range plan.Items {
		if err := ctx.Err(); err != nil {
			return err
		}
		item := &plan.Items[i]
		if item.stage == "" {
			continue
		}
		rel, err := pluginSignedRelative(item.Relative)
		if err != nil {
			return err
		}
		if item.Entry && strings.HasSuffix(strings.ToLower(rel), ".dll") {
			match := false
			enabled := false
			for _, prior := range plan.adoption {
				if slices.ContainsFunc(pluginGUIDs(prior), func(guid string) bool {
					return slices.ContainsFunc(item.guids, func(found string) bool { return strings.EqualFold(found, guid) })
				}) {
					match = true
					enabled = enabled || prior.Enabled
				}
			}
			if match && !enabled {
				rel = rel[:len(rel)-4] + ".dl_"
				item.Relative = "BepInEx/" + rel
				item.Target, err = upgradeTarget(inv.BepInEx, rel, false)
				if err != nil {
					return err
				}
				item.expected, err = upgradeFileState(ctx, item.Target, true)
				if err != nil {
					return err
				}
			}
		}
		key := strings.ToLower(rel)
		if targets[key] {
			return errors.New("云端包出现相同的安装目标")
		}
		targets[key] = true
		if item.expected.Exists {
			if _, managed := owned[key]; !managed && !adopted[normalizedModKey(item.Target)] && item.sha != item.expected.SHA {
				if !item.Entry && item.role == "resource" && pluginDocFile(item.Target) {
					item.Supported, item.Selected, item.Status, item.stage = false, false, "preserved", ""
					pluginAddText(&plan.Warnings, "保留已有文档："+item.Relative)
					continue
				}
				pluginAddText(&plan.Blockers, "目标路径已有其他文件："+item.Relative)
			}
		}
		item.Status, item.Supported, item.Selected = "new", true, true
		if item.expected.Exists {
			item.Status = "path_conflict"
		}
		if item.expected.SHA == item.sha {
			item.Status, item.Supported, item.Selected = "same_hash", false, false
		}
	}
	for _, key := range slices.Sorted(maps.Keys(owned)) {
		f := owned[key]
		if !targets[key] {
			rel, err := pluginSignedRelative(f.Path)
			if err != nil {
				return err
			}
			target, err := upgradeTarget(inv.BepInEx, rel, false)
			if err != nil {
				return err
			}
			if adopted[normalizedModKey(target)] {
				continue
			}
			state, err := upgradeFileState(ctx, target, true)
			if err != nil {
				return err
			}
			plan.obsolete = append(plan.obsolete, pluginObsoleteFile{target, state})
		}
	}
	final := map[string]string{}
	for _, p := range inv.Records {
		if !p.Enabled || adopted[normalizedModKey(p.Path)] {
			continue
		}
		for _, decl := range p.Declarations {
			final[strings.ToLower(decl.GUID)] = decl.Version
			for _, dep := range decl.Dependencies {
				v := versions[strings.ToLower(dep.GUID)]
				if dep.Minimum != "" && v != "" && pluginCompareVersion(v, dep.Minimum) < 0 {
					pluginAddText(&plan.Warnings, fmt.Sprintf("%s 依赖 %s %s 或更高版本，目标版本是 %s。", p.Name, dep.GUID, dep.Minimum, v))
				}
			}
		}
	}
	for guid, version := range versions {
		final[guid] = version
	}
	for _, dep := range dependencies {
		actual := final[strings.ToLower(dep.GUID)]
		if actual == "" && dep.Kind != "soft" {
			pluginAddText(&plan.Blockers, "缺少硬依赖："+dep.GUID)
			continue
		}
		if actual == "" || dep.Minimum == "" {
			continue
		}
		order, known := pluginVersionOrder(actual, dep.Minimum)
		if !known {
			pluginAddText(&plan.Warnings, "无法比较依赖版本："+dep.GUID)
		} else if order < 0 && dep.Kind != "soft" {
			pluginAddText(&plan.Blockers, "依赖版本不足："+dep.GUID)
		}
	}
	for _, guid := range release.Conflicts {
		if _, ok := final[strings.ToLower(guid)]; ok && !isExpected(guid) {
			pluginAddText(&plan.Blockers, "与当前插件冲突："+guid)
		}
	}
	return nil
}

func pluginVerifyInstalled(inv PluginInventory, plan PluginInstallPlan) error {
	if !inv.Scanned {
		return errors.New("安装后未完成插件扫描")
	}
	release := plan.release
	actual := map[string]string{}
	enabled := map[string]bool{}
	for _, p := range inv.Records {
		for _, decl := range p.Declarations {
			key := strings.ToLower(decl.GUID)
			if slices.ContainsFunc(release.GUIDs, func(guid string) bool { return strings.EqualFold(guid, key) }) {
				actual[key] = decl.Version
				enabled[key] = enabled[key] || p.Enabled
			}
		}
	}
	requireEnabled := slices.ContainsFunc(plan.Items, func(item PluginInstallItem) bool {
		return item.Entry && strings.HasSuffix(strings.ToLower(item.Target), ".dll")
	})
	for _, guid := range release.GUIDs {
		key := strings.ToLower(guid)
		if actual[key] == "" || requireEnabled && !enabled[key] {
			return fmt.Errorf("安装后未发现有效插件：%s", guid)
		}
	}
	for guid, want := range release.GUIDVersions {
		if actual[strings.ToLower(guid)] != want {
			return fmt.Errorf("安装后版本不符：%s", guid)
		}
	}
	if len(release.GUIDVersions) == 0 && !slices.ContainsFunc(release.GUIDs, func(guid string) bool { return actual[strings.ToLower(guid)] == release.Version }) {
		return errors.New("安装后版本不符")
	}
	return nil
}

func (a *App) commitPluginReceipt(ctx context.Context, b *PluginBatch, plan PluginInstallPlan) error {
	release := plan.release
	b.Package, b.ToRelease = release.Package, release.ID
	if plan.receipt != nil {
		b.FromRelease = plan.receipt.Release
	}
	file, err := pluginReceiptPath(b.Root, release.Package)
	if err != nil {
		return err
	}
	old, err := upgradeFileState(ctx, file, true)
	if err != nil {
		return err
	}
	if old != plan.receiptState || old.Exists != (plan.receipt != nil) {
		return errors.New("安装记录发生变化，请重新预览")
	}
	b.Receipt, b.ReceiptBefore = file, old.SHA
	for _, item := range plan.obsolete {
		state, err := upgradeFileState(ctx, item.path, true)
		if err != nil || state != item.expected {
			return fmt.Errorf("文件在预览后发生变化：%s", item.path)
		}
		if !state.Exists {
			continue
		}
		if err = pluginCommitFile(ctx, b, item.path, "", state, ""); err != nil {
			return err
		}
	}
	if old.Exists {
		backup := filepath.Join(filepath.Dir(b.Manifest), "receipt.before.json")
		if err = shareWriteNew(backup, func(out *os.File) error { return pluginCopy(ctx, file, out) }); err != nil {
			return err
		}
		b.ReceiptBackup = backup
	}
	receipt := pluginReceipt{Schema: 1, Package: release.Package, Release: release.ID, Version: release.Version, Channel: release.Channel, GUIDs: release.GUIDs, Artifact: release.Artifact.SHA, Batch: b.ID, Installed: modTimestamp(), Files: []pluginReceiptFile{}}
	for _, item := range plan.Items {
		if item.stage == "" {
			continue
		}
		state, err := upgradeFileState(ctx, item.Target, true)
		if err != nil || !strings.EqualFold(state.SHA, item.sha) {
			return errors.New("安装后校验失败")
		}
		if rel, err := modRelative(b.BepInEx, item.Target); err == nil {
			receipt.Files = append(receipt.Files, pluginReceiptFile{Path: "BepInEx/" + filepath.ToSlash(rel), SHA: item.sha, Size: state.Size, Entry: item.Entry, Enabled: !item.Entry || strings.HasSuffix(strings.ToLower(item.Target), ".dll")})
		} else {
			return err
		}
	}
	temp := filepath.Join(plan.temp, "receipt.json")
	if err = os.WriteFile(temp, []byte(rawModJSON(receipt)), 0o600); err != nil {
		return err
	}
	b.ReceiptAfter, err = pluginDigest(ctx, temp)
	if err != nil {
		return err
	}
	if err = savePluginBatch(b); err != nil {
		return err
	}
	return pluginReplace(ctx, b.Root, temp, file, old.SHA)
}

func pluginRestoreReceipt(ctx context.Context, b *PluginBatch) {
	if b.Receipt == "" {
		return
	}
	file, err := pluginReceiptPath(b.Root, b.Package)
	if err != nil || !sameModPath(file, upgradeLongPath(b.Receipt)) {
		b.Errors = append(b.Errors, "收据路径无效")
		return
	}
	current, err := upgradeFileState(ctx, file, true)
	if err != nil {
		b.Errors = append(b.Errors, err.Error())
		return
	}
	if current.Exists && current.SHA == b.ReceiptBefore {
		return
	}
	if current.Exists && (b.ReceiptAfter == "" || current.SHA != b.ReceiptAfter) {
		b.Errors = append(b.Errors, "收据已被其他操作修改")
		return
	}
	if b.ReceiptBackup != "" {
		backup, e := pluginInside(filepath.Dir(b.Manifest), b.ReceiptBackup)
		if e == nil {
			if sha, digestErr := pluginDigest(ctx, backup); digestErr != nil || sha != b.ReceiptBefore {
				e = errors.New("收据备份内容已变化")
			}
		}
		if e == nil {
			e = pluginReplace(ctx, b.Root, backup, file, current.SHA)
		}
		if e != nil {
			b.Errors = append(b.Errors, e.Error())
		}
	} else if b.ReceiptBefore != "" {
		b.Errors = append(b.Errors, "缺少原安装记录备份")
	} else if current.Exists {
		if e := os.Remove(file); e != nil {
			b.Errors = append(b.Errors, e.Error())
		}
	}
}

func (a *App) PluginCloudRestore(game, pkg string) (_ PluginActionResult, logErr error) {
	a.stopPluginStartupScans()
	ctx, end, err := a.repository.beginJob("插件管理器", "恢复上一版本", &logErr)
	if err != nil {
		return PluginActionResult{}, err
	}
	defer end()
	inv, err := a.pluginLocation(game)
	if err != nil {
		return PluginActionResult{}, err
	}
	if err = a.repository.gamesClosed(); err != nil {
		return PluginActionResult{}, err
	}
	history, err := a.PluginHistory(game)
	if err != nil {
		return PluginActionResult{}, err
	}
	for _, batch := range history {
		if batch.Operation == "version_switch" && batch.Status == "completed" && strings.EqualFold(batch.Package, pkg) {
			return a.restorePluginBatch(ctx, inv, &batch)
		}
	}
	return PluginActionResult{}, errors.New("没有可恢复的云端版本切换批次")
}
