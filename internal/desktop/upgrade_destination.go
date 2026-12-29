package desktop

import (
	"errors"
	"path/filepath"
	"strings"
)

// Keep game discovery independent of the upgrade destination. The launcher
// and plugin manager also call upgradeGame and must always get the game root.
func (a *App) upgradeSelectedGame(game string) UpgradeGame {
	return a.upgradeDestination(game, a.upgradePrefs().Destination)
}

func (a *App) upgradeDestination(game, mode string) UpgradeGame {
	target := a.upgradeGame(game)
	target.InstallRoot = target.Root
	if !target.Ready {
		target.InstallRoot = ""
	}
	target.SourceKey = game + "_mods"
	if mode == "repository" {
		dest, e := modDownloadRepository(a.repository)
		target.SourceKey = dest.Key
		target.Root, target.Mods = upgradeLongPath(dest.Root), dest.Root
		target.Separate, target.Ready = true, e == nil
		return target
	}
	// Preserve existing journals under the game root for conventional installs.
	if target.Ready && sameModPath(upgradeLongPath(target.Mods), upgradeLongPath(filepath.Join(target.Root, "mods"))) {
		target.Mods = filepath.Join(target.Root, "mods")
		if _, err := upgradeTarget(target.Root, "mods", false); err == nil {
			return target
		}
	}
	dest, ok := modDownloadRoot(target.Mods)
	target.Root, target.Mods = upgradeLongPath(dest), dest
	target.Separate, target.Ready = true, ok
	return target
}

func (g UpgradeGame) repositoryDestination() bool {
	return g.SourceKey == "mod_repository" || g.SourceKey == "mod_repository_2"
}

func (p *UpgradePlan) matchesDestination(g UpgradeGame) bool {
	return g.Ready && sameModPath(g.Root, p.Root) && (p.SourceKey == "" || p.SourceKey == g.SourceKey && sameModPath(g.Mods, p.Mods))
}

func (a *App) UpgradeSetDestination(mode string) error {
	if mode != "game" && mode != "repository" {
		return errors.New("Mod 升级只能保存到游戏 Mods 或 Mod 仓库")
	}
	if !a.CanLeaveModRepository() {
		return errors.New("请等待当前操作结束")
	}
	if mode == "repository" {
		if _, err := modDownloadRepository(a.repository); err != nil {
			return err
		}
	}
	a.upgrade.mu.Lock()
	defer a.upgrade.mu.Unlock()
	if a.upgrade.active {
		return errors.New("请等待当前升级结束")
	}
	prefs := a.upgradePrefs()
	prefs.Destination = mode
	if err := a.saveUpgradePrefs(prefs); err != nil {
		return err
	}
	a.upgrade.plan, a.upgrade.retry = nil, nil
	return nil
}

func (g UpgradeGame) indexSource() ModSource {
	if g.repositoryDestination() {
		return ModSource{Key: g.SourceKey, Label: "Mod 仓库", Game: "repository", Root: g.Mods}
	}
	return ModSource{Key: g.Game + "_mods", Label: strings.ToUpper(g.Game) + " Mods", Game: g.Game, Root: g.Mods}
}
