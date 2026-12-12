package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type ArchiveRequest struct {
	Mode            string               `json:"mode"`
	Paths           []string             `json:"paths"`
	Image           string               `json:"image"`
	Unpack          ArchiveUnpackOptions `json:"unpack"`
	Pack            ArchivePackOptions   `json:"pack"`
	RelativeParents map[string]string    `json:"relative_parents,omitempty"`
}

type ArchiveJobProgress struct {
	Mode     string                  `json:"mode"`
	Running  bool                    `json:"running"`
	Current  int                     `json:"current"`
	Total    int                     `json:"total"`
	Phase    string                  `json:"phase"`
	Paths    []string                `json:"paths,omitempty"`
	Password *ArchivePasswordRequest `json:"password,omitempty"`
}

type ArchiveJobItem struct {
	Input   string   `json:"input"`
	Output  string   `json:"output"`
	Error   string   `json:"error"`
	Warning string   `json:"warning"`
	Partial bool     `json:"partial,omitempty"`
	Paths   []string `json:"paths,omitempty"`
}
type ArchiveJobResult struct {
	Mode      string           `json:"mode"`
	Status    string           `json:"status"`
	Completed int              `json:"completed"`
	Cancelled bool             `json:"cancelled"`
	Items     []ArchiveJobItem `json:"items"`
}

type archiveState struct {
	mu       sync.Mutex
	file     string
	legacy   []string
	cancel   context.CancelFunc
	progress ArchiveJobProgress
	password *archivePasswordWait
	tool     string
	close    bool
}

func (a *App) ArchiveProgress() ArchiveJobProgress {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	progress := a.archive.progress
	if a.archive.password != nil {
		request := a.archive.password.request
		progress.Password = &request
	}
	return progress
}

func (a *App) ArchiveCancel() {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	if a.archive.cancel != nil {
		a.archive.cancel()
	}
}

func (a *App) requestArchiveClose() bool {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	if a.archive.cancel == nil {
		return false
	}
	a.archive.close = true
	a.archive.cancel()
	return true
}

func (a *App) archiveReport(task *runtimeLogTask, current, total int, phase, name string, paths []string) {
	a.archive.mu.Lock()
	a.archive.progress.Current = current
	a.archive.progress.Total = total
	a.archive.progress.Phase = phase
	a.archive.progress.Paths = paths
	a.archive.mu.Unlock()
	task.progress(ModProgress{Phase: phase, Current: current, Total: total, File: name})
}

