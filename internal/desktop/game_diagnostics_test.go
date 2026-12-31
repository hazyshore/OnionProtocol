package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const launcherTestXML = `<Setting><Width>1600</Width><Height>900</Height><Quality>2</Quality><Display>0</Display><FullScreen>false</FullScreen></Setting>`

func TestGameDiagnostics(t *testing.T) {
	a, _, mods := upgradeFixture(t)
	root := a.upgradeGame("kk").Root
	upgradeText(t, filepath.Join(root, "Koikatu.exe"), "test")
	upgradeText(t, filepath.Join(root, "UserData/setup.xml"), launcherTestXML)
	upgradeText(t, filepath.Join(root, "UserData/cap/test.txt"), "test")
	base := filepath.Join(root, "BepInEx")
	upgradeText(t, filepath.Join(base, "core/BepInEx.dll"), "test")
	inv := PluginInventory{Game: "kk", BepInEx: base, root: root, Ready: true, Scanned: true, Records: []PluginRecord{
		{Relative: "plugins/Sideloader.dll", File: "Sideloader.dll", Enabled: true},
		{Relative: "plugins/test.dll", File: "test.dll", Enabled: true, Compatibility: "incompatible", Issues: []string{"missing dependency"}},
		{Relative: "plugins/disabled.dl_", File: "disabled.dl_", Compatibility: "incompatible"},
	}}
	a.plugins.inventories = map[string]PluginInventory{"kk": inv}
	health, err := a.GameDiagnostics("kk", root)
	if err != nil || health.Mods != nil || !health.Core || !health.Display || !health.Sideloader || health.Enabled != 2 || health.Plugins != 3 || len(health.Issues) != 1 || health.Folders["screens"] == "" || health.Folders["male"] != "" {
		t.Fatal(health, err)
	}
	var bytes int64
	for _, name := range []string{"one.zipmod", "duplicate.zipmod"} {
		file := filepath.Join(mods, name)
		writeFixtureMod(t, file, `<manifest><guid>test.guid</guid><name>One</name></manifest>`, map[string][]byte{})
		info, e := os.Stat(file)
		if e != nil {
			t.Fatal(e)
		}
		bytes += info.Size()
	}
	if _, err = a.repository.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	health, err = a.GameDiagnostics("kk", root)
	if err != nil || health.Mods == nil || health.Mods.Files != 2 || health.Mods.Duplicate != 1 || health.Mods.Bytes != bytes {
		t.Fatal(health.Mods, err)
	}
	if err = a.repository.setConfiguredPath("kk_mods", t.TempDir()); err != nil {
		t.Fatal(err)
	}
	if d, _ := a.GameDiagnostics("kk", root); d.Mods != nil {
		t.Fatal("used another installation's index")
	}
	if _, err = a.GameDiagnostics("kk", root+"2"); err == nil {
		t.Fatal("stale installation")
	}
}

func TestGameLatestLog(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	root := a.upgradeGame("kk").Root
	if log, err := a.GameLatestLog("kk", root); err != nil || log.File != "" {
		t.Fatal(log, err)
	}
	fallback := filepath.Join(root, "output_log.txt")
	upgradeText(t, fallback, "Fatal error")
	old := time.Now().Add(-time.Hour)
	if err := os.Chtimes(fallback, old, old); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(root, "BepInEx/LogOutput.log")
	upgradeText(t, file, "[Info : Unity] no errors\n[Warning: Test] warning\n[Error : Test] bad\n[Error : Test] bad\nSystem.IO.FileNotFoundException: missing")
	log, err := a.GameLatestLog("kk", root)
	if err != nil || log.File != file || log.Errors != 3 || log.Warnings != 1 || len(log.Entries) != 3 || log.Entries[1].Count != 2 || log.Entries[1].Source != "Test" {
		t.Fatal(log, err)
	}
	upgradeText(t, file, "[Error : old] old\n"+strings.Repeat("X", 2<<20)+"\n[Error : New] new\n")
	log, err = a.GameLatestLog("kk", root)
	if err != nil || !log.Tail || log.Errors != 1 || log.Entries[0].Source != "New" {
		t.Fatal(log, err)
	}
	if _, err = a.GameLatestLog("kk", root+"2"); err == nil {
		t.Fatal("stale root")
	}
	var flood strings.Builder
	flood.WriteString("[Error : Test] keep this\n")
	for i := 0; i < 200; i++ {
		fmt.Fprintf(&flood, "[Warning : Test] flood %d\n", i)
	}
	var result GameLog
	result.analyze([]byte(flood.String()))
	if len(result.Entries) != 100 || result.Entries[0].Warning || result.Warnings != 200 {
		t.Fatal("lost the error in a warning flood")
	}
}

