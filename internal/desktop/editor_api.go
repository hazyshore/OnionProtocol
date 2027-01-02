package desktop

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
	"unicode"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type EditorView struct {
	Path           string                `json:"path"`
	Token          string                `json:"token"`
	Title          string                `json:"title"`
	Fullname       string                `json:"fullname"`
	Game           string                `json:"game"`
	Header         string                `json:"header"`
	Version        string                `json:"version"`
	Width          int                   `json:"width"`
	Height         int                   `json:"height"`
	Preview        []byte                `json:"preview"`
	Fields         EditorFields          `json:"fields"`
	Personalities  []EditorChoice        `json:"personalities"`
	Blocks         []EditorBlockOverview `json:"blocks"`
	Plugins        []EditorPlugin        `json:"plugins"`
	Textures       []EditorTexture       `json:"textures"`
	Report         string                `json:"report"`
	Details        string                `json:"details"`
	Face           string                `json:"face"`
	HasKKEx        bool                  `json:"hasKKEx"`
	ReadableKKEx   bool                  `json:"readableKKEx"`
	KKExSummary    string                `json:"kkexSummary"`
	ReadOnlyReason string                `json:"readOnlyReason,omitempty"`
}

type EditorQueueItem struct {
	Path  string `json:"path"`
	Name  string `json:"name"`
	Game  string `json:"game"`
	Error string `json:"error"`
}

type EditorWriteRequest struct {
	Path     string              `json:"path"`
	Token    string              `json:"token"`
	Fields   EditorFields        `json:"fields"`
	Textures []EditorTextureEdit `json:"textures"`
	Preview  []byte              `json:"preview"`
}

type EditorResult struct {
	Output   string         `json:"output"`
	Backup   string         `json:"backup"`
	Verified bool           `json:"verified"`
	Changes  []EditorChange `json:"changes"`
}

func (a *App) EditorChooseCards() ([]string, error) {
	<-a.ready
	return a.openMultipleFilesDialog(runtime.OpenDialogOptions{Title: "选择 KK / KKS 角色卡", Filters: []runtime.FileFilter{{DisplayName: "PNG 角色卡", Pattern: "*.png"}}})
}

func (a *App) EditorChooseOutput(source, mode string) (string, error) {
	<-a.ready
	ext, suffix := ".png", "_编辑"
	title := "另存为角色卡"
	dir := filepath.Dir(source)
	switch mode {
	case "card":
	case "me-embedded":
		suffix = "_ME"
	case "coordinate":
		suffix, title = "_衣装", "导出服装卡"
		a.model.Lock()
		game := a.model.unityInfo.Game
		a.model.Unlock()
		if game == "kk" || game == "kks" {
			folder := a.modelCoordinateDir(game)
			if st, err := os.Stat(folder); filepath.IsAbs(folder) && err == nil && st.IsDir() {
				dir = folder
			}
		}
	case "json":
		ext, suffix, title = ".json", "_解析", "导出解析 JSON"
	case "kkex-json":
		ext, suffix, title = ".json", ".kkex", "导出 KKEx JSON"
	case "kkex-bin":
		ext, suffix, title = ".bin", ".kkex", "导出 KKEx BIN"
	default:
		return "", errors.New("未知的导出方式")
	}
	name := strings.TrimSuffix(filepath.Base(source), filepath.Ext(source)) + suffix + ext
	target, err := a.saveFileDialog(runtime.SaveDialogOptions{Title: title, DefaultDirectory: dir, DefaultFilename: name,
		Filters: []runtime.FileFilter{{DisplayName: strings.ToUpper(strings.TrimPrefix(ext, ".")), Pattern: "*" + ext}}})
	if err == nil && target != "" && !strings.EqualFold(filepath.Ext(target), ext) {
		target += ext
	}
	return target, err
}

