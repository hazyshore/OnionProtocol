package desktop

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func logTestPlugin(name, version string, processes ...string) PluginRecord {
	return PluginRecord{File: name + ".dll", Name: name, Assembly: name, Enabled: true, Kind: "plugin", Version: version,
		Declarations: []PluginDeclaration{{GUID: "test." + name, Name: name, Version: version, Processes: processes}}}
}

func TestPluginRuntimeAndLoaderEvidence(t *testing.T) {
	rows := []PluginRecord{
		{File: "DemystifyExceptions.dll", Assembly: "DemystifyExceptions", FileVersion: "1.1.0.0", Kind: "patcher", Enabled: true},
		logTestPlugin("Catch Unity Event Exceptions", "1.0"),
		logTestPlugin("Modding API", "1.48.1"),
		logTestPlugin("Menu", "5.0"),
		logTestPlugin("MenuX", "1.1.0.1"),
		logTestPlugin("Sideloader", "21.1.4.1"),
		logTestPlugin("Real failure", "1.0"),
		logTestPlugin("Missing dependency", "2.0"),
		logTestPlugin("Camera", "1.0"),
		logTestPlugin("Camera", "1.0.1"),
		logTestPlugin("Tool", "21.01.04.0"),
		logTestPlugin("LoveMachine", "4.1.0"),
		logTestPlugin("BlendShapeEditor", "0.5.2"),
	}
	rows[8].FileVersion = "1.0.1"
	rows[4].Declarations[0].TypeName = "Hooks.Costume"
	root := t.TempDir()
	upgradeText(t, filepath.Join(root, "LogOutput.log"), `[Message:   BepInEx] BepInEx 5.4.23.2 - Koikatu (1/1/2026)
[Info : BepInEx] Loaded 1 patcher method from [DemystifyExceptions 1.1.0.0]
[Info : BepInEx] Loading [Catch Unity Event Exceptions 1.0]
[Info : BepInEx] Loading [Modding API 1.48.1]
[Info : BepInEx] Loading [Menu 5.0]
[Info : BepInEx] Loading [MenuX 1.1.0.1]
[Info : BepInEx] Loading [Sideloader 21.1.4.1]
[Error : Sideloader] Failed to load archive "Menu.zipmod"
[Info : BepInEx] Loading [Real failure 1.0]
[Error  : BepInEx] Error loading [Real failure 1.0]: System.Exception
[Warning: BepInEx] Could not load [Missing dependency 2.0] because it has missing dependencies: Camera
[Info : BepInEx] Loading [Camera 1.0.1]
[Error :Camera] Failed to open settings
[Info : BepInEx] Loading [Tool 21.1.4.0]
[Info : BepInEx] Loading [LoveMachine 4.1.0]
[Info :LoveMachine] Failed to connect to Intiface.
[Info : BepInEx] Loading [BlendShapeEditor 0.5.2]
[Error :HarmonyX] Failed to patch another method
void HarmonyLib.Other.Run()
IEnumerable<CodeInstruction> BlendShapeEditor.MaterialEditorBridge+Hooks.Transpile()
[Message: BepInEx] Chainloader startup complete
[Error : Modding API] Event handler crashed with exception: System.NullReferenceException
void Hooks.Costume.Setup()
void Modding.API.Run()
[Error :HarmonyX] Error while running MenuX.Hook()
void MenuX.UI.Reload()
[Info : Menu] Could not load [Tool 21.1.4.0]`)
	pluginReadLog(root, rows, "kk")
	pluginGraph(rows, "kk")
	for i, r := range rows {
		want := "loaded"
		if i == 6 || i == 7 {
			want = "failed"
		}
		if i == 8 {
			want = "not_seen"
		}
		if r.Load != want || (r.Compatibility == "incompatible") != (want == "failed") {
			t.Errorf("%s %s = %s, want %s", r.Name, r.Version, r.Load, want)
		}
		if len(r.Logs) != 1 {
			t.Fatalf("missing log %s", r.Name)
		}
		if n := len(r.Logs[0].Runtime); n != map[int]int{4: 2, 12: 1}[i] {
			t.Errorf("wrong stack attribution %s: %+v", r.Name, r.Logs)
		}
		if n := len(r.Logs[0].Reports); n != map[int]int{5: 1, 9: 1}[i] {
			t.Errorf("wrong log source %s: %+v", r.Name, r.Logs)
		}
	}
}

