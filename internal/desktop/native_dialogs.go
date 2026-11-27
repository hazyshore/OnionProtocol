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
	var messages map[string]map[string]string
	if data, err := frontend.ReadFile("module-locales.json"); err == nil {
		_ = json.Unmarshal(data, &messages)
	}
	return messages
})

func (a *App) uiText(chinese string) string {
	locale := a.SettingsActiveLanguage()
	if locale != "zh-CN" {
		if value := loadNativeMessages()[locale][chinese]; value != "" {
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
	result := slices.Clone(filters)
	for i := range result {
		result[i].DisplayName = a.uiText(result[i].DisplayName)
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
