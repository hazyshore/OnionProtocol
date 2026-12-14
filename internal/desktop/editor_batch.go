package desktop

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type editorBatchState struct {
	mu       sync.Mutex
	cancel   context.CancelFunc
	progress ModProgress
}

type EditorBatchOptions struct {
	Folder            string `json:"folder"`
	Game              string `json:"game"`
	TaskName          string `json:"taskName"`
	CopyExisting      bool   `json:"copyExisting"`
	PreserveStructure bool   `json:"preserveStructure"`
}
type EditorBatchSetup struct {
	Folder   string `json:"folder"`
	TaskName string `json:"taskName"`
	Convert  int    `json:"convert"`
	Copy     int    `json:"copy"`
	Invalid  int    `json:"invalid"`
}
type EditorBatchRow struct {
	Source     string `json:"source"`
	SourceGame string `json:"sourceGame"`
	TargetGame string `json:"targetGame"`
	Action     string `json:"action"`
	Output     string `json:"output"`
	Status     string `json:"status"`
	Error      string `json:"error"`
}
type EditorBatchResult struct {
	Output    string           `json:"output"`
	Record    string           `json:"record"`
	Converted int              `json:"converted"`
	Copied    int              `json:"copied"`
	Skipped   int              `json:"skipped"`
	Remaining int              `json:"remaining"`
	Failed    []string         `json:"failed"`
	Rows      []EditorBatchRow `json:"rows"`
}

func editorBatchTaskName(game string) string {
	return "Character_Cards_to_" + strings.ToUpper(game) + "_" + time.Now().Format("20060102_150405")
}

var editorBatchTaskPattern = regexp.MustCompile("^Character_Cards_to_(?:KK|KKS)_[0-9]{8}_[0-9]{6}$")

func editorBatchGameValid(game string) bool { return game == "kk" || game == "kks" }

