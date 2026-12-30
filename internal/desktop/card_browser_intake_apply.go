package desktop

import (
	"errors"
	"path/filepath"
	"strings"
)

func (c CardIntakeCard) folders(mode string) (cards, mods string) {
	switch mode {
	case "package":
		return filepath.Join(c.Package, "卡片"), filepath.Join(c.Package, "mods")
	case "flat":
		return ".", "mods"
	default:
		game, _, _ := strings.Cut(filepath.ToSlash(c.Category), "/")
		return c.Category, filepath.Join(game, "mods")
	}
}

func (a *App) applyIntake(s *cardIntakeState, id string, ids []string, target, mode string, mods bool) (out CardIntakeResult, err error) {
	if mode != "category" && mode != "package" && mode != "flat" {
		return out, errors.New("请选择归类方式")
	}
	target = upgradeLongPath(filepath.Clean(target))
	stat, err := browserTransferInfo(target)
	if err != nil || !stat.IsDir() {
		return out, errors.New("请选择已有的卡库文件夹，不能使用磁盘根目录或链接")
	}
	if len(ids) == 0 {
		return out, errors.New("请至少选择一张卡片")
	}
	s.mu.Lock()
	j := s.job
	if j == nil || j.busy || id != j.ID || len(ids) > len(j.Cards) {
		s.mu.Unlock()
		return out, errors.New("收录清单已过期，请重新选择")
	}
	unique := map[string]bool{}
	for _, key := range ids {
		if _, ok := j.byID[key]; !ok || unique[key] {
			s.mu.Unlock()
			return out, errors.New("卡片选择无效")
		}
		unique[key] = true
	}
	if j.archives.dir != "" {
		if _, inside := modRelative(j.archives.dir, target); inside == nil || sameModPath(target, j.archives.dir) {
			s.mu.Unlock()
			return out, errors.New("不能收录到解压临时目录")
		}
	}
	j.busy = true
	s.mu.Unlock()
	keep := true
	defer func() { s.finish(j, keep) }()
	// The batch is a library operation. Game installation only happens in
	// the separately confirmed, GUID-checked single-card workflow.
	var protected []string
	for _, key := range []string{"kk_mods", "kks_mods"} {
		if dir := a.repository.configuredPath(key); dir != "" {
			protected = append(protected, upgradeLongPath(dir))
		}
	}
	check := func(path string) error {
		for _, root := range protected {
			if _, e := modRelative(root, path); e == nil || sameModPath(root, path) {
				return errors.New("请选择卡库目录，游戏 Mods 目录请通过单卡补全写入")
			}
		}
		return nil
	}
	for _, key := range ids {
		cardDir, modDir := j.Cards[j.byID[key]].folders(mode)
		if err := check(filepath.Join(target, cardDir)); err != nil {
			return out, err
		}
		if mods {
			if err := check(filepath.Join(target, modDir)); err != nil {
				return out, err
			}
		}
	}
	out.Destination = target
	keep = false
	// Resolve any same-name differences without ever moving an original.
	copyOne := func(source shareInputFile, relative string, mod bool) bool {
		if j.ctx.Err() != nil {
			return false
		}
		if err := safeModDir(target, relative); err != nil {
			out.Warnings = append(out.Warnings, filepath.Base(source.rel)+" · "+err.Error())
			return false
		}
		dest := filepath.Join(target, relative, filepath.Base(source.rel))
		_, copied, err := shareCopy(j.ctx, source, dest, "intake", true, nil)
		if err != nil {
			out.Warnings = append(out.Warnings, filepath.Base(source.rel)+" · "+err.Error())
			return false
		}
		if !copied {
			out.Skipped++
		} else if mod {
			out.Mods++
		} else {
			out.Cards++
		}
		return true
	}
	saved := map[string]bool{}
	for i, key := range ids {
		if j.ctx.Err() != nil {
			break
		}
		card := j.Cards[j.byID[key]]
		s.report(j, "正在收录 "+card.Name, i+1, len(ids))
		cardDir, modDir := card.folders(mode)
		if !copyOne(card.input, cardDir, false) || !mods {
			continue
		}
		for _, idx := range card.Mods {
			if j.ctx.Err() != nil {
				break
			}
			m := j.Mods[idx]
			dest := filepath.Join(modDir, cleanModName(m.manifest.Author, "Unknown", 80))
			k := normalizedModKey(dest) + "\x00" + normalizedModKey(m.input.path())
			if saved[k] {
				continue
			}
			saved[k] = copyOne(m.input, dest, true)
		}
	}
	if j.ctx.Err() != nil {
		out.Warnings = append(out.Warnings, "已停止收录，已完成的文件保留在目标目录。")
	}
	if out.Cards+out.Skipped > 0 {
		a.library.refreshBrowserPaths([]string{target})
	}
	return out, nil
}
