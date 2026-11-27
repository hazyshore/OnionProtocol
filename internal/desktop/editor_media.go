package desktop

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"image"
	_ "image/jpeg"
	"regexp"
	"slices"
	"strconv"
	"strings"

	_ "golang.org/x/image/webp"
)

const editorMaterialID = "com.deathweasel.bepinex.materialeditor"
const editorMaxImageBytes = 16 << 20

var editorTextureKey = regexp.MustCompile("^_TextureID_([0-9]+)$")
var editorKSOXSlots = strings.Fields("Unknown BodyOver FaceOver BodyUnder FaceUnder EyeUnder EyeOver")
var editorSharedPlugins = strings.Fields(`Accessory_States KCOX KKABMPlugin.ABMData KK_PregnancyPlus KK_Profile KSOX Marco.SkinEffects MigrationHelper
com.bepis.sideloader.universalautoresolver com.deathweasel.bepinex.clothingunlocker com.deathweasel.bepinex.dynamicboneeditor
com.deathweasel.bepinex.eyecontrol com.deathweasel.bepinex.hairaccessorycustomizer com.deathweasel.bepinex.materialeditor
com.deathweasel.bepinex.moreoutfits com.deathweasel.bepinex.pushup com.deathweasel.bepinex.uncensorselector
com.snw.bepinex.breastphysicscontroller madevil.kk.ass madevil.kk.ca marco.authordata moreAccessories
org.njaecha.plugins.assetimport org.njaecha.plugins.dbde org.njaecha.plugins.editfangs`)
var editorGamePlugins = map[string][]string{"kk": {"MaskRemover", "PluginListTool", "orange.spork.advikplugin", "picolet21.koikatsu.LewdCrest"},
	"kks": {"org.njaecha.plugins.objimport"}}

type EditorPlugin struct {
	Name    string `json:"name"`
	Version string `json:"version"`
	Fields  int    `json:"fields"`
	Bytes   int    `json:"bytes"`
}
type EditorTexture struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Source      string   `json:"source"`
	Group       string   `json:"group"`
	Format      string   `json:"format"`
	Width       int      `json:"width"`
	Height      int      `json:"height"`
	Bytes       int      `json:"bytes"`
	Replaceable bool     `json:"replaceable"`
	Risks       []string `json:"risks"`
	TexID       string   `json:"texId,omitempty"`
	Usage       int      `json:"usage"`
	Properties  []string `json:"properties"`
	Materials   []string `json:"materials"`
	UsageSlots  []string `json:"usageSlots"`
	Version     string   `json:"version,omitempty"`
	raw         []byte
	node        *editorMP
	container   *editorMP
	offset      int
}

func editorPluginData(value *editorMP) (*editorMP, *editorMP) {
	if value == nil {
		return nil, nil
	}
	if len(value.items) >= 2 {
		return value.items[0], value.items[1]
	}
	if _, data := value.find("1", "data"); data != nil {
		_, version := value.find("0", "version")
		return version, data
	}
	return value.at("version"), value
}
func editorVersion(value *editorMP) string {
	if s := value.text(); s != "" {
		return s
	}
	if n, ok := value.integer(); ok {
		return strconv.Itoa(n)
	}
	return ""
}
func editorUnwrap(value *editorMP) *editorMP {
	if value == nil {
		return nil
	}
	if raw := value.binary(); len(raw) > 0 {
		v, _ := decodeEditorMP(raw)
		return v
	}
	return value
}

func (c *editorCard) plugins() []EditorPlugin {
	out := []EditorPlugin{}
	block := c.block("KKEx")
	if block == nil || block.data == nil {
		return out
	}
	for _, pair := range block.data.pairs {
		version, data := editorPluginData(pair.value)
		count := 0
		if data != nil {
			count = len(data.pairs)
		}
		out = append(out, EditorPlugin{pair.key.key(), editorVersion(version), count, len(pair.value.raw)})
	}
	slices.SortFunc(out, func(a, b EditorPlugin) int { return strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name)) })
	return out
}

