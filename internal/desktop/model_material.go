package desktop

import (
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"slices"
	"strconv"
	"strings"
)

// MaterialEditor scopes names by object type and slot. Hair and character edits
// belong to the whole card, clothing and accessories belong to a coordinate.
type modelEdit struct {
	Kind     string    `json:"kind"`
	Object   int       `json:"object"`
	Slot     int       `json:"slot"`
	Name     string    `json:"name"`
	Renderer string    `json:"renderer,omitempty"`
	Property string    `json:"property,omitempty"`
	Value    any       `json:"value,omitempty"`
	Queue    *int      `json:"queue,omitempty"`
	Texture  string    `json:"texture,omitempty"`
	Offset   []float64 `json:"offset,omitempty"`
	Scale    []float64 `json:"scale,omitempty"`
}
type modelTexture struct {
	data []byte
	mime string
}
type modelMaterialSet struct {
	edits       []byte
	textures    map[string]modelTexture
	hairTargets map[int]string
	headTargets [][2]string
	overlays    map[string]string
}

// Identify edited surfaces without sending the worker any edit values or
// texture data. A rename must match the material on that specific renderer.
func previewHeadTargets(edits []modelEdit) [][2]string {
	var targets [][2]string
	seen := make(map[[2]string]bool)
	for _, e := range edits {
		if e.Object != 4 || e.Name == "" {
			continue
		}
		target := [2]string{e.Renderer, strings.TrimSuffix(e.Name, " (Instance)")}
		if e.Kind == "renderer" {
			target = [2]string{e.Name, ""}
		}
		if !seen[target] {
			seen[target] = true
			targets = append(targets, target)
		}
	}
	return targets
}

// KSOX keeps per-coordinate texture references separately from MaterialEditor.
// Keep overlay keys in a distinct namespace and share the session texture route.
func (set *modelMaterialSet) addOverlays(card *editorCard, outfit int) {
	set.readOverlays(card, outfit, false)
}

func (set *modelMaterialSet) readOverlays(card *editorCard, outfit int, skinOnly bool) {
	ex := card.block("KKEx")
	if ex == nil || ex.data == nil {
		return
	}
	version, fields := editorPluginData(ex.data.at("KSOX"))
	if fields == nil {
		return
	}
	slots := map[int]string{1: "BodyOver", 2: "FaceOver", 3: "BodyUnder", 4: "FaceUnder", 5: "EyeUnder", 6: "EyeOver",
		7: "EyeUnderL", 8: "EyeOverL", 9: "EyeUnderR", 10: "EyeOverR", 20: "EyebrowUnder", 30: "EyelineUnder"}
	tables := editorUnwrap(fields.at("Lookup"))
	lookup := tables.at(strconv.Itoa(outfit))
	// KSOX OverlayStorage clones a shared table into an absent coordinate.
	// Explicit empty tables and distinct per-outfit entries must stay empty.
	if lookup == nil && tables != nil && len(tables.pairs) > 0 {
		first := tables.pairs[0].value
		if first != nil && first.kind == 'm' {
			lookup = first
			for _, entry := range tables.pairs[1:] {
				if entry.value == nil || !bytes.Equal(first.append(nil), entry.value.append(nil)) {
					lookup = nil
					break
				}
			}
		}
	}
	for index, name := range slots {
		if skinOnly && name != "FaceUnder" && name != "BodyUnder" {
			continue
		}
		var key string
		switch editorVersion(version) {
		case "1":
			key = name
		case "2":
			id, ok := lookup.at(strconv.Itoa(index)).integer()
			if !ok || id < 0 {
				continue
			}
			key = "_TextureID_" + strconv.Itoa(id)
		default:
			return
		}
		data := fields.at(key).binary()
		if len(data) == 0 || len(data) > 48<<20 {
			continue
		}
		format, w, h := editorImageInfo(data)
		if format != "PNG" || w > 8192 || h > 8192 || int64(w)*int64(h) > 32<<20 {
			continue
		}
		if set.textures == nil {
			set.textures = map[string]modelTexture{}
		}
		if set.overlays == nil {
			set.overlays = map[string]string{}
		}
		texture := "ks-" + key
		if _, ok := set.textures[texture]; !ok {
			// A warm request ends with packet creation and retains no card bytes.
			if !skinOnly {
				data = bytes.Clone(data)
			}
			set.textures[texture] = modelTexture{data, "image/png"}
		}
		set.overlays[name] = texture
	}
}

