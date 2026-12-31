package desktop

import (
	"bytes"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"golang.org/x/text/encoding/unicode"
)

func TestGameMenuBanner(t *testing.T) {
	a, root, _ := upgradeFixture(t)
	if _, url := gameBanner("kk", root); url != "" {
		t.Fatal("unexpected background in empty game directory")
	}
	file := filepath.Join(root, "UserData", "LauncherEN", "LauncherBG.png")
	upgradeText(t, file, "night")
	upgradeText(t, filepath.Join(root, "DefaultData", "bg", "bg_ks_01.png"), "day")
	if path, _ := gameBanner("kks", root); filepath.Base(path) != "bg_ks_01.png" {
		t.Fatal("Sunshine must prefer its own scenery")
	}
	menu, err := a.GameMenu("kk")
	if err != nil || menu.Banner == "" {
		t.Fatal(menu, err)
	}
	fetch := func(url string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		a.serveGameBanner(w, httptest.NewRequest("GET", url, nil))
		return w
	}
	if w := fetch(menu.Banner); w.Code != 200 || w.Body.String() != "night" || w.Header().Get("Content-Type") != "image/png" {
		t.Fatal(w)
	}
	upgradeText(t, file, "different")
	for _, url := range []string{menu.Banner, "/launcher/banner/kk/../../setup.xml", "/launcher/banner/kk?path=setup.xml"} {
		if w := fetch(url); w.Code != 404 {
			t.Fatal(url, w)
		}
	}
}

func TestGameMenuDisplay(t *testing.T) {
	a, root, _ := upgradeFixture(t)
	const setup = `<?xml version="1.0" encoding="utf-16"?>
<Setting>
  <Size>1600 x 900 (16 : 9)</Size>
  <Width>1600</Width><Height>900</Height>
  <Quality>2</Quality><FullScreen>false</FullScreen><Display>0</Display>
  <Language>3</Language><!--原文--><Other><Width>1</Width></Other>
</Setting>`
	encoded, err := unicode.UTF16(unicode.LittleEndian, unicode.UseBOM).NewEncoder().String(setup)
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(root, "UserData", "setup.xml")
	upgradeText(t, file, encoded)
	upgradeText(t, filepath.Join(root, "Koikatu.exe"), "")
	menu, err := a.GameMenu("kk")
	if err != nil || menu.Settings == nil || menu.Settings.Width != 1600 || menu.Targets["main"] != "Koikatu.exe" || len(menu.Targets) != 1 {
		t.Fatalf("%+v %v", menu, err)
	}
	if a.LaunchGame("kk", menu.Root, "../Koikatu.exe") == nil {
		t.Fatal("accepted non-target")
	}
	d := *menu.Settings
	d.Width = 1920
	d.Height = 1080
	d.Quality = 1
	d.FullScreen = true
	if err = a.SaveGameDisplay("kk", d); err != nil {
		t.Fatal(err)
	}
	if err = a.SaveGameDisplay("kk", d); err == nil {
		t.Fatal("accepted old revision")
	}
	doc, raw, updated, err := readGameDisplay(root)
	if err != nil || !bytes.HasPrefix(raw, []byte{255, 254}) || updated.Width != 1920 || updated.Quality != 1 || !updated.FullScreen || !strings.Contains(doc.text, "1920 x 1080 (16 : 9)") || !strings.Contains(doc.text, "<Language>3</Language><!--原文--><Other><Width>1</Width></Other>") {
		t.Fatalf("%s %v", doc.text, err)
	}
	backups, err := filepath.Glob(filepath.Join(root, gameBackupDir, "*", "setup.xml"))
	if err != nil || len(backups) != 1 {
		t.Fatalf("%v %v", backups, err)
	}
	upgradeAssertFile(t, backups[0], encoded)
}

