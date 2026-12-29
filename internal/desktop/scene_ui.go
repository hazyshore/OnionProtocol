package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type sceneState struct {
	mu         sync.Mutex
	work       sync.Mutex
	result     *sceneAnalysis
	progress   ModProgress
	lastFolder string
	source     *sceneSource
}

type SceneView struct {
	ID             string       `json:"id"`
	Path           string       `json:"path"`
	Report         string       `json:"report"`
	Timeline       string       `json:"timeline"`
	CharacterCount int          `json:"characterCount"`
	Details        sceneDetails `json:"details"`
}

type SceneExtraction struct {
	Files     []string `json:"files"`
	Folder    string   `json:"folder,omitempty"`
	Warning   string   `json:"warning,omitempty"`
	Cancelled bool     `json:"cancelled,omitempty"`
}

const sceneExtractDirKey = "koi_scene_extract_dir"

func (a *App) SceneChooseCard() (string, error) {
	<-a.ready
	return a.openFileDialog(runtime.OpenDialogOptions{
		Title: "选择 KK/KKS Studio 场景卡",
		Filters: []runtime.FileFilter{
			{DisplayName: "PNG 场景卡", Pattern: "*.png"},
			{DisplayName: "所有文件", Pattern: "*.*"},
		},
	})
}

func (a *App) SceneIsCard(path string) bool {
	if !strings.EqualFold(filepath.Ext(path), ".png") {
		return false
	}
	input, err := shareSingleFile(path)
	if err != nil {
		return false
	}
	file, err := input.open()
	if err != nil {
		return false
	}
	defer file.Close()
	png, offset, length := scenePNGRange(file, input.info.Size())
	return png && readSceneHeader(a.sceneContext(), io.NewSectionReader(file, offset, length), &sceneAnalysis{}) == ""
}