func (c *editorCard) compatibility() string {
	target := "kk"
	if c.game == "kk" {
		target = "kks"
	}
	lines := []string{"插件兼容检查", strings.ToUpper(c.game) + " → " + strings.ToUpper(target)}
	plugins := c.plugins()
	if len(plugins) == 0 {
		return strings.Join(append(lines, "未发现可读的 KKEx 插件记录。"), "\n")
	}
	var shared, sourceOnly, targetOnly, unknown []string
	for _, plugin := range plugins {
		key := plugin.Name
		switch {
		case slices.Contains(editorSharedPlugins, key):
			shared = append(shared, key)
		case slices.Contains(editorGamePlugins[c.game], key):
			sourceOnly = append(sourceOnly, key)
		case slices.Contains(editorGamePlugins[target], key):
			targetOnly = append(targetOnly, key)
		default:
			unknown = append(unknown, key)
		}
	}
	for _, part := range []struct {
		label string
		keys  []string
	}{{"两版共有", shared}, {"原游戏特有", sourceOnly}, {"目标游戏特有", targetOnly}, {"尚未归类", unknown}} {
		if len(part.keys) > 0 {
			lines = append(lines, "", part.label+" · "+strconv.Itoa(len(part.keys)), strings.Join(part.keys, "\n"))
		}
	}
	return strings.Join(append(lines, "", "转换会保留原有 KKEx 数据。游戏内效果取决于目标游戏安装的插件及版本。"), "\n")
}

func editorImageInfo(raw []byte) (string, int, int) {
	config, format, err := image.DecodeConfig(bytes.NewReader(raw))
	if err != nil || config.Width < 1 || config.Height < 1 {
		return "", 0, 0
	}
	if format == "jpeg" {
		format = "jpg"
	}
	switch format {
	case "png", "jpg", "webp":
		return strings.ToUpper(format), config.Width, config.Height
	}
	return "", 0, 0
}
func editorValidImage(raw []byte, preview bool) error {
	if len(raw) == 0 || len(raw) > editorMaxImageBytes {
		return errors.New("图片大小超出可处理范围")
	}
	format, w, h := editorImageInfo(raw)
	if w < 1 || h < 1 || int64(w) > maxImagePixels/int64(h) {
		return errors.New("图片尺寸超出可处理范围")
	}
	if preview && format == "PNG" {
		if end, err := editorPNGSize(raw); err != nil || end != len(raw) {
			return errors.New("预览必须是一张完整的 PNG 图片")
		}
		_, _, err := image.Decode(bytes.NewReader(raw))
		return err
	}
	if !preview && (format == "PNG" || format == "WEBP") {
		_, _, err := image.Decode(bytes.NewReader(raw))
		return err
	}
	return errors.New("图片格式不受支持")
}