func TestGameMenuShortcut(t *testing.T) {
	a, root, _ := upgradeFixture(t)
	path := filepath.Join(root, "BepInEx", "config", "fixture.cfg")
	const cfg = "\ufeff## Settings file was created by plugin Some Tool v1.0\r\n[Keys]\r\n# Setting type: KeyboardShortcut\r\n# Default value: Q\r\nRotate = E + LeftShift\r\n# Setting type: KeyCode\r\nSingle = F1\r\n# Setting type: KeyboardShortcut\r\nEmpty = \r\n# Setting type: String\r\nOther = Q"
	upgradeText(t, path, cfg)
	data, err := a.GameShortcuts("kk")
	if err != nil || len(data.Rows) != 3 {
		t.Fatalf("%+v %v", data, err)
	}
	r := data.Rows[0]
	if r.Plugin != "Some Tool" || r.Line != 5 || r.Section != "Keys" || *r.Default != "Q" || data.Rows[2].Value != "" {
		t.Fatal(r)
	}
	for _, input := range []struct {
		file  string
		line  int
		value string
	}{
		{"../fixture.cfg", 5, "F3"}, {r.File, 5, "A\nOther = X"}, {r.File, 5, "A + A"}, {r.File, 7, "A + LeftControl"}, {r.File, 11, "T"},
	} {
		if a.SaveGameShortcut("kk", input.file, r.Revision, input.line, input.value) == nil {
			t.Fatal(input)
		}
	}
	if err = a.SaveGameShortcut("kk", r.File, r.Revision, r.Line, "F4+RightControl"); err != nil {
		t.Fatal(err)
	}
	if err = a.SaveGameShortcut("kk", r.File, r.Revision, r.Line, "Q"); err == nil {
		t.Fatal("accepted stale shortcut")
	}
	upgradeAssertFile(t, path, strings.Replace(cfg, "E + LeftShift", "F4 + RightControl", 1))
	if v, err := shortcutValue("KeyCode", ""); err != nil || v != "None" {
		t.Fatal(v, err)
	}
}

// Optional read-only check against an installed game.
func TestGameMenuInstalled(t *testing.T) {
	for _, game := range []string{"kk", "kks"} {
		root := os.Getenv("ONION_TEST_MENU_" + strings.ToUpper(game))
		if root == "" {
			continue
		}
		a, _, _ := upgradeFixture(t)
		if err := a.repository.setConfiguredPath(game+"_root", root); err != nil {
			t.Fatal(err)
		}
		if host := os.Getenv("ONION_TEST_PLUGIN_HOST"); host != "" {
			a.plugins.host = host
			if _, err := a.PluginScan(game); err != nil {
				t.Fatal(err)
			}
		}
		menu, err := a.GameMenu(game)
		if err != nil || menu.Settings == nil {
			t.Fatalf("%+v %v", menu, err)
		}
		keys, err := a.GameShortcuts(game)
		if err != nil {
			t.Fatal(err)
		}
		count := 0
		for _, r := range keys.Rows {
			if r.Value != "" && r.Value != "None" {
				count++
			}
			if _, err := shortcutValue(r.Kind, r.Value); err != nil {
				t.Error(r.File, r.Line, r.Value, err)
			}
		}
		t.Log(game, menu.Targets, menu.Busy, len(keys.Rows), count, keys.Skipped)
		t.Log(game, menu.Manuals)
		health, err := a.GameDiagnostics(game, menu.Root)
		if err != nil {
			t.Fatal(err)
		}
		log, err := a.GameLatestLog(game, menu.Root)
		if err != nil {
			t.Fatal(err)
		}
		t.Log(game, "folders", len(health.Folders), "version", health.Version, "BepInEx", health.BepInEx, "plugins", health.Enabled, health.Plugins, "Sideloader", health.Sideloader, "issues", len(health.Issues), "log", filepath.Base(log.File), log.Errors, log.Warnings)
		for id, option := range menu.Options {
			t.Log(game, id, option.Enabled)
		}
	}
}
