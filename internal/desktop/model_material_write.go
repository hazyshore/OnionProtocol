package desktop

import (
	"bytes"
	"errors"
	"fmt"
	"image/png"
	"io"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type MaterialPNG struct {
	Name string `json:"name"`
	Data []byte `json:"data"`
}

// Keep the picker owned by the desktop window. Cancellation is a normal
// empty result, and no model lock is held during the modal dialog.
func (a *App) ModelChooseMaterialPNG(id string) (*MaterialPNG, error) {
	<-a.ready
	current := func() bool {
		a.model.Lock()
		defer a.model.Unlock()
		return id != "" && a.model.id == id
	}
	if !current() {
		return nil, errors.New("预览已切换，请重新选择贴图")
	}
	path, err := a.openFileDialog(runtime.OpenDialogOptions{Title: "选择 PNG 贴图",
		Filters: []runtime.FileFilter{{DisplayName: "PNG 贴图", Pattern: "*.png"}}})
	if err != nil || path == "" || !current() {
		return nil, err
	}
	return readMaterialPNG(path)
}

func readMaterialPNG(path string) (*MaterialPNG, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, editorMaxImageBytes+1))
	if err != nil {
		return nil, err
	}
	if len(data) > editorMaxImageBytes {
		return nil, errors.New("单张贴图上限 16 MB")
	}
	if end, err := editorPNGSize(data); err != nil || end != len(data) {
		return nil, errors.New("请选择完整的 PNG 贴图，不支持角色卡")
	}
	return &MaterialPNG{Name: filepath.Base(path), Data: data}, nil
}

// Only a complete image may leave the preview. Never use a material name
// or a path supplied by a card as the save destination.
func (a *App) ModelExportMaterialPNG(id string, data []byte) (bool, error) {
	return a.exportMaterialImage(id, data, false)
}

func (a *App) ModelExportMaterialUV(id string, data []byte) (bool, error) {
	return a.exportMaterialImage(id, data, true)
}

// A 4096-square map exceeds the card editor's 16 million pixel limit.
// Match the live material editor without relaxing card cover limits.
func validMaterialTexture(data []byte) error {
	if len(data) <= editorMaxImageBytes {
		if cfg, err := png.DecodeConfig(bytes.NewReader(data)); err == nil &&
			cfg.Width <= 8192 && cfg.Height <= 8192 && validMaterialUV(data) == nil {
			return nil
		}
	}
	return errors.New("贴图必须是完整 PNG，单张不超过 16 MB，合计不超过 48 MB")
}

