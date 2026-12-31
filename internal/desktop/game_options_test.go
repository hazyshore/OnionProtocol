package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestGameManuals(t *testing.T) {
	a, root, _ := upgradeFixture(t)
	for _, file := range []string{"manual/お読み下さい.html", "manual/使用说明_中文.html", "manual/manual_en.html", "manual_s/工作室手册.htm", "manual_v/index.HTML", "manual_vt/readme.html.exe", "manual_vt/img/index.html"} {
		upgradeText(t, filepath.Join(root, file), "test")
	}
	menu, err := a.GameMenu("kk")
	if err != nil || len(menu.Manuals) != 3 || !menu.Manuals["main"] || !menu.Manuals["studio"] || !menu.Manuals["vr"] {
		t.Fatal(menu.Manuals, err)
	}
	for lang, want := range map[string]string{"zh-CN": "使用说明_中文.html", "ja-JP": "お読み下さい.html", "en-US": "manual_en.html"} {
		if got := filepath.Base(gameManual(root, "main", lang)); got != want {
			t.Fatal(lang, got)
		}
	}
	if a.OpenGameManual("kk", root, "../manual") == nil || a.OpenGameManual("kk", root+"2", "main") == nil {
		t.Fatal("accepted invalid target or stale root")
	}
}

func TestGameOptionConfigs(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	root := a.upgradeGame("kk").Root
	base := filepath.Join(root, "BepInEx")
	file := filepath.Join(base, "config", "BepInEx.cfg")
	const cfg = "\ufeff[Logging.Console]\r\nEnabled  =  false \r\n[Logging.Disk]\r\nEnabled = false\r\n"
	upgradeText(t, file, cfg)
	upgradeText(t, filepath.Join(base, "patchers", "KK_SFW_Patcher.dll"), "fixture")
	marker := filepath.Join(base, "LauncherEN", "ilikebleeding.txt")
	upgradeText(t, marker, "original")
	read := func(id string) GameOption {
		t.Helper()
		menu, err := a.GameMenu("kk")
		if err != nil || menu.Options[id].Revision == "" {
			t.Fatal(id, menu.Options, err)
		}
		return menu.Options[id]
	}
	toggle := func(id string) {
		t.Helper()
		before := read(id)
		if err := a.SaveGameOption("kk", root, id, before.Revision, !before.Enabled, false); err != nil {
			t.Fatal(id, err)
		}
		after := read(id)
		if after.Enabled == before.Enabled || after.Revision == before.Revision {
			t.Fatal(id, after)
		}
	}
	old := read("console")
	if old.Enabled || read("sfw").Enabled || !read("experimental").Enabled {
		t.Fatal("wrong initial state")
	}
	if a.SaveGameOption("kk", root+"2", "sfw", "missing", true, false) == nil || a.SaveGameOption("kk", root, "../config", "missing", true, false) == nil {
		t.Fatal("accepted invalid request")
	}
	toggle("console")
	upgradeAssertFile(t, file, strings.Replace(cfg, "false", "true", 1))
	upgradeText(t, file, cfg+"# external edit")
	if a.SaveGameOption("kk", root, "console", old.Revision, true, false) == nil {
		t.Fatal("overwrote external changes")
	}
	upgradeAssertFile(t, file, cfg+"# external edit")
	toggle("sfw")
	toggle("sfw")
	upgradeAssertFile(t, filepath.Join(base, "config", "KK_SFW.cfg"), "[General]\r\n\r\nDisable NSFW content = false\r\n")
	toggle("experimental")
	if _, err := os.Stat(marker); !os.IsNotExist(err) {
		t.Fatal(err)
	}
	for name, want := range map[string]string{"ilikebleeding.txt": "original", "BepInEx.cfg": cfg} {
		files, err := filepath.Glob(filepath.Join(root, gameBackupDir, "*", name))
		if err != nil || len(files) != 1 {
			t.Fatal(files, err)
		}
		upgradeAssertFile(t, files[0], want)
	}
	toggle("experimental")
	for _, bad := range []string{"[Logging.Disk]\nEnabled = true", "[Logging.Console]\nEnabled=1", "[Logging.Console]\nEnabled=true\nEnabled=false"} {
		upgradeText(t, file, bad)
		menu, _ := a.GameMenu("kk")
		if _, ok := menu.Options["console"]; ok {
			t.Fatal("accepted malformed configuration", bad)
		}
	}
}

func TestGameOptionPlugins(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	root := a.upgradeGame("kk").Root
	base := filepath.Join(root, "BepInEx")
	dir := filepath.Join(base, "plugins", "nested")
	inv := PluginInventory{Ready: true, Scanned: true, Game: "kk", root: root, BepInEx: base}
	for _, name := range []string{"KK_RimRemover.dl_", "KK_Autosave.dll.disabled", "PostProcessingEffect.dll", "PostProcessingRuntime.dll", "KK_Save_PostProcessingEffects.dll"} {
		path := filepath.Join(dir, name)
		upgradeText(t, path, "fixture")
		record := PluginRecord{Enabled: strings.HasSuffix(name, ".dll")}
		if err := pluginFinalizeRecord(context.Background(), base, path, &record); err != nil {
			t.Fatal(err)
		}
		if name == "PostProcessingRuntime.dll" {
			record.UsedBy = []string{"dependent"}
		}
		inv.Records = append(inv.Records, record)
	}
	a.plugins.inventories = map[string]PluginInventory{"kk": inv}
	menu, err := a.GameMenu("kk")
	opts := menu.Options
	if err != nil || len(opts) != 3 || !opts["post"].Enabled || opts["rim"].Enabled || opts["autosave"].Enabled {
		t.Fatal(opts, err)
	}
	if a.SaveGameOption("kk", root, "post", opts["post"].Revision, false, false) == nil {
		t.Fatal("ignored plugin dependencies")
	}
	if err = a.SaveGameOption("kk", root, "post", opts["post"].Revision, false, true); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"PostProcessingEffect.dl_", "PostProcessingRuntime.dl_", "KK_Save_PostProcessingEffects.dll"} {
		upgradeAssertFile(t, filepath.Join(dir, name), "fixture")
	}
	inv.Records = append(inv.Records, inv.Records[0])
	stale, rescan := gameOptions(inv)
	if !rescan || stale["post"].Revision != "" {
		t.Fatal("stale inventory after rename")
	}
	if _, ok := stale["rim"]; ok {
		t.Fatal("ambiguous DLL")
	}
}
