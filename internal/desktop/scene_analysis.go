package desktop

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"maps"
	"slices"
	"strconv"
	"strings"
)

type sceneAnalysis struct {
	Path                   string                   `json:"path"`
	FileName               string                   `json:"file_name"`
	IsPNG                  bool                     `json:"is_png"`
	IsScene                bool                     `json:"is_scene"`
	FileSize               int64                    `json:"file_size"`
	PNGSize                int64                    `json:"png_size"`
	ExtraSize              int64                    `json:"extra_size"`
	Version                string                   `json:"version"`
	Game                   string                   `json:"game_hint"`
	ObjectCount            int                      `json:"object_count"`
	FirstObjectType        int32                    `json:"first_object_type"`
	FirstObjectTypeLabel   string                   `json:"first_object_type_label"`
	ObjectTypeCounts       map[string]int           `json:"object_type_counts"`
	EmbeddedCharacterCount int                      `json:"embedded_character_count"`
	RequiredModCount       int                      `json:"required_mod_count"`
	DependencySourceCounts map[string]int           `json:"dependency_source_counts"`
	RequiredModGUIDs       []string                 `json:"required_mod_guids"`
	EmbeddedCharacters     []sceneEmbeddedCharacter `json:"embedded_characters"`
	Objects                []sceneObject            `json:"scene_objects"`
	Environment            sceneObjectStream        `json:"environment"`
	Timeline               SceneTimeline            `json:"timeline"`
	DependenciesAnalyzed   bool                     `json:"dependencies_analyzed"`
	AnalysisNotes          []string                 `json:"analysis_notes"`
	Warnings               []string                 `json:"warnings"`
	Parser                 string                   `json:"parser"`
	id                     string
	input                  shareInputFile
}

type sceneEmbeddedCharacter struct {
	Index         int      `json:"index"`
	Offset        int64    `json:"offset"`
	EndOffset     int64    `json:"end_offset"`
	Product       uint32   `json:"product_no"`
	Header        string   `json:"header"`
	Version       string   `json:"version"`
	FaceImageSize int64    `json:"face_image_size"`
	BlockNames    []string `json:"block_names"`
	LastName      string   `json:"lastname"`
	FirstName     string   `json:"firstname"`
	Nickname      string   `json:"nickname"`
	ModCount      int      `json:"required_mod_count"`
	Mods          []string `json:"required_mod_guids"`
	ParseError    string   `json:"parse_error"`
	layout        modCharacterLayout
	coverSize     int64 // Outer PNG only. Zero requests a numbered cover.
}

func (c sceneEmbeddedCharacter) name() string {
	return upgradeFirst(strings.TrimSpace(c.LastName+" "+c.FirstName), c.Nickname, fmt.Sprintf("内嵌角色 %d", c.Index+1))
}

type sceneObject struct {
	Path          string         `json:"path"`
	Key           string         `json:"key"`
	DictionaryKey int32          `json:"dic_key"`
	ObjectType    int32          `json:"object_type"`
	TypeLabel     string         `json:"type_label"`
	Depth         int            `json:"depth"`
	Name          string         `json:"name"`
	Visible       bool           `json:"visible"`
	TreeState     int32          `json:"tree_state"`
	Position      [3]float64     `json:"position"`
	Rotation      [3]float64     `json:"rotation"`
	Scale         [3]float64     `json:"scale"`
	ChildCount    int            `json:"child_count"`
	Sex           int32          `json:"sex"`
	CharacterName string         `json:"character_name"`
	ItemGroup     int32          `json:"item_group"`
	ItemCategory  int32          `json:"item_category"`
	ItemNumber    int32          `json:"item_no"`
	Light         int32          `json:"light_no"`
	CameraActive  bool           `json:"camera_active"`
	Text          int32          `json:"text_id"`
	Fields        map[string]any `json:"fields"`
	ParseError    string         `json:"parse_error"`
	Animation     *[3]int32      `json:"-"`
	displayName   string
	modGUID       string
	modName       string
}

type sceneObjectLocation struct{ key, path string }

