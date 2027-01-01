package desktop

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

func paletteFixture(t *testing.T, key string) paletteDocument {
	t.Helper()
	css, err := frontend.ReadFile("themes/" + key + ".css")
	if err != nil {
		t.Fatal(err)
	}
	p := paletteDocument{"onion-palette", 1, "My " + key, map[string]string{}, map[string]string{}}
	for _, match := range regexp.MustCompile(`--(light|dark)-([a-z-]+): (#[a-fA-F0-9]{6});`).FindAllStringSubmatch(string(css), -1) {
		target := p.Light
		if match[1] == "dark" {
			target = p.Dark
		}
		target[match[2]] = match[3]
	}
	return p
}
func paletteJSON(t *testing.T, p paletteDocument) string {
	t.Helper()
	data, err := json.Marshal(p)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func TestPaletteSchemaAndContrast(t *testing.T) {
	for _, key := range []string{"glacier", "sakura", "lavender", "mint", "apricot", "graphite"} {
		p := paletteFixture(t, key)
		if _, err := decodePalette(paletteJSON(t, p), true); err != nil {
			t.Fatal(key, err)
		}
	}
	p := paletteFixture(t, "glacier")
	raw := paletteJSON(t, p)
	for _, bad := range []string{
		raw + "{}", strings.Repeat(" ", paletteLimit) + raw,
		strings.Replace(raw, `"version":1`, `"version":2`, 1),
		strings.Replace(raw, `"name":`, `"script":"no","name":`, 1),
		strings.Replace(raw, `"canvas":`, `"extra":"#aaaaaa","canvas":`, 1),
		strings.Replace(raw, p.Light["ink"], "url(https://example.invalid)", 1),
		strings.Replace(raw, p.Dark["canvas"], "#fff", 1),
	} {
		if _, err := decodePalette(bad, false); err == nil {
			t.Fatal("accepted malformed palette")
		}
	}
	p.Light["ink"] = p.Light["surface"]
	if _, err := decodePalette(paletteJSON(t, p), false); err != nil {
		t.Fatal("must allow repair in preview")
	}
	if _, err := decodePalette(paletteJSON(t, p), true); err == nil {
		t.Fatal("unsafe contrast applied")
	}
	file := filepath.Join(t.TempDir(), "theme.opalette.json")
	if err := os.WriteFile(file, []byte("\ufeff"+raw), 0600); err != nil {
		t.Fatal(err)
	}
	if got, err := readPaletteFile(file); err != nil || got != raw {
		t.Fatal("import mismatch", err)
	}
	if err := os.WriteFile(file, make([]byte, paletteLimit+1), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := readPaletteFile(file); err == nil {
		t.Fatal("accepted oversized file")
	}
}

func TestPersonalPaletteLifecycle(t *testing.T) {
	file := filepath.Join(t.TempDir(), "settings.json")
	a := &App{software: softwareState{file: file}}
	a.appearance.init(AppearancePreset{Name: "light", Palette: "glacier"})
	if _, err := a.SettingsSetAppearance("glass-dark", "mint"); err != nil {
		t.Fatal(err)
	}
	p := paletteFixture(t, "lavender")
	p.Name = `A "quote" <test> & B`
	id, err := a.SettingsSavePalette("", paletteJSON(t, p))
	if err != nil || !customPaletteID(id) {
		t.Fatal(id, err)
	}
	if err := a.SettingsSetLanguage("ja-JP"); err != nil {
		t.Fatal(err)
	}
	restored := &App{software: softwareState{file: file}}
	prefs, err := restored.software.preferences()
	if err != nil || prefs.Palette != id || prefs.Appearance != "glass-dark" || prefs.Language != "ja-JP" {
		t.Fatal(err, prefs)
	}
	restored.appearance.init(prefs.preset())
	before, changed := restored.appearance.watch()
	for _, html := range []string{mainWindowHTML(), browserWindowHTML()} {
		rec := httptest.NewRecorder()
		restored.appearance.middleware(html)(http.NotFoundHandler()).ServeHTTP(rec, httptest.NewRequest("GET", "/", nil))
		body := rec.Body.String()
		if !strings.Contains(body, `data-custom="`) || strings.Contains(body, "<test>") || !strings.Contains(body, `src="palette.js"`) {
			t.Fatal("unsafe or missing startup palette")
		}
	}
	if _, err := restored.SettingsSavePalette("", paletteJSON(t, p)); err == nil {
		t.Fatal("same name overwritten")
	}
	if _, err := restored.SettingsSavePalette("mint", paletteJSON(t, p)); err == nil {
		t.Fatal("built-in overwritten")
	}
	if err := restored.SettingsDeletePalette("mint"); err == nil {
		t.Fatal("built-in deleted")
	}
	select {
	case <-changed:
		t.Fatal("published rejected write")
	default:
	}
	p.Name = "New name"
	p.Dark["accent-dark"] = "#c0aaff"
	if got, err := restored.SettingsSavePalette(id, paletteJSON(t, p)); err != nil || got != id {
		t.Fatal(got, err)
	}
	select {
	case <-changed:
	default:
		t.Fatal("missed in-place edit")
	}
	peer := &browserPeer{owner: restored}
	var update BrowserWindowUpdate
	if err := peer.Wait(before, &update); err != nil || update.Appearance.Palette != id || update.Appearance.Custom != paletteJSON(t, p) {
		t.Fatal("child sync", err)
	}
	if _, err := restored.SettingsSetAppearance("dark", "graphite"); err != nil {
		t.Fatal(err)
	}
	if _, err := restored.SettingsSetAppearance("glass-light", id); err != nil {
		t.Fatal(err)
	}
	if err := restored.SettingsDeletePalette(id); err != nil {
		t.Fatal(err)
	}
	prefs, err = restored.software.preferences()
	if err != nil || prefs.Palette != "glacier" || prefs.Appearance != "glass-light" || len(prefs.Palettes) != 0 {
		t.Fatal("bad fallback", prefs, err)
	}
	if _, err := restored.SettingsSetAppearance("light", id); err == nil {
		t.Fatal("selected removed palette")
	}
}
