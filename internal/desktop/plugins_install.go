package desktop

import (
	"archive/zip"
	"context"
	"errors"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
)

const pluginInstallLimit = int64(2 << 30)

type PluginInstallItem struct {
	ID        string `json:"id"`
	Relative  string `json:"relative"`
	Target    string `json:"target"`
	Status    string `json:"status"`
	GUID      string `json:"guid"`
	Version   string `json:"version"`
	Message   string `json:"message,omitempty"`
	Supported bool   `json:"supported"`
	Selected  bool   `json:"selected"`
	Entry     bool   `json:"entrypoint"`
	role      string
	stage     string
	sha       string
	expected  upgradeFile
	previous  PluginRecord
	candidate *PluginRecord
	guids     []string
}
type PluginInstallPlan struct {
	ID               string              `json:"id"`
	Game             string              `json:"game"`
	Source           string              `json:"source"`
	Items            []PluginInstallItem `json:"items"`
	Warnings         []string            `json:"warnings"`
	Blockers         []string            `json:"blockers"`
	Cloud            bool                `json:"cloud"`
	Action           string              `json:"action"`
	TargetVersion    string              `json:"targetVersion,omitempty"`
	root, base, temp string
	known            map[string]upgradeFile
	release          *PluginCloudRelease
	receipt          *pluginReceipt
	receiptState     upgradeFile
	obsolete         []pluginObsoleteFile
	adoption         []PluginRecord
}
type pluginObsoleteFile struct {
	path     string
	expected upgradeFile
}
type pluginMember struct {
	name string
	size int64
	open func() (io.ReadCloser, error)
}

func (a *App) pluginOpenMembers(ctx context.Context, file string) ([]pluginMember, func(), error) {
	empty := func() {}
	if pluginDLL(filepath.Base(file)) {
		st, err := os.Lstat(file)
		if err != nil {
			return nil, empty, err
		}
		return []pluginMember{{filepath.Base(file), st.Size(), func() (io.ReadCloser, error) { return os.Open(file) }}}, empty, nil
	}
	if upgradeIsSeven(file) {
		files, err := a.upgradeSevenFiles(ctx, file, "", true)
		if err != nil {
			return nil, empty, err
		}
		out := []pluginMember{}
		for _, item := range files {
			addr := item.URL
			out = append(out, pluginMember{item.Path, item.Size, func() (io.ReadCloser, error) { return a.upgradeOpen(ctx, nil, addr) }})
		}
		return out, empty, nil
	}
	if !strings.EqualFold(filepath.Ext(file), ".zip") {
		return nil, empty, errors.New("请选择 DLL、ZIP、7z 或 RAR 插件包")
	}
	reader, err := zip.OpenReader(file)
	if err != nil {
		return nil, empty, err
	}
	close := func() { _ = reader.Close() }
	var out []pluginMember
	seen := map[string]bool{}
	for _, m := range reader.File {
		name, err := upgradeRelative(m.Name, false)
		key := strings.ToLower(name)
		if err != nil || seen[key] || m.Flags&1 != 0 || m.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			close()
			return nil, empty, errors.New("压缩包包含加密、链接或不安全路径")
		}
		seen[key] = true
		if m.FileInfo().IsDir() {
			continue
		}
		if !m.Mode().IsRegular() || m.UncompressedSize64 > uint64(pluginInstallLimit) {
			close()
			return nil, empty, errors.New("插件包文件格式或大小无效")
		}
		out = append(out, pluginMember{name, int64(m.UncompressedSize64), m.Open})
	}
	return out, close, nil
}

func pluginManagedRelative(name string) bool {
	key := strings.ToLower(name)
	return strings.HasPrefix(key, "plugins/") || strings.HasPrefix(key, "patchers/") || strings.HasPrefix(key, "config/")
}
func pluginNormalizeMembers(members []pluginMember) string {
	base := ""
	for _, m := range members {
		for i, part := range strings.Split(m.name, "/") {
			if strings.EqualFold(part, "BepInEx") {
				parts := strings.Split(m.name, "/")
				if i == len(parts)-1 {
					break
				}
				prefix := strings.Join(parts[:i+1], "/")
				if base == "" || strings.Count(prefix, "/") < strings.Count(base, "/") {
					base = prefix
				}
				break
			}
		}
	}
	return base
}

