package desktop

import (
	"archive/zip"

	"encoding/binary"
	"fmt"
	"io"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"golang.org/x/text/cases"
	"golang.org/x/text/unicode/norm"
)

var cleanupTextureWords = strings.Split("tex|texture|overlay|body overlay|face overlay|eye overlay|eyeover|tattoo|skin|detailmask|alpha|mask|normalmap|normal map|ramp|diffuse|albedo|emission|specular|bump|贴图|纹理|材质|法线|遮罩", "|")
var cleanupHeelWords = strings.Split("heel|highheel|high heel|stiletto|stiletto heels|shoe|shoes|高跟|高跟鞋", "|")
var cleanupPreviewWords = strings.Split("preview|预览|thumb|thumbnail|render|pic", "|")
var cleanupPreviewNames = strings.Split("screenshot|screen shot|screen_capture|screencapture|屏幕截图|截图|スクリーンショット|read me|readme|how to|setting guide|work list|worklist|if have problem|免责声明|disclaimer|使用教学|使用教學|新手导引|新手導引", "|")
var cleanupTextureFolders = strings.Split("overlay|overlays|texture|textures|chara_tex|studio_tex|maintex|tex|normalmap|normal map|ramp|贴图|纹理|材质|法线|遮罩|纹|服装眼睛|eye|服装", "|")
var cleanupHeelFolders = strings.Split("stiletto|highheel|high heel|heels|bepinex_config_stiletto_heels|高跟|鞋", "|")
var cleanupNoise = strings.Fields("kk kks card cards chara charas coordinate coordinates clothes mod mods overlay overlays texture textures tex maintex studio_tex chara_tex preview pic thumb thumbnail render userdata bepinex plugins female male scene scenes 角色卡 服装卡 场景卡 贴图 预览 插件 插件配置")
var cleanupPostPaths = strings.Split("postprocessingeffects|post processing effects|postprocessing|post processing|postprocess|post process|graphicssettings|graphics settings|com.illusionmods.graphics|graphicsmod|dhh|后处理|配色文件|配色", "|")
var cleanupPostRoots = strings.Split("postprocessingeffects|post processing effects|postprocessing|post processing|postprocess|post process|ppe|ppe2|ppe3|后处理|后处理配置|配色文件|配色", "|")
var cleanupPostSections = strings.Split("[bloom]|[ambient occlusion]|[color grading]|[depth of field]|[vignette]|[chromatic aberration]|[sun shafts]|[screen space reflections]", "|")

var cleanupASCIICompact = regexp.MustCompile("[^a-z0-9]+")
var cleanupContextClothing = regexp.MustCompile("^(top|bottom|coat|dress|clothes?|outfit)[0-9]*$")
var cleanupKKMarker = regexp.MustCompile("(^|[^a-z])kk([^a-z]|$)")
var cleanupKSMarker = regexp.MustCompile("(^|[^a-z])ks([^a-z]|$)")
var cleanupKKSMarker = regexp.MustCompile("(^|[^a-z])kks([^a-z]|$)")
var cleanupNumericFolder = regexp.MustCompile("^[0-9 _.,()\\-]+$|^[0-9一二三四五六七八九十]+月[①-⑩]?$")
var cleanupCardFolder = regexp.MustCompile("^[0-9]*\\s*(kk|kks)?\\s*card($|[ _(-])")
var cleanupAuthorMarker = regexp.MustCompile("[\\[【]([^\\]】]{1,80})[\\]】]")
var cleanupAuthorPrefix = regexp.MustCompile("^\\s*[\\[【][^\\]】]{1,80}[\\]】]\\s*")
var cleanupDatePrefix = regexp.MustCompile("^[0-9]{4}[-_][^ ]*\\s+|^[0-9]{1,2}月[①-⑩]?\\s*")
var cleanupRemarkSuffix = regexp.MustCompile("(?i)\\s*\\((headmod|no headmod|head mod|test)\\)\\s*$")
var cleanupHashedPNG = regexp.MustCompile("(?i)^(?:[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64})$")
var cleanupClothingSuffix = regexp.MustCompile("[0-9]+$")