func (a *App) EditorInspectQueue(paths []string) []EditorQueueItem {
	results := []EditorQueueItem{}
	for _, path := range paths {
		entry := EditorQueueItem{Path: path, Name: filepath.Base(path)}
		input, err := shareSingleFile(path)
		if err == nil {
			var meta *cardMetadata
			meta, err = shareCardMeta(input)
			if err == nil {
				if meta == nil || meta.Kind != "character" {
					err = errors.New("不是 KK / KKS 角色卡")
				} else {
					entry.Game = meta.Game
					entry.Path = input.path()
				}
			}
		}
		if err != nil {
			entry.Error = err.Error()
		}
		results = append(results, entry)
	}
	return results
}

func (a *App) EditorRead(path string) (EditorView, error) {
	card, err := readEditorCard(path)
	if err != nil {
		return EditorView{}, err
	}
	fields := card.fields()
	title := strings.TrimSuffix(filepath.Base(card.path), filepath.Ext(card.path))
	fullname := card.fullName(fields)
	if name := fullname; name != "" {
		title = name
	}
	detail, face := card.details()
	preview := card.preview
	if len(preview) > editorMaxImageBytes {
		preview = nil
	}
	choices := slices.Clone(editorPersonality[card.game])
	if fields.Personality != nil && !editorHasPersonality(card.game, *fields.Personality) {
		choices = append(choices, EditorChoice{*fields.Personality, fmt.Sprintf("%d · 当前卡片的性格", *fields.Personality)})
	}
	report := card.fullReport()
	textures := card.textures()
	a.editorMediaMu.Lock()
	a.editorMedia = &editorMediaCache{card.path, card.token, card.file.info, textures}
	a.editorMediaMu.Unlock()
	kkex := card.block("KKEx")
	readOnlyReason := ""
	if card.truncated {
		readOnlyReason = errEditorTruncated.Error()
	}
	return EditorView{Path: card.path, Token: card.token, Title: title, Fullname: fullname, Game: card.game, Header: card.header, Version: card.version,
		Width: card.width, Height: card.height, Preview: preview, Fields: fields, Personalities: choices, Blocks: card.blockOverview(),
		Plugins: card.plugins(), Textures: textures, Report: report, Details: detail, Face: face, HasKKEx: kkex != nil, ReadableKKEx: kkex != nil && kkex.data != nil,
		KKExSummary: card.kkexReport(textures).summary(), ReadOnlyReason: readOnlyReason}, nil
}

func editorApply(card *editorCard, request EditorWriteRequest) ([]EditorChange, error) {
	if card.truncated {
		return nil, errEditorTruncated
	}
	changes, err := card.edit(request.Fields)
	if err != nil {
		return nil, err
	}
	textures, err := card.replaceTextures(request.Textures)
	if err != nil {
		return nil, err
	}
	changes = append(changes, textures...)
	if len(request.Preview) > 0 {
		if err = editorValidImage(request.Preview, true); err != nil {
			return nil, err
		}
		ft, w, h := editorImageInfo(request.Preview)
		changes = append(changes, EditorChange{"外层预览图", fmt.Sprintf("PNG · %d × %d", card.width, card.height), fmt.Sprintf("%s · %d × %d", ft, w, h)})
	}
	return changes, nil
}

func (a *App) EditorPreviewDiff(request EditorWriteRequest) ([]EditorChange, error) {
	card, err := editorLoadVersion(request.Path, request.Token)
	if err != nil {
		return nil, err
	}
	return editorApply(card, request)
}

func (a *App) EditorSave(request EditorWriteRequest, target string, overwrite bool) (_ EditorResult, logErr error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	task := a.logs.start("角色卡编辑", "保存角色卡 "+filepath.Base(request.Path))
	defer task.finish(context.Background(), &logErr)
	card, err := editorLoadVersion(request.Path, request.Token)
	if err != nil {
		return EditorResult{}, err
	}
	changes, err := editorApply(card, request)
	if err != nil {
		return EditorResult{}, err
	}
	if overwrite && len(changes) == 0 {
		return EditorResult{}, errors.New("没有需要写回的改动")
	}
	result, err := editorCommit(card, request.Preview, target, overwrite, changes)
	if result.Verified {
		a.logs.add("角色卡编辑", "输出验证通过 · %s", result.Output)
	}
	return result, err
}