// KSOX skin underlays are inputs to the game's skin texture generator.
// Keep the original texture route for old readers and non-generated skin.
// The reader accepts a 64 MiB JSON line including base64 and rig data.
func (set *modelMaterialSet) skinUnderlays() map[string][]byte {
	var layers map[string][]byte
	budget := 32 << 20
	for _, slot := range []string{"FaceUnder", "BodyUnder"} {
		id := set.overlays[slot]
		t := set.textures[id]
		if id == "" || t.mime != "image/png" || len(t.data) == 0 || len(t.data) > budget {
			continue
		}
		if layers == nil {
			layers = make(map[string][]byte, 2)
		}
		layers[slot] = t.data
		budget -= len(t.data)
	}
	return layers
}

// Only infer a hair prefab when all material edits for an accessory identify
// the same numbered hair material. A conflicting name cancels the hint.
func modelHairTargets(edits []modelEdit) map[int]string {
	targets := map[int]string{}
	for _, e := range edits {
		if e.Object != 2 || e.Kind == "renderer" {
			continue
		}
		target := ""
		if suffix, ok := strings.CutPrefix(e.Name, "hair_m_acs_"); ok && len(suffix) == 3 && strings.Trim(suffix, "0123456789") == "" {
			target = "p_acs_head_hair_" + suffix
		}
		if prior, seen := targets[e.Slot]; seen && target != prior {
			target = ""
		}
		targets[e.Slot] = target
	}
	return targets
}

func modelNumber(v *editorMP) (float64, bool) {
	if v == nil {
		return 0, false
	}
	var n float64
	switch x := v.value.(type) {
	case float32:
		n = float64(x)
	case float64:
		n = x
	case bool:
		if x {
			n = 1
		}
	default:
		var err error
		n, err = strconv.ParseFloat(strings.TrimSpace(v.key()), 64)
		if err != nil {
			return 0, false
		}
	}
	return n, !math.IsNaN(n) && math.Abs(n) <= 1e6
}

func modelVector(v *editorMP, size int) []float64 {
	if v == nil || len(v.items) != size {
		return nil
	}
	values := make([]float64, size)
	for i, item := range v.items {
		n, ok := modelNumber(item)
		if !ok {
			return nil
		}
		values[i] = n
	}
	return values
}

func readModelEdit(row *editorMP, kind string, outfit int) (modelEdit, bool) {
	var edit modelEdit
	typ, ok := row.at("ObjectType").integer()
	if !ok || typ < 1 || typ > 4 {
		return edit, false
	}
	slot, ok := row.at("Slot").integer()
	if !ok || slot < 0 || slot > 1024 {
		return edit, false
	}
	coordinate, _ := row.at("CoordinateIndex").integer()
	if typ <= 2 && coordinate != outfit {
		return edit, false
	}
	if typ == 4 {
		slot = 0
	}
	field := "MaterialName"
	if kind == "renderer" {
		field = "RendererName"
	}
	name := strings.TrimSpace(row.at(field).key())
	if name == "" || len(name) > 512 {
		return edit, false
	}
	edit = modelEdit{Object: typ, Slot: slot, Name: name, Kind: kind}
	prop := strings.TrimSpace(row.at("Property").key())
	if len(prop) > 160 {
		return edit, false
	}
	edit.Property = prop
	switch kind {
	case "rename":
		edit.Renderer = strings.TrimSpace(row.at("Renderer").key())
		target := strings.TrimSpace(row.at("Value").key())
		edit.Value = target
		return edit, edit.Renderer != "" && len(edit.Renderer) <= 512 && target != "" && len(target) <= 512
	case "keyword":
		if prop == "" || len(prop) > 80 {
			return edit, false
		}
		for _, c := range prop {
			if !(c == '_' || c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || c >= '0' && c <= '9') {
				return edit, false
			}
		}
		n, valid := modelNumber(row.at("Value"))
		edit.Value = n == 1
		return edit, valid && (n == 0 || n == 1)
	case "shader":
		shader := strings.TrimSpace(row.at("ShaderName").key())
		if shader != "" && len(shader) <= 256 {
			edit.Value = shader
		}
		if q, valid := row.at("RenderQueue").integer(); valid && q >= -1 && q <= 1<<31-1 {
			edit.Queue = &q
		}
		return edit, edit.Value != nil || edit.Queue != nil
	case "copy":
		target := strings.TrimSpace(row.at("MaterialCopyName").key())
		edit.Value = target
		return edit, target != "" && target != name && len(target) <= 512
	case "texture":
		if id, valid := row.at("TexID").integer(); valid && id >= 0 {
			edit.Texture = strconv.Itoa(id)
		}
		edit.Scale = modelVector(row.at("Scale"), 2)
		edit.Offset = modelVector(row.at("Offset"), 2)
		return edit, prop != "" && (edit.Texture != "" || edit.Scale != nil || edit.Offset != nil)
	case "color":
		rgba := modelVector(row.at("Value"), 4)
		edit.Value = rgba
		return edit, prop != "" && rgba != nil
	case "float", "renderer":
		value, valid := modelNumber(row.at("Value"))
		edit.Value = value
		return edit, prop != "" && valid
	}
	return edit, false
}

