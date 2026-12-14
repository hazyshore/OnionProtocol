package desktop

import (
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

var editorLabels = func() map[string]map[string]string {
	result := map[string]map[string]string{}
	raw, err := frontend.ReadFile("editor-options.json")
	if err != nil {
		return result
	}
	var groups map[string][][2]json.RawMessage
	if json.Unmarshal(raw, &groups) != nil {
		return result
	}
	for group, entries := range groups {
		items := map[string]string{}
		for _, row := range entries {
			var key, label string
			if err = json.Unmarshal(row[0], &key); err != nil {
				key = string(row[0])
			}
			if json.Unmarshal(row[1], &label) == nil {
				items[key] = label
			}
		}
		result[group] = items
	}
	return result
}()

func editorPersonalityName(game string, value *int) string {
	if value == nil {
		return ""
	}
	for _, choice := range editorPersonality[game] {
		if choice.ID == *value {
			if _, name, ok := strings.Cut(choice.Label, " - "); ok {
				return strings.TrimSuffix(name, " · 剧情专用")
			}
			return choice.Label
		}
	}
	return ""
}

func editorOptionName(group, label string, value *int, allowNegative bool) string {
	if value != nil {
		if name := editorLabels[group][strconv.Itoa(*value)]; name != "" {
			return name
		}
		if *value >= 0 || allowNegative {
			return label + " " + strconv.Itoa(*value)
		}
	}
	if group == "weakPoint" {
		return editorLabels["weakPoint"]["-1"]
	}
	return "未读取"
}

func editorTextOrEmpty(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}
func editorIntOr(value *int, missing int) int {
	if value == nil {
		return missing
	}
	return *value
}
func editorBirthday(month, day int) string {
	switch {
	case month > 0 && day > 0:
		return fmt.Sprintf("%02d-%02d", month, day)
	case month > 0:
		return fmt.Sprintf("%02d-??", month)
	case day > 0:
		return fmt.Sprintf("??-%02d", day)
	default:
		return ""
	}
}

func (c *editorCard) fullName(fields EditorFields) string {
	p := c.block("Parameter").data
	if value := editorReadText(p, []string{"fullname", "fullName"}, false); value != nil && *value != "" {
		return *value
	}
	return strings.TrimSpace(editorTextOrEmpty(fields.Lastname) + " " + editorTextOrEmpty(fields.Firstname))
}

func (c *editorCard) warnings() []string {
	warnings := []string{}
	if c.truncated {
		warnings = append(warnings, errEditorTruncated.Error())
	}
	for _, b := range c.blocks {
		if c.truncated && b.raw == nil && b.parseError != "" {
			warnings = append(warnings, "块 "+b.name+" 不完整。")
		} else if b.parseError != "" {
			warnings = append(warnings, "块 "+b.name+" 可保留，当前无法结构化读取。")
		}
	}
	return warnings
}
func (c *editorCard) editSummary() map[string]any {
	fields := c.fields()
	person := editorPersonalityName(c.game, fields.Personality)
	personDisplay := person
	if personDisplay == "" && fields.Personality != nil {
		personDisplay = strconv.Itoa(*fields.Personality)
	}
	names := []string{}
	for _, b := range c.blocks {
		names = append(names, b.name)
	}
	month, day := editorIntOr(fields.BirthMonth, 0), editorIntOr(fields.BirthDay, 0)
	return map[string]any{
		"source_path": c.path, "product_no": c.product, "header": c.header, "version": c.version, "game_key": c.game,
		"game_label": editorGameLabel(c.game), "blocks": names, "lastname": editorTextOrEmpty(fields.Lastname), "firstname": editorTextOrEmpty(fields.Firstname),
		"nickname": editorTextOrEmpty(fields.Nickname), "fullname": c.fullName(fields), "birth_month": month, "birth_day": day,
		"birthday": editorBirthday(month, day), "personality": personDisplay, "personality_id": fields.Personality, "personality_name": person,
		"comment": editorTextOrEmpty(fields.Comment), "blood_type": editorIntOr(fields.Blood, -1), "club_activities": editorIntOr(fields.Club, -1),
		"weak_point": editorIntOr(fields.WeakPoint, -1), "blood_type_name": editorOptionName("blood", "血型", fields.Blood, false),
		"club_activities_name": editorOptionName("club", "社团", fields.Club, false), "weak_point_name": editorOptionName("weakPoint", "敏感部位", fields.WeakPoint, false),
		"answers": fields.Answers, "attributes": fields.Attributes, "denials": fields.Denials, "skin_effects": fields.SkinEffects,
		"has_parameter": c.block("Parameter") != nil, "has_about": c.block("About") != nil, "has_kkex": c.block("KKEx") != nil, "warnings": c.warnings(),
	}
}

// EditorBlockOverview describes the block without including its payload.
type EditorBlockOverview struct {
	Name       string `json:"name"`
	Version    string `json:"version"`
	RawSize    int    `json:"raw_size"`
	ParsedType string `json:"parsed_type"`
	ItemCount  int    `json:"item_count"`
	ParseError string `json:"parse_error"`
	Changed    bool   `json:"changed"`
}

func (c *editorCard) blockOverview() []EditorBlockOverview {
	out := make([]EditorBlockOverview, 0, len(c.blocks))
	for _, b := range c.blocks {
		typ, count := "raw", 0
		if data := b.data; data != nil {
			switch data.kind {
			case 'm':
				typ, count = "dict", len(data.pairs)
			case 'a':
				typ, count = "list", len(data.items)
			default:
				switch data.value.(type) {
				case bool:
					typ = "bool"
				case int, int64, uint64:
					typ = "int"
				case float32, float64:
					typ = "float"
				case []byte:
					typ = "bytes"
				case string:
					typ = "str"
				}
			}
		}
		out = append(out, EditorBlockOverview{b.name, b.version, len(b.raw), typ, count, b.parseError, b.changed})
	}
	return out
}

func editorSnapshot(value *editorMP, depth int) any {
	if depth > 7 {
		return map[string]any{"__truncated__": "max_depth"}
	}
	if value == nil {
		return nil
	}
	switch value.kind {
	case 'a':
		out := make([]any, 0, min(81, len(value.items)))
		for _, child := range value.items[:min(80, len(value.items))] {
			out = append(out, editorSnapshot(child, depth+1))
		}
		if len(value.items) > 80 {
			out = append(out, map[string]int{"__truncated_items__": len(value.items) - 80})
		}
		return out
	case 'm':
		out := map[string]any{}
		for _, pair := range value.pairs[:min(80, len(value.pairs))] {
			key := []rune(editorPythonText(pair.key))
			name := string(key)
			if len(key) > 160 {
				name = string(key[:160]) + "…"
			}
			out[name] = editorSnapshot(pair.value, depth+1)
		}
		if len(value.pairs) > 80 {
			out["__truncated_items__"] = len(value.pairs) - 80
		}
		return out
	}
	switch item := value.value.(type) {
	case string:
		raw := []rune(item)
		if len(raw) > 500 {
			return string(raw[:500]) + fmt.Sprintf("…（截断，原长度 %d）", len(raw))
		}
	case []byte:
		raw := item[:min(48, len(item))]
		out := map[string]any{"__type__": "bytes", "length": len(item), "preview_hex": fmt.Sprintf("% x", raw)}
		if len(raw) > 0 && utf8.Valid(raw) && strings.IndexFunc(string(raw), func(r rune) bool { return !unicode.IsPrint(r) && !unicode.IsSpace(r) }) < 0 {
			out["preview_text"] = string(raw)
		}
		return out
	case float64:
		if math.IsNaN(item) || math.IsInf(item, 0) {
			return fmt.Sprint(item)
		}
	case float32:
		if math.IsNaN(float64(item)) || math.IsInf(float64(item), 0) {
			return fmt.Sprint(item)
		}
		return float64(item)
	}
	return value.value
}

func editorPythonText(node *editorMP) string {
	if node == nil || node.value == nil {
		return "None"
	}
	if v, ok := node.value.(bool); ok {
		if v {
			return "True"
		}
		return "False"
	}
	return editorScalarText(node)
}

func (c *editorCard) inspection() ([]byte, error) {
	blocks := map[string]any{}
	for _, block := range c.blocks {
		pack := block.data != nil && (block.data.kind != 0 || block.data.value != nil) && block.parseError == ""
		value := any(map[string]any{"__type__": "raw_bytes", "length": len(block.raw)})
		if pack {
			value = editorSnapshot(block.data, 0)
		}
		blocks[block.name] = map[string]any{"name": block.name, "version": block.version, "raw_size": len(block.raw),
			"can_pack": pack, "parse_error": block.parseError, "data": value}
	}
	return json.MarshalIndent(map[string]any{"source_path": c.path, "product_no": c.product, "header": c.header,
		"version": c.version, "face_image_size": len(c.face), "png_size": len(c.preview), "edit_summary": c.editSummary(),
		"block_overview": c.blockOverview(), "blocks": blocks, "warnings": c.warnings()}, "", "  ")
}

func (c *editorCard) fullReport() string {
	info := c.editSummary()
	lines := []string{"已读取角色卡", "路径 · " + c.path, "类型 · " + editorGameLabel(c.game), "Header · " + c.header, "版本 · " + c.version,
		fmt.Sprintf("ProductNo · %d", c.product)}
	for _, key := range [][2]string{{"fullname", "显示名"}, {"nickname", "昵称"}, {"personality", "性格"}, {"blood_type_name", "血型"},
		{"club_activities_name", "社团"}, {"birthday", "生日"}, {"weak_point_name", "敏感部位"}} {
		text, _ := info[key[0]].(string)
		if text == "" {
			text = "未读取"
		}
		lines = append(lines, key[1]+" · "+text)
	}
	for _, key := range [][2]string{{"answers", "提问"}, {"attributes", "特点"}, {"denials", "H 接受项"}} {
		m, _ := info[key[0]].(map[string]bool)
		checked := 0
		for _, state := range m {
			if state {
				checked++
			}
		}
		lines = append(lines, fmt.Sprintf("%s · %d / %d", key[1], checked, len(m)))
	}
	for _, name := range []string{"Parameter", "About", "KKEx"} {
		label := "缺少"
		if c.block(name) != nil {
			label = "存在"
		}
		lines = append(lines, name+" · "+label)
	}
	lines = append(lines, "Block · "+strings.Join(info["blocks"].([]string), ", "))
	lines = append(lines, c.warnings()...)
	return strings.Join(lines, "\n")
}
