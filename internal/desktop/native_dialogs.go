package desktop

import (
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

var loadNativeMessages = sync.OnceValue(func() map[string]map[string]string {
	messages := make(map[string]map[string]string)
	for locale := range softwareLanguages {
		if locale == "zh-CN" || locale == "system" {
			continue
		}
		var catalog map[string]string
		if data, err := frontend.ReadFile("locales/" + locale + "/legacy.json"); err == nil && json.Unmarshal(data, &catalog) == nil {
			messages[locale] = catalog
		}
	}
	return messages
})

func (a *App) uiText(chinese string) string {
	return nativeText(a.SettingsActiveLanguage(), chinese)
}

func nativeText(locale, chinese string) string {
	if locale != "zh-CN" {
		catalogs := loadNativeMessages()
		if value := upgradeFirst(catalogs[locale][chinese], catalogs["en-US"][chinese]); value != "" {
			return value
		}
	}
	return chinese
}

func (a *App) uiTemplate(chinese string, values ...string) string {
	replacements := make([]string, 0, 2*len(values))
	for index, value := range values {
		replacements = append(replacements, fmt.Sprintf("{v%d}", index), value)
	}
	return strings.NewReplacer(replacements...).Replace(a.uiText(chinese))
}

func (a *App) localDialogFilters(filters []runtime.FileFilter) []runtime.FileFilter {
	return nativeFilters(a.SettingsActiveLanguage(), filters)
}

func nativeFilters(locale string, filters []runtime.FileFilter) []runtime.FileFilter {
	result := slices.Clone(filters)
	for i := range result {
		result[i].DisplayName = nativeText(locale, result[i].DisplayName)
	}
	return result
}

func (a *App) openFileDialog(options runtime.OpenDialogOptions) (string, error) {
	options.Title = a.uiText(options.Title)
	options.Filters = a.localDialogFilters(options.Filters)
	return runtime.OpenFileDialog(a.ctx, options)
}

func (a *App) openMultipleFilesDialog(options runtime.OpenDialogOptions) ([]string, error) {
	options.Title = a.uiText(options.Title)
	options.Filters = a.localDialogFilters(options.Filters)
	return runtime.OpenMultipleFilesDialog(a.ctx, options)
}

func (a *App) openDirectoryDialog(options runtime.OpenDialogOptions) (string, error) {
	options.Title = a.uiText(options.Title)
	return runtime.OpenDirectoryDialog(a.ctx, options)
}

func (a *App) saveFileDialog(options runtime.SaveDialogOptions) (string, error) {
	options.Title = a.uiText(options.Title)
	options.Filters = a.localDialogFilters(options.Filters)
	return runtime.SaveFileDialog(a.ctx, options)
}