func (a *App) PluginPrepareInstall(game, source string) (_ PluginInstallPlan, logErr error) {
	ctx, done, err := a.repository.beginJob("插件管理器", "准备本地插件安装", &logErr)
	if err != nil {
		return PluginInstallPlan{}, err
	}
	defer done()
	inv := a.PluginInventory(game)
	if !inv.Scanned {
		return PluginInstallPlan{}, errors.New("请先扫描本地插件")
	}
	plan, err := a.buildPluginInstall(ctx, inv, source, nil)
	if err != nil {
		return plan, err
	}
	a.storePluginPlan(&plan)
	return plan, nil
}
func (a *App) storePluginPlan(plan *PluginInstallPlan) {
	a.plugins.mu.Lock()
	old := a.plugins.plan
	a.plugins.plan = plan
	a.plugins.mu.Unlock()
	if old != nil && old.temp != "" {
		_ = os.RemoveAll(old.temp)
	}
}
func (a *App) PluginDiscardInstall(id string) {
	a.plugins.mu.Lock()
	plan := a.plugins.plan
	if plan != nil && plan.ID == id {
		a.plugins.plan = nil
	} else {
		plan = nil
	}
	a.plugins.mu.Unlock()
	if plan != nil {
		_ = os.RemoveAll(plan.temp)
	}
}
func (a *App) closePluginDrafts() {
	a.plugins.mu.Lock()
	defer a.plugins.mu.Unlock()
	if a.plugins.plan != nil {
		_ = os.RemoveAll(a.plugins.plan.temp)
	}
	if a.plugins.draft != nil {
		_ = os.RemoveAll(a.plugins.draft.temp)
	}
}