func (c *editorCard) textures() []EditorTexture {
	out := []EditorTexture{}
	seq := 0
	scan := func(data []byte, source string) {
		for at := 0; at+12 <= len(data) && len(out) < 2000; at++ {
			var size int
			tail := data[at:]
			switch {
			case bytes.HasPrefix(tail, []byte("\x89PNG\r\n\x1a\n")):
				size, _ = editorPNGSize(tail)
			case string(tail[:4]) == "RIFF" && string(tail[8:12]) == "WEBP":
				length := uint64(binary.LittleEndian.Uint32(tail[4:8])) + 8
				if length <= uint64(len(tail)) {
					size = int(length)
				}
			case bytes.HasPrefix(tail, []byte{0xff, 0xd8, 0xff}):
				if end := bytes.Index(tail[3:], []byte{0xff, 0xd9}); end >= 0 {
					size = end + 5
				}
			}
			if size < 12 {
				continue
			}
			data := tail[:size]
			format, w, h := editorImageInfo(data)
			if format != "" {
				seq++
				name := source + " " + strconv.Itoa(seq)
				switch source {
				case "preview":
					name = "外层预览图"
				case "face_image":
					name = "头像"
				}
				out = append(out, EditorTexture{ID: fmt.Sprintf("embedded:%d", seq), Name: name, Source: source, Group: "embedded", Format: format, Width: w, Height: h, Bytes: len(data), raw: data, offset: at})
			}
			at += size - 1
		}
	}
	scan(c.preview, "preview")
	scan(c.face, "face_image")
	for _, block := range c.blocks {
		scan(block.raw, "Block:"+block.name)
	}
	kkex := c.block("KKEx")
	if kkex == nil || kkex.data == nil {
		return out
	}
	riskDigests := map[string]map[[32]byte]bool{}
	for _, id := range []string{"KSOX", "KCOX", "madevil.kk.ca", editorMaterialID} {
		_, payload := editorPluginData(kkex.data.at(id))
		riskDigests[id] = editorPluginDigests(payload)
	}
	for _, mode := range []struct {
		group, plugin string
		risks         []string
	}{
		{"material", editorMaterialID, []string{"KSOX", "KCOX", "madevil.kk.ca"}},
		{"ksox", "KSOX", []string{editorMaterialID, "KCOX", "madevil.kk.ca"}},
	} {
		version, plugin := editorPluginData(kkex.data.at(mode.plugin))
		if plugin == nil || plugin.kind != 'm' {
			continue
		}
		rows := plugin
		container := (*editorMP)(nil)
		var used map[int][]string
		usage := map[string]*editorTextureUsage{}
		if mode.group == "material" {
			container = plugin.at("TextureDictionary")
			rows = editorUnwrap(container)
			usage = editorMaterialUsage(plugin.at("MaterialTexturePropertyList"))
		} else if editorVersion(version) == "2" {
			lookup := editorUnwrap(plugin.at("Lookup"))
			if lookup == nil || lookup.kind != 'm' && lookup.kind != 'a' {
				continue
			}
			used = map[int][]string{}
			var visit func(*editorMP, string)
			visit = func(value *editorMP, path string) {
				for _, p := range value.pairs {
					visit(p.value, editorJoinTextureSlot(path, p.key.key()))
				}
				for index, item := range value.items {
					visit(item, editorJoinTextureSlot(path, strconv.Itoa(index)))
				}
				switch value.value.(type) {
				case int, int64, uint64:
					if id, ok := value.integer(); ok {
						used[id] = append(used[id], path)
					}
				}
			}
			visit(lookup, "")
		} else if editorVersion(version) != "1" {
			continue
		}
		if rows == nil || rows.kind != 'm' {
			continue
		}
		for _, entry := range rows.pairs {
			key := entry.key.key()
			texID := key
			var slots []string
			if mode.group == "ksox" {
				if used == nil && !slices.Contains(editorKSOXSlots, key) {
					continue
				}
				if used != nil {
					match := editorTextureKey.FindStringSubmatch(key)
					if len(match) != 2 {
						continue
					}
					id, _ := strconv.Atoi(match[1])
					if len(used[id]) == 0 {
						continue
					}
					texID = strconv.Itoa(id)
					slots = used[id]
				} else {
					slots = []string{key}
				}
			}
			raw := entry.value.binary()
			format, w, h := editorImageInfo(raw)
			if format == "" {
				if mode.group != "material" || raw == nil {
					continue
				}
				format = "BIN"
			}
			tex := EditorTexture{ID: mode.group + ":" + key, Name: key, TexID: texID, Source: mode.plugin, Group: mode.group, Format: format, Width: w, Height: h, Bytes: len(raw), raw: raw, node: entry.value,
				Version: editorVersion(version), Usage: len(slots), UsageSlots: slots}
			if u := usage[key]; u != nil {
				tex.Usage, tex.Properties, tex.Materials = u.count, u.properties, u.materials
			}
			if container != nil && container.binary() != nil {
				tex.container = container
			}
			digest := sha256.Sum256(raw)
			for _, id := range mode.risks {
				if riskDigests[id][digest] {
					tex.Risks = append(tex.Risks, id)
				}
			}
			tex.Replaceable = (format == "PNG" || format == "WEBP") && len(tex.Risks) == 0
			out = append(out, tex)
		}
	}
	ksoxStart := slices.IndexFunc(out, func(tex EditorTexture) bool { return tex.Group == "ksox" })
	if ksoxStart >= 0 {
		slices.SortStableFunc(out[ksoxStart:], func(a, b EditorTexture) int { return strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name)) })
	}
	for i, tex := range out {
		if tex.Group != "embedded" || tex.Source != "Block:KKEx" {
			continue
		}
		var matches []EditorTexture
		for _, other := range out {
			if other.Group == "ksox" && bytes.Equal(tex.raw, other.raw) {
				matches = append(matches, other)
			}
		}
		if len(matches) == 1 {
			out[i].Name = "KSOX · TexID " + matches[0].TexID
		}
	}
	return out
}

type editorTextureUsage struct {
	count                 int
	properties, materials []string
}

