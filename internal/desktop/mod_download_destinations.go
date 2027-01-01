package desktop

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Only the backend resolves destinations. The UI chooses a category and
// echoes its preview for comparison, never a free-form output directory.
func modDownloadRoot(dir string) (string, bool) {
	if !filepath.IsAbs(dir) || filepath.Dir(filepath.Clean(dir)) == filepath.Clean(dir) {
		return "", false
	}
	actual, err := filepath.EvalSymlinks(dir)
	if err != nil || filepath.Dir(actual) == actual {
		return "", false
	}
	info, err := os.Stat(actual)
	// The global index keeps the configured spelling (including DOS short
	// names). Preserve it for the same directory, but resolve junctions.
	if sameModPath(upgradeLongPath(dir), actual) {
		actual = filepath.Clean(dir)
	}
	return actual, err == nil && info.IsDir()
}

func modDownloadRepository(r *modRepository) (ModSource, error) {
	for _, key := range []string{"mod_repository", "mod_repository_2"} {
		if dir, ok := modDownloadRoot(r.configuredPath(key)); ok {
			return ModSource{Key: key, Root: dir, Game: "repository", Label: "Mod 仓库"}, nil
		}
	}
	return ModSource{}, errors.New("请先在软件设置中配置可用的 Mod 仓库")
}

func completionDestination(r *modRepository, row CompletionRow, mode string) (ModSource, error) {
	switch mode {
	case "repository":
		return modDownloadRepository(r)
	case "game":
		if row.Game != "kk" && row.Game != "kks" {
			return ModSource{}, errors.New("无法确定卡片所属游戏")
		}
		key := row.Game + "_mods"
		if dir, ok := modDownloadRoot(r.configuredPath(key)); ok {
			return ModSource{Key: key, Root: dir, Game: row.Game}, nil
		}
		return ModSource{}, fmt.Errorf("请先配置 %s 的游戏 Mods 目录", strings.ToUpper(row.Game))
	case "card":
		if filepath.IsAbs(row.CardPath) && completionFileExists(row.CardPath) {
			if dir, ok := modDownloadRoot(filepath.Dir(row.CardPath)); ok {
				return ModSource{Game: "card", Root: dir}, nil
			}
		}
		return ModSource{}, errors.New("原卡片或卡片所在目录已不可用")
	default:
		return ModSource{}, errors.New("下载位置无效")
	}
}

// Used for the initial suggestion and legacy API calls only. Card folders
// always require explicit selection.
func completionDownloadDestination(r *modRepository, row CompletionRow) (ModSource, error) {
	dest, err := completionDestination(r, row, "game")
	if err != nil {
		dest, err = completionDestination(r, row, "repository")
	}
	if err != nil {
		return ModSource{}, errors.New("请在下载确认时选择保存位置")
	}
	if row.DownloadDirectory != "" && !sameModPath(dest.Root, row.DownloadDirectory) {
		return ModSource{}, errors.New("下载位置已改变，请重新确认")
	}
	return dest, nil
}

type CompletionDownloadOption struct {
	Mode    string            `json:"mode"`
	Targets map[string]string `json:"targets"`
	Reason  string            `json:"reason,omitempty"`
}

// Only called with a native picker result. Never accept an output path from JS.
func (a *App) setCompletionDownloadFolder(id, path string) (string, error) {
	root, ok := modDownloadRoot(path)
	if !ok {
		return "", errors.New("下载位置无效")
	}
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return "", err
	}
	report.customRoot = root
	return root, nil
}

func (a *App) CompletionPrepareDownloads(id string, ids []string) ([]CompletionDownloadOption, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return nil, err
	}
	report.customRoot = ""
	selected := completionScope(ids, true)
	options := []CompletionDownloadOption{}
	for _, mode := range []string{"game", "repository", "card"} {
		o := CompletionDownloadOption{Mode: mode, Targets: map[string]string{}}
		cache := map[string]ModSource{}
		for _, row := range report.Rows {
			if !selected(row.ID) || !row.cloudCheckable() || len(row.cloudCandidates) == 0 {
				continue
			}
			key := row.Game
			if mode == "card" {
				key = row.CardPath
			}
			dest, ok := cache[key]
			if !ok {
				dest, err = completionDestination(a.repository, row, mode)
				if err != nil {
					o.Reason = err.Error()
					o.Targets = nil
					break
				}
				cache[key] = dest
			}
			o.Targets[row.ID] = dest.Root
		}
		if o.Reason == "" && (len(ids) == 0 || len(o.Targets) != len(ids)) {
			return nil, errors.New("下载项目已变化，请重新检查云端")
		}
		options = append(options, o)
	}
	return options, nil
}

func (a *App) CompletionDownloadTo(id string, ids []string, choices map[string][]string, mode string, preview map[string]string) (CompletionResult, error) {
	if len(ids) == 0 || len(preview) != len(ids) || (mode != "game" && mode != "repository" && mode != "card" && mode != "custom") {
		return CompletionResult{}, errors.New("请重新确认下载位置")
	}
	return a.completionDownloadSelection(id, ids, true, choices, mode, preview)
}