func (a *App) buildPluginInstall(ctx context.Context, inv PluginInventory, raw string, release *PluginCloudRelease) (PluginInstallPlan, error) {
	plan := PluginInstallPlan{ID: shareID(), Game: inv.Game, Items: []PluginInstallItem{}, Warnings: []string{}, Blockers: []string{}, Cloud: release != nil, root: inv.root, base: inv.BepInEx, known: map[string]upgradeFile{}, release: release}
	source, err := sharePath(raw)
	if err != nil {
		return plan, err
	}
	st, err := os.Lstat(source)
	if err != nil || !st.Mode().IsRegular() {
		return plan, errors.New("安装源不是普通文件")
	}
	plan.Source = filepath.Base(source)
	members, close, err := a.pluginOpenMembers(ctx, source)
	if err != nil {
		return plan, err
	}
	defer close()
	if len(members) == 0 || len(members) > 4096 {
		return plan, errors.New("插件包文件数量无效")
	}
	var signed map[string]pluginSignedFile
	if release != nil {
		signed, err = pluginValidateSignedPackage(members, *release, inv.Game)
		if err != nil {
			return plan, err
		}
	}
	temp, err := os.MkdirTemp("", "onion-plugin-plan-")
	if err != nil {
		return plan, err
	}
	plan.temp = temp
	ok := false
	defer func() {
		if !ok {
			_ = os.RemoveAll(temp)
		}
	}()
	base := pluginNormalizeMembers(members)
	seen := map[string]bool{}
	var dlls []string
	total := int64(0)
	for _, m := range members {
		if err := ctx.Err(); err != nil {
			return plan, err
		}
		total += m.size
		if m.size < 0 || total > pluginInstallLimit {
			return plan, errors.New("插件包解压大小超过限制")
		}
		var relative string
		if release != nil {
			relative = strings.TrimPrefix(m.name, "payload/BepInEx/")
			if _, present := signed[strings.ToLower(relative)]; !present {
				continue
			}
		} else if base != "" {
			relative, _ = upgradeUnderPrefix(m.name, base)
		} else if pluginDLL(path.Base(m.name)) {
			relative = "plugins/Installed by OnionProtocol/" + pluginEnabledName(path.Base(m.name))
		}
		item := PluginInstallItem{ID: shareID(), Relative: m.name, Status: "unsupported"}
		if !pluginManagedRelative(relative) {
			plan.Items = append(plan.Items, item)
			continue
		}
		item.Relative = "BepInEx/" + relative
		key := strings.ToLower(relative)
		if seen[key] {
			return plan, errors.New("多个文件映射到同一安装路径")
		}
		seen[key] = true
		item.stage, err = upgradeTarget(temp, relative, false)
		if err != nil {
			return plan, err
		}
		item.Target, err = upgradeTarget(inv.BepInEx, relative, false)
		if err != nil {
			return plan, err
		}
		if err = pluginEnsureParent(temp, item.stage); err != nil {
			return plan, err
		}
		err = shareWriteNew(item.stage, func(out *os.File) error {
			in, err := m.open()
			if err != nil {
				return err
			}
			defer in.Close()
			n, err := io.Copy(out, io.LimitReader(shareReader{ctx, in}, m.size+1))
			if err == nil && n != m.size {
				return errors.New("包内文件长度不符")
			}
			return err
		})
		if err != nil {
			return plan, err
		}
		item.sha, err = pluginDigest(ctx, item.stage)
		if err != nil {
			return plan, err
		}
		if release != nil && signed[key].SHA != item.sha {
			return plan, errors.New("云端包内文件 SHA-256 不符")
		}
		if release != nil {
			item.Entry, item.role = signed[key].Entry, signed[key].Role
		}
		item.expected, err = upgradeFileState(ctx, item.Target, true)
		if err != nil {
			return plan, err
		}
		item.Supported, item.Selected, item.Status = true, true, "new"
		if item.expected.Exists {
			item.Selected = false
			if item.expected.SHA == item.sha {
				item.Status, item.Supported = "same_hash", false
			} else {
				item.Status = "path_conflict"
			}
		}
		if pluginDLL(path.Base(relative)) {
			dlls = append(dlls, item.stage)
		}
		plan.Items = append(plan.Items, item)
	}
	if len(dlls) > 0 {
		if err := pluginStageReferenceAssemblies(ctx, inv.BepInEx, temp); err != nil {
			return plan, err
		}
	}
	candidates, err := a.pluginMetadata(ctx, temp, dlls)
	if err != nil {
		return plan, err
	}
	pluginGraph(candidates, inv.Game)
	index := map[string][]PluginRecord{}
	for _, p := range inv.Records {
		plan.known[normalizedModKey(p.Path)] = p.snapshot
		for _, guid := range pluginGUIDs(p) {
			key := strings.ToLower(guid)
			if !slices.ContainsFunc(index[key], func(old PluginRecord) bool { return old.ID == p.ID }) {
				index[key] = append(index[key], p)
			}
		}
	}
	byPath := map[string]PluginRecord{}
	for _, p := range candidates {
		byPath[normalizedModKey(p.Path)] = p
	}
	for i := range plan.Items {
		item := &plan.Items[i]
		p, found := byPath[normalizedModKey(item.stage)]
		if !found {
			continue
		}
		item.GUID, item.Version, item.guids = p.GUID, p.Version, pluginGUIDs(p)
		item.candidate = &p
		if !item.Supported {
			continue
		}
		if p.Error != "" && p.Kind == "error" {
			item.Selected, item.Status, item.Message = false, "parse_error", p.Error
			continue
		}
		var previous []PluginRecord
		for _, guid := range item.guids {
			for _, old := range index[strings.ToLower(guid)] {
				if !slices.ContainsFunc(previous, func(match PluginRecord) bool { return old.ID == match.ID }) {
					previous = append(previous, old)
				}
			}
		}
		if release != nil {
			continue
		}
		switch len(previous) {
		case 1:
			item.previous = previous[0]
			item.Selected = false
			order, known := pluginVersionOrder(p.Version, previous[0].Version)
			switch {
			case !known:
				item.Status = "guid_conflict"
			case order < 0:
				item.Status = "downgrade"
			case order > 0:
				item.Status = "upgrade"
			default:
				item.Status = "same_version"
			}
		default:
			if len(previous) > 1 {
				item.Selected, item.Supported, item.Status = false, false, "guid_conflict"
			}
		}
		var missing []string
		for _, guid := range p.Missing {
			if len(index[strings.ToLower(guid)]) == 0 {
				missing = append(missing, guid)
			}
		}
		if len(missing) > 0 {
			item.Selected, item.Message = false, "缺少："+strings.Join(missing, "、")
			if item.Status == "new" {
				item.Status = "missing_dependency"
			}
		}
	}
	if release != nil {
		if err = a.preparePluginSwitch(ctx, inv, &plan, candidates, *release); err != nil {
			return plan, err
		}
		if err = plan.checkProtection(inv, plan.Items); err != nil {
			pluginAddText(&plan.Blockers, err.Error())
		}
	} else {
		count := map[string]int{}
		for _, item := range plan.Items {
			for _, guid := range item.guids {
				count[strings.ToLower(guid)]++
			}
		}
		for i := range plan.Items {
			item := &plan.Items[i]
			if item.Supported && slices.ContainsFunc(item.guids, func(guid string) bool { return count[strings.ToLower(guid)] > 1 }) {
				item.Status, item.Selected = "guid_conflict", false
				var duplicates []string
				for _, guid := range item.guids {
					if count[strings.ToLower(guid)] > 1 {
						duplicates = append(duplicates, guid)
					}
				}
				item.Message = strings.Join(duplicates, "、")
			}
		}
	}
	ok = true
	return plan, nil
}