func TestPluginLogsByGameAndProcess(t *testing.T) {
	root := filepath.Join(t.TempDir(), "BepInEx")
	now := time.Now()
	write := func(name, process, line string, age int) {
		p := filepath.Join(root, name)
		upgradeText(t, p, "[Message: BepInEx] BepInEx 5.4.23.2 - "+process+" (date)\n[Info : BepInEx] "+line)
		when := now.Add(-time.Duration(age) * time.Minute)
		if err := os.Chtimes(p, when, when); err != nil {
			t.Fatal(err)
		}
	}
	write("LogOutput.log.2", "Koikatu", "Could not load [Both 1.0]", 4)
	write("LogOutput.log.1", "CharaStudio.exe", "Loading [Pose Tools 1.1.2]\n[Error : BepInEx] Error loading [Both 1.0]", 3)
	write("LogOutput.log", "Koikatu", "Loading [Both 1.0]\n[Info : BepInEx] Loading [Pose Tools 1.1.2]", 1)
	write("LogOutput.log.3", "KoikatsuSunshine", "Could not load [Both 1.0]", 0)
	rows := []PluginRecord{logTestPlugin("Both", "1.0"), logTestPlugin("Pose Tools", "1.1.2", "CharaStudio"), logTestPlugin("Old", "2.0")}
	rows[2].snapshot.MTime = now.UnixNano()
	pluginReadLog(root, rows, "kk")
	if len(rows[0].Logs) != 2 || rows[0].Logs[0].Load != "loaded" || rows[0].Logs[1].Load != "failed" || rows[0].Load != "failed" {
		t.Fatalf("independent results: %+v", rows[0])
	}
	if rows[1].Load != "loaded" || rows[1].Logs[0].Load != "process_filtered" || !strings.HasSuffix(rows[1].LogPath, ".1") {
		t.Fatalf("studio: %+v", rows[1])
	}
	if rows[2].Load != "outdated" {
		t.Fatal(rows[2].Load)
	}
	pluginReadLog(root, rows, "kks")
	if len(rows[0].Logs) != 2 || rows[0].Logs[0].Process != "koikatsusunshine" || rows[0].Logs[0].Load != "failed" {
		t.Fatal(rows[0].Logs)
	}
}

func TestPluginDiagnosticsSeverity(t *testing.T) {
	rows := []PluginRecord{logTestPlugin("Shared", "1.0", "Koikatu"), logTestPlugin("Shared", "1.0"),
		logTestPlugin("Optional", "1.0"), logTestPlugin("Mandatory", "1.0"),
		{Enabled: true, Kind: "native", Error: "BadImageFormatException"}, {Enabled: true, Kind: "error", Error: "corrupt DLL"}}
	rows[0].Declarations = append(rows[0].Declarations, PluginDeclaration{GUID: "test.shared", Processes: []string{"CharaStudio"}, Version: "1.0"})
	rows[1].Enabled = false
	rows[2].Declarations[0].Dependencies = []PluginDependency{{Kind: "soft", GUID: "missing"}, {Kind: "soft", GUID: "test.shared", Minimum: "2.0"}}
	rows[3].Declarations[0].Dependencies = []PluginDependency{{Kind: "hard", GUID: "missing"}}
	pluginGraph(rows, "kk")
	if len(rows[0].Duplicates)+len(rows[1].Duplicates) != 0 || rows[0].Compatibility != "compatible" {
		t.Fatal(rows[:2])
	}
	if rows[2].Compatibility != "compatible" || len(rows[2].Notices) != 2 || len(rows[2].Issues) > 0 {
		t.Fatal(rows[2])
	}
	if rows[3].Compatibility != "incompatible" || len(rows[3].Missing) != 1 {
		t.Fatal(rows[3])
	}
	if rows[4].Error != "" || rows[4].Compatibility != "unknown" || rows[5].Compatibility != "incompatible" {
		t.Fatal(rows[4:])
	}
	rows[1].Enabled = true
	pluginGraph(rows, "kk")
	if len(rows[0].Duplicates) != 1 || len(rows[1].Duplicates) != 1 {
		t.Fatal(rows[:2])
	}
}
