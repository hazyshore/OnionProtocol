package desktop

import (
	"path/filepath"
	"strings"
	"testing"
)

func TestResolveLanguage(t *testing.T) {
	for system, want := range map[string]string{
		"zh-Hans": "zh-CN", "zh-SG": "zh-CN", "zh-Hant": "zh-TW", "zh_HK": "zh-TW",
		"ja": "ja-JP", "ko-KR": "ko-KR", "ru": "ru-RU", "fr-FR": "en-US",
	} {
		if got := resolveLanguage("system", system); got != want {
			t.Errorf("system %q: got %q, want %q", system, got, want)
		}
		if got := resolveLanguage("ja-JP", system); got != "ja-JP" {
			t.Errorf("explicit language lost for %s", system)
		}
	}
}

func TestLiveLanguageAndDialog(t *testing.T) {
	a := &App{software: softwareState{file: filepath.Join(t.TempDir(), "software-settings.json")}}
	for _, choice := range []string{"en-US", "zh-TW", "ko-KR", "ja-JP", "ru-RU", "system", "zh-CN"} {
		got, err := a.SettingsChangeLanguage(choice)
		if err != nil || got != resolveLanguage(choice, systemLanguage()) || a.SettingsActiveLanguage() != got {
			t.Fatalf("change %q: %q, %v", choice, got, err)
		}
		prefs, err := a.software.preferences()
		if err != nil || prefs.Language != choice {
			t.Fatalf("saved language: %q, %v", prefs.Language, err)
		}
		title := a.uiTemplate("选择 {v0} 游戏目录", "KKS")
		if !strings.Contains(title, "KKS") || strings.Contains(title, "{v0}") || got != "zh-CN" && title == "选择 KKS 游戏目录" {
			t.Errorf("%s dialog: %q", got, title)
		}
	}
	if _, err := a.SettingsChangeLanguage("invalid"); err == nil || a.SettingsActiveLanguage() != "zh-CN" {
		t.Fatal("invalid selection changed the active language")
	}
}