func (a *App) SceneAnalyze(path string) (_ SceneView, logErr error) {
	if !a.scene.work.TryLock() {
		return SceneView{}, errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	a.scene.mu.Lock()
	a.scene.result = nil
	a.scene.mu.Unlock()
	ctx := a.sceneContext()
	task := a.logs.start("场景卡工具", "分析场景卡 "+filepath.Base(path))
	defer task.finish(ctx, &logErr)
	defer a.sceneProgress(0, "")
	info, err := inspectScene(ctx, path, func(current int, label string) {
		a.sceneProgress(current, label)
		task.progress(ModProgress{Phase: label, Current: current, Total: 100})
	})
	if err != nil {
		return SceneView{}, err
	}
	a.scene.mu.Lock()
	a.scene.result = info
	a.scene.mu.Unlock()
	if info.IsScene {
		a.logs.add("场景卡工具", "场景版本 %s，对象 %d 个，内嵌角色 %d 张", info.Version, info.ObjectCount, info.EmbeddedCharacterCount)
	} else if len(info.Warnings) > 0 {
		a.logs.add("场景卡工具", "未识别为场景卡：%s", info.Warnings[0])
	}
	return SceneView{
		ID: info.id, Path: info.Path, Report: info.report(), Timeline: info.Timeline.summary(),
		CharacterCount: info.EmbeddedCharacterCount, Details: info.details(),
	}, nil
}

func (a *App) SceneProgress() ModProgress {
	a.scene.mu.Lock()
	defer a.scene.mu.Unlock()
	return a.scene.progress
}

func (a *App) sceneProgress(current int, label string) {
	a.scene.mu.Lock()
	defer a.scene.mu.Unlock()
	a.scene.progress = ModProgress{Phase: label, Current: current, Total: 100}
}

func (a *App) sceneContext() context.Context {
	if a.ctx != nil {
		return a.ctx
	}
	return context.Background()
}

func (a *App) sceneResult(id string) (*sceneAnalysis, error) {
	a.scene.mu.Lock()
	defer a.scene.mu.Unlock()
	if a.scene.result == nil || a.scene.result.id != id {
		return nil, errors.New("请先分析当前场景卡")
	}
	return a.scene.result, nil
}

func (a *App) SceneChooseOutput(id string, extract bool) (string, error) {
	info, err := a.sceneResult(id)
	if err != nil {
		return "", err
	}
	<-a.ready
	parent := filepath.Dir(info.Path)
	if extract {
		return a.chooseSceneExtractDirectory(info.Path)
	}
	name := strings.TrimSuffix(info.FileName, filepath.Ext(info.FileName)) + ".koi_scene.json"
	target, err := a.saveFileDialog(runtime.SaveDialogOptions{
		Title: "导出场景 JSON", DefaultDirectory: parent, DefaultFilename: name,
		Filters: []runtime.FileFilter{{DisplayName: "JSON 文件", Pattern: "*.json"}},
	})
	if err == nil && target != "" && !strings.EqualFold(filepath.Ext(target), ".json") {
		target += ".json"
	}
	return target, err
}

func (a *App) chooseSceneExtractDirectory(source string) (string, error) {
	a.scene.mu.Lock()
	previous := a.scene.lastFolder
	a.scene.mu.Unlock()
	if previous == "" && a.repository != nil {
		previous = a.repository.configuredPath(sceneExtractDirKey)
	}
	if sceneOutputDirectory(previous) {
		return previous, nil
	}
	parent := filepath.Dir(source)
	preferred := filepath.Join(parent, strings.TrimSuffix(filepath.Base(source), filepath.Ext(source))+"_scene_characters")
	if !sceneOutputDirectory(preferred) {
		preferred = parent
	}
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择角色卡提取目录", DefaultDirectory: preferred})
}

func sceneOutputDirectory(path string) bool {
	if !filepath.IsAbs(path) {
		return false
	}
	info, err := os.Stat(path)
	return err == nil && info.IsDir()
}

func (a *App) rememberSceneExtractDirectory(folder string) error {
	a.scene.mu.Lock()
	a.scene.lastFolder = folder
	a.scene.mu.Unlock()
	if a.repository == nil {
		return nil
	}
	r := a.repository
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.prefs.Paths == nil {
		r.prefs.Paths = map[string]string{}
	}
	old, exists := r.prefs.Paths[sceneExtractDirKey]
	if exists && sameModPath(old, folder) {
		return nil
	}
	r.prefs.Paths[sceneExtractDirKey] = folder
	if err := r.savePreferences(); err != nil {
		if exists {
			r.prefs.Paths[sceneExtractDirKey] = old
		} else {
			delete(r.prefs.Paths, sceneExtractDirKey)
		}
		return err
	}
	return nil
}

func (a *App) SceneExtractSelected(source string) (_ SceneExtraction, logErr error) {
	if !a.scene.work.TryLock() {
		return SceneExtraction{}, errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	input, err := shareSingleFile(source)
	if err != nil {
		return SceneExtraction{}, err
	}
	<-a.ready
	folder, err := a.chooseSceneExtractDirectory(input.path())
	if err != nil {
		return SceneExtraction{}, err
	}
	if folder == "" {
		return SceneExtraction{Cancelled: true}, nil
	}
	task := a.logs.start("场景卡工具", "提取内嵌角色")
	defer task.finish(a.sceneContext(), &logErr)
	info, err := sceneInputCharacters(a.sceneContext(), input)
	if err != nil {
		return SceneExtraction{}, err
	}
	return a.writeSelectedSceneCharacters(info, info.EmbeddedCharacters, folder)
}

func (a *App) writeSelectedSceneCharacters(info *sceneAnalysis, cards []sceneEmbeddedCharacter, folder string) (SceneExtraction, error) {
	rememberErr := a.rememberSceneExtractDirectory(folder)
	out, err := extractSceneCharacterCards(a.sceneContext(), info, cards, folder)
	if rememberErr != nil {
		out.Warning = strings.TrimSpace(out.Warning + " 输出目录未能保存：" + rememberErr.Error())
	}
	if err == nil {
		a.logs.add("场景卡工具", "已提取 %d 张角色卡到 %s", len(out.Files), folder)
		if out.Warning != "" {
			a.logs.add("场景卡工具", "%s", out.Warning)
		}
	}
	return out, err
}

// SceneExtractCharacters writes the selected cards from the current analysis.
// A nil or empty selection requests all the embedded cards.
func (a *App) SceneExtractCharacters(id string, indices []int) (_ SceneExtraction, logErr error) {
	if !a.scene.work.TryLock() {
		return SceneExtraction{}, errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	info, err := a.sceneResult(id)
	if err != nil {
		return SceneExtraction{}, err
	}
	cards := info.EmbeddedCharacters
	if len(indices) > 0 {
		selected := make([]bool, len(cards))
		for _, index := range indices {
			if index < 0 || index >= len(cards) {
				return SceneExtraction{}, errors.New("内嵌角色已变化，请重新分析场景卡")
			}
			selected[index] = true
		}
		cards = slices.DeleteFunc(slices.Clone(cards), func(card sceneEmbeddedCharacter) bool { return !selected[card.Index] })
	}
	if len(cards) == 0 {
		return SceneExtraction{Files: []string{}}, nil
	}
	<-a.ready
	folder, err := a.chooseSceneExtractDirectory(info.Path)
	if err != nil {
		return SceneExtraction{}, err
	}
	if folder == "" {
		return SceneExtraction{Cancelled: true}, nil
	}
	task := a.logs.start("场景卡工具", "提取内嵌角色")
	defer task.finish(a.sceneContext(), &logErr)
	return a.writeSelectedSceneCharacters(info, cards, folder)
}

func sceneInputCharacters(ctx context.Context, input shareInputFile) (*sceneAnalysis, error) {
	file, err := input.open()
	if err != nil {
		return nil, err
	}
	defer file.Close()
	png, offset, length := scenePNGRange(file, input.info.Size())
	if !png || length == 0 {
		return nil, errors.New("不是有效的 PNG 场景卡。")
	}
	payload := io.NewSectionReader(file, offset, length)
	info := &sceneAnalysis{Path: input.path(), FileName: input.rel, PNGSize: offset, ExtraSize: length, input: input}
	if reason := readSceneHeader(ctx, payload, info); reason != "" {
		return nil, errors.New("当前文件未识别为 KK/KKS Studio 场景卡：" + reason)
	}
	info.EmbeddedCharacters, err = discoverSceneCharacters(ctx, payload)
	if err != nil {
		return nil, err
	}
	return info, checkSceneInput(input, file)
}

func (a *App) SceneExportTimeline(id string) (string, error) {
	return a.saveSceneTimeline(id, nil)
}

func (a *App) SceneExportTracks(id string, indices []int) (string, error) {
	if len(indices) == 0 {
		return "", errors.New("请先选择轨道")
	}
	return a.saveSceneTimeline(id, indices)
}

func (a *App) saveSceneTimeline(id string, indices []int) (target string, logErr error) {
	if !a.scene.work.TryLock() {
		return "", errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	info, err := a.sceneResult(id)
	if err != nil {
		return "", err
	}
	if info.Timeline.xmlSize == 0 {
		return "", errors.New("没有可导出的 Timeline 轨道")
	}
	var selected map[int]bool
	suffix := ".timeline.xml"
	if len(indices) > 0 {
		selected = make(map[int]bool)
		for _, index := range indices {
			if index < 0 || index >= len(info.Timeline.previewTracks) {
				return "", errors.New("找不到所选轨道")
			}
			selected[index] = true
		}
		suffix = ".tracks.xml"
	}
	<-a.ready
	name := strings.TrimSuffix(info.FileName, filepath.Ext(info.FileName)) + suffix
	target, err = a.saveFileDialog(runtime.SaveDialogOptions{
		Title: "导出 Timeline XML", DefaultDirectory: filepath.Dir(info.Path), DefaultFilename: name,
		Filters: []runtime.FileFilter{{DisplayName: "Timeline XML", Pattern: "*.xml"}},
	})
	if err != nil || target == "" {
		return "", err
	}
	if !strings.EqualFold(filepath.Ext(target), ".xml") {
		target += ".xml"
	}
	task := a.logs.start("场景卡工具", "导出 Timeline XML")
	defer task.finish(a.sceneContext(), &logErr)
	if err := exportSceneTimeline(info, target, selected); err != nil {
		return "", err
	}
	return target, nil
}

func exportSceneTimeline(info *sceneAnalysis, target string, selected map[int]bool) error {
	timeline := info.Timeline
	if timeline.xmlSize == 0 {
		return errors.New("没有可导出的 Timeline 轨道")
	}
	source, err := info.input.open()
	if err != nil {
		return err
	}
	defer source.Close()
	if err := checkSceneInput(info.input, source); err != nil {
		return err
	}
	return writeCompletionExport(target, func(file *os.File) error {
		xml := io.NewSectionReader(source, info.PNGSize+timeline.xmlOffset, timeline.xmlSize)
		hash := sha256.New()
		var raw bytes.Buffer
		var dst io.Writer = file
		if selected != nil {
			raw.Grow(int(timeline.xmlSize))
			dst = &raw
		}
		if _, err := io.CopyN(io.MultiWriter(dst, hash), xml, timeline.xmlSize); err != nil {
			return err
		}
		if [sha256.Size]byte(hash.Sum(nil)) != timeline.xmlHash {
			return errors.New("场景卡已变化，请重新分析")
		}
		if selected != nil {
			if err := writeSelectedTracks(file, raw.Bytes(), selected); err != nil {
				return err
			}
		}
		return checkSceneInput(info.input, source)
	})
}

func (a *App) SceneExport(id, target string) (logErr error) {
	if !a.scene.work.TryLock() {
		return errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	info, err := a.sceneResult(id)
	if err != nil {
		return err
	}
	target, err = sharePath(target)
	if err != nil {
		return err
	}
	if !strings.EqualFold(filepath.Ext(target), ".json") {
		return errors.New("请选择 JSON 导出文件")
	}
	task := a.logs.start("场景卡工具", "导出场景 JSON")
	defer task.finish(a.sceneContext(), &logErr)
	return writeCompletionExport(target, func(file *os.File) error {
		encoder := json.NewEncoder(file)
		encoder.SetEscapeHTML(false)
		encoder.SetIndent("", "  ")
		return encoder.Encode(info)
	})
}

func (a *App) SceneExtract(id, folder string) (SceneExtraction, error) {
	if !a.scene.work.TryLock() {
		return SceneExtraction{}, errors.New("请等待当前场景卡操作结束")
	}
	defer a.scene.work.Unlock()
	info, err := a.sceneResult(id)
	if err != nil {
		return SceneExtraction{}, err
	}
	folder, err = sharePath(folder)
	if err != nil {
		return SceneExtraction{}, err
	}
	if stat, err := os.Stat(folder); err != nil || !stat.IsDir() {
		return SceneExtraction{}, errors.New("请选择现有的角色卡输出目录")
	}
	out, err := extractSceneCharacters(a.sceneContext(), info, folder)
	if len(out.Files) > 0 {
		a.scene.mu.Lock()
		a.scene.lastFolder = folder
		a.scene.mu.Unlock()
	}
	return out, err
}

func checkSceneInput(input shareInputFile, file *os.File) error {
	current, err := os.Lstat(input.path())
	if err != nil || !current.Mode().IsRegular() || !os.SameFile(input.info, current) ||
		current.Size() != input.info.Size() || !current.ModTime().Equal(input.info.ModTime()) {
		return errors.New("场景卡已变化，请重新分析")
	}
	stat, err := file.Stat()
	if err != nil || !os.SameFile(current, stat) || current.Size() != stat.Size() || !current.ModTime().Equal(stat.ModTime()) {
		return errors.New("场景卡已变化，请重新分析")
	}
	return nil
}

func extractSceneCharacters(ctx context.Context, info *sceneAnalysis, folder string) (SceneExtraction, error) {
	return extractSceneCharacterCards(ctx, info, info.EmbeddedCharacters, folder)
}

func extractSceneCharacterCards(ctx context.Context, info *sceneAnalysis, cards []sceneEmbeddedCharacter, folder string) (SceneExtraction, error) {
	out := SceneExtraction{Files: []string{}, Folder: folder}
	if len(cards) == 0 {
		return out, nil
	}
	file, err := info.input.open()
	if err != nil {
		return out, err
	}
	defer file.Close()
	if err := checkSceneInput(info.input, file); err != nil {
		return out, err
	}
	payload := io.NewSectionReader(file, info.PNGSize, info.ExtraSize)
	stem := strings.TrimSuffix(info.FileName, filepath.Ext(info.FileName))
	numbered := 0
	for _, item := range cards {
		target, err := writeSceneCharacter(ctx, info.input, file, payload, item, folder, stem)
		if err != nil {
			if len(out.Files) == 0 {
				return out, err
			}
			out.Warning = fmt.Sprintf("提取在第 %d 张角色卡停止：%s", item.Index+1, err)
			break
		}
		out.Files = append(out.Files, target)
		if item.coverSize == 0 {
			numbered++
		}
	}
	if numbered > 0 {
		out.Warning = strings.TrimSpace(out.Warning + fmt.Sprintf(" %d 张角色卡缺少可用头像，已使用编号封面，原始角色数据已保留。", numbered))
	}
	return out, nil
}

func writeSceneCharacter(ctx context.Context, input shareInputFile, source *os.File, payload *io.SectionReader, item sceneEmbeddedCharacter, folder, stem string) (string, error) {
	name := shareSafeName(fmt.Sprintf("%s_scene_chara_%02d_%s", stem, item.Index+1, item.name()))
	layout := item.layout
	for suffix := 0; suffix < 10000; suffix++ {
		if err := ctx.Err(); err != nil {
			return "", err
		}
		candidate := name
		if suffix > 0 {
			candidate += fmt.Sprintf("_%d", suffix)
		}
		target := filepath.Join(folder, candidate+".png")
		if _, err := os.Lstat(target); err == nil {
			continue
		} else if !errors.Is(err, os.ErrNotExist) {
			return "", err
		}
		err := shareWriteNew(target, func(out *os.File) error {
			cover, err := item.cover(payload)
			if err != nil {
				return err
			}
			composite := io.MultiReader(
				cover,
				io.NewSectionReader(payload, layout.start, layout.end-layout.start),
			)
			if _, err := io.Copy(out, shareReader{ctx, composite}); err != nil {
				return err
			}
			return checkSceneInput(input, source)
		})
		if err == nil {
			return target, nil
		}
		if _, statErr := os.Lstat(target); statErr != nil {
			return "", err
		}
	}
	return "", errors.New("目标目录中存在过多同名角色卡")
}
