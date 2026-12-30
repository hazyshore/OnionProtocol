package desktop

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// The selected folder bounds the input. Output uses the owning Mods or
// repository root, or the selected directory for standalone folders.
type modAuthorFolder struct {
	root   string
	info   os.FileInfo
	source ModSource
}

func (r *modRepository) resolveAuthorFolder(path string, sources []ModSource) (*modAuthorFolder, error) {
	if !filepath.IsAbs(path) {
		return nil, errors.New("请选择要整理的文件夹")
	}
	root, err := filepath.EvalSymlinks(path)
	if err != nil {
		return nil, err
	}
	// On Windows os.Stat may look up the file ID lazily by name. Capture
	// the ID from an open handle before the preview can become stale.
	dir, err := os.Open(root)
	if err != nil {
		return nil, err
	}
	info, err := dir.Stat()
	_ = dir.Close()
	if err != nil || !info.IsDir() || sameModPath(root, filepath.Dir(root)) {
		return nil, errors.New("请选择可访问的文件夹，不能直接整理磁盘根目录")
	}
	folder := &modAuthorFolder{root: root, info: info}
	for _, source := range sources {
		if source.Root == "" && (source.Game == "kk" || source.Game == "kks") {
			if game := r.configuredPath(source.Game + "_root"); game != "" {
				source.Root = filepath.Join(game, "mods")
			}
		}
		if source.Root == "" {
			continue
		}
		base, err := filepath.EvalSymlinks(source.Root)
		if err != nil {
			base = source.Root
		}
		if _, err := modRelative(root, base); err == nil {
			return nil, fmt.Errorf("所选目录包含 %s，请直接选择要整理的子目录", source.Label)
		}
		rel, err := filepath.Rel(base, root)
		if err != nil || !filepath.IsLocal(rel) {
			continue
		}
		if folder.source.Key != "" {
			return nil, errors.New("所选目录同时属于多个 Mod 来源，请先检查来源设置")
		}
		folder.source = source
		folder.root = filepath.Join(source.Root, rel)
	}
	if folder.source.Key == "" {
		folder.source = ModSource{Root: root, Game: "repository", Label: "指定文件夹"}
	}
	return folder, nil
}

func (a *App) ModRepositoryPlanFolder(path string, rules ModRules) (_ ModPlan, logErr error) {
	r := a.repository
	ctx, done, err := r.beginJob("Mod 仓库", "预览指定文件夹的作者整理", &logErr)
	if err != nil {
		return ModPlan{}, err
	}
	defer done()
	db, err := r.connection()
	if err != nil {
		return ModPlan{}, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return ModPlan{}, err
	}
	folder, err := r.resolveAuthorFolder(path, sources)
	if err != nil {
		return ModPlan{}, err
	}
	if err := validateModRules(rules); err != nil {
		return ModPlan{}, err
	}
	scope := folder.source
	scope.Root = folder.root
	// Selecting an existing output or archive directly must not nest it again.
	if inManagedModFolder(folder.root) || insideAuthorPack(folder.root) {
		return ModPlan{}, errors.New("所选文件夹位于归档或整理目录内，请选择其他文件夹")
	}
	if folder.source.Key == "" && slices.ContainsFunc(strings.Split(filepath.ToSlash(folder.root), "/"), func(s string) bool { return strings.EqualFold(s, oldAuthorRoot) }) {
		return ModPlan{}, errors.New("请选择旧整理目录的上级文件夹，或先配置所属的游戏 Mods 或仓库目录")
	}
	scan, _, err := r.collectSource(ctx, db, scope, func(_ string, current, total int, file string) {
		r.report("扫描指定文件夹", current, total, file)
	}, false)
	if err != nil {
		return ModPlan{}, err
	}
	// One row per physical file, including duplicate GUIDs but not migration aliases.
	mods := scan.Duplicates
	for guid, m := range scan.Index {
		if guid == m.GUID {
			mods = append(mods, m)
		}
	}
	slices.SortFunc(mods, func(a, b modManifest) int { return strings.Compare(a.Relative, b.Relative) })
	plan := newModPlan("author")
	plan.folder = folder
	plan.OutputRoot = folder.source.Root
	paths := r.authorPackPaths(ctx)
	plan.Warnings = append(plan.Warnings, scan.Bad...)
	for i, m := range mods {
		if err := ctx.Err(); err != nil {
			return ModPlan{}, err
		}
		if i%25 == 0 {
			r.report("正在生成整理预览", i+1, len(mods), m.File)
		}
		relative, err := modRelative(folder.source.Root, m.Path)
		if err != nil {
			return ModPlan{}, err
		}
		local := m.Relative
		m.Relative = relative
		item := authorPlanItem(m, folder.source, rules, paths)
		item.Relative = local
		if reason := authorProtection(rules, scope, local); item.Status != "index_error" && reason != "" {
			item.Status, item.Reason, item.Destination = "protected", reason, ""
		}
		plan.append(item)
	}
	if len(mods) == 0 && len(plan.Warnings) == 0 {
		return ModPlan{}, errors.New("所选文件夹及其子目录中未找到 Mod")
	}
	return r.storePlan(plan), nil
}

func (a *App) ModRepositoryRevealPlanItem(id string, index int) error {
	r := a.repository
	r.mu.Lock()
	plan, ok := r.plans[id]
	r.mu.Unlock()
	if !ok || index < 0 || index >= len(plan.Items) {
		return errors.New("请重新生成预览")
	}
	item := plan.Items[index]
	return showModFile(ModRow{Root: item.sourceRoot.Root, Path: item.Path})
}
