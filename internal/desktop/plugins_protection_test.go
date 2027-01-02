package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func protectionFixture(name, guid, version string, requires ...string) PluginRecord {
	d := PluginDeclaration{GUID: guid, Version: version, Name: name}
	for _, dep := range requires {
		d.Dependencies = append(d.Dependencies, PluginDependency{GUID: dep, Kind: "hard"})
	}
	return PluginRecord{Enabled: true, Kind: "plugin", Name: name, File: name + ".dll", Path: name + ".dll", Declarations: []PluginDeclaration{d}}
}

func TestPluginProtectionGraph(t *testing.T) {
	rows := []PluginRecord{protectionFixture("base", "provider", "2.0", "child0")}
	for i := 0; i < 5; i++ {
		consumer := protectionFixture("same name", fmt.Sprintf("child%d", i), "1", "Provider", "provider")
		rows = append(rows, consumer)
	}
	rows = append(rows, protectionFixture("both", "both", "1", "child1", "child2"),
		protectionFixture("soft", "soft", "1", "provider"), protectionFixture("off", "off", "1", "provider"))
	rows[7].Declarations[0].Dependencies[0].Kind = "soft"
	rows[8].Enabled = false
	pluginGraph(rows, "kk")
	p := rows[0].Protection
	if p.Level != "important" || !p.locked() || p.Direct != 5 || p.Impact != 6 {
		t.Fatal(p)
	}
	rows[5].Enabled = false
	pluginGraph(rows, "kk")
	if p := rows[0].Protection; p.Level != "normal" || p.locked() || p.Direct != 4 || p.Impact != 5 {
		t.Fatal(p)
	}
	for _, guid := range []string{"MARCO.KKAPI", "com.bepis.bepinex.extendedsave", "com.bepis.bepinex.sideloader"} {
		rows := []PluginRecord{protectionFixture("renamed", guid, "1"), protectionFixture("KKAPI", "other", "1")}
		rows[1].ExtData = []string{guid}
		pluginGraph(rows, "kks")
		if !rows[0].Protection.locked() || rows[0].Protection.Level != "core" || rows[1].Protection.locked() {
			t.Fatal("GUID recognition", guid)
		}
	}
}

func TestPluginProtectionReplacements(t *testing.T) {
	old := protectionFixture("old", "marco.kkapi", "1")
	other := protectionFixture("new", "marco.kkapi", "2")
	consumer := protectionFixture("consumer", "client", "1", "marco.kkapi")
	consumer.Declarations[0].Dependencies[0].Minimum = "2"
	rows := []PluginRecord{old, other, consumer}
	pluginGraph(rows, "kk")
	if !rows[0].Protection.Redundant || rows[0].Protection.locked() || !rows[1].Protection.locked() || rows[1].Protection.Impact != 1 {
		t.Fatal("invalid keeper")
	}
	removed := map[string]bool{normalizedModKey(other.Path): true}
	if err := validatePluginTransition(rows, removed, nil); err == nil || !strings.Contains(err.Error(), "硬依赖") {
		t.Fatal("unsafe downgrade", err)
	}
	update := protectionFixture("upgrade", "marco.kkapi", "3")
	if err := validatePluginTransition(rows, removed, []PluginRecord{update}); err != nil {
		t.Fatal(err)
	}
	update.Declarations[0].Dependencies = []PluginDependency{{GUID: "missing", Kind: "hard"}}
	if err := validatePluginTransition(rows, removed, []PluginRecord{update}); err == nil {
		t.Fatal("missing dependency")
	}
	rows[1].Enabled = false
	pluginGraph(rows, "kk")
	if !rows[0].Protection.locked() {
		t.Fatal("disabled copy bypass")
	}
	rows[1].Enabled = true
	rows[1].Load = "failed"
	pluginGraph(rows, "kk")
	if !rows[0].Protection.locked() {
		t.Fatal("failed copy bypass")
	}
	rows[1].Load = "loaded"
	rows[0].Declarations = append(rows[0].Declarations, PluginDeclaration{GUID: "unique", Version: "1"})
	pluginGraph(rows, "kk")
	if !rows[0].Protection.locked() {
		t.Fatal("partial replacement")
	}
	if err := validatePluginTransition(rows, map[string]bool{normalizedModKey(old.Path): true}, nil); err == nil {
		t.Fatal("lost secondary declaration")
	}
}

func TestPluginProtectionLauncherAndSession(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	root := a.upgradeGame("kk").Root
	inv := PluginInventory{Game: "kk", root: root, BepInEx: filepath.Join(root, "BepInEx"), Ready: true, Scanned: true}
	setup := filepath.Join(root, "UserData/setup.xml")
	upgradeText(t, setup, launcherTestXML)
	r := protectionFixture("KK_Autosave", "marco.kkapi", "1")
	file := filepath.Join(inv.BepInEx, "plugins", r.File)
	upgradeText(t, file, "fixture")
	if err := pluginFinalizeRecord(context.Background(), inv.BepInEx, file, &r); err != nil {
		t.Fatal(err)
	}
	inv.Records = []PluginRecord{r}
	pluginGraph(inv.Records, "kk")
	a.plugins.inventories = map[string]PluginInventory{"kk": inv}
	menu, err := a.GameMenu("kk")
	if err != nil || menu.Settings == nil || !menu.Options["autosave"].Locked {
		t.Fatal(menu, err)
	}
	rev := menu.Options["autosave"].Revision
	if err = a.SaveGameOption("kk", root, "autosave", rev, false, true); err == nil {
		t.Fatal("launcher bypass")
	}
	profile := GameProfile{Game: "kk", Name: "test", Display: *menu.Settings, Options: map[string]bool{"autosave": false}}
	profile.Display.Width = 1920
	if err = a.ApplyGameProfile(root, profile, map[string]string{"autosave": rev}, true); err == nil {
		t.Fatal("profile bypass")
	}
	upgradeAssertFile(t, setup, launcherTestXML)
	for _, op := range []string{"archive", "disable"} {
		if _, err = a.PluginChange("kk", op, []string{r.ID}, true, true); err == nil {
			t.Fatal("confirm bypass", op)
		}
	}
	upgradeAssertFile(t, file, "fixture")
	if _, err = os.Stat(filepath.Join(root, pluginBackupDir)); !os.IsNotExist(err) {
		t.Fatal("created batch for blocked operation")
	}
	unlocked, err := a.PluginSetUnlocked("kk", r.ID, true)
	if err != nil || unlocked.Records[0].Protection.locked() || !inv.Records[0].Protection.locked() {
		t.Fatal("unlock changed published snapshot", err)
	}
	if a.plugins.unlocked[unlockKey("kks", r)] {
		t.Fatal("cross-game grant")
	}
	r.SHA256 = "different"
	if a.plugins.unlocked[unlockKey("kk", r)] {
		t.Fatal("grant followed a replacement DLL")
	}
	locked, err := a.PluginSetUnlocked("kk", r.ID, false)
	if err != nil || !locked.Records[0].Protection.locked() {
		t.Fatal("relock", err)
	}
}
