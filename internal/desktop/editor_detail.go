package desktop

import (
	"encoding/binary"
	"encoding/xml"
	"fmt"
	"math"
	"slices"
	"strconv"
	"strings"
)

func editorUnpackNested(x *editorMP, depth int) *editorMP {
	if x == nil || depth >= 8 {
		return x
	}
	if raw := x.binary(); len(raw) > 0 {
		if node, err := decodeEditorMP(raw); err == nil {
			return editorUnpackNested(node, depth+1)
		}
		if chunks := editorNestedChunks(raw); len(chunks) > 0 {
			return editorUnpackNested(&editorMP{kind: 'a', items: chunks}, depth+1)
		}
		return x
	}
	if x.kind == 'm' {
		node := mpEditorMap()
		for _, p := range x.pairs {
			node.pairs = append(node.pairs, editorMPPair{p.key, editorUnpackNested(p.value, depth+1)})
		}
		return node
	}
	if x.kind == 'a' {
		node := &editorMP{kind: 'a'}
		for _, v := range x.items {
			node.items = append(node.items, editorUnpackNested(v, depth+1))
		}
		return node
	}
	return x
}

func editorNestedChunks(raw []byte) []*editorMP {
	var parts []*editorMP
	for pos := 0; pos < len(raw); {
		if len(raw)-pos < 4 || len(parts) >= 1024 {
			return nil
		}
		length := int(binary.LittleEndian.Uint32(raw[pos : pos+4]))
		if length < 1 || length > len(raw)-pos-4 {
			if raw[pos] == 0 && len(raw)-pos >= 5 {
				pos++
				continue
			}
			return nil
		}
		start := pos + 4
		value, err := decodeEditorMP(raw[start : start+length])
		if err != nil || value.kind == 0 && value.value == nil {
			return nil
		}
		parts = append(parts, value)
		pos = start + length
	}
	return parts
}

func editorPartInt(node *editorMP) (int, bool) {
	return editorBoundedPartInt(node, 100000)
}

func editorBoundedPartInt(node *editorMP, maxID int) (int, bool) {
	if node == nil {
		return 0, false
	}
	if n, ok := node.integer(); ok {
		if n >= -1 && n <= maxID {
			return n, true
		}
		return 0, false
	}
	switch value := node.value.(type) {
	case bool:
		if value {
			return 1, true
		}
		return 0, true
	case float32:
		return editorPartFloat(float64(value), maxID)
	case float64:
		return editorPartFloat(value, maxID)
	}
	return 0, false
}
func editorPartFloat(f float64, maxID int) (int, bool) {
	if math.IsNaN(f) || math.IsInf(f, 0) || f < -2 || f >= float64(maxID)+1 {
		return 0, false
	}
	n := int(f)
	if n >= -1 && n <= maxID {
		return n, true
	}
	return 0, false
}
func editorPartID(value *editorMP) (int, bool) {
	if value == nil {
		return 0, false
	}
	for _, p := range value.pairs {
		switch strings.ToLower(p.key.key()) {
		case "id", "no", "partsid", "partid", "idmain", "mainid", "hairid", "clothesid", "itemid":
			if id, ok := editorPartInt(p.value); ok {
				return id, true
			}
		}
	}
	for _, p := range value.pairs {
		if id, ok := editorPartInt(p.value); ok {
			return id, true
		}
	}
	for _, child := range value.items {
		if id, ok := editorPartInt(child); ok {
			return id, true
		}
	}
	return editorPartInt(value)
}
func editorPartSequence(value *editorMP, count int, minimum bool) []int {
	if value == nil || value.kind != 'a' || minimum && len(value.items) < count {
		return nil
	}
	out := []int{}
	for _, child := range value.items[:min(count, len(value.items))] {
		id, ok := editorPartID(child)
		if !ok {
			return nil
		}
		out = append(out, id)
	}
	return out
}

