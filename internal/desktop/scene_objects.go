package desktop

import (
	"context"
	"fmt"
	"io"
	"strconv"
	"strings"
)

// Read only the relevant KKEx blocks. An unrelated large plugin (such as a
// Timeline XML string) can exceed the general MessagePack decoder's limits.
func scenePluginFields(payload *io.SectionReader, span *[2]int64) map[string]any {
	if span == nil {
		return nil
	}
	raw, err := readModCardRange(payload, span[0], span[1])
	if err != nil {
		return nil
	}
	value, _ := mpDecode(raw)
	wrapper, _ := value.([]any)
	if len(wrapper) < 2 {
		return nil
	}
	fields, _ := wrapper[1].(map[string]any)
	return fields
}

func readSceneObjectLabels(ctx context.Context, payload *io.SectionReader, objects []sceneObject, index shareKKExIndex) {
	if index.nodeNames == nil && index.resolver == nil {
		return
	}
	nodeData := scenePluginFields(payload, index.nodeNames)
	rawNames, _ := nodeData["names"].([]byte)
	decoded, _ := mpDecode(rawNames)
	names, _ := decoded.(map[string]any)
	items := make(map[int]*sceneObject)
	for i := range objects {
		node := &objects[i]
		key := int(node.DictionaryKey)
		name, _ := names[strconv.Itoa(key)].(string)
		node.displayName = strings.TrimSpace(name)
		if node.ObjectType == 1 {
			items[key] = node
		}
	}
	resolver := scenePluginFields(payload, index.resolver)
	entries, _ := resolver["itemInfo"].([]any)
	for _, entry := range entries {
		if ctx.Err() != nil {
			return
		}
		raw, _ := entry.([]byte)
		value, _ := mpDecode(raw)
		record, _ := value.(map[string]any)
		key, ok := mpInt(record["SceneDicKey"])
		node := items[key]
		if !ok || node == nil {
			continue
		}
		node.modGUID, _ = record["ModID"].(string)
		node.modName, _ = record["Name"].(string)
	}
}

type sceneTreeDecoder struct {
	sceneDecoder
	objects    []sceneObject
	characters map[int64]sceneEmbeddedCharacter
}

func readFullSceneTree(ctx context.Context, payload *io.SectionReader, chars []sceneEmbeddedCharacter) (out []sceneObject, end int64, reason string) {
	r := sceneTreeDecoder{
		sceneDecoder: sceneDecoder{shareSceneCursor: newShareSceneCursor(ctx, payload)},
		objects:      []sceneObject{}, characters: map[int64]sceneEmbeddedCharacter{},
	}
	for _, card := range chars {
		r.characters[card.Offset] = card
	}
	committed := 0
	defer func() {
		out, end = r.objects[:committed], r.pos
		if reason != "" {
			reason = fmt.Sprintf("%s (pos=%d)", reason, end)
		}
	}()
	defer sceneDecodeFailure(&reason)
	r.code = shareSceneVersionCode(r.takeText(64))
	if r.code < 0 {
		r.fail("不像场景版本号")
	}
	for n := r.countEntries("顶层对象", 50000); n > 0; n-- {
		key := strconv.Itoa(int(r.integer()))
		r.object(r.integer(), 0, sceneObjectLocation{key, key})
		committed = len(r.objects)
	}
	return
}

func (r *sceneTreeDecoder) childrenAt(depth int, path string) int {
	count := r.countEntries("子对象", 50000)
	for i := range count {
		kind := r.integer()
		key := strconv.Itoa(i)
		r.object(kind, depth+1, sceneObjectLocation{key, fmt.Sprintf("%s/%d:%d", path, i, kind)})
	}
	return count
}