func archiveOutputReady(path string) (string, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) == filepath.VolumeName(path)+`\` {
		return "", errors.New("请在输出目录设置中选择可用目录")
	}
	if err := os.MkdirAll(path, 0o700); err != nil {
		return "", err
	}
	return filepath.EvalSymlinks(path)
}

func (a *App) ArchiveExecute(request ArchiveRequest) (value ArchiveJobResult, resultErr error) {
	if !archiveModeValid(request.Mode) || len(request.Paths) == 0 {
		return value, errors.New("请先向任务队列添加文件或文件夹")
	}
	a.archive.mu.Lock()
	if a.archive.cancel != nil {
		a.archive.mu.Unlock()
		return value, errors.New("已有解包或打包任务正在运行")
	}
	settings, err := a.archive.settings()
	if err != nil {
		a.archive.mu.Unlock()
		return value, err
	}
	parent := a.ctx
	if parent == nil {
		parent = context.Background()
	}
	ctx, cancel := context.WithCancel(parent)
	a.archive.cancel = cancel
	a.archive.progress = ArchiveJobProgress{Mode: request.Mode, Running: true, Phase: "正在准备任务"}
	a.archive.mu.Unlock()
	defer func() {
		cancel()
		a.archive.mu.Lock()
		a.archive.cancel = nil
		a.archive.progress.Running = false
		closeRequested := a.archive.close
		a.archive.close = false
		a.archive.mu.Unlock()
		if closeRequested && a.ctx != nil {
			go runtime.Quit(a.ctx)
		}
	}()
	title := "解包"
	if request.Mode == "pack" {
		title = "打包"
	}
	task := a.logs.start("解包 / 打包", title)
	defer task.finish(ctx, &resultErr)
	tool, repair := a.archiveToolPaths()
	if tool == "" {
		return value, errors.New("未检测到 7-Zip")
	}
	paths := make([]string, 0, len(request.Paths))
	seen := map[string]bool{}
	for _, path := range request.Paths {
		if !filepath.IsAbs(path) {
			return value, errors.New("任务队列包含无效路径")
		}
		key := normalizedModKey(path)
		if !seen[key] {
			seen[key] = true
			paths = append(paths, filepath.Clean(path))
		}
	}
	value = ArchiveJobResult{Mode: request.Mode, Items: []ArchiveJobItem{}}
	if request.Mode == "pack" {
		value, err = a.executeArchivePack(ctx, &task, value, tool, settings, paths, request)
	} else {
		value, err = a.executeArchiveUnpack(ctx, &task, value, tool, repair, settings, paths, request)
	}
	if errors.Is(err, context.Canceled) {
		value.Cancelled = true
		err = nil
	}
	if err == nil {
		switch {
		case value.Cancelled:
			value.Status = "cancelled"
		case value.Completed == 0:
			value.Status = "failed"
		case value.Completed < len(value.Items) || slices.ContainsFunc(value.Items, func(item ArchiveJobItem) bool { return item.Partial }):
			value.Status = "partial"
		default:
			value.Status = "success"
		}
		message := fmt.Sprintf("%s完成 %d / %d 项", title, value.Completed, len(value.Items))
		if value.Cancelled {
			message = "任务已取消，" + message
		}
		a.archiveReport(&task, value.Completed, len(value.Items), message, "", nil)
	}
	return value, err
}

func (a *App) recordArchiveItem(result *ArchiveJobResult, item ArchiveJobItem, err error) {
	if err != nil {
		item.Error = err.Error()
		a.logs.add("解包 / 打包", "%s：%s", item.Input, item.Error)
	} else {
		result.Completed++
		a.logs.add("解包 / 打包", "已校验输出：%s", item.Output)
	}
	if item.Warning != "" {
		a.logs.add("解包 / 打包", "%s", item.Warning)
	}
	result.Items = append(result.Items, item)
}

func (a *App) executeArchivePack(ctx context.Context, task *runtimeLogTask, result ArchiveJobResult, tool string, settings ArchiveSettings, paths []string, request ArchiveRequest) (ArchiveJobResult, error) {
	options := request.Pack
	if settings.Media == "" {
		return result, errors.New("请选择素材池")
	}
	if _, err := archiveCompressionArgs(options); err != nil {
		return result, err
	}
	if options.Onion {
		if options.KeyMode == "image" || options.KeyMode == "image+password" {
			if !filepath.IsAbs(request.Image) {
				return result, errors.New("请选择原始图片密钥")
			}
		}
		if options.KeyMode == "password" && options.Password == "" {
			options.KeyMode = "builtin"
		}
	}
	root, err := archiveOutputReady(settings.Pack)
	if err != nil {
		return result, err
	}
	pool, err := archiveCarrierPool(settings.Media)
	if err != nil {
		return result, err
	}
	for index, path := range paths {
		if ctx.Err() != nil {
			break
		}
		name := filepath.Base(path)
		item := ArchiveJobItem{Input: name, Paths: []string{path}}
		a.archiveReport(task, index, len(paths), "正在压缩和校验", name, item.Paths)
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() {
			a.recordArchiveItem(&result, item, errors.New("待打包文件夹不可用"))
			continue
		}
		item.Output, item.Warning, err = runPackFolder(ctx, tool, path, root, request.Image, options, &pool)
		a.recordArchiveItem(&result, item, err)
	}
	result.Cancelled = ctx.Err() != nil
	return result, nil
}

func (a *App) executeArchiveUnpack(ctx context.Context, task *runtimeLogTask, result ArchiveJobResult, tool, repair string, settings ArchiveSettings, paths []string, request ArchiveRequest) (ArchiveJobResult, error) {
	groups, err := collectArchiveSources(ctx, paths, request.Unpack.Preserve && !settings.Source, request.RelativeParents)
	if err != nil {
		return result, err
	}
	root := ""
	if !settings.Source {
		root, err = archiveOutputReady(settings.Unpack)
		if err != nil {
			return result, err
		}
	}
	for index, group := range groups {
		if ctx.Err() != nil {
			break
		}
		name := group.files[0].rel
		item := ArchiveJobItem{Input: name, Paths: make([]string, 0, len(group.files))}
		for _, file := range group.files {
			item.Paths = append(item.Paths, file.path())
		}
		a.archiveReport(task, index, len(groups), "正在识别分卷和解包", name, item.Paths)
		target := group.directory
		if !settings.Source {
			if group.relative != "" {
				if err := safeModDir(root, group.relative); err != nil {
					a.recordArchiveItem(&result, item, err)
					continue
				}
			}
			target = filepath.Join(root, group.relative)
		}
		unlock := archiveUnlock{passwords: archivePasswords(request.Unpack.Passwords)}
		if len(unlock.passwords) == 1 {
			unlock.ask = a.waitArchivePassword
		}
		item.Output, item.Warning, item.Partial, err = unpackArchiveGroup(ctx, tool, repair, target, request.Image, group, request.Unpack, &unlock)
		a.recordArchiveItem(&result, item, err)
	}
	result.Cancelled = ctx.Err() != nil
	return result, nil
}