func editorNamedParts(value *editorMP, count int, minimum bool, needles ...string) []int {
	if value == nil {
		return nil
	}
	for _, p := range value.pairs {
		key := strings.NewReplacer("_", "", "-", "").Replace(strings.ToLower(p.key.key()))
		if shareContains(key, needles...) {
			if found := editorPartSequence(p.value, count, minimum); len(found) > 0 {
				return found
			}
		}
	}
	for _, p := range value.pairs {
		if found := editorNamedParts(p.value, count, minimum, needles...); len(found) > 0 {
			return found
		}
	}
	for _, item := range value.items {
		if found := editorNamedParts(item, count, minimum, needles...); len(found) > 0 {
			return found
		}
	}
	return nil
}
func editorPickParts(value *editorMP, count int, needles ...string) []int {
	if chosen := editorNamedParts(value, count, true, needles...); len(chosen) > 0 {
		return chosen
	}
	var best []int
	topScore, nonZero := -1, -1
	var visit func(*editorMP, int)
	visit = func(node *editorMP, score int) {
		if node == nil {
			return
		}
		if candidate := editorPartSequence(node, count, true); len(candidate) > 0 {
			power := 0
			for _, n := range candidate {
				if n != 0 {
					power++
				}
			}
			if score > topScore || score == topScore && power > nonZero {
				topScore, nonZero, best = score, power, candidate
			}
		}
		for _, p := range node.pairs {
			boost := 0
			if shareContains(strings.ToLower(p.key.key()), "hair", "parts", "cloth", "coordinate", "clothes", "sub") {
				boost = 30
			}
			visit(p.value, score+boost)
		}
		for _, child := range node.items {
			visit(child, score)
		}
	}
	visit(value, 0)
	return best
}
func editorCoordinateSets(root *editorMP) []*editorMP {
	if root == nil {
		return nil
	}
	root = editorUnpackNested(root, 0)
	if root.kind == 'm' {
		for _, field := range []string{"coordinate", "coordinates", "coordinateList", "lstCoordinate", "clothesInfo", "clothes"} {
			for _, p := range root.pairs {
				if strings.EqualFold(p.key.key(), field) && p.value.kind == 'a' {
					return p.value.items
				}
			}
		}
		type row struct {
			n     int
			child *editorMP
		}
		var rows []row
		for _, pair := range root.pairs {
			if n, ok := pair.key.integer(); ok {
				rows = append(rows, row{n, pair.value})
			}
		}
		if len(rows) >= 2 {
			slices.SortStableFunc(rows, func(a, b row) int {
				if a.n < b.n {
					return -1
				}
				if a.n > b.n {
					return 1
				}
				return 0
			})
			var out []*editorMP
			for _, row := range rows {
				out = append(out, row.child)
			}
			return out
		}
	}
	if root.kind == 'a' {
		if len(root.items) == 7 {
			return root.items
		}
		for _, node := range root.items[:min(9, len(root.items))] {
			if _, ok := editorPartInt(node); !ok {
				return root.items
			}
		}
	}
	return nil
}
func editorCoordinateSegment(node *editorMP, index int) *editorMP {
	if node == nil || node.kind != 'a' {
		return node
	}
	for _, item := range node.items {
		parts := item.at("parts")
		if parts == nil || parts.kind != 'a' {
			continue
		}
		if index == 0 && len(parts.items) >= 9 {
			if _, v := item.find("subPartsId", "hideBraOpt", "hideShortsOpt"); v != nil {
				return item
			}
			all := true
			for _, v := range parts.items[:9] {
				if v.at("id") == nil {
					all = false
					break
				}
			}
			if all {
				return item
			}
		}
		if index == 1 && len(parts.items) >= 10 {
			for _, v := range parts.items {
				if _, p := v.find("type", "parentKey"); p != nil {
					return item
				}
			}
		}
	}
	if index < len(node.items) {
		return node.items[index]
	}
	return node
}
func editorAccessoryIDs(node *editorMP) []int {
	parts := editorCoordinateSegment(node, 1).at("parts")
	var ids []int
	if parts != nil {
		for _, item := range parts.items[:min(len(parts.items), 20)] {
			if item == nil || item.kind != 'm' {
				continue
			}
			kind, ok := editorPartInt(item.at("type"))
			if !ok {
				kind = 120
			}
			id, _ := editorPartInt(item.at("id"))
			if id != 0 || kind != 120 || editorScalarText(item.at("parentKey")) != "" {
				ids = append(ids, id)
			}
		}
	}
	if len(ids) == 0 {
		return editorNamedParts(node, 20, false, "accessory", "accessories", "accessoriesparts", "acs")
	}
	return ids
}
func editorMoreAccessoryIDs(c *editorCard) map[int][]int {
	result := map[int][]int{}
	kkex := c.block("KKEx")
	if kkex == nil || kkex.data == nil {
		return result
	}
	var raw string
	var visit func(*editorMP)
	visit = func(input *editorMP) {
		if input == nil || raw != "" {
			return
		}
		if found := input.at("additionalAccessories").text(); found != "" {
			raw = found
			return
		}
		for _, pair := range input.pairs {
			visit(pair.value)
		}
		for _, item := range input.items {
			visit(item)
		}
	}
	for _, p := range kkex.data.pairs {
		if strings.EqualFold(p.key.key(), "moreAccessories") {
			visit(editorUnpackNested(p.value, 0))
		}
	}
	if raw == "" {
		return result
	}
	var layout struct {
		XMLName xml.Name
		Sets    []struct {
			Type  *int `xml:"type,attr"`
			Slots []struct {
				Kind   *int   `xml:"type,attr"`
				ID     int    `xml:"id,attr"`
				Parent string `xml:"parentKey,attr"`
			} `xml:"accessory"`
		} `xml:"accessorySet"`
	}
	if xml.Unmarshal([]byte(raw), &layout) != nil || layout.XMLName.Local != "additionalAccessories" {
		return result
	}
	for _, set := range layout.Sets {
		if set.Type == nil {
			continue
		}
		for _, slot := range set.Slots {
			if slot.ID != 0 || slot.Parent != "" || slot.Kind != nil && *slot.Kind != 120 {
				result[*set.Type] = append(result[*set.Type], slot.ID)
			}
		}
	}
	return result
}

