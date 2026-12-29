package desktop

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"golang.org/x/sys/windows"
)

func makeRepairGame(t *testing.T, base, game string) string {
	t.Helper()
	path := filepath.Join(base, "整合包 "+game)
	for _, dir := range []string{"UserData/chara/female", "BepInEx", "abdata", "mods"} {
		if err := os.MkdirAll(filepath.Join(path, dir), 0700); err != nil {
			t.Fatal(err)
		}
	}
	upgradeText(t, filepath.Join(path, settingsGameExecutables[game][0]), "")
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		t.Fatal(err)
	}
	return resolved
}

func TestGameDirectoryDiagnostics(t *testing.T) {
	r, _, _, _ := modFixture(t)
	a := &App{repository: r}
	root := t.TempDir()
	kk, kks := makeRepairGame(t, root, "kk"), makeRepairGame(t, root, "kks")
	for _, tc := range []struct{ path, want string }{
		{"", "未设置"}, {filepath.Join(root, "gone"), "不存在"}, {root, "Koikatu.exe"},
		{filepath.Join(kk, "mods"), "子目录"}, {kks, "KKS 游戏目录"},
	} {
		if err := a.checkSoftwareGameRoot("kk", tc.path); err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("check %q: %v", tc.path, err)
		}
	}
	if err := gameDirectoryError(root, &os.PathError{Op: "open", Path: root, Err: windows.ERROR_ACCESS_DENIED}); !strings.Contains(err.Error(), "权限") {
		t.Fatal(err)
	}
	mask, err := windows.GetLogicalDrives()
	if err != nil {
		t.Fatal(err)
	}
	for i := 25; i >= 0; i-- {
		if mask&(1<<i) != 0 {
			continue
		}
		drive := string(rune('A' + i))
		if err := a.checkSoftwareGameRoot("kk", drive+":\\Game\\Koikatu"); err == nil || !strings.Contains(err.Error(), drive+" 盘不可用") {
			t.Fatal(err)
		}
		break
	}
	if err := os.Remove(filepath.Join(kk, "abdata")); err != nil {
		t.Fatal(err)
	}
	if err := a.checkSoftwareGameRoot("kk", kk); err == nil || !strings.Contains(err.Error(), "abdata") {
		t.Fatal(err)
	}
}

func TestGameDirectoryInputAndRecovery(t *testing.T) {
	r, _, _, _ := modFixture(t)
	a := &App{repository: r}
	base := t.TempDir()
	kk, kks := makeRepairGame(t, base, "kk"), makeRepairGame(t, base, "kks")
	exe := filepath.Join(kk, "Koikatu.exe")
	raw := " \ufeff\"" + strings.Replace(exe, "整合包", "整\u200b合包", 1) + "\"\u200e "
	selected, err := a.InspectGamePath("", raw)
	if err != nil || selected.Path != kk || selected.Game != "kk" || selected.Adjusted {
		t.Fatal(selected, err)
	}
	if _, err = a.InspectGamePath("kks", exe); err == nil {
		t.Fatal("wrong edition accepted")
	}
	bad := filepath.Join(kk, "CharaStudio.exe")
	upgradeText(t, bad, "")
	if _, err = a.InspectGamePath("", bad); err == nil {
		t.Fatal("studio executable accepted")
	}
	if _, err = a.SettingsSetPath("kk_root", raw); err != nil || r.configuredPath("kk_root") != kk {
		t.Fatal(err)
	}
	if _, err = a.SettingsSetPath("kk_root", "\ufeff"); err == nil || r.configuredPath("kk_root") != kk {
		t.Fatal("blank input cleared root")
	}
	sub := filepath.Join(kks, "UserData", "chara", "female")
	item, err := a.InspectGamePath("", sub)
	if err != nil || !item.Adjusted || item.Game != "kks" || item.Path != kks {
		t.Fatal(item, err)
	}
	if _, err = a.SettingsSetPath("kks_root", sub); err == nil || r.configuredPath("kks_root") != "" {
		t.Fatal("silently saved parent")
	}
	if _, err = a.UseGameInstall(item.Game, item.Path, item.Previous); err != nil {
		t.Fatal(err)
	}
	if r.configuredPath("kks_mods") != filepath.Join(kks, "mods") {
		t.Fatal("derived paths missing")
	}
}

func TestPreviewGamePathFailureAndSuggestions(t *testing.T) {
	r, _, _, _ := modFixture(t)
	a := &App{repository: r}
	var issue *previewDirectoryError
	_, _, err := a.previewInstallation("kk")
	if !errors.As(err, &issue) || len(issue.roots) != 0 || !strings.Contains(err.Error(), "任一") {
		t.Fatal(err)
	}
	disk := t.TempDir()
	kk := makeRepairGame(t, filepath.Join(disk, "unusual", "nested"), "kk")
	stale := filepath.Join(disk, "gone")
	if err := r.setConfiguredPaths(map[string]string{"kk_root": stale, "kk_female": filepath.Join(kk, "UserData", "chara", "female"), "kk_mods": filepath.Join(kk, "mods")}); err != nil {
		t.Fatal(err)
	}
	_, _, err = a.previewInstallation("kks")
	if !errors.As(err, &issue) || len(issue.roots) != 1 || issue.roots[0].Game != "kk" || issue.roots[0].Path != stale || strings.Contains(err.Error(), "KKS") {
		t.Fatal(err)
	}
	matches := a.GamePathSuggestions()
	if len(matches) != 1 || matches[0].Path != kk || matches[0].Previous != stale || r.configuredPath("kk_root") != stale {
		t.Fatal(matches)
	}
	quick := a.findGames(context.Background(), []string{disk}, nil, nil, false, func(GameSearchResult) {})
	if len(quick.Matches) != 1 || quick.Visited != 0 || quick.Matches[0].Path != kk {
		t.Fatal(quick)
	}
	if _, err := a.UseGameInstall("kk", kk, stale); err != nil {
		t.Fatal(err)
	}
	if game, dir, err := a.previewInstallation("kks"); err != nil || game != "kk" || dir != kk {
		t.Fatal(game, dir, err)
	}
	if len(a.GamePathSuggestions()) != 0 {
		t.Fatal("already configured root offered")
	}
	if _, err := a.UseGameInstall("kk", kk, stale); err == nil {
		t.Fatal("stale confirmation accepted")
	}
}