func (a *App) editorBatchPrefs() map[string]string {
	dirs := map[string]string{}
	if a.repository == nil {
		return dirs
	}
	for _, game := range []string{"kk", "kks"} {
		dirs[game] = modConfigString(a.repository.legacy, "koi_editor_batch_output_"+game)
	}
	if raw, err := os.ReadFile(filepath.Join(a.repository.profile, "editor-batch.json")); err == nil {
		_ = json.Unmarshal(raw, &dirs)
	}
	return dirs
}
func (a *App) editorRememberBatchDir(game, dir string) error {
	if a.repository == nil {
		return nil
	}
	dirs := a.editorBatchPrefs()
	dirs[game] = dir
	path := filepath.Join(a.repository.profile, "editor-batch.json")
	raw, err := json.MarshalIndent(dirs, "", "  ")
	if err != nil {
		return err
	}
	if err = os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".editor-batch-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(raw)
	err = errors.Join(err, f.Close())
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

func (a *App) EditorBatchPreview(paths []string, game string) (EditorBatchSetup, error) {
	if !editorBatchGameValid(game) {
		return EditorBatchSetup{}, errors.New("请选择目标游戏")
	}
	result := EditorBatchSetup{Folder: a.editorBatchPrefs()[game], TaskName: editorBatchTaskName(game)}
	for _, item := range a.EditorInspectQueue(paths) {
		switch {
		case item.Error != "":
			result.Invalid++
		case item.Game == game:
			result.Copy++
		default:
			result.Convert++
		}
	}
	if result.Folder != "" {
		if info, err := os.Stat(result.Folder); err != nil || !info.IsDir() {
			result.Folder = ""
		}
	}
	return result, nil
}

func (a *App) EditorChooseBatchFolder(current string) (string, error) {
	<-a.ready
	if info, err := os.Stat(current); err != nil || !info.IsDir() {
		current = ""
	}
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择批量转换输出目录", DefaultDirectory: current})
}

func (a *App) EditorRememberBatchFolder(game, path string) error {
	if !editorBatchGameValid(game) {
		return errors.New("请选择目标游戏")
	}
	dir, err := sharePath(path)
	if err != nil {
		return err
	}
	if st, err := os.Stat(dir); err != nil || !st.IsDir() {
		return errors.New("输出目录不可用")
	}
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	return a.editorRememberBatchDir(game, dir)
}

func (a *App) EditorBatchCancel() {
	a.editorBatch.mu.Lock()
	defer a.editorBatch.mu.Unlock()
	if a.editorBatch.cancel != nil {
		a.editorBatch.cancel()
	}
}
func (a *App) EditorBatchProgress() ModProgress {
	a.editorBatch.mu.Lock()
	defer a.editorBatch.mu.Unlock()
	return a.editorBatch.progress
}

func editorCommonRoot(items []EditorQueueItem) string {
	var parent string
	for _, item := range items {
		if item.Error != "" {
			continue
		}
		path := item.Path
		if resolved, err := filepath.EvalSymlinks(path); err == nil {
			path = resolved
		}
		if parent == "" {
			parent = filepath.Dir(path)
			continue
		}
		for {
			if _, err := modRelative(parent, path); err == nil {
				break
			}
			if filepath.Dir(parent) == parent {
				return ""
			}
			parent = filepath.Dir(parent)
		}
	}
	if parent == "" || filepath.Dir(parent) == parent {
		return ""
	}
	return parent
}
func editorRelativeOutput(parent, path string) string {
	if parent != "" {
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil {
			resolved = path
		}
		if rel, err := modRelative(parent, resolved); err == nil {
			return rel
		}
	}
	return filepath.Base(path)
}

func (a *App) EditorBatchConvert(paths []string, folder, game string) (EditorBatchResult, error) {
	return a.EditorBatchConvertWithOptions(paths, EditorBatchOptions{Folder: folder, Game: game, CopyExisting: true, PreserveStructure: true})
}
func (a *App) EditorBatchConvertWithOptions(paths []string, options EditorBatchOptions) (_ EditorBatchResult, logErr error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	game := options.Game
	if !editorBatchGameValid(game) {
		return EditorBatchResult{}, errors.New("请选择目标游戏")
	}
	if len(paths) == 0 {
		return EditorBatchResult{}, errors.New("编辑队列为空")
	}
	parent, err := sharePath(options.Folder)
	if err != nil {
		return EditorBatchResult{}, err
	}
	if info, err := os.Stat(parent); err != nil || !info.IsDir() {
		return EditorBatchResult{}, errors.New("输出目录不可用，请重新选择")
	}
	name := options.TaskName
	if !editorBatchTaskPattern.MatchString(name) || !strings.HasPrefix(name, "Character_Cards_to_"+strings.ToUpper(game)+"_") {
		name = editorBatchTaskName(game)
	}
	ctx, cancel := context.WithCancel(context.Background())
	a.editorBatch.mu.Lock()
	a.editorBatch.cancel = cancel
	a.editorBatch.mu.Unlock()
	defer func() {
		cancel()
		a.editorBatch.mu.Lock()
		a.editorBatch.cancel = nil
		a.editorBatch.progress = ModProgress{}
		a.editorBatch.mu.Unlock()
	}()
	task := a.logs.start("角色卡编辑", "批量转换角色卡")
	defer task.finish(ctx, &logErr)
	entries := a.EditorInspectQueue(paths)
	hasWork := false
	for _, item := range entries {
		if item.Error == "" && (item.Game != game || options.CopyExisting) {
			hasWork = true
			break
		}
	}
	if !hasWork {
		return EditorBatchResult{}, errors.New("没有可处理的角色卡")
	}
	dir, err := uniqueShareTarget(filepath.Join(parent, name))
	if err != nil {
		return EditorBatchResult{}, err
	}
	if err = os.Mkdir(dir, 0o700); err != nil {
		return EditorBatchResult{}, err
	}
	result := EditorBatchResult{Output: dir, Rows: []EditorBatchRow{}, Failed: []string{}}
	root := ""
	if options.PreserveStructure {
		root = editorCommonRoot(entries)
	}
	for index, item := range entries {
		row := EditorBatchRow{Source: item.Path, SourceGame: item.Game, TargetGame: game}
		if ctx.Err() != nil {
			row.Action, row.Status = "not_processed", "cancelled"
			result.Remaining++
			result.Rows = append(result.Rows, row)
			continue
		}
		a.editorBatch.mu.Lock()
		a.editorBatch.progress = ModProgress{Phase: "正在批量转换角色卡", Current: index, Total: len(entries), File: item.Name}
		task.progress(a.editorBatch.progress)
		a.editorBatch.mu.Unlock()
		if item.Error == "" && item.Game == game && !options.CopyExisting {
			row.Action, row.Status = "skip", "skipped"
			result.Skipped++
			result.Rows = append(result.Rows, row)
			continue
		}
		row.Action = "convert"
		if item.Game == game {
			row.Action = "copy"
		}
		err = func() error {
			if item.Error != "" {
				return errors.New(item.Error)
			}
			card, err := readEditorCard(item.Path)
			if err != nil {
				return err
			}
			if card.truncated {
				return errEditorTruncated
			}
			if card.game != item.Game {
				return errors.New("卡片游戏类型在检查后发生变化")
			}
			relative := editorRelativeOutput(root, card.path)
			if err = safeModDir(dir, filepath.Dir(relative)); err != nil {
				return err
			}
			target, err := uniqueShareTarget(filepath.Join(dir, relative))
			if err != nil {
				return err
			}
			row.Output = target
			if card.game == game {
				err = shareWriteNew(target, func(out *os.File) error {
					source, err := card.file.open()
					if err != nil {
						return err
					}
					defer source.Close()
					_, err = io.Copy(out, shareReader{ctx, source})
					return errors.Join(err, ctx.Err())
				})
				if err == nil {
					result.Copied++
				}
				return err
			}
			changes, err := card.convert(game)
			if err != nil {
				return err
			}
			if err = ctx.Err(); err != nil {
				return err
			}
			if _, err = editorCommit(card, nil, target, false, changes); err == nil {
				result.Converted++
			}
			return err
		}()
		if errors.Is(err, context.Canceled) {
			row.Action, row.Status, row.Output = "not_processed", "cancelled", ""
			result.Remaining++
		} else if err != nil {
			row.Status, row.Error = "failed", err.Error()
			result.Failed = append(result.Failed, item.Name+" · "+row.Error)
		} else {
			row.Status = "completed"
		}
		result.Rows = append(result.Rows, row)
	}
	record := filepath.Join(dir, "conversion_record.csv")
	a.logs.add("角色卡编辑", "批量转换结果：已转换 %d，复制 %d，跳过 %d，失败 %d，未处理 %d", result.Converted, result.Copied, result.Skipped, len(result.Failed), result.Remaining)
	if err = shareWriteNew(record, func(f *os.File) error {
		if _, err = f.WriteString("\ufeff"); err != nil {
			return err
		}
		w := csv.NewWriter(f)
		w.UseCRLF = true
		_ = w.Write([]string{"source_path", "source_game", "target_game", "action", "output_path", "status", "error"})
		for _, row := range result.Rows {
			_ = w.Write([]string{row.Source, row.SourceGame, row.TargetGame, row.Action, row.Output, row.Status, row.Error})
		}
		w.Flush()
		return w.Error()
	}); err != nil {
		return result, fmt.Errorf("写入转换记录失败：%w", err)
	}
	result.Record = record
	if err = a.editorRememberBatchDir(game, parent); err != nil {
		return result, fmt.Errorf("保存批量转换目录失败：%w", err)
	}
	return result, nil
}
