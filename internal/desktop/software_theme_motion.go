package desktop

import (
	"encoding/json"
	"math"
	"slices"
	"strings"
)

type SoftwareWallpaperTransition struct {
	Type       string  `json:"type"`
	DurationMS int     `json:"durationMs"`
	Direction  string  `json:"direction"`
	Distance   float64 `json:"distance"`
	Easing     string  `json:"easing"`
}

type SoftwareWallpaperMotion struct {
	Type   string  `json:"type"`
	Amount float64 `json:"amount"`
	Smooth float64 `json:"smooth"`
	Zoom   float64 `json:"zoom"`
	Speed  float64 `json:"speed"`
}

func themeMotionChoice(raw string, choices ...string) string {
	value := strings.ToLower(strings.TrimSpace(raw))
	if slices.Contains(choices, value) {
		return value
	}
	return choices[0]
}

func themeMotionNumber(value *float64, fallback, low, high float64) float64 {
	if value == nil {
		return fallback
	}
	return min(high, max(low, *value))
}

func (m softwareThemeManifest) wallpaperTransition(name string) *SoftwareWallpaperTransition {
	var raw struct {
		Type       string   `json:"type"`
		DurationMS *float64 `json:"duration_ms"`
		Direction  string   `json:"direction"`
		Distance   *float64 `json:"distance"`
		Easing     string   `json:"easing"`
	}
	if data := m.BackgroundTransitions[strings.TrimSpace(name)]; len(data) == 0 || data[0] != '{' || json.Unmarshal(data, &raw) != nil {
		return nil
	}
	return &SoftwareWallpaperTransition{
		Type:       themeMotionChoice(raw.Type, "crossfade", "slide_fade", "zoom_fade"),
		DurationMS: int(math.Round(themeMotionNumber(raw.DurationMS, 280, 80, 2000))),
		Direction:  themeMotionChoice(raw.Direction, "from_right", "from_left", "from_top", "from_bottom", "to_right", "to_left", "to_top", "to_bottom"),
		Distance:   themeMotionNumber(raw.Distance, 42, 0, 160),
		Easing:     themeMotionChoice(raw.Easing, "out_cubic", "linear", "in_out_cubic"),
	}
}

func (m softwareThemeManifest) wallpaperMotion(name string) *SoftwareWallpaperMotion {
	var raw struct {
		Type   string   `json:"type"`
		Amount *float64 `json:"amount"`
		Smooth *float64 `json:"smooth"`
		Zoom   *float64 `json:"zoom_safe_area"`
		Speed  *float64 `json:"speed"`
	}
	if data := m.BackgroundMotions[strings.TrimSpace(name)]; len(data) == 0 || data[0] != '{' || json.Unmarshal(data, &raw) != nil {
		return nil
	}
	return &SoftwareWallpaperMotion{
		Type:   themeMotionChoice(raw.Type, "mouse_parallax", "slow_drift"),
		Amount: themeMotionNumber(raw.Amount, 12, 0, 60),
		Smooth: themeMotionNumber(raw.Smooth, .12, .01, 1),
		Zoom:   themeMotionNumber(raw.Zoom, 1.05, 1, 1.2),
		Speed:  themeMotionNumber(raw.Speed, 1, .05, 5),
	}
}