func (r *sceneTreeDecoder) object(kind int32, depth int, loc sceneObjectLocation) {
	if depth > 128 || len(r.objects) >= 200000 {
		r.fail("场景对象超过解析上限")
	}
	node := sceneObject{
		Path: loc.path, Key: loc.key, Depth: depth, ObjectType: kind, TypeLabel: sceneObjectLabel(kind),
		Sex: -1, ItemGroup: -1, ItemCategory: -1, ItemNumber: -1, Light: -1, Text: -1,
	}
	node.DictionaryKey = r.integer()
	node.Position, node.Rotation, node.Scale = r.vector(), r.vector(), r.vector()
	node.TreeState, node.Visible = r.integer(), r.flag("visible")
	node.Fields = map[string]any{"base": map[string]any{
		"dicKey": node.DictionaryKey, "position": sceneXYZ(node.Position), "rotation": sceneXYZ(node.Rotation),
		"scale": sceneXYZ(node.Scale), "treeState": node.TreeState, "visible": node.Visible,
	}}
	index := len(r.objects)
	r.objects = append(r.objects, sceneObject{})
	switch kind {
	case 0:
		r.character(&node)
	case 1:
		r.item(&node)
	case 2:
		node.Light = r.integer()
		node.Fields["light"] = map[string]any{
			"no": node.Light, "color": map[string]float64{"r": r.number("light color r"), "g": r.number("light color g"), "b": r.number("light color b"), "a": r.number("light color a")},
			"intensity": r.number("light intensity"), "range": r.number("light range"), "spotAngle": r.number("light spotAngle"),
			"shadow": r.flag("light shadow"), "enable": r.flag("light enable"), "drawTarget": r.flag("light drawTarget"),
		}
	case 3:
		node.Name = r.takeText(1 << 20)
		node.ChildCount = r.childrenAt(depth, loc.path)
		node.Fields["folder"] = map[string]any{"name": node.Name, "child_count": node.ChildCount}
	case 4:
		r.route(&node)
	case 5:
		node.Name, node.CameraActive = r.takeText(1<<20), r.flag("camera active")
		node.Fields["camera"] = map[string]any{"name": node.Name, "active": node.CameraActive}
	case 7:
		node.Text = r.integer()
		node.Fields["text"] = map[string]any{"id": node.Text, "color": r.color(), "outlineColor": r.color(),
			"outlineSize": r.number("outline size"), "textInfos": sceneMessagePack(r.bytesWithLength("text msgpack", false, 128<<20))}
	default:
		r.fail(fmt.Sprintf("未知对象类型：%d", kind))
	}
	r.objects[index] = node
}

func (r *sceneTreeDecoder) character(node *sceneObject) {
	node.Sex = r.integer()
	card, ok := r.characters[r.pos]
	if !ok {
		layout, err := readModCharacterLayout(r.payload, r.pos, true)
		if err != nil {
			r.fail(fmt.Sprintf("角色卡数据解析失败：offset=%d", r.pos))
		}
		card = readSceneCharacter(r.payload, layout, 0)
	}
	card.Index = 0
	node.Name, node.CharacterName = card.name(), card.name()
	fields := map[string]any{"sex": node.Sex, "embedded_card": map[string]any{
		"offset": card.Offset, "end_offset": card.EndOffset, "product_no": card.Product, "header": card.Header,
		"version": card.Version, "face_image_size": card.FaceImageSize, "block_names": card.BlockNames,
		"lastname": card.LastName, "firstname": card.FirstName, "nickname": card.Nickname, "required_mod_guids": card.Mods,
	}}
	node.Fields["character"] = fields
	r.jump(card.EndOffset)
	for _, scope := range []struct{ label, field string }{{"骨骼", "bones"}, {"IK", "ik_targets"}} {
		values := map[string]any{}
		for n := r.countEntries(scope.label, 200000); n > 0; n-- {
			// V2 evaluates the right-hand side before the subscript in
			// bones[str(stream.i32(...))] = _read_bone_info(stream).
			bone := r.bone()
			key := strconv.Itoa(int(r.integer()))
			values[key] = bone
		}
		fields[scope.field] = values
	}
	groups := map[string]int{}
	for n := r.countEntries("角色子对象组", 50000); n > 0; n-- {
		key := strconv.Itoa(int(r.integer()))
		count := r.childrenAt(node.Depth, node.Path+"/char:"+key)
		node.ChildCount += count
		groups[key] = count
	}
	fields["child_groups"] = groups
	fields["kinematic_mode"] = r.integer()
	animation := r.animationIndex()
	fields["anime_info"] = animation
	node.Animation = &[3]int32{animation["group"], animation["category"], animation["no"]}
	fields["hand_patterns"] = [2]int32{r.integer(), r.integer()}
	fields["nipple"] = r.number("nipple")
	var siru [5]byte
	r.take(siru[:], "siru")
	fields["siru"] = [5]int{int(siru[0]), int(siru[1]), int(siru[2]), int(siru[3]), int(siru[4])}
	fields["mouth_open"] = r.number("mouth open")
	fields["lip_sync"] = r.flag("lip sync")
	fields["lookAtTarget"] = r.bone()
	fields["enable_ik"] = r.flag("enable ik")
	fields["active_ik"] = r.flags(5, "active ik")
	fields["enable_fk"] = r.flag("enable fk")
	fields["active_fk"] = r.flags(7, "active fk")
	expressions := 4
	if r.code >= 900 {
		expressions = 8
	}
	fields["expression"] = r.flags(expressions, "expression")
	fields["anime_speed"] = r.number("anime speed")
	fields["anime_pattern"] = r.number("anime pattern")
	fields["anime_option_visible"] = r.flag("anime option visible")
	fields["is_anime_force_loop"] = r.flag("anime force loop")
	count := r.countEntries("语音条目", 200000)
	voices := make([]map[string]int32, 0, min(1024, count))
	for range count {
		voices = append(voices, r.animationIndex())
	}
	fields["voiceCtrl"] = map[string]any{"list": voices, "repeat": r.integer()}
	fields["visible_son"] = r.flag("visible son")
	fields["son_length"] = r.number("son length")
	fields["visible_simple"] = r.flag("visible simple")
	fields["simple_color"] = r.shortColor()
	fields["anime_option_param"] = [2]float64{r.number("anime option param 0"), r.number("anime option param 1")}
	fields["neck_byte_data"] = sceneByteSummary(r.bytesWithLength("neck byte data", false, 128<<20))
	fields["eyes_byte_data"] = sceneByteSummary(r.bytesWithLength("eyes byte data", false, 128<<20))
	fields["anime_normalized_time"] = r.number("anime normalized time")
	fields["dic_access_group"] = r.intMap("access group")
	fields["dic_access_no"] = r.intMap("access no")
}

