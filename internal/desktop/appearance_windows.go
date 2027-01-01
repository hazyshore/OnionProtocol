package desktop

import (
	"context"
	"errors"
	htmlstd "html"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
	"unsafe"

	"github.com/wailsapp/wails/v2/pkg/options/windows"
	"github.com/wailsapp/wails/v2/pkg/runtime"
	win "golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

// A complete snapshot travels over the card window RPC, including when
// only the palette changes and the native backdrop stays the same.
type AppearancePreset struct {
	Name    string
	Palette string
	Custom  string
}

func validPalette(palette string) bool {
	switch palette {
	case "glacier", "sakura", "lavender", "mint", "apricot", "graphite":
		return true
	}
	return false
}

// Each process owns one Wails window. Keep the requested preset even when
// composition is unavailable, so the preference survives a native fallback.
type windowAppearance struct {
	mu        sync.Mutex
	preset    AppearancePreset
	effective string
	changed   chan struct{}
	release   *time.Timer
}

func validAppearance(name string) bool {
	switch name {
	case "light", "dark", "glass-light", "glass-dark":
		return true
	}
	return false
}

func (w *windowAppearance) init(preset AppearancePreset) {
	if !validAppearance(preset.Name) {
		preset.Name = "light"
	}
	if validPalette(preset.Palette) {
		preset.Custom = ""
	} else if _, err := decodePalette(preset.Custom, true); err != nil || !customPaletteID(preset.Palette) {
		preset.Palette, preset.Custom = "glacier", ""
	}
	w.preset, w.changed = preset, make(chan struct{})
}

func (w *windowAppearance) watch() (AppearancePreset, <-chan struct{}) {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.preset, w.changed
}

func (w *windowAppearance) options() *windows.Options {
	preset, _ := w.watch()
	name := preset.Name
	opts := &windows.Options{WebviewIsTransparent: true, WindowIsTranslucent: true, Theme: windows.Light, BackdropType: windows.None}
	if strings.HasSuffix(name, "dark") {
		opts.Theme = windows.Dark
	}
	if strings.HasPrefix(name, "glass-") && transparencyEnabled() {
		opts.BackdropType = windows.Acrylic
	}
	return opts
}

func (a *App) SettingsSetAppearance(name, palette string) (string, error) {
	if !validAppearance(name) {
		return "", errors.New("无效的界面主题")
	}
	return a.changeAppearance(func(p *softwarePreferences) error {
		p.Appearance, p.Palette = name, palette
		if p.preset().Palette != palette {
			return errPalette
		}
		return nil
	})
}

func (w *windowAppearance) apply(ctx context.Context, preset AppearancePreset) string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.applyLocked(ctx, preset)
}

func (w *windowAppearance) applyLocked(ctx context.Context, preset AppearancePreset) string {
	previous := w.preset
	if preset != previous {
		if w.changed != nil {
			close(w.changed)
		}
		w.init(preset)
	}
	name := w.preset.Name
	if ctx == nil {
		return strings.TrimPrefix(name, "glass-")
	}
	if name == previous.Name && w.effective != "" {
		return w.effective
	}
	// Keep Acrylic behind the outgoing transparent frame until the WebView
	// has painted the opaque destination. Switching back cancels the release.
	if w.release != nil && strings.HasPrefix(name, "glass-") {
		w.release.Stop()
		w.release = nil
	}
	if strings.HasSuffix(name, "dark") {
		runtime.WindowSetDarkTheme(ctx)
	} else {
		runtime.WindowSetLightTheme(ctx)
	}
	if !strings.HasPrefix(name, "glass-") && (strings.HasPrefix(w.effective, "glass-") || w.release != nil) {
		w.effective = name
		if w.release == nil {
			// Allow the material fade to finish, including snapshot capture and IPC.
			var timer *time.Timer
			timer = time.AfterFunc(550*time.Millisecond, func() {
				w.mu.Lock()
				defer w.mu.Unlock()
				if w.release == timer && !strings.HasPrefix(w.preset.Name, "glass-") {
					windowMaterial(w.preset.Name)
					w.release = nil
				}
			})
			w.release = timer
		}
	} else {
		w.effective = windowMaterial(name)
	}
	return w.effective
}