func (a *App) PluginApplyInstall(id string, selected []string, confirm bool) (_ PluginActionResult, logErr error) {
	a.stopPluginStartupScans()
	ctx, done, err := a.repository.beginJob("插件管理器", "安装插件", &logErr)
	if err != nil {
		return PluginActionResult{}, err
	}
	defer done()
	a.plugins.mu.Lock()
	plan := a.plugins.plan
	if plan == nil || plan.ID != id {
		a.plugins.mu.Unlock()
		return PluginActionResult{}, errors.New("安装预览已失效")
	}
	if len(plan.Blockers) > 0 || plan.Cloud && !confirm {
		a.plugins.mu.Unlock()
		return PluginActionResult{}, errors.New("请解决安装预览中的问题并确认")
	}
	a.plugins.plan = nil
	a.plugins.mu.Unlock()
	defer os.RemoveAll(plan.temp)
	inv, err := a.pluginLocation(plan.Game)
	if err != nil || inv.BepInEx != plan.base || inv.root != plan.root {
		return PluginActionResult{}, errors.New("游戏路径已变化，请重新预览")
	}
	if err = a.repository.gamesClosed(); err != nil {
		return PluginActionResult{}, err
	}
	wanted := map[string]bool{}
	for _, id := range selected {
		wanted[id] = true
	}
	var apply []PluginInstallItem
	owned, guids := map[string]bool{}, map[string]string{}
	for _, item := range plan.Items {
		if plan.release != nil {
			if item.stage != "" {
				owned[normalizedModKey(item.Target)] = true
			}
			if item.Supported {
				wanted[item.ID] = true
			}
		}
		if !wanted[item.ID] {
			continue
		}
		delete(wanted, item.ID)
		if !item.Supported || item.Status != "new" && !confirm {
			return PluginActionResult{}, errors.New("请确认所选安装项")
		}
		for _, guid := range item.guids {
			key := strings.ToLower(guid)
			if other := guids[key]; other != "" && other != item.ID && !plan.Cloud {
				return PluginActionResult{}, errors.New("一次安装不能保留两个同 GUID 插件")
			}
			guids[key] = item.ID
		}
		owned[normalizedModKey(item.Target)] = true
		apply = append(apply, item)
	}
	if len(wanted) > 0 || len(apply) == 0 && plan.release == nil {
		return PluginActionResult{}, errors.New("请选择可安装文件")
	}
	current, err := pluginDiscover(ctx, inv.BepInEx, []string{".", "plugins", "patchers"})
	if err != nil {
		return PluginActionResult{}, err
	}
	if len(current) != len(plan.known) {
		return PluginActionResult{}, errors.New("插件目录已变化，请重新预览")
	}
	for _, file := range current {
		state, err := upgradeFileState(ctx, file, true)
		prior := plan.known[normalizedModKey(file)]
		if err != nil || state != prior {
			return PluginActionResult{}, errors.New("插件目录已变化，请重新预览")
		}
	}
	currentInventory := a.PluginInventory(plan.Game)
	if !currentInventory.Scanned || len(currentInventory.Records) != len(plan.known) {
		return PluginActionResult{}, errors.New("插件目录已变化，请重新预览")
	}
	for _, p := range currentInventory.Records {
		if p.snapshot != plan.known[normalizedModKey(p.Path)] {
			return PluginActionResult{}, errors.New("插件目录已变化，请重新预览")
		}
	}
	if err = plan.checkProtection(currentInventory, apply); err != nil {
		return PluginActionResult{}, err
	}
	op := "install"
	if plan.release != nil {
		op = "version_switch"
	}
	b, err := newPluginBatch(inv, op)
	if err != nil {
		return PluginActionResult{}, err
	}
	var opErr error
	for _, old := range plan.adoption {
		if owned[normalizedModKey(old.Path)] {
			continue
		}
		if opErr = pluginCommitFile(ctx, &b, old.Path, "", old.snapshot, ""); opErr != nil {
			break
		}
		owned[normalizedModKey(old.Path)] = true
	}
	for i, item := range apply {
		if opErr != nil {
			break
		}
		a.repository.report("正在安装插件", i, len(apply), path.Base(item.Relative))
		stage, e := pluginInside(plan.temp, item.stage)
		if e != nil {
			opErr = e
			break
		}
		if sha, e := pluginDigest(ctx, stage); e != nil || sha != item.sha {
			opErr = errors.New("暂存文件已变化")
			break
		}
		if item.previous.Path != "" && !owned[normalizedModKey(item.previous.Path)] {
			if e := pluginCommitFile(ctx, &b, item.previous.Path, "", item.previous.snapshot, ""); e != nil {
				opErr = e
				break
			}
			owned[normalizedModKey(item.previous.Path)] = true
		}
		if e := pluginCommitFile(ctx, &b, item.Target, stage, item.expected, item.sha); e != nil {
			opErr = e
			break
		}
	}
	if opErr == nil && plan.release != nil {
		opErr = a.commitPluginReceipt(ctx, &b, *plan)
		if opErr == nil {
			var installed PluginInventory
			installed, opErr = a.scanPluginInventory(ctx, plan.Game)
			if opErr == nil {
				opErr = pluginVerifyInstalled(installed, *plan)
			}
			if opErr == nil {
				return a.finishPluginActionWithInventory(ctx, inv, &b, nil, &installed)
			}
		}
	}
	return a.finishPluginAction(ctx, inv, &b, opErr)
}

