package desktop

import (
	"errors"
	"fmt"
	"math"
	"strconv"
	"strings"
)

// A patch refers to a MaterialEditor target, never to the transient WebGL ID.
// The coordinate and file version come from the active preview.
type ModelMaterialChange struct {
	Kind           string    `json:"kind"`
	Object         int       `json:"object"`
	Slot           int       `json:"slot"`
	Name           string    `json:"name"`
	Property       string    `json:"property"`
	Value          []float64 `json:"value"`
	Original       []float64 `json:"original"`
	Shader         string    `json:"shader"`
	ShaderOriginal string    `json:"shaderOriginal"`
	Queue          *int      `json:"queue"`
	QueueOriginal  int       `json:"queueOriginal"`
	PNG            []byte    `json:"png"`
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
	path, token, outfit, active := m.sourcePath, m.sourceToken, m.outfit, m.id
	m.Unlock()
	if id == "" || id != active || token == "" {
		return EditorResult{}, errors.New("请先载入角色卡并还原卡内衣装")
	}
	card, err := editorLoadVersion(path, token)
	if err != nil {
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
		// Both v0 and v1 use named MessagePack properties. v1 additionally
		// stores texture animation metadata. Leave the plugin version intact.
		if fields == nil || fields.kind != 'm' || (version != nil && editorVersion(version) != "0" && editorVersion(version) != "1") {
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
		if materialName(r.at("MaterialName").key()) == c.Name && (c.Kind == "shader" || strings.TrimLeft(r.at("Property").key(), "_") == c.Property) {
			return r
		}
	}
	r := mpEditorMap()
	r.set("ObjectType", mpEditorValue(c.Object))
	r.set("CoordinateIndex", mpEditorValue(outfit))
	r.set("Slot", mpEditorValue(c.Slot))
	r.set("MaterialName", mpEditorValue(c.Name))
	if c.Kind != "shader" {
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
	keys := map[string]string{"color": "MaterialColorPropertyList", "float": "MaterialFloatPropertyList", "shader": "MaterialShaderList", "texture": "MaterialTexturePropertyList"}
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
		if key == "" || c.Object < 1 || c.Object > 4 || c.Slot < 0 || c.Slot > 1024 || c.Object == 4 && c.Slot != 0 || len(c.Name) == 0 || len(c.Name) > 512 || len(c.Property) > 160 || c.Kind != "shader" && c.Property == "" {
			return invalid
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
		row := materialRow(list, c, outfit)
		initField := func(k string, v *editorMP) {
			if row.at(k) == nil {
				row.set(k, v)
			}
		}
		switch c.Kind {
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
				format, w, h := editorImageInfo(c.PNG)
				if totalBytes > 48<<20 || format != "PNG" || w > 8192 || h > 8192 || int64(w)*int64(h) > 32<<20 || editorValidImage(c.PNG, true) != nil {
					return errors.New("贴图必须是完整 PNG，单张不超过 16 MB，合计不超过 48 MB")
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
	for _, key := range []string{keys["color"], keys["float"], keys["shader"], keys["texture"], "TextureDictionary"} {
		if v := changed[key]; v != nil {
			if old := fields.at(key); old != nil && old.kind == v.kind {
				continue
			}
			fields.set(key, mpEditorValue(v.append(nil)))
		}
	}
	return nil
}