// Wails can fetch index.html before the native window exists. Its startup
// options set the requested backdrop. Verify it once the WebView is ready.
func (w *windowAppearance) ready(ctx context.Context) {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.effective = windowMaterial(w.preset.Name)
	if w.effective != w.preset.Name {
		runtime.EventsEmit(ctx, "onion:appearance", w.preset.Name, w.effective, w.preset.Palette, w.preset.Custom)
	}
}

func mainWindowHTML() string {
	html, _ := frontend.ReadFile("index.html")
	return string(html)
}

// Serve the current palette before the first stylesheet is parsed, including
// on reload. Only validated preset names ever enter the document.
func (w *windowAppearance) middleware(html string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(res http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/" && r.URL.Path != "/index.html" {
				next.ServeHTTP(res, r)
				return
			}
			preset, _ := w.watch()
			name := preset.Name
			material := "solid"
			if strings.HasPrefix(name, "glass-") && transparencyEnabled() {
				material = "glass"
			}
			attrs := `<html data-appearance="` + name + `" data-theme="` + strings.TrimPrefix(name, "glass-") + `" data-material="` + material + `" data-palette="` + preset.Palette + `" `
			if preset.Custom != "" {
				attrs += "data-custom=\"" + htmlstd.EscapeString(preset.Custom) + "\" "
			}
			res.Header().Set("Content-Type", "text/html; charset=utf-8")
			res.Header().Set("Cache-Control", "no-store")
			_, _ = io.WriteString(res, strings.Replace(html, "<html ", attrs, 1))
		})
	}
}

var (
	appearanceDWM         = win.NewLazySystemDLL("dwmapi.dll").NewProc("DwmSetWindowAttribute")
	appearanceComposition = win.NewLazySystemDLL("user32.dll").NewProc("SetWindowCompositionAttribute")
	// A file chooser or WebView helper may also belong to our process.
	findAppearanceWindow = win.NewCallback(func(hwnd win.HWND, result *win.HWND) uintptr {
		var pid uint32
		_, _ = win.GetWindowThreadProcessId(hwnd, &pid)
		if pid == win.GetCurrentProcessId() {
			var class [64]uint16
			if n, err := win.GetClassName(hwnd, &class[0], int32(len(class))); err == nil && win.UTF16ToString(class[:n]) == "wailsWindow" {
				*result = hwnd
				return 0
			}
		}
		return 1
	})
)

func transparencyEnabled() bool {
	key, err := registry.OpenKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Themes\Personalize`, registry.QUERY_VALUE)
	if err != nil {
		return true
	}
	defer key.Close()
	value, _, err := key.GetIntegerValue("EnableTransparency")
	return err != nil || value != 0
}

func windowMaterial(name string) string {
	base := strings.TrimPrefix(name, "glass-")
	glass := base != name && transparencyEnabled()
	var hwnd win.HWND
	_ = win.EnumWindows(findAppearanceWindow, unsafe.Pointer(&hwnd))
	if hwnd != 0 && setWindowBackdrop(hwnd, glass) && glass {
		return name
	}
	return base
}

func setWindowBackdrop(hwnd win.HWND, glass bool) bool {
	if win.RtlGetVersion().BuildNumber >= 22621 {
		if appearanceDWM.Find() != nil {
			return false
		}
		backdrop := windows.None
		if glass {
			backdrop = windows.Acrylic
		}
		const dwmSystemBackdropType = 38
		result, _, _ := appearanceDWM.Call(uintptr(hwnd), dwmSystemBackdropType, uintptr(unsafe.Pointer(&backdrop)), unsafe.Sizeof(backdrop))
		return int32(result) >= 0
	}
	// Older Windows builds use the BlurBehind accent policy, as in vrc-library.
	if appearanceComposition.Find() != nil {
		return false
	}
	var accent struct{ State, Flags, Color, Animation uint32 }
	if glass {
		accent.State = 3
	}
	data := struct {
		Attribute uint32
		Data      unsafe.Pointer
		Size      uintptr
	}{19, unsafe.Pointer(&accent), unsafe.Sizeof(accent)}
	result, _, _ := appearanceComposition.Call(uintptr(hwnd), uintptr(unsafe.Pointer(&data)))
	return result != 0
}