func validMaterialUV(data []byte) error {
	if len(data) > 132<<20 {
		return errors.New("UV 图片过大，请降低导出分辨率")
	}
	if end, err := editorPNGSize(data); err != nil || end != len(data) {
		return errors.New("UV 导出需要完整的 PNG 图片")
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width < 1 || cfg.Height < 1 || cfg.Width > (32<<20)/cfg.Height {
		return errors.New("UV 图片尺寸超出可处理范围")
	}
	_, err = png.Decode(bytes.NewReader(data))
	return err
}

func (a *App) exportMaterialImage(id string, data []byte, uv bool) (bool, error) {
	a.model.Lock()
	active := a.model.id
	a.model.Unlock()
	if id == "" || id != active {
		return false, errors.New("预览已切换，请重新选择贴图")
	}
	title, filename := "导出原尺寸贴图", "texture.png"
	if uv {
		title, filename = "导出 UV", "UV.png"
		if err := validMaterialUV(data); err != nil {
			return false, err
		}
	} else if err := validMaterialTexture(data); err != nil {
		return false, err
	}
	<-a.ready
	path, err := a.saveFileDialog(runtime.SaveDialogOptions{Title: title, DefaultFilename: filename,
		Filters: []runtime.FileFilter{{DisplayName: "PNG 贴图", Pattern: "*.png"}}})
	if err != nil || path == "" {
		return false, err
	}
	if !strings.EqualFold(filepath.Ext(path), ".png") {
		path += ".png"
	}
	err = shareWriteNew(path, func(f *os.File) error { _, e := f.Write(data); return e })
	return err == nil, err
}

// A patch refers to a MaterialEditor target, never to the transient WebGL ID.
// The coordinate and file version come from the active preview.
type ModelMaterialChange struct {
	Kind           string    `json:"kind"`
	Object         int       `json:"object"`
	Slot           int       `json:"slot"`
	Name           string    `json:"name"`
	Renderer       string    `json:"renderer"`
	Target         string    `json:"target"`
	Property       string    `json:"property"`
	Value          []float64 `json:"value"`
	Original       []float64 `json:"original"`
	Shader         string    `json:"shader"`
	ShaderOriginal string    `json:"shaderOriginal"`
	Queue          *int      `json:"queue"`
	QueueOriginal  int       `json:"queueOriginal"`
	PNG            []byte    `json:"png"`
	RemoveTexture  bool      `json:"removeTexture"`
	Scale          []float64 `json:"scale"`
	Offset         []float64 `json:"offset"`
	ScaleOriginal  []float64 `json:"scaleOriginal"`
	OffsetOriginal []float64 `json:"offsetOriginal"`
}

func (a *App) ModelSaveMaterials(id, target string, changes []ModelMaterialChange) (EditorResult, error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	m := &a.model
	m.Lock()
	root := m.root
	path, token, outfit, active := m.sourcePath, m.editToken(), m.outfit, m.id
	sculpt := m.sculpt
	m.Unlock()
	if id == "" || id != active || token == "" {
		return EditorResult{}, errors.New("当前预览无法编辑，请重新打开角色卡")
	}
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return EditorResult{}, err
	}
	card.meRoot = root
	if err = sculpt.apply(card, outfit); err != nil {
		return EditorResult{}, err
	}
	if err = applyMaterialChanges(card, outfit, changes); err != nil {
		return EditorResult{}, err
	}
	return editorCommit(card, nil, target, false, []EditorChange{{"MaterialEditor", "原卡材质", fmt.Sprintf("编辑 %d 项", len(changes))}})
}

