package desktop

import (
	"errors"
	"strings"
)

func resolveLanguage(choice, system string) string {
	if choice != "system" {
		if softwareLanguages[choice] {
			return choice
		}
		return "zh-CN"
	}
	parts := strings.Split(strings.ToLower(strings.ReplaceAll(system, "_", "-")), "-")
	switch parts[0] {
	case "zh":
		for _, tag := range parts[1:] {
			switch tag {
			case "hant", "tw", "hk", "mo":
				return "zh-TW"
			case "hans":
				return "zh-CN"
			}
		}
		return "zh-CN"
	case "ja":
		return "ja-JP"
	case "ko":
		return "ko-KR"
	case "ru":
		return "ru-RU"
	default:
		return "en-US"
	}
}

// SettingsSetLanguage remains available for clients that only save a preference.
// Live changes use the same persistence path before notifying the current UI.
func (a *App) SettingsChangeLanguage(choice string) (string, error) {
	if !softwareLanguages[choice] {
		return "", errors.New("界面语言无效")
	}
	locale := resolveLanguage(choice, systemLanguage())
	a.software.mu.Lock()
	defer a.software.mu.Unlock()
	if err := a.updateSoftwarePreferencesLocked(func(p *softwarePreferences) { p.Language = choice }); err != nil {
		return "", err
	}
	a.software.startLanguage = locale
	return locale, nil
}