func sceneObjectLabel(kind int32) string {
	switch kind {
	case 0:
		return "Character / 角色"
	case 1:
		return "Item / 物件"
	case 2:
		return "Light / 灯光"
	case 3:
		return "Folder / 文件夹"
	case 4:
		return "Route / 路径"
	case 5:
		return "Camera / 相机"
	case 7:
		return "Text / 文本"
	default:
		return fmt.Sprintf("未知类型 %d", kind)
	}
}

func inspectScene(ctx context.Context, path string, progress func(int, string)) (*sceneAnalysis, error) {
	progress(2, "正在读取场景数据")
	input, err := shareSingleFile(path)
	if err != nil {
		return nil, err
	}
	file, err := input.open()
	if err != nil {
		return nil, err
	}
	defer file.Close()
	size := input.info.Size()
	info := &sceneAnalysis{
		Path: input.path(), FileName: input.rel, FileSize: size, ObjectCount: -1, FirstObjectType: -1,
		ObjectTypeCounts: map[string]int{}, EmbeddedCharacters: []sceneEmbeddedCharacter{},
		DependencySourceCounts: map[string]int{}, RequiredModGUIDs: []string{},
		Objects: []sceneObject{}, AnalysisNotes: []string{}, Warnings: []string{},
		Environment: emptySceneEnvironment(), Timeline: defaultSceneTimeline(0),
		Parser: "OnionKoiLoader.Scene", id: shareID(), input: input,
	}
	info.IsPNG, info.PNGSize, info.ExtraSize = scenePNGRange(file, size)
	if !info.IsPNG {
		info.DependenciesAnalyzed = true
		warning := "不是 PNG 文件"
		if size > sceneFileLimit {
			warning = fmt.Sprintf("文件过大：%d bytes", size)
		}
		info.Warnings = append(info.Warnings, warning)
		return info, checkSceneInput(input, file)
	}
	payload := io.NewSectionReader(file, info.PNGSize, info.ExtraSize)
	progress(10, "正在识别场景头信息")
	if warning := readSceneHeader(ctx, payload, info); warning != "" {
		info.Warnings = append(info.Warnings, "场景头解析失败："+warning)
		info.Timeline.Classification, info.Timeline.Confidence, info.Timeline.ParseError = "unknown", "low", "不是可识别的 KK/KKS 场景卡。"
		return info, checkSceneInput(input, file)
	}
	info.IsScene = true

	progress(18, "正在解析内嵌角色")
	characters, err := discoverSceneCharacters(ctx, payload)
	if err != nil {
		return nil, err
	}
	info.EmbeddedCharacters, info.EmbeddedCharacterCount = characters, len(characters)
	info.Game = sceneGameHint(characters)

	progress(28, "正在解析 Studio 对象树")
	objects, end, treeError := readFullSceneTree(ctx, payload, characters)
	info.Objects = objects
	plugins, indexed := shareSceneKKEx(ctx, payload)
	if !indexed {
		plugins = shareKKExIndex{}
	}
	if len(objects) > 0 {
		readSceneObjectLabels(ctx, payload, objects, plugins)
	}
	if treeError != "" {
		info.Environment.End, info.Environment.ParseError = end, treeError
	} else {
		info.Environment = readSceneEnvironment(ctx, payload, info.Version, end)
	}
	if info.Environment.ParseError != "" && len(info.Objects) == 0 {
		info.Warnings = append(info.Warnings, "场景对象树解析失败："+info.Environment.ParseError)
	}
	presets := 0
	for _, object := range info.Objects {
		info.ObjectTypeCounts[object.TypeLabel]++
		if object.Animation != nil && slices.Max(object.Animation[:]) > 0 {
			presets++
		}
	}
	if len(info.Objects) == 0 {
		if info.FirstObjectTypeLabel != "" {
			info.ObjectTypeCounts["首个对象："+info.FirstObjectTypeLabel] = 1
		}
		if info.ObjectCount > 1 {
			info.ObjectTypeCounts["未展开对象"] = info.ObjectCount - 1
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	progress(38, "正在分析 Timeline")
	info.Timeline, err = inspectSceneTimeline(ctx, payload, presets, plugins.timeline)
	if err != nil {
		return nil, err
	}
	if treeError == "" {
		info.Timeline.bindObjects(info.Objects)
	}
	progress(72, "正在生成分析结果")
	info.collectNotes()
	if len(characters) == 0 {
		info.Warnings = append(info.Warnings, "未发现可提取的内嵌角色卡。该场景可能没有角色，或当前解析器暂不支持该结构。")
	}
	progress(96, "正在生成分析结果")
	if err := checkSceneInput(input, file); err != nil {
		return nil, err
	}
	return info, ctx.Err()
}

const sceneFileLimit = 1024 << 20

func scenePNGRange(file io.ReaderAt, size int64) (isPNG bool, png, extra int64) {
	if size > sceneFileLimit {
		return false, 0, 0
	}
	var header [8]byte
	if _, err := file.ReadAt(header[:], 0); err != nil || string(header[:]) != "\x89PNG\r\n\x1a\n" {
		return false, 0, 0
	}
	for offset := int64(8); offset <= size-12; {
		if _, err := file.ReadAt(header[:], offset); err != nil {
			break
		}
		offset += 12 + int64(binary.BigEndian.Uint32(header[:4]))
		if offset > size {
			break
		}
		if string(header[4:]) == "IEND" {
			return true, offset, size - offset
		}
	}
	return true, 0, 0
}

func readSceneHeader(ctx context.Context, payload *io.SectionReader, info *sceneAnalysis) (reason string) {
	defer func() {
		if strings.HasPrefix(reason, "字符串长度异常") {
			reason = "场景版本" + reason
		}
	}()
	defer sceneDecodeFailure(&reason)
	r := sceneDecoder{shareSceneCursor: newShareSceneCursor(ctx, payload)}
	version := r.takeText(32)
	if !strings.Contains(version, ".") || strings.ContainsFunc(version, func(c rune) bool { return c != '.' && (c < '0' || c > '9') }) {
		r.fail("不像场景版本号")
	}
	count := r.countEntries("对象", 200000)
	info.Version, info.ObjectCount = version, count
	if count > 0 && payload.Size()-r.pos >= 8 {
		r.integer()
		info.FirstObjectType = r.integer()
		info.FirstObjectTypeLabel = sceneObjectLabel(info.FirstObjectType)
	}
	return
}

func sceneGameHint(cards []sceneEmbeddedCharacter) string {
	for _, hint := range []struct{ header, game string }{
		{"KoiKatuCharaSun", "KKS / Sunshine"}, {"KoiKatuCharaSP", "KK Special Patch"},
		{"KoiKatuCharaS", "KK Steam"}, {"KoiKatuChara", "KK"},
	} {
		if slices.ContainsFunc(cards, func(card sceneEmbeddedCharacter) bool { return strings.Contains(card.Header, hint.header) }) {
			return hint.game + " 场景倾向（来自内嵌角色头）"
		}
	}
	return "未知（场景头本身不直接标明 KK/KKS）"
}

func (info *sceneAnalysis) collectNotes() {
	if len(info.Objects) > 0 {
		info.AnalysisNotes = append(info.AnalysisNotes,
			"已递归读取 Studio 对象树与原生字段：层级、基础变换、角色状态、物件颜色/Pattern/骨骼、灯光、路径、镜头和文本字段。",
			"文本报告只显示摘要；完整字段请导出 JSON 查看 scene_objects[].fields 与 environment。解析过程只读，不会修改场景卡。",
			"插件私有数据会尽量 MessagePack 解包；无法解释的二进制块以大小和 hex 预览保留。")
	} else if info.ObjectCount > 0 {
		info.AnalysisNotes = append(info.AnalysisNotes, "当前仅读取到场景头，Studio 对象树解析未成功展开。")
	}
	if len(info.EmbeddedCharacters) > 0 {
		info.AnalysisNotes = append(info.AnalysisNotes, "内嵌角色数量来自场景二进制中的角色卡结构扫描，可能包含文件夹/子对象中的角色。")
	}
	if info.Environment.ParseError != "" {
		info.AnalysisNotes = append(info.AnalysisNotes, "场景全局设置摘要未完全读取："+info.Environment.ParseError)
	}
}

func discoverSceneCharacters(ctx context.Context, payload *io.SectionReader) ([]sceneEmbeddedCharacter, error) {
	cards := []sceneEmbeddedCharacter{}
	err := visitModScenePartsWith(ctx, payload, func(*io.SectionReader) error { return nil }, func(data any) {
		cards = append(cards, data.(sceneEmbeddedCharacter))
	}, func(r *io.SectionReader, start int64, embedded bool) (any, int64, error) {
		if len(cards) >= 10000 {
			return nil, start + 1, errors.New("内嵌角色数量超过解析上限")
		}
		layout, err := readModCharacterLayout(r, start, embedded)
		if err != nil {
			return nil, 0, err
		}
		info := readSceneCharacter(r, layout, len(cards))
		return info, layout.end, nil
	})
	return cards, err
}

func readSceneCharacter(payload *io.SectionReader, layout modCharacterLayout, index int) sceneEmbeddedCharacter {
	out := sceneEmbeddedCharacter{
		Index: index, Offset: layout.start, EndOffset: layout.end, Product: layout.product,
		Header: layout.header, Version: layout.version, FaceImageSize: layout.faceSize, layout: layout,
		BlockNames: []string{}, Mods: []string{},
	}
	out.coverSize = scenePortraitSize(io.NewSectionReader(payload, layout.faceStart, layout.faceSize))
	list, err := readModCharacterIndex(payload, layout)
	if err != nil {
		return out
	}
	mods := map[string]bool{}
	for _, entry := range list {
		block, ok := entry.(map[string]any)
		if !ok {
			continue
		}
		name := mpText(block["name"])
		out.BlockNames = append(out.BlockNames, name)
		if name != "Parameter" && name != "KKEx" {
			continue
		}
		chunk, err := layout.block(payload, block)
		if err != nil || chunk.Size() == 0 {
			continue
		}
		if name == "KKEx" {
			data, err := completionReadKKEx(chunk)
			if err == nil {
				collectModExtSave(data, mods)
			}
			continue
		}
		raw, err := readModCardRange(chunk, 0, chunk.Size())
		if err != nil {
			continue
		}
		decoded, err := mpDecode(raw)
		parameter, ok := decoded.(map[string]any)
		if !ok || err != nil {
			continue
		}
		text := func(keys ...string) string {
			value, _ := modMapValue(parameter, keys...)
			return strings.TrimSpace(modGUIDText(value))
		}
		out.LastName = text("lastname", "familyName")
		out.FirstName = text("firstname", "givenName")
		out.Nickname = text("nickname")
	}
	out.Mods = slices.Sorted(maps.Keys(mods))
	out.ModCount = len(out.Mods)
	return out
}

func (info *sceneAnalysis) report() string {
	var lines []string
	write := func(format string, arguments ...any) { lines = append(lines, fmt.Sprintf(format, arguments...)) }
	value := func(text string) string {
		if text == "" {
			return "-"
		}
		return text
	}
	numeric := func(n int) string {
		if n < 0 {
			return "-"
		}
		return strconv.Itoa(n)
	}
	write("场景卡分析结果")
	write("")
	write("基础信息：")
	write("  文件：%s", info.Path)
	write("  PNG：%s", sceneYesNo(info.IsPNG))
	write("  场景卡：%s", sceneYesNo(info.IsScene))
	write("  游戏倾向：%s", value(info.Game))
	write("  版本：%s", value(info.Version))
	write("  PNG 图像段：%d bytes", info.PNGSize)
	write("  附加数据段：%d bytes", info.ExtraSize)
	write("")
	write("场景结构线索：")
	write("  声明对象数：%s", numeric(info.ObjectCount))
	write("  首个对象类型：%s", value(info.FirstObjectTypeLabel))
	for _, label := range slices.Sorted(maps.Keys(info.ObjectTypeCounts)) {
		write("  %s：%d", label, info.ObjectTypeCounts[label])
	}
	write("  内嵌角色线索：%d", info.EmbeddedCharacterCount)
	if info.DependenciesAnalyzed {
		write("  疑似 Mod 依赖：%d", info.RequiredModCount)
	}
	env := info.Environment
	if env.MapID >= 0 || env.Tail != "" || env.ModHeader != "" {
		write("")
		write("场景全局设置摘要：")
		write("  地图 ID：%s", numeric(int(env.MapID)))
		write("  背景：%s", value(env.Background))
		write("  画框：%s", value(env.Frame))
		write("  尾标：%s", value(env.Tail))
		write("  插件数据：%s", value(env.ModHeader))
	}
	timeline := info.Timeline
	write("")
	write("Timeline 分析")
	write("  分类：%s", timeline.label())
	write("  存在 Timeline：%s", sceneYesNo(timeline.Present))
	write("  时长：%s", timeline.durationText())
	write("  SFX：%s", sceneYesNo(timeline.SFX))
	write("  分类置信度：%s", timeline.confidenceText())
	write("  轨道：%d；关键帧：%d；角色运动轨道：%d", timeline.Tracks, timeline.Keyframes, timeline.CharacterTracks)
	if timeline.Presets > 0 {
		write("  Studio 预设动画引用：%d", timeline.Presets)
	}
	if timeline.ParseError != "" {
		write("  解析错误：%s", timeline.ParseError)
	}
	for _, warning := range timeline.Warnings {
		write("  - %s", warning)
	}
	if len(info.Objects) > 0 {
		write("")
		write("Studio 对象树：")
		for _, object := range info.Objects[:min(120, len(info.Objects))] {
			indent := strings.Repeat("  ", object.Depth+1)
			name := upgradeFirst(object.Name, object.CharacterName, fmt.Sprintf("%s #%d", object.TypeLabel, object.DictionaryKey))
			state := "隐藏"
			if object.Visible {
				state = "可见"
			}
			var details []string
			switch {
			case object.ObjectType == 0 && object.Sex >= 0:
				details = append(details, fmt.Sprintf("sex=%d", object.Sex))
			case object.ObjectType == 1 && object.ItemGroup >= 0:
				details = append(details, fmt.Sprintf("item=%d/%d/%d", object.ItemGroup, object.ItemCategory, object.ItemNumber))
			case object.ObjectType == 2 && object.Light >= 0:
				details = append(details, fmt.Sprintf("light=%d", object.Light))
			case object.ObjectType == 5:
				active := "inactive"
				if object.CameraActive {
					active = "active"
				}
				details = append(details, active)
			}
			if object.ChildCount > 0 {
				details = append(details, fmt.Sprintf("children=%d", object.ChildCount))
			}
			suffix := ""
			if len(details) > 0 {
				suffix = " | " + strings.Join(details, "; ")
			}
			write("%s- %s #%d：%s [%s] pos=(%.3g, %.3g, %.3g)%s", indent, object.TypeLabel, object.DictionaryKey,
				name, state, object.Position[0], object.Position[1], object.Position[2], suffix)
			if object.ParseError != "" {
				write("%s  解析提示：%s", indent, object.ParseError)
			}
		}
		if len(info.Objects) > 120 {
			write("  ... 另有 %d 个对象未显示，可导出 JSON 查看完整列表。", len(info.Objects)-120)
		}
	}
	if len(info.EmbeddedCharacters) > 0 {
		write("")
		write("内嵌角色：")
		for _, card := range info.EmbeddedCharacters {
			blocks := strings.Join(card.BlockNames[:min(8, len(card.BlockNames))], ", ")
			if len(card.BlockNames) > 8 {
				blocks += fmt.Sprintf(" ... +%d", len(card.BlockNames)-8)
			}
			write("  #%d %s", card.Index+1, card.name())
			write("     头信息：%s | version=%s", card.Header, card.Version)
			write("     偏移：%d - %d | 脸图：%d bytes", card.Offset, card.EndOffset, card.FaceImageSize)
			write("     块：%s", value(blocks))
			if info.DependenciesAnalyzed {
				write("     角色 KKEx 依赖线索：%d", card.ModCount)
				if len(card.Mods) > 0 {
					sample := strings.Join(card.Mods[:min(8, len(card.Mods))], ", ")
					if len(card.Mods) > 8 {
						sample += fmt.Sprintf(" ... +%d", len(card.Mods)-8)
					}
					write("     角色依赖 GUID：%s", sample)
				}
			}
		}
	}
	for _, block := range []struct {
		title string
		items []string
	}{{"解析说明：", info.AnalysisNotes}, {"提示 / 警告：", info.Warnings}} {
		if len(block.items) > 0 {
			write("")
			write("%s", block.title)
			for _, item := range block.items {
				write("  - %s", item)
			}
		}
	}
	return strings.Join(lines, "\n")
}