func materialFieldsForWrite(card *editorCard) (*editorMP, error) {
	if card.truncated {
		return nil, errEditorTruncated
	}
	ex := card.block("KKEx")
	if ex == nil {
		card.add("KKEx", "3", mpEditorMap())
		ex = card.block("KKEx")
	}
	if ex.data == nil || ex.data.kind != 'm' {
		return nil, errors.New("无法安全写入此卡的 KKEx 数据")
	}
	ex.changed = true
	for _, pair := range ex.data.pairs {
		if !strings.EqualFold(pair.key.key(), editorMaterialID) {
			continue
		}
		version, fields := editorPluginData(pair.value)
		// v2 retains the named lists and may use LOCAL_TextureDictionary.
		// Keep the version, animation metadata and unrelated fields intact.
		v := editorVersion(version)
		if fields == nil || fields.kind != 'm' || (version != nil && v != "0" && v != "1" && v != "2") {
			return nil, errors.New("无法安全编辑此版本的 MaterialEditor 数据")
		}
		return fields, nil
	}
	fields := mpEditorMap()
	ex.data.set(editorMaterialID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	return fields, nil
}

func materialVector(values []float64) *editorMP {
	a := &editorMP{kind: 'a'}
	for _, v := range values {
		a.items = append(a.items, mpEditorValue(float32(v)))
	}
	return a
}

func materialName(name string) string {
	name = strings.TrimSpace(name)
	for _, suffix := range []string{"(instance)", " instance"} {
		if strings.HasSuffix(strings.ToLower(name), suffix) {
			return strings.TrimSpace(name[:len(name)-len(suffix)])
		}
	}
	return name
}

func materialRow(list *editorMP, c ModelMaterialChange, outfit int) *editorMP {
	nameKey := "MaterialName"
	if c.Kind == "renderer" {
		nameKey = "RendererName"
	}
	if c.Object > 2 {
		outfit = 0
	}
	for i := len(list.items) - 1; i >= 0; i-- {
		r := list.items[i]
		obj, _ := r.at("ObjectType").integer()
		slot, ok := r.at("Slot").integer()
		coord, _ := r.at("CoordinateIndex").integer()
		if obj != c.Object || !ok || obj != 4 && slot != c.Slot || obj <= 2 && coord != outfit {
			continue
		}
		if materialName(r.at(nameKey).key()) != c.Name {
			continue
		}
		switch c.Kind {
		case "shader":
			return r
		case "copy":
			if r.at("MaterialCopyName").key() == c.Target {
				return r
			}
		case "rename":
			if materialName(r.at("Renderer").key()) == c.Renderer {
				return r
			}
		default:
			if strings.TrimLeft(r.at("Property").key(), "_") == c.Property {
				return r
			}
		}
	}
	r := mpEditorMap()
	r.set("ObjectType", mpEditorValue(c.Object))
	r.set("CoordinateIndex", mpEditorValue(outfit))
	r.set("Slot", mpEditorValue(c.Slot))
	r.set(nameKey, mpEditorValue(c.Name))
	if c.Kind == "renderer" {
		prop, _ := strconv.Atoi(c.Property)
		r.set("Property", mpEditorValue(prop))
	} else if c.Kind != "copy" && c.Kind != "rename" && c.Kind != "shader" {
		r.set("Property", mpEditorValue(c.Property))
	}
	list.items = append(list.items, r)
	return r
}

func applyMaterialChanges(card *editorCard, outfit int, changes []ModelMaterialChange) error {
	if len(changes) == 0 || len(changes) > 1024 {
		return errors.New("请提交 1 至 1024 项材质改动")
	}
	fields, err := materialFieldsForWrite(card)
	if err != nil {
		return err
	}
	keys := map[string]string{"color": "MaterialColorPropertyList", "float": "MaterialFloatPropertyList", "shader": "MaterialShaderList", "texture": "MaterialTexturePropertyList",
		"renderer": "RendererPropertyList", "keyword": "MaterialKeywordPropertyList", "copy": "MaterialCopyList", "rename": "MaterialNamePropertyList"}
	// Decode only modified lists. Unrelated plugin blobs and unknown fields
	// stay intact, including ValueOriginal on an existing property.
	changed := map[string]*editorMP{}
	load := func(key string, kind byte) (*editorMP, error) {
		if v := changed[key]; v != nil {
			return v, nil
		}
		raw := fields.at(key)
		v := &editorMP{kind: kind}
		if raw != nil && (raw.kind != 0 || raw.value != nil) {
			v = editorUnwrap(raw)
			if v == nil || v.kind != kind {
				return nil, fmt.Errorf("无法解析 MaterialEditor 的 %s，已取消保存", key)
			}
		}
		changed[key] = v
		return v, nil
	}
	nextID, totalBytes := 0, 0
	invalid := errors.New("材质名称、属性或数值无效")
	for _, c := range changes {
		c.Name = materialName(c.Name)
		c.Property = strings.TrimLeft(strings.TrimSpace(c.Property), "_")
		key := keys[c.Kind]
		if key == "" || c.Object < 1 || c.Object > 4 || c.Slot < 0 || c.Slot > 1024 || c.Object == 4 && c.Slot != 0 || len(c.Name) == 0 || len(c.Name) > 512 || len(c.Property) > 160 || c.Kind != "shader" && c.Kind != "copy" && c.Kind != "rename" && c.Property == "" {
			return invalid
		}
		if c.Kind == "copy" || c.Kind == "rename" {
			c.Target = materialName(c.Target)
			c.Renderer = materialName(c.Renderer)
			if c.Target == "" || c.Target == c.Name || len(c.Target) > 512 || c.Kind == "rename" && (c.Renderer == "" || len(c.Renderer) > 512) {
				return invalid
			}
		}
		for _, values := range [][]float64{c.Value, c.Original, c.Scale, c.ScaleOriginal, c.Offset, c.OffsetOriginal} {
			for _, n := range values {
				if math.IsNaN(n) || math.Abs(n) > 1e6 {
					return invalid
				}
			}
		}
		list, e := load(key, 'a')
		if e != nil {
			return e
		}
		// The plugin creates copies before applying renderer-specific renames.
		// Resolve the displayed name back through this renderer's rename chain.
		if c.Kind == "copy" && c.Renderer != "" && fields.at(keys["rename"]) != nil {
			names, err := load(keys["rename"], 'a')
			if err != nil {
				return err
			}
			for i := len(names.items) - 1; i >= 0; i-- {
				r := names.items[i]
				object, _ := r.at("ObjectType").integer()
				slot, ok := r.at("Slot").integer()
				index, _ := r.at("CoordinateIndex").integer()
				if !ok || object != c.Object || object != 4 && slot != c.Slot || object <= 2 && index != outfit {
					continue
				}
				if materialName(r.at("Renderer").key()) == c.Renderer && materialName(r.at("Value").key()) == c.Name {
					c.Name = materialName(r.at("MaterialName").key())
					if c.Name == "" || c.Name == c.Target || len(c.Name) > 512 {
						return invalid
					}
				}
			}
		}
		if c.RemoveTexture {
			if c.Kind != "texture" || len(c.PNG) != 0 {
				return invalid
			}
			// Clear every matching override (including older duplicates) so
			// none can resurface on reload. Keep the texture dictionary intact:
			// other slots, outfits and animations can reference the same ID.
			found := false
			for _, r := range list.items {
				edit, ok := readModelEdit(r, "texture", outfit)
				if !ok || edit.Texture == "" || edit.Object != c.Object || edit.Slot != c.Slot ||
					materialName(edit.Name) != c.Name || strings.TrimLeft(edit.Property, "_") != c.Property {
					continue
				}
				r.set("TexID", mpEditorValue(nil))
				r.set("TexAnimationDef", mpEditorValue(nil))
				found = true
			}
			if !found {
				return errors.New("未找到对应的自定义贴图，请重新加载角色卡")
			}
			if len(c.Scale) == 0 && len(c.Offset) == 0 {
				continue
			}
		}
		row := materialRow(list, c, outfit)
		initField := func(k string, v *editorMP) {
			if row.at(k) == nil {
				row.set(k, v)
			}
		}
		switch c.Kind {
		case "renderer", "keyword":
			max := 1.
			if c.Kind == "renderer" {
				if len(c.Property) != 1 || c.Property[0] < '0' || c.Property[0] > '4' {
					return invalid
				}
				if c.Property == "1" {
					max = 3
				}
			} else {
				if len(c.Property) > 80 {
					return invalid
				}
				for _, ch := range c.Property {
					if ch != '_' && (ch < '0' || ch > '9') && (ch < 'a' || ch > 'z') && (ch < 'A' || ch > 'Z') {
						return invalid
					}
				}
			}
			for _, v := range [][]float64{c.Value, c.Original} {
				if len(v) != 1 || v[0] != math.Trunc(v[0]) || v[0] < 0 || v[0] > max {
					return invalid
				}
			}
			value := func(n float64) *editorMP {
				if c.Kind == "keyword" {
					return mpEditorValue(n == 1)
				}
				return mpEditorValue(strconv.Itoa(int(n)))
			}
			row.set("Value", value(c.Value[0]))
			initField("ValueOriginal", value(c.Original[0]))
		case "copy":
			row.set("MaterialCopyName", mpEditorValue(c.Target))
		case "rename":
			row.set("Renderer", mpEditorValue(c.Renderer))
			row.set("Value", mpEditorValue(c.Target))
			initField("ValueOriginal", mpEditorValue(c.Name))
		case "color":
			if len(c.Value) != 4 || len(c.Original) != 4 {
				return invalid
			}
			row.set("Value", materialVector(c.Value))
			initField("ValueOriginal", materialVector(c.Original))
		case "float":
			if len(c.Value) != 1 || len(c.Original) != 1 {
				return invalid
			}
			scalar := func(v float64) *editorMP { return mpEditorValue(strconv.FormatFloat(v, 'f', -1, 32)) }
			row.set("Value", scalar(c.Value[0]))
			initField("ValueOriginal", scalar(c.Original[0]))
		case "shader":
			c.Shader = strings.TrimSpace(c.Shader)
			if c.Shader == "" && c.Queue == nil || len(c.Shader) > 256 || len(c.ShaderOriginal) > 256 {
				return invalid
			}
			if c.Shader != "" {
				if row.at("ShaderName").key() == "" {
					row.set("ShaderNameOriginal", mpEditorValue(c.ShaderOriginal))
				}
				row.set("ShaderName", mpEditorValue(c.Shader))
			}
			if c.Queue != nil {
				if *c.Queue < -1 || *c.Queue > 5000 || c.QueueOriginal < -1 || c.QueueOriginal > 5000 {
					return invalid
				}
				if _, ok := row.at("RenderQueue").integer(); !ok {
					row.set("RenderQueueOriginal", mpEditorValue(c.QueueOriginal))
				}
				row.set("RenderQueue", mpEditorValue(*c.Queue))
			}
			for _, k := range []string{"ShaderName", "ShaderNameOriginal", "RenderQueue", "RenderQueueOriginal"} {
				initField(k, mpEditorValue(nil))
			}
		case "texture":
			if len(c.PNG) == 0 && len(c.Scale) == 0 && len(c.Offset) == 0 {
				return invalid
			}
			if len(c.PNG) > 0 {
				totalBytes += len(c.PNG)
				if totalBytes > 48<<20 || validMaterialTexture(c.PNG) != nil {
					return errors.New("贴图必须是完整 PNG，单张不超过 16 MB，合计不超过 48 MB")
				}
				// ME prefers the embedded dictionary and ignores local references
				// once a PNG is added. Resolve the whole card before mixing IDs.
				if nextID == 0 && fields.at(localMEKey) != nil {
					if err := ensureEmbeddedME(card); err != nil {
						return err
					}
				}
				dict, e := load("TextureDictionary", 'm')
				if e != nil {
					return e
				}
				if nextID == 0 {
					nextID = 1
					for _, p := range dict.pairs {
						if id, ok := p.key.integer(); ok && id >= nextID {
							nextID = id + 1
						}
					}
					for _, r := range list.items {
						if id, ok := r.at("TexID").integer(); ok && id >= nextID {
							nextID = id + 1
						}
					}
				}
				if nextID > math.MaxInt32 {
					return invalid
				}
				dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(nextID), mpEditorValue(c.PNG)})
				row.set("TexID", mpEditorValue(nextID))
				nextID++
				row.set("TexAnimationDef", mpEditorValue(nil))
			}
			for _, v := range []struct {
				name            string
				value, original []float64
			}{{"Scale", c.Scale, c.ScaleOriginal}, {"Offset", c.Offset, c.OffsetOriginal}} {
				if len(v.value) == 0 {
					continue
				}
				if len(v.value) != 2 || len(v.original) != 2 {
					return invalid
				}
				if modelVector(row.at(v.name), 2) == nil {
					row.set(v.name+"Original", materialVector(v.original))
				}
				row.set(v.name, materialVector(v.value))
			}
			for _, k := range []string{"TexID", "Offset", "OffsetOriginal", "Scale", "ScaleOriginal", "TexAnimationDef"} {
				initField(k, mpEditorValue(nil))
			}
		}
	}
	// ME looks up properties by the final name. Carry over the source
	// overrides, including edits made in this session. Keep original rows
	// intact for other renderers sharing this name and reuse texture IDs.
	for _, c := range changes {
		if c.Kind != "copy" && c.Kind != "rename" {
			continue
		}
		for _, kind := range []string{"color", "float", "keyword", "texture", "shader"} {
			key := keys[kind]
			if fields.at(key) == nil && changed[key] == nil {
				continue
			}
			list, e := load(key, 'a')
			if e != nil {
				return e
			}
			var source []*editorMP
			for _, r := range list.items {
				object, _ := r.at("ObjectType").integer()
				slot, ok := r.at("Slot").integer()
				index, _ := r.at("CoordinateIndex").integer()
				if !ok || object != c.Object || object != 4 && slot != c.Slot || object <= 2 && index != outfit {
					continue
				}
				name := materialName(r.at("MaterialName").key())
				if name == materialName(c.Target) {
					return errors.New("该槽位已有同名材质记录，请换一个名称")
				}
				if name == materialName(c.Name) {
					source = append(source, r)
				}
			}
			if len(list.items)+len(source) > 65536 {
				return errors.New("材质记录过多，无法安全复制")
			}
			for _, r := range source {
				clone, e := decodeEditorMP(r.append(nil))
				if e != nil {
					return e
				}
				clone.set("MaterialName", mpEditorValue(materialName(c.Target)))
				list.items = append(list.items, clone)
			}
		}
	}
	for _, key := range []string{keys["color"], keys["float"], keys["shader"], keys["texture"], keys["renderer"], keys["keyword"], keys["copy"], keys["rename"], "TextureDictionary"} {
		if v := changed[key]; v != nil {
			if old := fields.at(key); old != nil && old.kind == v.kind {
				continue
			}
			fields.set(key, mpEditorValue(v.append(nil)))
		}
	}
	return nil
}