type editorDetailCoordinate struct{ Clothes, Sub, Accessories []int }
type editorDetailCard struct {
	Chunks      int
	Head        int
	Hair        []int
	Face        *editorMP
	Coordinates []editorDetailCoordinate
	Warnings    []string
}

func (c *editorCard) detailValues() editorDetailCard {
	result := editorDetailCard{Warnings: c.warnings(), Coordinates: []editorDetailCoordinate{}}
	if custom := c.block("Custom"); custom != nil {
		chunks := editorChunks(custom.raw, 64)
		result.Chunks = len(chunks)
		if len(chunks) > 0 {
			result.Face = editorUnpackNested(chunks[0], 0)
			result.Head, _ = editorBoundedPartInt(result.Face.at("headId"), math.MaxInt32)
		}
		if len(chunks) >= 3 {
			result.Hair = editorPickParts(editorUnpackNested(chunks[2], 0), 4, "hair", "part", "parts")
		} else {
			result.Warnings = append(result.Warnings, "Custom 块未解析到 face/body/hair 三段 MessagePack。")
			if direct, err := decodeEditorMP(custom.raw); err == nil {
				result.Hair = editorPickParts(editorUnpackNested(direct, 0), 4, "hair", "part", "parts")
			}
		}
	} else {
		result.Warnings = append(result.Warnings, "角色卡缺少 Custom 块。")
	}
	if coordinate := c.block("Coordinate"); coordinate != nil {
		var sets []*editorMP
		if node, err := decodeEditorMP(coordinate.raw); err == nil {
			sets = editorCoordinateSets(node)
		}
		if len(sets) == 0 {
			chunks := editorChunks(coordinate.raw, 64)
			switch len(chunks) {
			case 0:
			case 1:
				sets = editorCoordinateSets(chunks[0])
			default:
				sets = chunks
			}
		}
		additional := editorMoreAccessoryIDs(c)
		for index, raw := range sets[:min(7, len(sets))] {
			node := editorUnpackNested(raw, 0)
			clothes := editorCoordinateSegment(node, 0)
			ids := editorPartSequence(clothes.at("parts"), 9, true)
			if len(ids) == 0 {
				ids = editorPickParts(node, 9, "clothes", "cloth", "parts")
			}
			sub := editorNamedParts(clothes, 16, false, "subpartsid", "subpart", "sub", "kind")
			if len(sub) == 0 {
				sub = editorNamedParts(node, 16, false, "subpartsid", "subpart", "sub", "kind")
			}
			accessories := append(editorAccessoryIDs(node), additional[index]...)
			result.Coordinates = append(result.Coordinates, editorDetailCoordinate{ids, sub, accessories})
		}
		if len(sets) == 0 {
			result.Warnings = append(result.Warnings, "Coordinate 块未解析到服装坐标。")
		}
	} else {
		result.Warnings = append(result.Warnings, "角色卡缺少 Coordinate 块。")
	}
	return result
}

