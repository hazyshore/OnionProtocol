package desktop

import (
	"archive/zip"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type SoftwareTheme struct {
	Ref             string                             `json:"ref"`
	Name            string                             `json:"name"`
	Description     string                             `json:"description"`
	Colors          map[string]string                  `json:"colors"`
	Wallpaper       bool                               `json:"wallpaper"`
	Font            bool                               `json:"font"`
	Fit             string                             `json:"fit,omitempty"`
	Overlay         string                             `json:"overlay,omitempty"`
	OverlayOpacity  float64                            `json:"overlayOpacity,omitempty"`
	PanelOpacity    *float64                           `json:"panelOpacity,omitempty"`
	Transition      *SoftwareWallpaperTransition       `json:"transition,omitempty"`
	Motion          *SoftwareWallpaperMotion           `json:"motion,omitempty"`
	PageBackgrounds map[string]SoftwareThemeBackground `json:"pageBackgrounds,omitempty"`
	RichTitles      map[string][]SoftwareTitleSegment  `json:"richTitles,omitempty"`
}

type SoftwareThemeBackground struct {
	Wallpaper      bool                         `json:"wallpaper"`
	Fit            string                       `json:"fit,omitempty"`
	Overlay        string                       `json:"overlay,omitempty"`
	OverlayOpacity float64                      `json:"overlayOpacity,omitempty"`
	PanelOpacity   *float64                     `json:"panelOpacity,omitempty"`
	Transition     *SoftwareWallpaperTransition `json:"transition,omitempty"`
	Motion         *SoftwareWallpaperMotion     `json:"motion,omitempty"`
}

type softwareThemeBackground struct {
	Token      string   `json:"token"`
	Image      string   `json:"image"`
	Fit        string   `json:"fit"`
	Overlay    string   `json:"overlay_color"`
	Opacity    *float64 `json:"overlay_opacity"`
	Panel      *float64 `json:"panel_alpha"`
	Transition string   `json:"transition"`
	Motion     string   `json:"motion"`
}

func (background *softwareThemeBackground) UnmarshalJSON(raw []byte) error {
	if len(raw) > 0 && raw[0] == '"' {
		return json.Unmarshal(raw, &background.Token)
	}
	type object softwareThemeBackground
	return json.Unmarshal(raw, (*object)(background))
}

type softwareThemeManifest struct {
	Version               int                                `json:"schema_version"`
	ID                    string                             `json:"id"`
	Name                  string                             `json:"name"`
	Description           string                             `json:"description"`
	Palette               map[string]string                  `json:"palette"`
	Semantic              map[string]string                  `json:"semantic"`
	Colors                map[string]string                  `json:"colors"`
	Background            softwareThemeBackground            `json:"background"`
	PageBackgrounds       map[string]softwareThemeBackground `json:"page_backgrounds"`
	BackgroundTokens      map[string]softwareThemeBackground `json:"background_tokens"`
	BackgroundTransitions map[string]json.RawMessage         `json:"background_transitions"`
	BackgroundMotions     map[string]json.RawMessage         `json:"background_motions"`
	RichTextRoles         map[string]json.RawMessage         `json:"rich_text_roles"`
	TextEffects           map[string]json.RawMessage         `json:"text_effects"`
	RichText              map[string]json.RawMessage         `json:"rich_text"`
	Fonts                 struct {
		File string `json:"family_file"`
	} `json:"fonts"`
}

func (m softwareThemeManifest) pageBackground(page string) softwareThemeBackground {
	item := m.PageBackgrounds[page]
	value := m.BackgroundTokens[item.Token]
	if item.Image != "" {
		value.Image = item.Image
	}
	if item.Fit != "" {
		value.Fit = item.Fit
	}
	if item.Overlay != "" {
		value.Overlay = item.Overlay
	}
	if item.Opacity != nil {
		value.Opacity = item.Opacity
	}
	if item.Panel != nil {
		value.Panel = item.Panel
	}
	value.Transition = upgradeFirst(item.Transition, value.Transition)
	value.Motion = upgradeFirst(item.Motion, value.Motion)
	return value
}

type softwareThemePackage struct {
	manifest softwareThemeManifest
	root     string
	arc      *zip.ReadCloser
	base     string
}

func (p *softwareThemePackage) close() {
	if p.arc != nil {
		_ = p.arc.Close()
	}
}

func openSoftwareTheme(ref string) (softwareThemePackage, error) {
	const maxManifest = 1 << 20
	var pack softwareThemePackage
	if !filepath.IsAbs(ref) {
		return pack, errors.New("请选择绝对路径的主题文件或目录")
	}
	info, err := os.Stat(ref)
	if err != nil {
		return pack, errors.New("主题文件或目录不存在")
	}
	var manifest io.ReadCloser
	switch {
	case info.IsDir():
		var name string
		pack.root = ref
		if entries, readErr := os.ReadDir(ref); readErr == nil {
			for _, entry := range entries {
				if !entry.Type().IsRegular() || !strings.EqualFold(filepath.Ext(entry.Name()), ".json") {
					continue
				}
				if name == "" || strings.EqualFold(entry.Name(), "theme.json") {
					name = entry.Name()
				}
			}
		}
		if name == "" {
			return pack, errors.New("主题目录中没有主题 JSON")
		}
		manifest, err = os.Open(filepath.Join(ref, name))
	case strings.EqualFold(filepath.Ext(ref), ".optheme"):
		pack.arc, err = zip.OpenReader(ref)
		if err != nil {
			return pack, errors.New("无法读取 .optheme 主题包")
		}
		var entry *zip.File
		for _, member := range pack.arc.File {
			name, err := archiveSafeMember(member.Name)
			if err != nil || !strings.EqualFold(path.Ext(name), ".json") || !member.Mode().IsRegular() || member.UncompressedSize64 > maxManifest {
				continue
			}
			if entry == nil || path.Base(name) == "theme.json" {
				entry = member
				pack.base = path.Dir(name)
			}
			if name == "theme.json" {
				break
			}
		}
		if entry == nil {
			pack.close()
			return pack, errors.New("主题包缺少 theme.json")
		}
		manifest, err = entry.Open()
	case strings.EqualFold(filepath.Ext(ref), ".json"):
		pack.root = filepath.Dir(ref)
		manifest, err = os.Open(ref)
	default:
		return pack, errors.New("请选择 .json 或 .optheme 主题文件")
	}
	if err != nil {
		pack.close()
		return pack, errors.New("无法打开主题配置")
	}
	defer manifest.Close()
	data, err := io.ReadAll(io.LimitReader(manifest, maxManifest+1))
	if err != nil || len(data) > maxManifest || json.Unmarshal(data, &pack.manifest) != nil || strings.TrimSpace(pack.manifest.Name) == "" || pack.manifest.Version < 0 || pack.manifest.Version > 2 {
		pack.close()
		return pack, errors.New("主题配置无效或版本过高")
	}
	return pack, nil
}

func (p *softwareThemePackage) asset(kind, page string) (io.ReadCloser, string, error) {
	background := p.manifest.Background
	if value := p.manifest.pageBackground(page); page != "" && value.Image != "" {
		background = value
	}
	file := background.Image
	extensions := map[string]string{".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}
	if kind == "font" {
		file = p.manifest.Fonts.File
		extensions = map[string]string{".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff", ".woff2": "font/woff2"}
	}
	name, err := archiveSafeMember(file)
	contentType := extensions[strings.ToLower(path.Ext(name))]
	if err != nil || contentType == "" {
		return nil, "", os.ErrNotExist
	}
	const limit = 24 << 20
	if p.arc != nil {
		target := path.Join(p.base, name)
		for _, entry := range p.arc.File {
			if entry.Name == target && entry.Mode().IsRegular() && entry.UncompressedSize64 <= limit {
				reader, err := entry.Open()
				return reader, contentType, err
			}
		}
		return nil, "", os.ErrNotExist
	}
	root, err := os.OpenRoot(p.root)
	if err != nil {
		return nil, "", err
	}
	defer root.Close()
	name = filepath.FromSlash(name)
	info, err := root.Stat(name)
	if err != nil || !info.Mode().IsRegular() || info.Size() > limit {
		return nil, "", os.ErrNotExist
	}
	reader, err := root.Open(name)
	return reader, contentType, err
}

func (p *softwareThemePackage) background(page string, config softwareThemeBackground) SoftwareThemeBackground {
	out := SoftwareThemeBackground{
		Fit:     map[string]string{"contain": "contain", "stretch": "100% 100%", "center": "auto", "cover": "cover"}[config.Fit],
		Overlay: p.manifest.resolveColor(config.Overlay),
	}
	if config.Opacity != nil {
		out.OverlayOpacity = max(0, min(1, *config.Opacity))
	}
	if config.Panel != nil {
		alpha := max(0, min(1, *config.Panel))
		out.PanelOpacity = &alpha
	}
	if config.Image != "" {
		if stream, _, err := p.asset("wallpaper", page); err == nil {
			_ = stream.Close()
			out.Wallpaper = true
			out.Transition = p.manifest.wallpaperTransition(config.Transition)
			out.Motion = p.manifest.wallpaperMotion(config.Motion)
		}
	}
	return out
}

var softwareColor = regexp.MustCompile(`(?i)^#(?:[0-9a-f]{3}|[0-9a-f]{6})$`)

func (m softwareThemeManifest) color(keys ...string) string {
	for _, key := range keys {
		for _, table := range []map[string]string{m.Colors, m.Semantic, m.Palette} {
			value := strings.TrimSpace(table[key])
			if resolved := m.resolveColor(value); resolved != "" {
				return resolved
			}
		}
	}
	return ""
}

func (m softwareThemeManifest) resolveColor(value string) string {
	for range 8 {
		if softwareColor.MatchString(value) {
			return value
		}
		if !strings.HasPrefix(value, "{") || !strings.HasSuffix(value, "}") {
			break
		}
		group, key, _ := strings.Cut(value[1:len(value)-1], ".")
		switch group {
		case "palette":
			value = m.Palette[key]
		case "semantic":
			value = m.Semantic[key]
		case "colors":
			value = m.Colors[key]
		default:
			return ""
		}
	}
	return ""
}

func (a *App) softwareThemeDir() string {
	if a.software.sharedThemeDir != "" {
		return a.software.sharedThemeDir
	}
	return filepath.Join(filepath.Dir(a.software.file), "themes")
}

func (a *App) softwareThemeDirs() []string {
	paths := []string{a.softwareThemeDir()}
	if old := filepath.Join(filepath.Dir(a.software.file), "themes"); !slices.Contains(paths, old) {
		paths = append(paths, old)
	}
	if exe, err := os.Executable(); err == nil {
		paths = append(paths, filepath.Join(filepath.Dir(exe), "themes"))
	}
	for _, file := range a.software.legacy {
		candidate := filepath.Join(filepath.Dir(file), "themes")
		if filepath.IsAbs(candidate) && !slices.Contains(paths, candidate) {
			paths = append(paths, candidate)
		}
	}
	return paths
}

func (a *App) resolveSoftwareTheme(ref string) string {
	if filepath.IsAbs(ref) || strings.HasPrefix(ref, "builtin:") {
		return ref
	}
	if !filepath.IsLocal(ref) {
		return ref
	}
	for _, dir := range a.softwareThemeDirs() {
		for _, suffix := range []string{"", ".json", ".optheme"} {
			candidate := filepath.Join(dir, ref+suffix)
			if _, err := os.Stat(candidate); err == nil {
				return candidate
			}
		}
	}
	return ref
}

func (a *App) softwareTheme(ref string) (SoftwareTheme, error) {
	out := SoftwareTheme{Ref: a.resolveSoftwareTheme(ref), Name: "默认主题"}
	switch out.Ref {
	case defaultSoftwareTheme:
		return out, nil
	case "builtin:default_dark", "builtin:solid_dark_purple":
		out.Ref, out.Name = "builtin:solid_dark_purple", "暗蓝灰"
		out.Colors = map[string]string{"canvas": "#1e1f29", "sidebar": "#1b1d29", "panel": "#242633", "field": "#272936",
			"text": "#e8ebf8", "muted": "#b0b8ce", "border": "#494d67", "accent": "#b4d2ff", "accentSoft": "#343e58",
			"button": "#3a2b42", "buttonText": "#ffcff2", "pink": "#ff91d0"}
		return out, nil
	}
	pack, err := openSoftwareTheme(out.Ref)
	if err != nil {
		return out, err
	}
	defer pack.close()
	m := pack.manifest
	out.Name, out.Description = m.Name, m.Description
	out.RichTitles = m.richTitleSegments(a.SettingsActiveLanguage())
	background := pack.background("", m.Background)
	out.Fit, out.Overlay, out.OverlayOpacity = background.Fit, background.Overlay, background.OverlayOpacity
	out.PanelOpacity, out.Wallpaper = background.PanelOpacity, background.Wallpaper
	out.Transition, out.Motion = background.Transition, background.Motion
	for _, page := range []string{"unpack_pack", "card_browser", "koi_editor", "koi_share", "koi_zipmod", "mod_completion", "mod_upgrade", "plugin_manager", "koi_scene", "checkin", "log", "settings", "about"} {
		if item := pack.background(page, m.pageBackground(page)); item.Wallpaper {
			if out.PageBackgrounds == nil {
				out.PageBackgrounds = make(map[string]SoftwareThemeBackground)
			}
			out.PageBackgrounds[page] = item
		}
	}
	out.Colors = map[string]string{
		"canvas": m.color("page_bg", "app_bg", "bg0", "paper"), "sidebar": m.color("sidebar_bg", "sidebar", "bg1"),
		"panel": m.color("panel_bg", "surface0", "glass"), "field": m.color("field_bg", "field", "field_alt"),
		"text": m.color("text", "text_strong", "text0"), "muted": m.color("text_muted", "text_dim", "text1"),
		"border": m.color("border", "border0", "window_border"), "accent": m.color("path_text", "accent", "accent0"),
		"accentSoft": m.color("accent_soft", "nav_selected"), "button": m.color("button_bg", "button"),
		"buttonText": m.color("button_text", "text0"), "pink": m.color("accent_alt", "accent1", "accent"),
	}
	if stream, _, err := pack.asset("font", ""); err == nil {
		_ = stream.Close()
		out.Font = true
	}
	return out, nil
}

func (a *App) SettingsThemes() ([]SoftwareTheme, error) {
	prefs, err := a.software.preferences()
	if err != nil {
		return nil, err
	}
	var themes []SoftwareTheme
	seen := map[string]bool{}
	add := func(ref string) {
		if theme, err := a.softwareTheme(ref); err == nil && !seen[normalizedModKey(theme.Ref)] {
			themes = append(themes, theme)
			seen[normalizedModKey(theme.Ref)] = true
		}
	}
	add(defaultSoftwareTheme)
	add("builtin:solid_dark_purple")
	for _, dir := range a.softwareThemeDirs() {
		entries, _ := os.ReadDir(dir)
		for _, entry := range entries {
			if entry.Name() == "default_dark.json" || entry.Name() == "mahiro_rust_pastel.json" {
				continue
			}
			add(filepath.Join(dir, entry.Name()))
		}
	}
	add(prefs.Theme)
	return themes, nil
}

func (a *App) SettingsActiveTheme() (SoftwareTheme, error) {
	prefs, err := a.software.preferences()
	if err != nil {
		return SoftwareTheme{}, err
	}
	return a.softwareTheme(prefs.Theme)
}

func (a *App) SettingsSetTheme(ref string) (SoftwareTheme, error) {
	theme, err := a.softwareTheme(ref)
	if err != nil {
		return SoftwareTheme{}, err
	}
	if err := a.updateSoftwarePreferences(func(p *softwarePreferences) { p.Theme = theme.Ref }); err != nil {
		return SoftwareTheme{}, err
	}
	a.logs.add("软件设置", "已切换外观主题 %s", theme.Name)
	return theme, nil
}

func (a *App) SettingsImportTheme() (*SoftwareTheme, error) {
	<-a.ready
	if err := os.MkdirAll(a.softwareThemeDir(), 0o700); err != nil {
		return nil, err
	}
	ref, err := a.openFileDialog(runtime.OpenDialogOptions{Title: "导入外观主题", DefaultDirectory: a.softwareThemeDir(), Filters: []runtime.FileFilter{{DisplayName: "外观主题", Pattern: "*.json;*.optheme"}}})
	if ref == "" || err != nil {
		return nil, err
	}
	theme, err := a.SettingsSetTheme(ref)
	return &theme, err
}

func (a *App) SettingsOpenThemeFolder() error {
	dir := a.softwareThemeDir()
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	return a.ShareOpenFolder(dir)
}

func (a *App) settingsThemeAsset(w http.ResponseWriter, req *http.Request) {
	kind := path.Base(req.URL.Path)
	if req.Method != http.MethodGet || (kind != "font" && kind != "wallpaper") {
		http.NotFound(w, req)
		return
	}
	prefs, err := a.software.preferences()
	if err != nil {
		http.NotFound(w, req)
		return
	}
	pack, err := openSoftwareTheme(a.resolveSoftwareTheme(prefs.Theme))
	if err != nil {
		http.NotFound(w, req)
		return
	}
	defer pack.close()
	reader, contentType, err := pack.asset(kind, req.URL.Query().Get("page"))
	if err != nil {
		http.NotFound(w, req)
		return
	}
	defer reader.Close()
	w.Header().Set("Content-Type", contentType)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = io.Copy(w, io.LimitReader(reader, 24<<20))
}