func editorMaterialUsage(value *editorMP) map[string]*editorTextureUsage {
	result := map[string]*editorTextureUsage{}
	list := editorUnwrap(value)
	if list == nil {
		return result
	}
	for _, row := range list.items {
		key := row.at("TexID").key()
		if key == "" {
			continue
		}
		item := result[key]
		if item == nil {
			item = &editorTextureUsage{}
			result[key] = item
		}
		item.count++
		if prop := editorScalarText(row.at("Property")); prop != "" && !slices.Contains(item.properties, prop) {
			item.properties = append(item.properties, prop)
		}
		if material := editorScalarText(row.at("MaterialName")); material != "" && !slices.Contains(item.materials, material) {
			item.materials = append(item.materials, material)
		}
	}
	for _, item := range result {
		slices.Sort(item.properties)
		slices.Sort(item.materials)
	}
	return result
}

func editorJoinTextureSlot(base, part string) string {
	if base == "" {
		return part
	}
	return base + "/" + part
}

func editorPluginDigests(root *editorMP) map[[32]byte]bool {
	digests := map[[32]byte]bool{}
	if root == nil {
		return digests
	}
	stack := []*editorMP{root}
	for count := 0; len(stack) > 0 && count < 5000; count++ {
		last := len(stack) - 1
		item := stack[last]
		stack = stack[:last]
		if item == nil {
			continue
		}
		for _, pair := range item.pairs {
			stack = append(stack, pair.value)
		}
		stack = append(stack, item.items...)
		if value := item.binary(); len(value) > 0 {
			digests[sha256.Sum256(value)] = true
			if unpacked, err := decodeEditorMP(value); err == nil {
				stack = append(stack, unpacked)
			}
		}
	}
	return digests
}

type EditorTextureEdit struct {
	ID   string `json:"id"`
	Data []byte `json:"data"`
}

func (c *editorCard) replaceTextures(changes []EditorTextureEdit) ([]EditorChange, error) {
	result := []EditorChange{}
	if len(changes) == 0 {
		return result, nil
	}
	if len(changes) > 64 {
		return nil, errors.New("单次贴图替换数量过多")
	}
	textures := c.textures()
	containers := map[*editorMP]*editorMP{}
	for _, change := range changes {
		if err := editorValidImage(change.Data, false); err != nil {
			return nil, err
		}
		index := slices.IndexFunc(textures, func(tex EditorTexture) bool { return tex.ID == change.ID })
		if index < 0 || !textures[index].Replaceable {
			return nil, fmt.Errorf("贴图 %s 不支持写回", change.ID)
		}
		tex := textures[index]
		if bytes.Equal(tex.raw, change.Data) {
			continue
		}
		format, _, _ := editorImageInfo(change.Data)
		result = append(result, EditorChange{"贴图 " + tex.Name, fmt.Sprintf("%s · %d 字节", tex.Format, tex.Bytes), fmt.Sprintf("%s · %d 字节", format, len(change.Data))})
		if tex.container == nil {
			*tex.node = *mpEditorValue(change.Data)
		} else {
			tree := containers[tex.container]
			if tree == nil {
				tree = editorUnwrap(tex.container)
				containers[tex.container] = tree
			}
			if existing := tree.at(tex.Name); existing != nil {
				*existing = *mpEditorValue(change.Data)
			} else {
				return nil, errors.New("贴图字典发生变化")
			}
		}
	}
	for field, value := range containers {
		*field = *mpEditorValue(value.append(nil))
	}
	if len(result) > 0 {
		c.block("KKEx").changed = true
	}
	return result, nil
}

func editorChunks(raw []byte, limit int) []*editorMP {
	var best []*editorMP
	for _, width := range []int{4, 8, 1} {
		b := editorBuffer{data: raw}
		var items []*editorMP
		for b.at < len(raw) && len(items) <= limit {
			var chunk []byte
			var err error
			if width == 1 {
				count, used := binary.Uvarint(raw[b.at:])
				if used <= 0 || count > uint64(len(raw)-b.at-used) {
					break
				}
				b.at += used
				chunk, err = b.take(int(count))
			} else {
				chunk, err = b.span(width)
			}
			if err != nil {
				break
			}
			item, err := decodeEditorMP(chunk)
			if err != nil {
				break
			}
			items = append(items, item)
		}
		if b.at == len(raw) && len(items) > len(best) && len(items) <= limit {
			best = items
		}
	}
	if len(best) == 0 {
		if value, err := decodeEditorMP(raw); err == nil {
			best = []*editorMP{value}
		}
	}
	return best
}