func editorCommit(card *editorCard, preview []byte, target string, overwrite bool, changes []EditorChange) (EditorResult, error) {
	if overwrite {
		target = card.path
	}
	output, err := sharePath(target)
	if err != nil {
		return EditorResult{}, err
	}
	if !strings.EqualFold(filepath.Ext(output), ".png") {
		return EditorResult{}, errors.New("角色卡输出必须是 PNG")
	}
	data, err := card.build(preview)
	if err != nil {
		return EditorResult{}, err
	}
	result := EditorResult{Output: output, Changes: changes}
	if overwrite {
		fresh, err := editorLoadVersion(card.path, card.token)
		if err != nil {
			return result, err
		}
		backup, err := editorBackup(fresh)
		if err != nil {
			return result, fmt.Errorf("创建原卡备份失败：%w", err)
		}
		result.Backup = backup
		if _, err = editorLoadVersion(card.path, card.token); err != nil {
			return result, err
		}
	}
	if err = editorVerifiedPut(output, data, overwrite); err != nil {
		return result, err
	}
	result.Verified = true
	return result, nil
}
func editorBackup(card *editorCard) (string, error) {
	ext := filepath.Ext(card.path)
	stem := strings.TrimSuffix(card.path, ext)
	path, err := uniqueShareTarget(stem + ".backup_" + time.Now().Format("20060102_150405") + ext)
	if err != nil {
		return "", err
	}
	err = shareWriteNew(path, func(f *os.File) error {
		source, err := card.file.open()
		if err != nil {
			return err
		}
		defer source.Close()
		n, err := io.Copy(f, source)
		if err == nil && n != card.file.info.Size() {
			err = errors.New("备份长度不符")
		}
		return err
	})
	if err != nil {
		return "", err
	}
	backup, err := readEditorCard(path)
	if err != nil || backup.token != card.token {
		return "", errors.New("备份与原卡不一致")
	}
	return path, nil
}
func (a *App) EditorInspect(path, token, mode, plugin string) (string, error) {
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return "", err
	}
	switch mode {
	case "json":
		data, err := card.inspection()
		return string(data), err
	case "blocks":
		var result strings.Builder
		result.WriteString("Block 概览\n")
		for _, b := range card.blockOverview() {
			fmt.Fprintf(&result, "%s · %s · %d 字节 · %s · %d 项\n", b.Name, b.Version, b.RawSize, b.ParsedType, b.ItemCount)
			if b.ParseError != "" {
				fmt.Fprintln(&result, b.ParseError)
			}
		}
		return result.String(), nil
	case "plugin":
		kkex := card.block("KKEx")
		if kkex == nil || kkex.data == nil {
			return "", errors.New("当前卡片没有可读取的 KKEx")
		}
		return card.kkexReport(nil).pluginText(plugin)
	case "compatibility":
		return card.compatibility(), nil
	default:
		return "", errors.New("未知的检查方式")
	}
}

func (a *App) EditorExport(path, token, mode, target string) (logErr error) {
	task := a.logs.start("角色卡编辑", "导出角色卡数据 "+filepath.Base(path))
	defer task.finish(context.Background(), &logErr)
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return err
	}
	var output []byte
	switch mode {
	case "json":
		output, err = card.inspection()
	case "kkex-json", "kkex-bin":
		b := card.block("KKEx")
		if b == nil || len(b.raw) == 0 {
			return errors.New("当前卡片没有 KKEx 数据")
		}
		if mode == "kkex-bin" {
			output = b.raw
		} else {
			output, err = card.kkexJSON()
		}
	default:
		return errors.New("未知的导出类型")
	}
	if err != nil {
		return err
	}
	return shareWriteNew(target, func(f *os.File) error { _, err := f.Write(output); return err })
}