func editorListText(items []int, missing string) string {
	if len(items) == 0 {
		return missing
	}
	str := make([]string, len(items))
	for i, value := range items {
		str[i] = strconv.Itoa(value)
	}
	return "[" + strings.Join(str, ", ") + "]"
}

func editorFaceFloat(node *editorMP) (float64, bool) {
	if node == nil {
		return 0, false
	}
	switch value := node.value.(type) {
	case float32:
		return float64(value), true
	case float64:
		return value, true
	case string:
		f, err := strconv.ParseFloat(value, 64)
		return f, err == nil
	}
	if n, ok := node.integer(); ok {
		return float64(n), true
	}
	return 0, false
}
func editorFaceText(face *editorMP) string {
	getID := func(key string) int { n, _ := editorPartInt(face.at(key)); return n }
	head, _ := editorBoundedPartInt(face.at("headId"), math.MaxInt32)
	var pupils []int
	if rows := face.at("pupil"); rows != nil {
		for _, row := range rows.items {
			if val, ok := editorPartInt(row.at("id")); ok && val != 0 && !slices.Contains(pupils, val) {
				pupils = append(pupils, val)
			}
		}
	}
	version := face.at("version").text()
	if version == "" {
		version = "未知"
	}
	power, _ := editorFaceFloat(face.at("detailPower"))
	makeup := face.at("baseMakeup")
	shadow, _ := editorPartInt(makeup.at("eyeshadowId"))
	cheek, _ := editorPartInt(makeup.at("cheekId"))
	lip, _ := editorPartInt(makeup.at("lipId"))
	values := []float64{}
	if shape := face.at("shapeValueFace"); shape != nil {
		for _, v := range shape.items {
			if n, ok := editorFaceFloat(v); ok {
				values = append(values, n)
			}
		}
	}
	lines := []string{"捏脸 / 脸部数据", "Face version: " + version, fmt.Sprintf("Head ID：%d", head),
		fmt.Sprintf("Eyebrow ID：%d", getID("eyebrowId")), "Pupil IDs: " + editorListText(pupils, "未解析"),
		fmt.Sprintf("Eyeline：%d / %d", getID("eyelineUpId"), getID("eyelineDownId")), fmt.Sprintf("Skin ID：%d", getID("skinId")),
		fmt.Sprintf("Detail ID / power：%d / %.4f", getID("detailId"), power), fmt.Sprintf("Mole ID：%d", getID("moleId")),
		fmt.Sprintf("Base makeup：eyeshadow=%d, cheek=%d, lip=%d", shadow, cheek, lip), "", fmt.Sprintf("shapeValueFace 数量：%d", len(values)), ""}
	if len(values) == 0 {
		lines = append(lines, "未解析到 shapeValueFace。")
	}
	for i := 0; i < len(values); i += 4 {
		var line []string
		for index := i; index < min(i+4, len(values)); index++ {
			line = append(line, fmt.Sprintf("%02d: %.4f", index, values[index]))
		}
		lines = append(lines, strings.Join(line, "    "))
	}
	hints := editorFaceHints(getID, pupils)
	if len(hints) > 0 {
		lines = append(append(lines, "", "脸部贴图线索："), hints...)
	}
	return strings.Join(lines, "\n")
}
func editorFaceHints(getID func(string) int, pupils []int) []string {
	type hint struct {
		prefix string
		digits int
	}
	var out []string
	add := func(label string, ids []int, names ...hint) {
		var values []string
		for _, id := range ids {
			if id <= 0 {
				continue
			}
			for _, name := range names {
				value := fmt.Sprintf("%s_%0*d", name.prefix, name.digits, id)
				for _, variant := range []string{value, value + ".png", value + ".tex"} {
					if !slices.Contains(values, variant) {
						values = append(values, variant)
					}
				}
			}
		}
		if len(values) > 0 {
			out = append(out, "- "+label+": "+strings.Join(values[:min(12, len(values))], ", "))
		}
	}
	add("eyebrow", []int{getID("eyebrowId")}, hint{"cw_t_mayuge", 3}, hint{"thumb_mayuge", 3}, hint{"cm_t_mayu", 2})
	add("eye", pupils, hint{"cw_t_hitomi", 3}, hint{"thumb_hitomi", 3}, hint{"cm_t_hitomi", 2}, hint{"cw_t_hitomigrad", 3}, hint{"thumb_hitomigrad", 3}, hint{"cm_t_hitomigrad", 2})
	add("eye_highlight_up", []int{getID("hlUpId")}, hint{"cw_t_hitomi_hi_u", 3}, hint{"thumb_hitomi_hi_u", 3})
	add("eye_highlight_down", []int{getID("hlDownId")}, hint{"cw_t_hitomi_hi_d", 3}, hint{"thumb_hitomi_hi_d", 3})
	add("eyeline_up", []int{getID("eyelineUpId")}, hint{"cw_t_eyeline_up", 3}, hint{"thumb_eyeline_up", 3}, hint{"cm_t_eyeline_up", 2})
	add("eyeline_down", []int{getID("eyelineDownId")}, hint{"cw_t_eyeline_down", 3}, hint{"thumb_eyeline_down", 3}, hint{"cm_t_eyeline_low", 2})
	return out
}
func (c *editorCard) details() (string, string) {
	d := c.detailValues()
	profile := "Koikatsu / Koikatu"
	if c.game == "kks" {
		profile = "Koikatsu Sunshine"
	}
	lines := []string{"卡片详情", "路径：" + c.path, "游戏倾向：" + profile, "Header：" + c.header, "版本：" + c.version,
		fmt.Sprintf("ProductNo：%d", c.product), "", "Custom", fmt.Sprintf("- Custom chunks：%d", d.Chunks),
		fmt.Sprintf("- Head ID：%d", d.Head), "- Hair IDs: " + editorListText(d.Hair, "未解析"), "", "Coordinate",
		fmt.Sprintf("- 坐标套数：%d", len(d.Coordinates))}
	for index, row := range d.Coordinates {
		lines = append(lines, fmt.Sprintf("  [%d] clothes=%s", index, editorListText(row.Clothes, "无")),
			"      sub="+editorListText(row.Sub, "无"), "      accessories="+editorListText(row.Accessories, "无"))
	}
	if len(d.Warnings) > 0 {
		lines = append(lines, "", "提示")
		for _, row := range d.Warnings {
			lines = append(lines, "- "+row)
		}
	}
	return strings.Join(lines, "\n"), editorFaceText(d.Face)
}