func TestGameProfiles(t *testing.T) {
	for _, conflict := range []bool{false, true} {
		a, _, _ := upgradeFixture(t)
		root := a.upgradeGame("kk").Root
		base := filepath.Join(root, "BepInEx")
		setup := filepath.Join(root, "UserData/setup.xml")
		console := filepath.Join(base, "config/BepInEx.cfg")
		const original = "[Logging.Console]\r\nEnabled = false\r\n"
		upgradeText(t, setup, launcherTestXML)
		upgradeText(t, console, original)
		inv := PluginInventory{Game: "kk", BepInEx: base, root: root, Ready: true, Scanned: true}
		for _, name := range []string{"KK_Autosave.dll", "KK_RimRemover.dl_"} {
			file := filepath.Join(base, "plugins", name)
			upgradeText(t, file, name)
			p := PluginRecord{Enabled: strings.HasSuffix(name, ".dll")}
			if err := pluginFinalizeRecord(context.Background(), base, file, &p); err != nil {
				t.Fatal(err)
			}
			inv.Records = append(inv.Records, p)
		}
		a.plugins.inventories = map[string]PluginInventory{"kk": inv}
		menu, err := a.GameMenu("kk")
		if err != nil || menu.Settings == nil {
			t.Fatal(menu, err)
		}
		p := GameProfile{Game: "kk", Name: "test", Display: *menu.Settings, Options: map[string]bool{"console": true, "rim": true, "autosave": false}}
		p.Display.Width = 1920
		rev := map[string]string{}
		for id, option := range menu.Options {
			rev[id] = option.Revision
		}
		if a.ApplyGameProfile(root, p, nil, false) == nil {
			t.Fatal("stale options")
		}
		p.Options["experimental"] = true
		if a.ApplyGameProfile(root, p, rev, false) == nil {
			t.Fatal("unexpected option")
		}
		delete(p.Options, "experimental")
		upgradeAssertFile(t, setup, launcherTestXML)
		target := filepath.Join(base, "plugins/KK_RimRemover.dll")
		if conflict {
			upgradeText(t, target, "occupied")
		}
		err = a.ApplyGameProfile(root, p, rev, false)
		if conflict {
			if err == nil {
				t.Fatal("expected rollback")
			}
			upgradeAssertFile(t, setup, launcherTestXML)
			upgradeAssertFile(t, console, original)
			upgradeAssertFile(t, target, "occupied")
			upgradeAssertFile(t, filepath.Join(base, "plugins/KK_Autosave.dll"), "KK_Autosave.dll")
		} else {
			if err != nil {
				t.Fatal(err)
			}
			upgradeAssertFile(t, setup, strings.Replace(launcherTestXML, "1600", "1920", 1))
			upgradeAssertFile(t, console, strings.Replace(original, "false", "true", 1))
			upgradeAssertFile(t, target, "KK_RimRemover.dl_")
			upgradeAssertFile(t, filepath.Join(base, "plugins/KK_Autosave.dl_"), "KK_Autosave.dll")
			if a.ApplyGameProfile(root, p, rev, false) == nil {
				t.Fatal("replayed an old profile")
			}
		}
	}
}