type editorMediaCache struct {
	path, token string
	info        os.FileInfo
	textures    []EditorTexture
}

func (a *App) EditorTextureBytes(path, token, id string) ([]byte, error) {
	a.editorMediaMu.Lock()
	cache := a.editorMedia
	a.editorMediaMu.Unlock()
	var textures []EditorTexture
	if cache != nil && cache.path == path && cache.token == token {
		info, err := os.Stat(cache.path)
		if err != nil || info.Size() != cache.info.Size() || !info.ModTime().Equal(cache.info.ModTime()) || !os.SameFile(info, cache.info) {
			return nil, errors.New("原卡文件已变化，请重新载入")
		}
		textures = cache.textures
	} else {
		card, err := editorLoadVersion(path, token)
		if err != nil {
			return nil, err
		}
		textures = card.textures()
	}
	for _, item := range textures {
		if item.ID == id {
			if item.Height < 1 || item.Width < 1 || item.Bytes > editorMaxImageBytes || int64(item.Width) > maxImagePixels/int64(item.Height) {
				return nil, errors.New("贴图过大，请使用导出")
			}
			return item.raw, nil
		}
	}
	return nil, errors.New("找不到贴图")
}

func (a *App) EditorExportTextures(path, token, folder string, ids []string) (int, error) {
	return a.EditorExportTexturesWithDrafts(path, token, folder, ids, nil)
}

func (a *App) EditorExportTexturesWithDrafts(path, token, folder string, ids []string, drafts []EditorTextureEdit) (int, error) {
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return 0, err
	}
	var chosenDrafts []EditorTextureEdit
	for _, item := range drafts {
		if slices.Contains(ids, item.ID) {
			chosenDrafts = append(chosenDrafts, item)
		}
	}
	if _, err = card.replaceTextures(chosenDrafts); err != nil {
		return 0, err
	}
	dir, err := sharePath(folder)
	if err != nil {
		return 0, err
	}
	count := 0
	for _, tex := range card.textures() {
		if !slices.Contains(ids, tex.ID) {
			continue
		}
		stem := tex.TexID
		if stem == "" || stem == "0" {
			stem = fmt.Sprintf("image_%03d", count+1)
		}
		stem = strings.Map(func(r rune) rune {
			if unicode.IsLetter(r) || unicode.IsNumber(r) || strings.ContainsRune("._-", r) {
				return r
			}
			return '_'
		}, stem)
		stem = strings.Trim(stem, ".")
		if stem == "" {
			stem = fmt.Sprintf("image_%03d", count+1)
		}
		name := shareSafeName(stem) + "." + strings.ToLower(tex.Format)
		target, err := uniqueShareTarget(filepath.Join(dir, name))
		if err != nil {
			return count, err
		}
		if err = shareWriteNew(target, func(f *os.File) error { _, err := f.Write(tex.raw); return err }); err != nil {
			return count, err
		}
		count++
	}
	if count == 0 {
		return 0, errors.New("没有可导出的选中贴图")
	}
	return count, nil
}

func (a *App) EditorConversionPreview(path, token, game string) ([]EditorChange, error) {
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return nil, err
	}
	return card.convert(game)
}
func (a *App) EditorConvert(path, token, game string) (_ EditorResult, logErr error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	task := a.logs.start("角色卡编辑", "转换角色卡 "+filepath.Base(path))
	defer task.finish(context.Background(), &logErr)
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return EditorResult{}, err
	}
	changes, err := card.convert(game)
	if err != nil {
		return EditorResult{}, err
	}
	result, err := editorCommit(card, nil, "", true, changes)
	if result.Verified {
		a.logs.add("角色卡编辑", "转换输出验证通过 · %s", result.Output)
	}
	return result, err
}
