package desktop

import (
	"encoding/json"
	"strconv"
	"strings"
	"sync"
)

type SoftwareTitleSegment struct {
	Text      string                  `json:"text"`
	Color     string                  `json:"color,omitempty"`
	Weight    int                     `json:"weight,omitempty"`
	Italic    bool                    `json:"italic,omitempty"`
	Underline bool                    `json:"underline,omitempty"`
	Glow      *softwareTitleDetail    `json:"glow,omitempty"`
	Outline   *softwareTitleDetail    `json:"outline,omitempty"`
	Gradient  *softwareTitleDetail    `json:"gradient,omitempty"`
	Animation *softwareTitleAnimation `json:"animation,omitempty"`
}

type softwareTitleDetail struct {
	Color     string   `json:"color,omitempty"`
	From      string   `json:"from,omitempty"`
	To        string   `json:"to,omitempty"`
	Direction string   `json:"direction,omitempty"`
	Width     *float64 `json:"width,omitempty"`
	Radius    *float64 `json:"radius,omitempty"`
	Alpha     *float64 `json:"alpha,omitempty"`
}

type softwareTitleAnimation struct {
	Type      string   `json:"type"`
	Speed     *float64 `json:"speed"`
	Intensity *float64 `json:"intensity"`
}

type themeTitlePart struct {
	Text       string `json:"text"`
	Role       string `json:"role"`
	Color      string `json:"color"`
	Effect     string `json:"effect"`
	FontWeight string `json:"font_weight"`
	Italic     *bool  `json:"italic"`
	Underline  *bool  `json:"underline"`
}

type themeTitleLocale struct {
	Defaults map[string][]themeTitlePart            `json:"rich_text"`
	Themes   map[string]map[string][]themeTitlePart `json:"theme_rich_text"`
}

var themeTitleLocales = sync.OnceValue(func() map[string]themeTitleLocale {
	var result map[string]themeTitleLocale
	if raw, err := frontend.ReadFile("theme-title-segments.json"); err == nil {
		_ = json.Unmarshal(raw, &result)
	}
	return result
})

func themeTitleParts(raw json.RawMessage, locale string) []themeTitlePart {
	if len(raw) == 0 {
		return nil
	}
	if raw[0] == '{' {
		var variants map[string]json.RawMessage
		if json.Unmarshal(raw, &variants) != nil {
			return nil
		}
		raw = variants[locale]
		if len(raw) == 0 {
			raw = variants[strings.ReplaceAll(locale, "-", "_")]
		}
	} else if locale != "zh-CN" {
		return nil
	}
	var items []json.RawMessage
	if err := json.Unmarshal(raw, &items); err != nil {
		return nil
	}
	parts := make([]themeTitlePart, 0, len(items))
	for _, item := range items {
		var part themeTitlePart
		if len(item) > 0 && item[0] == '"' {
			_ = json.Unmarshal(item, &part.Text)
		} else {
			_ = json.Unmarshal(item, &part)
		}
		if part.Text != "" {
			parts = append(parts, part)
		}
	}
	return parts
}

func (m softwareThemeManifest) richTitleSegments(locale string) map[string][]SoftwareTitleSegment {
	if len(m.RichTextRoles) == 0 && len(m.RichText) == 0 && len(m.TextEffects) == 0 {
		return nil
	}
	catalog := themeTitleLocales()[locale]
	keys := make(map[string]bool, len(catalog.Defaults)+len(m.RichText))
	for key := range catalog.Defaults {
		keys[key] = true
	}
	for key := range catalog.Themes[m.ID] {
		keys[key] = true
	}
	for key := range m.RichText {
		if strings.HasPrefix(key, "page.") {
			keys[key] = true
		}
	}
	result := make(map[string][]SoftwareTitleSegment)
	for key := range keys {
		parts := catalog.Themes[m.ID][key]
		if len(parts) == 0 {
			parts = themeTitleParts(m.RichText[key], locale)
		}
		if len(parts) == 0 {
			parts = catalog.Defaults[key]
		}
		for _, part := range parts {
			result[key] = append(result[key], m.titleSegment(part))
		}
	}
	return result
}

func titleEffectBound(number *float64, fallback, low, high float64) *float64 {
	value := themeMotionNumber(number, fallback, low, high)
	return &value
}

func (m softwareThemeManifest) titleSegment(part themeTitlePart) SoftwareTitleSegment {
	var role themeTitlePart
	_ = json.Unmarshal(m.RichTextRoles[part.Role], &role)
	var effect struct {
		Fill      string                  `json:"fill"`
		Glow      *softwareTitleDetail    `json:"glow"`
		Outline   *softwareTitleDetail    `json:"outline"`
		Gradient  *softwareTitleDetail    `json:"gradient"`
		Animation *softwareTitleAnimation `json:"animation"`
	}
	_ = json.Unmarshal(m.TextEffects[upgradeFirst(part.Effect, role.Effect)], &effect)
	color := func(token string) string {
		if value := m.resolveColor(token); value != "" {
			return value
		}
		return m.color(token)
	}
	out := SoftwareTitleSegment{Text: part.Text, Color: color(upgradeFirst(effect.Fill, part.Color, role.Color))}
	weight := upgradeFirst(part.FontWeight, role.FontWeight)
	if value, err := strconv.Atoi(weight); err == nil && value >= 100 && value <= 1000 {
		out.Weight = value
	}
	if part.Italic == nil {
		part.Italic = role.Italic
	}
	if part.Underline == nil {
		part.Underline = role.Underline
	}
	out.Italic = part.Italic != nil && *part.Italic
	out.Underline = part.Underline != nil && *part.Underline
	if glow := effect.Glow; glow != nil {
		glow.Color = color(glow.Color)
		glow.Radius = titleEffectBound(glow.Radius, 4, 0, 64)
		glow.Alpha = titleEffectBound(glow.Alpha, 1, 0, 1)
		out.Glow = glow
	}
	if outline := effect.Outline; outline != nil {
		outline.Color = color(outline.Color)
		outline.Width = titleEffectBound(outline.Width, 1, 0, 8)
		out.Outline = outline
	}
	if gradient := effect.Gradient; gradient != nil {
		gradient.From, gradient.To = color(gradient.From), color(gradient.To)
		gradient.Direction = themeMotionChoice(gradient.Direction, "horizontal", "vertical", "diagonal")
		out.Gradient = gradient
	}
	if animation := effect.Animation; animation != nil {
		animation.Type = themeMotionChoice(animation.Type, "none", "breath", "shine", "glitch")
		if animation.Type != "none" {
			limit := 1.0
			if animation.Type == "glitch" {
				limit = .35
			}
			animation.Intensity = titleEffectBound(animation.Intensity, .15, 0, limit)
			animation.Speed = titleEffectBound(animation.Speed, 1, .05, 5)
			out.Animation = animation
		}
	}
	return out
}
