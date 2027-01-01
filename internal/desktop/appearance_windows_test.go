package desktop

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/wailsapp/wails/v2/pkg/options/windows"
)

func TestAppearancePreferences(t *testing.T) {
	path := filepath.Join(t.TempDir(), "software-settings.json")
	app := &App{software: softwareState{file: path}}
	for _, data := range []string{`{"theme":"custom.optheme"}`, `{"appearance":"unknown","palette":"bad"}`} {
		if err := os.WriteFile(path, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
		prefs, err := app.software.preferences()
		if err != nil || prefs.Appearance != "light" || prefs.Palette != "glacier" {
			t.Fatalf("default: %+v %v", prefs, err)
		}
	}
	app.appearance.init(AppearancePreset{Name: "light", Palette: "glacier"})
	for _, palette := range []string{"glacier", "sakura", "lavender", "mint", "apricot", "graphite"} {
		for _, name := range []string{"dark", "glass-light", "glass-dark", "light"} {
			applied, err := app.SettingsSetAppearance(name, palette)
			if err != nil || applied != strings.TrimPrefix(name, "glass-") {
				t.Fatalf("headless fallback: %q %v", applied, err)
			}
			if err := app.SettingsSetLanguage("ja-JP"); err != nil {
				t.Fatal(err)
			}
			if _, err := app.SettingsSetAppearance("unknown", palette); err == nil {
				t.Fatal("invalid preset accepted")
			}
			prefs, err := app.software.preferences()
			if err != nil || prefs.Appearance != name || prefs.Palette != palette || prefs.Language != "ja-JP" {
				t.Fatalf("read back: %+v %v", prefs, err)
			}
			opts := app.appearance.options()
			if !opts.WebviewIsTransparent || !opts.WindowIsTranslucent ||
				(opts.Theme == windows.Dark) != strings.HasSuffix(name, "dark") ||
				(opts.BackdropType == windows.Acrylic) != (strings.HasPrefix(name, "glass-") && transparencyEnabled()) {
				t.Fatalf("startup %s: %+v", name, opts)
			}
		}
	}

	if _, err := app.SettingsSetAppearance("dark", "unknown"); err == nil {
		t.Fatal("invalid palette accepted")
	}
}

func TestAppearanceCardSync(t *testing.T) {
	app := &App{software: softwareState{file: filepath.Join(t.TempDir(), "settings.json")}}
	app.appearance.init(AppearancePreset{Name: "dark", Palette: "glacier"})
	peer := &browserPeer{owner: app, done: make(chan struct{}), incoming: make(chan string, 1)}
	var current AppearancePreset
	if err := peer.Appearance(0, &current); err != nil || current != (AppearancePreset{Name: "dark", Palette: "glacier"}) {
		t.Fatal(current, err)
	}
	updates := make(chan BrowserWindowUpdate, 1)
	go func() {
		var update BrowserWindowUpdate
		_ = peer.Wait(current, &update)
		updates <- update
	}()
	if _, err := app.SettingsSetAppearance("dark", "mint"); err != nil {
		t.Fatal(err)
	}
	select {
	case update := <-updates:
		if update.Appearance != (AppearancePreset{Name: "dark", Palette: "mint"}) || update.Tab != "" {
			t.Fatal(update)
		}
	case <-time.After(time.Second):
		t.Fatal("missed appearance update")
	}
	peer.incoming <- "{}"
	var update BrowserWindowUpdate
	if err := peer.Wait(AppearancePreset{Name: "dark", Palette: "mint"}, &update); err != nil || update.Tab != "{}" || update.Appearance.Name != "" {
		t.Fatal(update, err)
	}
	app.software.file = t.TempDir()
	if _, err := app.SettingsSetAppearance("glass-dark", "sakura"); err == nil {
		t.Fatal("missing save error")
	}
	if got, _ := app.appearance.watch(); got != (AppearancePreset{Name: "dark", Palette: "mint"}) {
		t.Fatal("broadcast failed save")
	}
}

func TestAppearanceFirstPaint(t *testing.T) {
	var w windowAppearance
	w.init(AppearancePreset{Name: "dark", Palette: "lavender"})
	for _, doc := range []string{mainWindowHTML(), browserWindowHTML()} {
		handler := w.middleware(doc)(http.NotFoundHandler())
		for _, path := range []string{"/", "/index.html"} {
			rec := httptest.NewRecorder()
			handler.ServeHTTP(rec, httptest.NewRequest("GET", path, nil))
			html := rec.Body.String()
			if !strings.Contains(html, `<html data-appearance="dark" data-theme="dark" data-material="solid" data-palette="lavender"`) ||
				!strings.Contains(html, `href="themes/lavender.css"`) || !strings.Contains(html, `src="theme-motion.js"`) || !strings.Contains(html, `href="theme-motion.css"`) ||
				!strings.Contains(html, `src="theme.js"`) || !strings.Contains(html, `href="theme.css"`) {
				t.Fatal("missing startup theme")
			}
		}
		rec := httptest.NewRecorder()
		handler.ServeHTTP(rec, httptest.NewRequest("GET", "/media/test", nil))
		if rec.Code != 404 {
			t.Fatal("intercepted media")
		}
	}
}