func (r *sceneTreeDecoder) item(node *sceneObject) {
	node.ItemGroup, node.ItemCategory, node.ItemNumber = r.integer(), r.integer(), r.integer()
	fields := map[string]any{"group": node.ItemGroup, "category": node.ItemCategory, "no": node.ItemNumber, "anime_pattern": 0}
	node.Fields["item"] = fields
	if r.code >= 1010100 {
		fields["anime_pattern"] = r.integer()
	}
	fields["anime_speed"] = r.number("item anime speed")
	white := map[string]float64{"r": 1, "g": 1, "b": 1, "a": 1}
	colors := make([]any, 8)
	for i := range colors {
		if i == 7 && r.code < 300 {
			colors[i] = white
		} else {
			colors[i] = r.color()
		}
	}
	fields["colors"] = colors
	fields["patterns"] = [3]map[string]any{r.patternInfo(), r.patternInfo(), r.patternInfo()}
	fields["alpha"] = r.number("item alpha")
	if r.code >= 400 {
		fields["line_color"], fields["line_width"] = r.color(), r.number("item line width")
	} else {
		fields["line_color"] = map[string]float64{"r": 128.0 / 255, "g": 128.0 / 255, "b": 128.0 / 255, "a": 1}
		fields["line_width"] = 1.0
	}
	if r.code >= 700 {
		fields["emission_color"], fields["emission_power"], fields["light_cancel"] = r.color(), r.number("item emission power"), r.number("item light cancel")
	} else {
		fields["emission_color"], fields["emission_power"], fields["light_cancel"] = white, 0.0, 0.0
	}
	if r.code >= 600 {
		fields["panel"] = r.patternInfo()
	} else {
		fields["panel"] = map[string]any{"key": 0, "file_path": "", "clamp": true, "uv": map[string]int{"x": 0, "y": 0, "z": 1, "w": 1}, "rot": 0}
	}
	fields["enable_fk"] = r.flag("item enable fk")
	bones := map[string]any{}
	for n := r.countEntries("物件骨骼", 200000); n > 0; n-- {
		key := r.takeText(1 << 20)
		bones[key] = r.bone()
	}
	fields["bones"] = bones
	fields["enable_dynamic_bone"] = r.code < 1000100 || r.flag("item enable dynamic bone")
	fields["anime_normalized_time"] = r.number("item anime normalized time")
	node.ChildCount = r.childrenAt(node.Depth, node.Path)
	fields["child_count"] = node.ChildCount
}

func (r *sceneTreeDecoder) route(node *sceneObject) {
	node.Name = r.takeText(1 << 20)
	node.ChildCount = r.childrenAt(node.Depth, node.Path)
	fields := map[string]any{"name": node.Name, "child_count": node.ChildCount}
	node.Fields["route"] = fields
	points := []map[string]any{}
	for n := r.countEntries("路径点", 200000); n > 0; n-- {
		point := map[string]any{"dicKey": r.integer(), "changeAmount": r.transform(), "speed": r.number("route point speed"), "easeType": r.integer()}
		if r.code == 1000300 {
			point["legacy_unused"] = r.flag("route point unused")
		}
		if r.code >= 1000401 {
			point["connection"] = r.integer()
			point["aidInfo"] = map[string]any{"dicKey": r.integer(), "changeAmount": r.transform(), "isInit": r.flag("route aid init")}
		}
		if r.code >= 1000402 {
			point["link"] = r.flag("route link")
		}
		points = append(points, point)
	}
	fields["route_points"] = points
	if r.code >= 1000300 {
		fields["active"], fields["loop"], fields["visibleLine"] = r.flag("route active"), r.flag("route loop"), r.flag("route visibleLine")
	}
	if r.code >= 1000400 {
		fields["orient"] = r.integer()
	}
	if r.code >= 1000401 {
		fields["color"] = r.color()
	}
}