var cleanupTextureNames = []struct {
	name  string
	match *regexp.Regexp
}{
	{"eye", regexp.MustCompile("(^|[^a-z])eye([_ .-]?(l|r|left|right|base|old))?([_ .-]?[0-9]+)?$")},
	{"face", regexp.MustCompile("(^|[^a-z])(s[_ .-]?)?face([_ .-]?[0-9]+)?$")},
	{"cloth", regexp.MustCompile("(^|[^a-z])cloth[0-9]*([_ .-][a-z0-9]+)*$")},
	{"bra", regexp.MustCompile("^bra[_ .-]?[ab]([_ .-]?[0-9]+)?$")},
	{"body_part", regexp.MustCompile("(^|[^a-z])(neck|uv|ear)([_ .-][a-z0-9]+)*$")},
	{"color_map", regexp.MustCompile("(^|[^a-z])(hair|body)[_ .-]?color([_ .-][a-z0-9]+)*$")},
	{"body_texture", regexp.MustCompile("(^|[^a-z])(tatto+|hitomi)([_ .-][a-z0-9]+)*$|^pumpkin ass$|^(目|ハイライト|耳朵)$|髪$")},
	{"clothing", regexp.MustCompile("(^|[^a-z])(swim[_ .-]?bra|bunnysuit|bunny)$")},
	{"body_overlay", regexp.MustCompile("^([a-z0-9]+[_ .-])?swim$|bodyover$")},
	{"material_map", regexp.MustCompile("^.+[_-]me$")},
}
var cleanupEyeCompact = regexp.MustCompile("(^|[^a-z])eye(left|right|base|old)[0-9]*$")
var cleanupCompactClothing = regexp.MustCompile("^(coat|top|bottom|dress|outfit)[0-9]*$")