func modelMaterials(card *editorCard, outfit int) (modelMaterialSet, []string) {
	return modelMaterialParts(card, outfit, 0)
}

// Older players accept arbitrary positive queue numbers, including values
// well above Overlay. Map only the preview's material list into the range
// shared by both renderers. Keep ties, order and normal queues where possible.
// Nothing here is applied to the raw MessagePack or the editor write path.
func fitPreviewQueues(edits []modelEdit) []string {
	var keys []int
	needed := false
	for _, e := range edits {
		if e.Queue == nil || *e.Queue < 0 {
			continue
		}
		v := *e.Queue
		keys = append(keys, v)
		needed = needed || v < 1000 || v > 5000
	}
	if !needed {
		return nil
	}
	slices.Sort(keys)
	keys = slices.Compact(keys)
	mapping := make(map[int]int, len(keys))
	previous := 999
	for i, q := range keys {
		v := min(max(previous+1, q), 5000-(len(keys)-1-i))
		if len(keys) > 4001 {
			v = 1000 + i*4000/(len(keys)-1)
		}
		mapping[q] = v
		previous = v
	}
	var details []string
	for _, k := range keys {
		if mapping[k] != k && len(details) < 8 {
			details = append(details, fmt.Sprintf("%d → %d", k, mapping[k]))
		}
	}
	for i, e := range edits {
		if e.Queue != nil && *e.Queue >= 0 {
			v := mapping[*e.Queue]
			edits[i].Queue = &v
		}
	}
	note := "预览渲染队列映射 · " + strings.Join(details, "、")
	if len(keys) > 4001 {
		note += " · 超过可用队列数，邻近顺序可能合并"
	}
	return []string{note}
}

func modelMaterialParts(card *editorCard, outfit, scope int) (modelMaterialSet, []string) {
	return modelMaterialSelection(card, outfit, scope, nil)
}

func modelMaterialSelection(card *editorCard, outfit, scope int, keep map[int]int) (modelMaterialSet, []string) {
	return selectModelMaterials(card, outfit, scope, keep, nil)
}

