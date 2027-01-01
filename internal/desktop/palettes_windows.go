package desktop

import (
	"encoding/json"
	"errors"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// The portable schema is deliberately separate from window options and local IDs.
type paletteDocument struct {
	Format  string            `json:"format"`
	Version int               `json:"version"`
	Name    string            `json:"name"`
	Light   map[string]string `json:"light"`
	Dark    map[string]string `json:"dark"`
}

const paletteLimit = 32 << 10

var paletteRoles = strings.Fields("canvas surface paper sunken stage ink muted line control-line accent accent-dark accent-hover accent-soft accent-line scroll-thumb on-accent")
var paletteHex = regexp.MustCompile("^#[0-9a-fA-F]{6}$")
var errPalette = errors.New("invalid_palette")
var paletteFilters = []runtime.FileFilter{{DisplayName: "Onion Protocol (*.opalette.json)", Pattern: "*.opalette.json"}, {DisplayName: "JSON", Pattern: "*.json"}}

func paletteLuminance(s string) float64 {
	channel := func(pos int) float64 {
		n, _ := strconv.ParseUint(s[pos:pos+2], 16, 8)
		c := float64(n) / 255
		if c <= 0.04045 {
			return c / 12.92
		}
		return math.Pow((c+0.055)/1.055, 2.4)
	}
	return .05 + .2126*channel(1) + .7152*channel(3) + .0722*channel(5)
}

// Allow low-contrast files into the editor for repair, never onto the live window.
func decodePalette(raw string, requireContrast bool) (paletteDocument, error) {
	var p paletteDocument
	if len(raw) > paletteLimit || !utf8.ValidString(raw) {
		return p, errPalette
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal([]byte(raw), &fields) != nil || len(fields) != 5 {
		return p, errPalette
	}
	for _, key := range []string{"format", "version", "name", "light", "dark"} {
		if fields[key] == nil {
			return p, errPalette
		}
	}
	if json.Unmarshal([]byte(raw), &p) != nil || p.Format != "onion-palette" || p.Version != 1 ||
		strings.TrimSpace(p.Name) == "" || utf8.RuneCountInString(p.Name) > 40 || strings.IndexFunc(p.Name, unicode.IsControl) >= 0 {
		return p, errPalette
	}
	p.Name = strings.TrimSpace(p.Name)
	for _, colors := range []map[string]string{p.Light, p.Dark} {
		if len(colors) != len(paletteRoles) {
			return p, errPalette
		}
		for _, key := range paletteRoles {
			if !paletteHex.MatchString(colors[key]) {
				return p, errPalette
			}
		}
		if !requireContrast {
			continue
		}
		for _, pair := range [][2]string{
			{"ink", "canvas"}, {"ink", "surface"}, {"muted", "surface"}, {"muted", "paper"},
			{"accent-dark", "surface"}, {"accent-dark", "accent-soft"}, {"on-accent", "accent-dark"}, {"on-accent", "accent-hover"},
		} {
			a, b := paletteLuminance(colors[pair[0]]), paletteLuminance(colors[pair[1]])
			if max(a, b)/min(a, b) < 4.5 {
				return p, errPalette
			}
		}
	}
	return p, nil
}

func customPaletteID(id string) bool {
	return len(id) == 43 && strings.HasPrefix(id, "custom-") && uuid.Validate(id[7:]) == nil
}

func (p softwarePreferences) preset() AppearancePreset {
	if validPalette(p.Palette) {
		return AppearancePreset{Name: p.Appearance, Palette: p.Palette}
	}
	raw := string(p.Palettes[p.Palette])
	if _, err := decodePalette(raw, true); customPaletteID(p.Palette) && err == nil {
		return AppearancePreset{Name: p.Appearance, Palette: p.Palette, Custom: raw}
	}
	return AppearancePreset{Name: p.Appearance, Palette: "glacier"}
}

func (a *App) SettingsPalettes() (map[string]json.RawMessage, error) {
	p, err := a.software.preferences()
	if err != nil {
		return nil, err
	}
	result := make(map[string]json.RawMessage)
	for id, raw := range p.Palettes {
		if _, err := decodePalette(string(raw), true); err == nil && customPaletteID(id) {
			result[id] = raw
		}
	}
	return result, nil
}

// Commit the selection together with the collection. A failed write must not
// activate a new preset or send a stale update to detached card windows.
func (a *App) changeAppearance(edit func(*softwarePreferences) error) (string, error) {
	w := &a.appearance
	w.mu.Lock()
	defer w.mu.Unlock()
	a.software.mu.Lock()
	p, err := a.software.preferencesLocked()
	if err == nil {
		err = edit(&p)
	}
	if err == nil {
		err = replaceJSON(a.software.file, p)
	}
	a.software.mu.Unlock()
	if err != nil {
		return "", err
	}
	return w.applyLocked(a.ctx, p.preset()), nil
}

func (a *App) SettingsSavePalette(id, raw string) (string, error) {
	doc, err := decodePalette(raw, true)
	if err != nil {
		return "", err
	}
	encoded, err := json.Marshal(doc)
	if err != nil {
		return "", err
	}
	_, err = a.changeAppearance(func(p *softwarePreferences) error {
		if id == "" {
			id = "custom-" + uuid.NewString()
		} else if !customPaletteID(id) || p.Palettes[id] == nil {
			return errPalette
		}
		for other, value := range p.Palettes {
			if other == id {
				continue
			}
			var entry struct{ Name string }
			if json.Unmarshal(value, &entry) == nil && strings.EqualFold(doc.Name, strings.TrimSpace(entry.Name)) {
				return errors.New("palette_name_taken")
			}
		}
		if p.Palettes == nil {
			p.Palettes = make(map[string]json.RawMessage)
		}
		p.Palettes[id] = encoded
		p.Palette = id
		return nil
	})
	return id, err
}

func (a *App) SettingsDeletePalette(id string) error {
	_, err := a.changeAppearance(func(p *softwarePreferences) error {
		if !customPaletteID(id) || p.Palettes[id] == nil {
			return errPalette
		}
		delete(p.Palettes, id)
		if p.Palette == id {
			p.Palette = "glacier"
		}
		return nil
	})
	return err
}

func readPaletteFile(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > paletteLimit {
		return "", errPalette
	}
	data, err := io.ReadAll(io.LimitReader(f, paletteLimit+1))
	if err != nil {
		return "", err
	}
	raw := strings.TrimPrefix(string(data), "\ufeff")
	if _, err := decodePalette(raw, false); err != nil {
		return "", err
	}
	return raw, nil
}

func (a *App) SettingsImportPalette() (string, error) {
	path, err := a.openFileDialog(runtime.OpenDialogOptions{Title: "导入配色", Filters: paletteFilters})
	if err != nil || path == "" {
		return "", err
	}
	return readPaletteFile(path)
}

func (a *App) SettingsExportPalette(raw string) (bool, error) {
	doc, err := decodePalette(raw, true)
	if err != nil {
		return false, err
	}
	name := strings.Map(func(r rune) rune {
		if unicode.IsLetter(r) || unicode.IsNumber(r) || r == '-' || r == '_' {
			return r
		}
		return '_'
	}, doc.Name)
	path, err := a.saveFileDialog(runtime.SaveDialogOptions{Title: "导出配色", DefaultFilename: "Onion-" + name + ".opalette.json", Filters: paletteFilters})
	if err != nil || path == "" {
		return false, err
	}
	if filepath.Ext(path) == "" {
		path += ".opalette.json"
	}
	if !strings.EqualFold(filepath.Ext(path), ".json") {
		return false, errPalette
	}
	path, err = sharePath(path)
	if err != nil {
		return false, err
	}
	err = writeCompletionExport(path, func(f *os.File) error {
		enc := json.NewEncoder(f)
		enc.SetIndent("", "  ")
		return enc.Encode(doc)
	})
	return err == nil, err
}