func cleanupDefaultOptions(o ShareOrganizeOptions) ShareOrganizeOptions {
	if len(o.TextureWords) == 0 {
		o.TextureWords = cleanupTextureWords
	}
	if len(o.HeelWords) == 0 {
		o.HeelWords = cleanupHeelWords
	}
	if len(o.InvalidFolders) == 0 {
		o.InvalidFolders = []string{"UserData", "chara", "card", "cards"}
	}
	if len(o.GarbageNames) == 0 {
		o.GarbageNames = []string{"desktop.ini", "Thumbs.db", ".DS_Store", ".localized", "$RECYCLE.BIN", "System Volume Information", ".Trashes", ".fseventsd", ".Spotlight-V100", ".TemporaryItems"}
	}
	if len(o.IgnoredExtensions) == 0 {
		o.IgnoredExtensions = []string{".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".dll"}
	}
	if len(o.Gen1Words) == 0 {
		o.Gen1Words = []string{"kk", "koikatu", "kkp"}
	}
	if len(o.Gen2Words) == 0 {
		o.Gen2Words = []string{"kks", "sunshine", "ks"}
	}
	if o.Grouping == "" && o.PreserveFolders {
		o.Grouping = "preserve"
	}
	if o.Grouping != "preserve" && o.Grouping != "rules" {
		o.Grouping = "none"
	}
	o.PreserveFolders = o.Grouping == "preserve"
	return o
}

func cleanupContainsWord(text string, words []string) string {
	text = strings.ToLower(filepath.ToSlash(text))
	for _, word := range words {
		if word != "" && strings.Contains(text, strings.ToLower(word)) {
			return word
		}
	}
	return ""
}

func cleanupEqual(value string, list []string) bool {
	for _, item := range list {
		if strings.EqualFold(value, item) {
			return true
		}
	}
	return false
}

func cleanupParts(path string) []string { return strings.Split(filepath.ToSlash(path), "/") }

func cleanupGeneration(path string, o ShareOrganizeOptions) (string, string) {
	path = strings.ToLower(filepath.ToSlash(path))
	for _, generation := range []struct {
		name  string
		words []string
	}{{"gen2", o.Gen2Words}, {"gen1", o.Gen1Words}} {
		for _, word := range generation.words {
			w := strings.ToLower(strings.TrimSpace(word))
			if w == "" {
				continue
			}
			applies := strings.Contains(path, w)
			switch w {
			case "kk":
				applies = !strings.Contains(path, "kks") && cleanupKKMarker.MatchString(path)
			case "ks":
				applies = cleanupKSMarker.MatchString(path)
			case "kks":
				applies = cleanupKKSMarker.MatchString(path)
			}
			if applies {
				return generation.name, word
			}
		}
	}
	return "unknown", ""
}

func cleanupContextGame(parts []string) (string, string, string) {
	for _, part := range parts {
		compact := cleanupASCIICompact.ReplaceAllString(strings.ToLower(part), "")
		if shareContains(compact, "koikatsusun", "sunshine", "kks") {
			return "kks", "gen2", part
		}
	}
	for _, part := range parts {
		fold := strings.ToLower(part)
		compact := cleanupASCIICompact.ReplaceAllString(fold, "")
		if shareContains(compact, "koikatu", "kkcoorde", "cardkk") || cleanupKKMarker.MatchString(fold) {
			return "kk", "gen1", part
		}
	}
	return "", "unknown", ""
}

func cleanupContextMarker(part string, words []string) bool {
	fold := strings.ToLower(strings.TrimSpace(part))
	for _, word := range words {
		switch word {
		case "eye", "服装":
			if fold == word {
				return true
			}
		case "pic", "tex", "shoe", "kk", "kks", "纹":
			for _, token := range strings.FieldsFunc(fold, func(r rune) bool { return r < 'a' || r > 'z' }) {
				if token == word {
					return true
				}
			}
			if fold == word {
				return true
			}
		default:
			if strings.Contains(fold, word) {
				return true
			}
		}
	}
	return false
}

type cleanupContext struct {
	game, generation, gamePart string
	kind, kindPart             string
	author, name               string
}

func getCleanupContext(relative string) cleanupContext {
	parts := cleanupParts(relative)
	game, gen, marker := cleanupContextGame(parts)
	c := cleanupContext{game: game, generation: gen, gamePart: marker}
	for i := len(parts) - 2; i >= 0; i-- {
		part := parts[i]
		switch {
		case cleanupContextMarker(part, cleanupHeelFolders):
			c.kind, c.kindPart = "highheel", part
		case cleanupContextMarker(part, cleanupPreviewWords):
			c.kind, c.kindPart = "preview", part
		case cleanupContextMarker(part, cleanupTextureFolders) || cleanupContextClothing.MatchString(strings.ToLower(part)):
			c.kind, c.kindPart = "texture", part
		}
		if c.kind != "" {
			break
		}
	}
	for i := len(parts) - 2; i >= -1; i-- {
		index := i
		if index < 0 {
			index = len(parts) - 1
		}
		if m := cleanupAuthorMarker.FindStringSubmatch(parts[index]); len(m) > 1 {
			c.author = strings.TrimSpace(m[1])
			break
		}
	}
	for i := len(parts) - 2; i >= 0; i-- {
		part := parts[i]
		fold := strings.ToLower(strings.TrimSpace(part))
		compact := cleanupASCIICompact.ReplaceAllString(fold, "")
		if fold == "" || strings.HasSuffix(fold, ":") || slices.Contains(cleanupNoise, fold) || slices.Contains(cleanupNoise, compact) ||
			cleanupCardFolder.MatchString(fold) || cleanupNumericFolder.MatchString(part) ||
			cleanupContextMarker(part, cleanupPreviewWords) || cleanupContextMarker(part, cleanupTextureFolders) || cleanupContextMarker(part, cleanupHeelFolders) {
			continue
		}
		name := cleanupAuthorPrefix.ReplaceAllString(part, "")
		name = cleanupDatePrefix.ReplaceAllString(name, "")
		name = strings.TrimSpace(cleanupRemarkSuffix.ReplaceAllString(name, ""))
		if len([]rune(name)) >= 2 {
			c.name = name
			break
		}
	}
	return c
}

func cleanupAppendReason(entry *ShareEntry, word string) {
	if word == "" {
		return
	}
	if entry.Reason != "" {
		entry.Reason += ";"
	}
	entry.Reason += word
}

func (c cleanupContext) apply(e *ShareEntry, o ShareOrganizeOptions) {
	if e.Kind == "mod" || e.Kind == "mod_dir" {
		e.Game, e.Generation = "", "shared"
	} else {
		if e.Game == "" {
			e.Game = c.game
		}
		if e.Generation == "unknown" {
			e.Generation = c.generation
		}
		if !o.SplitGenerations {
			e.Generation = "all"
		}
	}
	if e.Author == "" {
		e.Author = c.author
	}
	e.PackageName = c.name
	var hints []string
	for _, pair := range [][2]string{{"game", c.gamePart}, {"folder", c.kindPart}, {"author", c.author}, {"package", c.name}} {
		if pair[1] != "" {
			hints = append(hints, pair[0]+":"+pair[1])
		}
	}
	if len(hints) > 0 {
		e.Context = strings.Join(hints, ";")
		cleanupAppendReason(e, "context:"+e.Context)
	}
}

func cleanupTextureFile(f shareInputFile, stem, ext string) string {
	if ext == ".jpg" || ext == ".jpeg" {
		return ""
	}
	if ext == ".png" && cleanupHashedPNG.MatchString(stem) {
		if handle, err := f.open(); err == nil {
			var head [26]byte
			_, e := io.ReadFull(handle, head[:])
			handle.Close()
			if e == nil && string(head[:8]) == "\x89PNG\r\n\x1a\n" && string(head[12:16]) == "IHDR" {
				width, height := binary.BigEndian.Uint32(head[16:20]), binary.BigEndian.Uint32(head[20:24])
				if width == height && width >= 512 && width <= 8192 && (head[25] == 4 || head[25] == 6) {
					return "hashed_transparent_png"
				}
			}
		}
	}
	compact := cleanupASCIICompact.ReplaceAllString(stem, "")
	for _, rule := range cleanupTextureNames {
		if rule.match.MatchString(stem) || rule.name == "eye" && cleanupEyeCompact.MatchString(compact) || rule.name == "body_overlay" && strings.HasSuffix(compact, "bodyover") {
			return rule.name
		}
	}
	if cleanupCompactClothing.MatchString(compact) {
		return cleanupClothingSuffix.ReplaceAllString(compact, "")
	}
	return ""
}

func cleanupPlugin(relative string, ext string) (string, bool) {
	var kind string
	binary := ext == ".dll" || ext == ".dl_" || strings.HasSuffix(strings.ToLower(relative), ".dll.disabled")
	if binary {
		kind = "binary"
	} else {
		switch ext {
		case ".cfg", ".ini", ".json", ".toml", ".xml":
			kind = "config"
		default:
			return "", false
		}
	}
	for _, part := range cleanupParts(relative) {
		part = strings.ToLower(strings.TrimSpace(part))
		if shareContains(part, "bepinex", "plugins", "patchers", "plugin", "插件", "插件配置", "pluginconfig") {
			return kind + ":" + part, binary
		}
	}
	return "", binary
}

func cleanupPostReason(f shareInputFile, rel string) string {
	if !strings.EqualFold(filepath.Ext(f.rel), ".cfg") {
		return ""
	}
	dirAndPath := filepath.Join(filepath.Base(f.root), rel)
	fold := strings.ToLower(filepath.ToSlash(dirAndPath))
	compact := cleanupASCIICompact.ReplaceAllString(fold, "")
	for _, word := range cleanupPostPaths {
		needle := cleanupASCIICompact.ReplaceAllString(word, "")
		if strings.Contains(fold, word) || (needle != "" && strings.Contains(compact, needle)) {
			return "path:" + word
		}
	}
	for _, part := range cleanupParts(dirAndPath) {
		base := strings.ToLower(strings.TrimSpace(part))
		switch strings.TrimSuffix(base, filepath.Ext(base)) {
		case "ppe", "ppe2", "ppe3", "dhh", "graphics", "graphicsmod":
			return "path:" + part
		}
	}
	in, err := f.open()
	if err != nil {
		return ""
	}
	raw, err := io.ReadAll(io.LimitReader(in, 512<<10))
	in.Close()
	if err != nil {
		return ""
	}
	text := strings.ToLower(string(raw))
	if strings.Contains(cleanupASCIICompact.ReplaceAllString(text, ""), "postprocessingeffects") {
		return "content:postprocessingeffects"
	}
	var matches []string
	for _, section := range cleanupPostSections {
		if strings.Contains(text, section) {
			matches = append(matches, section)
		}
	}
	if len(matches) >= 2 {
		return "content:" + strings.Join(matches[:min(3, len(matches))], ",")
	}
	return ""
}

func cleanupSkipPath(rel string, directory bool, o ShareOrganizeOptions) bool {
	parts := cleanupParts(rel)
	if !directory {
		parts = parts[:len(parts)-1]
	}
	for _, part := range parts {
		name := strings.ToLower(part)
		if cleanupEqual(name, o.GarbageNames) || strings.HasPrefix(name, "onionprotocol_整理_") || strings.HasPrefix(name, "onionprotocol_备份_") {
			return true
		}
	}
	return false
}

func cleanupArchiveContext(f shareInputFile, o ShareOrganizeOptions) bool {
	gen, _ := cleanupGeneration(f.rel, o)
	return gen != "unknown" || shareContains(strings.ToLower(f.rel), "koikatsu", "koikatu", "コイカツ", "恋活")
}

func cleanupArchiveProperties(f shareInputFile) (bool, bool) {
	in, err := f.open()
	if err != nil {
		return false, false
	}
	defer in.Close()
	reader, err := zip.NewReader(in, f.info.Size())
	if err != nil {
		return false, false
	}
	for _, entry := range reader.File {
		if !entry.FileInfo().IsDir() && strings.EqualFold(filepath.Ext(entry.Name), ".zipmod") {
			return true, true
		}
	}
	return true, false
}

func (scan *organizationScan) cleanupClassify(f shareInputFile) (ShareEntry, bool) {
	o := scan.options
	item := newShareEntry(f)
	item.Relative = filepath.ToSlash(shareCleanRelative(f.rel, o))
	item.Kind, item.Category, item.Generation = "other", "其他文件", "unknown"
	c := getCleanupContext(f.rel)
	ext := strings.ToLower(filepath.Ext(f.rel))
	if cleanupEqual(item.Name, o.GarbageNames) {
		item.Kind, item.Reason = "garbage", "garbage_name"
		item.relativeTarget = filepath.Join("待确认", "垃圾文件", filepath.FromSlash(item.Relative))
		item.recycle = o.Recycle
		if !item.recycle {
			item.Status = "review"
		}
		return item, !o.SkipResources
	}
	plugin, binary := cleanupPlugin(f.rel, ext)
	if plugin != "" && binary {
		item.Kind, item.Category, item.Reason = "plugin", "插件", "plugin:"+plugin
	} else if cleanupEqual(ext, o.IgnoredExtensions) {
		return item, false
	}
	classifyMetadata := func() {
		if item.Generation == "unknown" && !shareIsCard(item.Kind) {
			item.Generation, _ = cleanupGeneration(f.rel, o)
		}
		c.apply(&item, o)
		item.relativeTarget = cleanupTarget(item)
	}
	if ext == ".png" {
		card := scan.readCard(f)
		if meta := card.meta; meta != nil {
			item.Kind, item.Category, item.Game = meta.Kind, shareCardCategory(meta.Kind), meta.Game
			item.Reason = "card:" + card.cardType
			if item.Game == "kk" {
				item.Generation = "gen1"
			} else if item.Game == "kks" {
				item.Generation = "gen2"
			}
			if meta.Kind == "scene" && o.SplitScene {
				scene := *card.scene
				item.scene = scene
				if scene.timeline {
					cleanupAppendReason(&item, "scene_timeline:dynamic")
				} else {
					cleanupAppendReason(&item, "scene_timeline:static")
				}
				if scene.error != "" {
					item.Error = "scene timeline: " + scene.error
				}
				if len(scene.sources) > 0 {
					cleanupAppendReason(&item, "scene_auto_motion:"+strings.Join(scene.sources, "|"))
				}
			} else if meta.Kind == "scene" {
				cleanupAppendReason(&item, "scene_timeline:disabled")
			}
			item.Name, item.gender = card.name, card.gender
			if item.Name == "" {
				item.Name = c.name
			}
			if item.Name == "" {
				item.Name = strings.TrimSuffix(filepath.Base(f.rel), filepath.Ext(f.rel))
			}
			classifyMetadata()
			return item, true
		}
	}
	if shareModExtension(ext) {
		valid, nested := cleanupArchiveProperties(f)
		if !valid {
			item.Category, item.Reason, item.Status, item.Error = "待确认/格式错误", "invalid_archive", "review", "invalid or damaged archive"
			item.relativeTarget = filepath.Join("待确认", "格式错误", filepath.FromSlash(item.Relative))
			return item, !o.SkipResources || ext == ".zipmod" || cleanupArchiveContext(f, o)
		}
		if mod, err := shareInspectMod(f); err == nil {
			item.Kind, item.Category, item.Author, item.Name, item.Reason = "mod", "Mod", mod.Author, mod.Name, "manifest:guid"
			if item.Name == "" {
				item.Name = strings.TrimSuffix(filepath.Base(f.rel), filepath.Ext(f.rel))
			}
			if item.Author != "" {
				cleanupAppendReason(&item, "manifest:author")
			} else if author := cleanupAuthorMarker.FindStringSubmatch(filepath.Base(f.rel)); len(author) > 1 {
				item.Author = author[1]
			} else {
				item.Author = "未知作者"
			}
			if mod.Version == "" {
				cleanupAppendReason(&item, "manifest:version_missing")
			}
			item.normalize = o.Normalize
			classifyMetadata()
			return item, true
		}
		if o.SkipArchives && ext == ".zip" && !nested && !cleanupArchiveContext(f, o) {
			return item, false
		}
		item.Reason = "plain_archive"
		if nested {
			item.Reason = "archive:nested_zipmod"
		}
		classifyMetadata()
		item.relativeTarget = filepath.Join("其他文件", "压缩包", filepath.FromSlash(item.Relative))
		return item, !o.SkipResources
	}
	if o.SkipArchives && shareOtherBucket(ext) == "压缩包" && !cleanupArchiveContext(f, o) {
		return item, false
	}
	bucket := shareOtherBucket(ext)
	post := cleanupPostReason(f, item.Relative)
	stem := strings.ToLower(strings.TrimSpace(strings.TrimSuffix(filepath.Base(f.rel), ext)))
	preview, texture, textureKeyword := "", "", ""
	if bucket == "图片" {
		preview = cleanupContainsWord(stem, cleanupPreviewNames)
		texture = cleanupTextureFile(f, stem, ext)
		textureKeyword = cleanupContainsWord(f.rel, o.TextureWords)
	}
	switch {
	case item.Kind == "plugin":
	case post != "":
		item.Kind, item.Category, item.Reason = "post_processing_config", "后处理配置", "post_processing_config:"+post
		item.Author = c.author
		if item.Author == "" {
			item.Author = c.name
		}
	case plugin != "":
		item.Kind, item.Category, item.Reason = "plugin", "插件", "plugin:"+plugin
	case bucket == "图片" && (preview != "" || c.kind == "preview"):
		item.Kind = "preview"
		if preview != "" {
			item.Reason = "preview_filename:" + preview
		} else {
			item.Reason = "preview_folder:" + c.kindPart
		}
	case bucket == "图片" && (texture != "" || textureKeyword != "" || c.kind == "texture"):
		item.Kind, item.Category = "texture", "贴图"
		if texture == "" {
			texture = textureKeyword
		}
		if texture == "" {
			texture = c.kindPart
		}
		item.Reason = "texture:" + texture
	case ext == ".txt" && (cleanupContainsWord(f.rel, o.HeelWords) != "" || c.kind == "highheel"):
		item.Kind, item.Category = "highheel", "高跟"
		hint := cleanupContainsWord(f.rel, o.HeelWords)
		if hint == "" {
			hint = c.kindPart
		}
		item.Reason = "highheel:" + hint
	default:
		item.Reason = "unrecognized"
	}
	classifyMetadata()
	if item.Category == "其他文件" {
		item.relativeTarget = filepath.Join("其他文件", bucket, filepath.FromSlash(item.Relative))
		return item, !o.SkipResources
	}
	return item, true
}

func cleanupCardType(meta *cardMetadata, payload *io.SectionReader) string {
	switch meta.Kind {
	case "coordinate":
		return "clothes"
	case "scene":
		return "scene"
	default:
		if meta.Game == "kks" {
			return "kks_character"
		}
		if header, err := readModCardRange(payload, 0, min(64, payload.Size())); err == nil {
			if shareContains(string(header), "KoiKatuCharaSP") {
				return "kk_character_sp"
			}
			if shareContains(string(header), "KoiKatuCharaS") {
				return "kk_character_steam"
			}
		}
		return "kk_character"
	}
}

func cleanupTarget(item ShareEntry) string {
	filename := filepath.Base(item.file.rel)
	scope := strings.ToUpper(item.Game)
	relative := filepath.FromSlash(item.Relative)
	switch item.Kind {
	case "character":
		folder := "性别未识别"
		switch item.gender {
		case "male":
			folder = "男性"
		case "female":
			folder = "女性"
		}
		return filepath.Join(scope, item.Category, folder, filename)
	case "coordinate":
		return filepath.Join(scope, item.Category, filename)
	case "scene":
		return filepath.Join("场景卡", item.scene.bucket, filename)
	case "mod", "mod_dir":
		base := filename
		if item.Kind == "mod" {
			base = strings.TrimSuffix(filename, filepath.Ext(filename))
		}
		return filepath.Join("Mod", base+".zipmod")
	case "texture", "highheel":
		generation := item.Generation
		switch generation {
		case "unknown":
			return filepath.Join(item.Category, relative)
		case "all":
			generation = "全部"
		case "shared":
			generation = "通用"
		}
		return filepath.Join(scope, item.Category, generation, relative)
	case "post_processing_config":
		parts := cleanupParts(relative)
		for len(parts) > 1 && cleanupEqual(strings.TrimSpace(parts[0]), cleanupPostRoots) {
			parts = parts[1:]
		}
		return filepath.Join(append([]string{"后处理配置"}, parts...)...)
	case "plugin":
		return filepath.Join("插件", relative)
	default:
		return filepath.Join(scope, "其他文件", relative)
	}
}

type cleanupAuthorRule struct {
	alias  string
	author string
	match  *regexp.Regexp
}

func cleanupFold(value string) string {
	return cases.Fold().String(strings.TrimSpace(norm.NFKC.String(value)))
}

func cleanupAuthorRules(text string) ([]cleanupAuthorRule, error) {
	var rules []cleanupAuthorRule
	aliases, names := map[string]string{}, map[string]string{}
	for i, line := range strings.Split(text, "\n") {
		if strings.TrimSpace(line) == "" {
			continue
		}
		split := strings.Split(line, "|")
		name := strings.TrimSpace(split[0])
		n, ok := shareLocal(name)
		if !ok || strings.ContainsAny(n, "/\\") || len([]rune(n)) > 80 {
			return nil, fmt.Errorf("第 %d 行作者目录名无效", i+1)
		}
		canonical := cleanupFold(name)
		if names[canonical] == "" {
			names[canonical] = name
		}
		for _, alias := range split {
			alias = cleanupFold(alias)
			if alias == "" {
				return nil, fmt.Errorf("第 %d 行别名为空", i+1)
			}
			if prior := aliases[alias]; prior != "" {
				if prior != canonical {
					return nil, fmt.Errorf("作者别名冲突：%s", alias)
				}
				continue
			}
			aliases[alias] = canonical
			literal := regexp.QuoteMeta(alias)
			pattern := regexp.MustCompile("(^" + literal + "($|[^\\p{L}\\p{N}])|(^|[^\\p{L}\\p{N}])" + literal + "([ _-]+[0-9]+)?$)")
			rules = append(rules, cleanupAuthorRule{alias, names[canonical], pattern})
		}
	}
	return rules, nil
}

var cleanupBracketAlias = regexp.MustCompile("\\[([^\\]]+)\\]|【([^】]+)】|\\(([^)]+)\\)")

func findCleanupAuthor(relative string, rules []cleanupAuthorRule) (string, string) {
	parts := cleanupParts(relative)
	for i := len(parts) - 1; i >= 0; i-- {
		part := parts[i]
		evidence := "folder"
		if i == len(parts)-1 {
			part = strings.TrimSuffix(part, filepath.Ext(part))
			evidence = "filename"
		}
		value := cleanupFold(part)
		var brackets []string
		for _, found := range cleanupBracketAlias.FindAllStringSubmatch(value, -1) {
			for _, match := range found[1:] {
				if match != "" {
					brackets = append(brackets, strings.TrimSpace(match))
				}
			}
		}
		var matched string
		for _, rule := range rules {
			if slices.Contains(brackets, rule.alias) || rule.match.MatchString(value) {
				if matched != "" && matched != rule.author {
					return "", "conflict"
				}
				matched = rule.author
			}
		}
		if matched != "" {
			return matched, evidence
		}
	}
	return "", ""
}

func cleanupGroup(item *ShareEntry, o ShareOrganizeOptions, rules []cleanupAuthorRule) {
	parts := cleanupParts(item.file.rel)
	target := cleanupParts(item.relativeTarget)
	folders := target[:len(target)-1]
	if item.Kind == "character" {
		// The gender folder is a classification, even if an author has the same name.
		folders = folders[:len(folders)-1]
	}
	if o.Grouping == "rules" {
		if item.Kind == "mod" || item.Kind == "mod_dir" {
			return
		}
		author, evidence := findCleanupAuthor(item.file.rel, rules)
		item.Author = author
		if evidence == "conflict" {
			cleanupAppendReason(item, "作者规则冲突：未归组")
			return
		}
		if author == "" {
			return
		}
		for _, part := range parts[:len(parts)-1] {
			index := slices.Index(folders, part)
			if index >= 0 && slices.ContainsFunc(rules, func(r cleanupAuthorRule) bool { return r.alias == cleanupFold(part) && r.author == author }) {
				target = slices.Delete(target, index, index+1)
				break
			}
		}
		item.SourceGroup = shareSafeName(author)
		item.relativeTarget = filepath.Join(append([]string{item.SourceGroup}, target...)...)
		source := "父目录"
		if evidence == "filename" {
			source = "文件名"
		}
		cleanupAppendReason(item, "作者规则："+author+"（"+source+"）")
		return
	}
	if o.Grouping != "preserve" || len(parts) < 2 || cleanupEqual(parts[0], o.InvalidFolders) || cleanupEqual(parts[0], o.GarbageNames) {
		return
	}
	group := shareSafeName(parts[0])
	item.SourceGroup = group
	if item.Author == "" {
		item.Author = group
	}
	index := slices.IndexFunc(folders, func(value string) bool { return strings.EqualFold(value, group) })
	if index >= 0 {
		target = slices.Delete(target, index, index+1)
	}
	item.relativeTarget = filepath.Join(append([]string{group}, target...)...)
	cleanupAppendReason(item, "source_group:"+group)
}