func selectModelMaterials(card *editorCard, outfit, scope int, keep map[int]int, local *localME) (modelMaterialSet, []string) {
	var set modelMaterialSet
	ex := card.block("KKEx")
	if ex == nil || ex.data == nil {
		return set, nil
	}
	var fields *editorMP
	for _, plugin := range ex.data.pairs {
		if strings.EqualFold(plugin.key.key(), editorMaterialID) {
			_, fields = editorPluginData(plugin.value)
			fields = editorUnwrap(fields)
			break
		}
	}
	if fields == nil {
		return set, nil
	}
	var notes []string
	var edits []modelEdit
	ids := map[string]bool{}
	specs := []struct{ name, kind string }{
		{"MaterialCopyList", "copy"}, {"MaterialNamePropertyList", "rename"}, {"MaterialShaderList", "shader"},
		{"RendererPropertyList", "renderer"}, {"MaterialFloatPropertyList", "float"}, {"MaterialKeywordPropertyList", "keyword"},
		{"MaterialColorPropertyList", "color"}, {"MaterialTexturePropertyList", "texture"},
	}
	// A standalone coordinate may retain the originating wardrobe index.
	// Never merge several outfits when the plugin saved a mixed table.
	lists := map[string]*editorMP{}
	sourceIndex, mixed := -1, false
	for _, spec := range specs {
		raw := fields.at(spec.name)
		if raw == nil || raw.kind == 0 && raw.value == nil {
			continue
		}
		list := editorUnwrap(raw)
		lists[spec.name] = list
		if scope != 2 || list == nil {
			continue
		}
		for _, row := range list.items {
			typ, _ := row.at("ObjectType").integer()
			if typ == 1 || typ == 2 {
				index, _ := row.at("CoordinateIndex").integer()
				if sourceIndex == -1 && index >= 0 {
					sourceIndex = index
				} else if index != sourceIndex || index < 0 {
					mixed = true
				}
			}
		}
	}
	if scope == 2 && !mixed && sourceIndex >= 0 {
		outfit = sourceIndex
	}
	for _, spec := range specs {
		list, exists := lists[spec.name]
		if !exists {
			continue
		}
		if list == nil || list.kind != 'a' {
			notes = append(notes, "MaterialEditor 无法解析 "+spec.name)
			continue
		}
		for _, row := range list.items {
			if edit, ok := readModelEdit(row, spec.kind, outfit); ok {
				_, retained := keep[edit.Slot]
				if scope == 1 && (edit.Object == 1 || edit.Object == 2 && !retained) || scope == 2 && edit.Object > 2 {
					continue
				}
				if len(edits) >= 16384 {
					return set, []string{"MaterialEditor 记录过多，使用基础材质"}
				}
				if edit.Texture != "" {
					ids[edit.Texture] = true
					if scope == 2 {
						edit.Texture = "suit-" + edit.Texture
					}
				}
				edits = append(edits, edit)
			}
		}
	}
	var textures *editorMP
	if len(ids) > 0 || fields.at(localMEKey) != nil {
		textures = editorUnwrap(fields.at("TextureDictionary"))
		var err error
		textures, err = local.resolve(fields, textures, ids, false)
		if err != nil {
			notes = append(notes, "MaterialEditor 无法解析 "+localMEKey)
		}
	}
	if len(edits) == 0 {
		return set, notes
	}
	notes = append(notes, fitPreviewQueues(edits)...)
	set.edits, _ = json.Marshal(edits)
	set.hairTargets = modelHairTargets(edits)
	set.headTargets = previewHeadTargets(edits)
	if len(ids) == 0 {
		return set, notes
	}
	set.textures = make(map[string]modelTexture)
	oversize := int64(160 << 20)
	reduced := 0
	if textures != nil {
		for _, entry := range textures.pairs {
			key := entry.key.key()
			if !ids[key] {
				continue
			}
			raw := entry.value.binary()
			if len(raw) == 0 || len(raw) > 48<<20 {
				continue
			}
			format, w, h := editorImageInfo(raw)
			if w <= 0 || h <= 0 || w > 8192 || h > 8192 {
				continue
			}
			mime := map[string]string{"PNG": "image/png", "JPG": "image/jpeg", "WEBP": "image/webp"}[format]
			if mime == "" {
				continue
			}
			if pixels := int64(w) * int64(h); pixels > 32<<20 {
				if pixels > oversize {
					continue
				}
				oversize -= pixels
				scaled, ok := previewLargeTexture(raw, w, h)
				if !ok {
					continue
				}
				raw, mime = scaled, "image/png"
				reduced++
			}
			// Do not retain the backing buffer for the whole card or send base64 over Wails.
			id := key
			if scope == 2 {
				id = "suit-" + id
			}
			set.textures[id] = modelTexture{bytes.Clone(raw), mime}
			delete(ids, key)
		}
	}
	if reduced > 0 {
		notes = append(notes, fmt.Sprintf("MaterialEditor 已缩放 %d 张大尺寸贴图用于预览", reduced))
	}
	if len(ids) > 0 {
		notes = append(notes, fmt.Sprintf("MaterialEditor 有 %d 张贴图缺失、过大或格式不受支持，沿用原材质贴图", len(ids)))
	}
	return set, notes
}