func pluginStageReferenceAssemblies(ctx context.Context, source, temp string) error {
	core, err := upgradeTarget(source, "core", false)
	if err != nil {
		return err
	}
	files, err := os.ReadDir(core)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	for _, file := range files {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if !file.Type().IsRegular() || !strings.EqualFold(filepath.Ext(file.Name()), ".dll") {
			continue
		}
		dst, err := upgradeTarget(temp, "core/"+file.Name(), false)
		if err != nil {
			return err
		}
		if err = pluginEnsureParent(temp, dst); err != nil {
			return err
		}
		if err = shareWriteNew(dst, func(out *os.File) error { return pluginCopy(ctx, filepath.Join(core, file.Name()), out) }); err != nil {
			return err
		}
	}
	return nil
}

func pluginCommitFile(ctx context.Context, b *PluginBatch, target, stage string, expected upgradeFile, newSHA string) error {
	file, err := pluginInside(b.BepInEx, target)
	if err != nil {
		return err
	}
	state, err := upgradeFileState(ctx, file, true)
	if err != nil || state != expected {
		return errors.New("安装目标已变化，请重新预览")
	}
	rel, err := modRelative(b.BepInEx, file)
	if err != nil {
		return err
	}
	item := PluginOperationItem{Source: file, Target: file, Status: "pending", Before: expected.SHA, After: newSHA}
	if expected.Exists {
		item.Backup = filepath.Join(filepath.Dir(b.Manifest), "files", rel)
		if err = pluginEnsureParent(b.Root, item.Backup); err != nil {
			return err
		}
		if err = shareWriteNew(item.Backup, func(dst *os.File) error { return pluginCopy(ctx, file, dst) }); err != nil {
			return err
		}
		if sha, err := pluginDigest(ctx, item.Backup); err != nil || sha != expected.SHA {
			return errors.New("备份校验失败")
		}
	}
	b.Items = append(b.Items, item)
	if err = savePluginBatch(b); err != nil {
		return err
	}
	if stage == "" {
		if sha, err := pluginDigest(ctx, file); err != nil || sha != expected.SHA {
			return errors.New("待替换文件已变化")
		}
		err = os.Remove(file)
	} else {
		err = pluginReplace(ctx, b.Root, stage, file, expected.SHA)
	}
	if err != nil {
		return err
	}
	b.Items[len(b.Items)-1].Status = "completed"
	return savePluginBatch(b)
}
