package desktop

import (
	"crypto/sha1"
	"encoding/hex"
	"encoding/xml"
	"fmt"
	"io"
	"strconv"
	"strings"
)

const parentDataID = "aaaaaaaaaaaa_data"
const previewSlotLimit = 512

type modelRigNode struct {
	Name   string
	Parent int
}
type modelCompatibility struct {
	BodyMasks        map[int]string         `json:"bodyMasks,omitempty"`
	Garments         map[string]outfitLayer `json:"garments,omitempty"`
	Coverage         map[string]string      `json:"coverage,omitempty"`
	FullBraMask      bool                   `json:"fullBraMask,omitempty"`
	RecoveredMasks   []string               `json:"recoveredMasks,omitempty"`
	HairShadows      bool                   `json:"hairShadows,omitempty"`
	Fit              *modelFit              `json:"fit,omitempty"`
	Extra            int                    `json:"extra,omitempty"`
	ParentCount      int                    `json:"parentCount,omitempty"`
	Parents          map[int]string         `json:"parents,omitempty"`
	Dynamics         []modelDynamicEdit     `json:"dynamics,omitempty"`
	AccessoryPhysics []modelAccessoryEdit   `json:"accessoryPhysics,omitempty"`
	BoneRoots        []modelBoneRoot        `json:"boneRoots,omitempty"`
	IK               modelFields            `json:"ik,omitempty"`
	Shape            modelFields            `json:"shape,omitempty"`
	parentHashes     map[int]string
}

func previewPlugin(c *editorCard, id string) *editorMP {
	ex := c.block("KKEx")
	if ex == nil || ex.data == nil {
		return nil
	}
	for _, pair := range ex.data.pairs {
		if strings.EqualFold(id, pair.key.key()) {
			_, data := editorPluginData(pair.value)
			return data
		}
	}
	return nil
}
func unpackPreviewField(v *editorMP) *editorMP {
	if v == nil || len(v.raw) > 4<<20 || len(v.binary()) > 4<<20 {
		return nil
	}
	return editorUnwrap(v)
}

// Clothing Unlocker stores a coordinate-indexed MessagePack map on a card.
// Trying on an external outfit replaces that selection, even if it has no flag.
func previewClothingUnlocked(card *editorCard, outfit int, external *modelCoordinate) bool {
	const plugin = "com.deathweasel.bepinex.clothingunlocker"
	var flag *editorMP
	if external != nil {
		if external.card == nil {
			return false
		}
		flag = previewPlugin(external.card, plugin).at("ClothingUnlockedCoordinate")
	} else if card != nil && outfit >= 0 {
		table := unpackPreviewField(previewPlugin(card, plugin).at("ClothingUnlocked"))
		flag = table.at(strconv.Itoa(outfit))
	}
	return flag != nil && flag.value == true
}

func previewRecordDetail(c *editorCard, id string) string {
	switch strings.ToLower(id) {
	case "marco.authordata":
		authors := unpackPreviewField(previewPlugin(c, id).at("Authors"))
		var names []string
		if authors != nil {
			for _, v := range authors.items {
				name := editorSafeText(v.text())
				if name != "" {
					names = append(names, name)
				}
				if len(names) >= 8 {
					break
				}
			}
		}
		if len(names) == 0 {
			return "未填写作者"
		}
		return "作者 · " + strings.Join(names, "、")
	case "marco.skineffects":
		f := previewPlugin(c, id)
		n := 0
		if f != nil {
			for _, p := range f.pairs {
				if on, ok := p.value.value.(bool); ok && on {
					n++
				}
			}
		}
		if n == 0 {
			return "场景效果均未启用"
		}
		return fmt.Sprintf("已读取 %d 个场景开关 · 静态预览不触发", n)
	case "com.bepis.sideloader.universalautoresolver":
		f := previewPlugin(c, id).at("info")
		if f == nil || len(f.items) == 0 {
			return "无资源映射条目"
		}
		return fmt.Sprintf("资源映射 · %d 条记录", len(f.items))
	case "kk_pregnancyplus", "kks_pregnancyplus":
		f := previewPlugin(c, id)
		version := editorSafeText(f.at("pluginVersion").text())
		title := "PregnancyPlus"
		if version != "" {
			title += " " + version
		}
		if enabled := f.at("GameplayEnabled"); enabled != nil && !enabled.truth() {
			return title + " · 卡内已关闭形变"
		}
		if len(f.at("meshBlendShape").binary()) > 0 {
			return title + " · 自定义形变未复现"
		}
		if n, _ := modelNumber(f.at("inflationSize")); n > 0 {
			if f.at("GameplayEnabled") == nil {
				return title + " · 仅保存体型参数，可手动预览"
			}
			return title + " · 参数形变近似"
		}
		return title + " · 无启用的形变"
	case "moreaccessories":
		return "扩展饰品 · 按衣装读取"
	case parentDataID:
		return "自定义饰品挂点"
	case "org.njaecha.plugins.dbde":
		return "动态骨骼分布"
	case "orange.spork.advikplugin":
		return "AdvIK · 呼吸和肩部修正"
	}
	return ""
}

func previewClothesAccessory(n int) bool {
	// ClothesToAccessory also supports the two multipart uniform families.
	return n >= 105 && n <= 112 || n >= 200 && n <= 202 || n >= 210 && n <= 212
}

func previewAccessoryType(n int) bool {
	return n >= 121 && n <= 130 || n >= 101 && n <= 104 || previewClothesAccessory(n)
}

type extraSlot struct {
	index, kind, id int
	fields          modelFields
}

// Some cards repeat the extended slots both in Coordinate and in XML.
// The native slot takes precedence. Empty XML rows still consume an index.
func moreAccessoryParts(c *editorCard, outfit int) []extraSlot {
	data := previewPlugin(c, "moreAccessories")
	text := data.at("additionalAccessories").text()
	if text == "" || len(text) > 4<<20 {
		return nil
	}
	reader := xml.NewDecoder(strings.NewReader(text))
	var result []extraSlot
	depth, index := 0, 20
	selected := outfit < 0
	for {
		tok, err := reader.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil
		}
		switch el := tok.(type) {
		case xml.StartElement:
			depth++
			if depth > 4 || depth == 1 && el.Name.Local != "additionalAccessories" {
				return nil
			}
			if el.Name.Local != "accessorySet" && el.Name.Local != "accessory" {
				continue
			}
			a := map[string]string{}
			for _, attr := range el.Attr {
				a[attr.Name.Local] = attr.Value
			}
			kind, err := strconv.Atoi(a["type"])
			if el.Name.Local == "accessorySet" {
				selected = outfit < 0 || err == nil && kind == outfit
				index = 20
				continue
			}
			if !selected || index >= previewSlotLimit {
				continue
			}
			slot := index
			index++
			id, badID := strconv.Atoi(a["id"])
			if err != nil || !previewAccessoryType(kind) || badID != nil || id < 0 || id > 1<<31-1 || len(result) >= previewSlotLimit {
				continue
			}
			number := func(key string, def float64) float64 {
				if n, ok := modelNumber(mpEditorValue(a[key])); ok {
					return n
				}
				return def
			}
			var moves, colors [][]float64
			for i := 0; i < 6; i++ {
				key := fmt.Sprintf("addMove%d%d", i/3, i%3)
				def := 0.
				if i%3 == 2 {
					def = 1
				}
				moves = append(moves, []float64{number(key+"x", def), number(key+"y", def), number(key+"z", def)})
			}
			for i := 0; i < 4; i++ {
				key := "color" + strconv.Itoa(i)
				colors = append(colors, []float64{number(key+"r", 1), number(key+"g", 1), number(key+"b", 1), number(key+"a", 1)})
			}
			noShake, _ := strconv.ParseBool(a["noShake"])
			result = append(result, extraSlot{slot, kind, id, modelFields{"type": kind, "id": id, "color": colors, "addMove": []any{2, 3, moves}, "parentKey": editorSafeText(a["parentKey"]), "hideCategory": int(number("hideCategory", 0)), "noShake": noShake}})
		case xml.EndElement:
			if el.Name.Local == "accessorySet" {
				selected = false
			}
			depth--
		}
	}
	return result
}

func readModelCompatibility(card *editorCard, outfit int, external *modelCoordinate, ch modelFields) modelCompatibility {
	var out modelCompatibility
	source, coord := card, outfit
	if external != nil {
		source, coord = external.card, -1
	}
	for _, piece := range ch["pieces"].([]modelFields) {
		if piece["role"] == "accessory" && piece["index"].(int) >= 20 {
			out.Extra++
		}
	}
	data := previewPlugin(source, parentDataID)
	parents := unpackPreviewField(data.at("accParentsCoord"))
	if coord >= 0 {
		parents = unpackPreviewField(data.at("accParents")).at(strconv.Itoa(coord))
	}
	if parents != nil {
		out.parentHashes = map[int]string{}
		for _, p := range parents.pairs {
			slot, err := strconv.Atoi(p.key.key())
			target := p.value.text()
			if err == nil && slot >= 0 && slot < previewSlotLimit && len(target) > 0 && len(target) < 512 {
				out.parentHashes[slot] = target
			}
		}
		out.ParentCount = len(out.parentHashes)
	}
	out.Dynamics = readDynamicEdits(source, coord)
	out.AccessoryPhysics = readAccessoryPhysics(source, coord)
	if external != nil && len(external.slots) > 0 {
		for _, slot := range external.slots {
			if slot >= 20 {
				out.Extra++
			}
		}
		for _, e := range readDynamicEdits(card, outfit) {
			if dest, ok := external.slots[e.Slot]; ok {
				e.Slot = dest
				out.Dynamics = append(out.Dynamics, e)
			}
		}
		for _, e := range readAccessoryPhysics(card, outfit) {
			if dest, ok := external.slots[e.Slot]; ok {
				e.Slot = dest
				out.AccessoryPhysics = append(out.AccessoryPhysics, e)
			}
		}
		parents := unpackPreviewField(previewPlugin(card, parentDataID).at("accParents")).at(strconv.Itoa(outfit))
		for src, dest := range external.slots {
			key := parents.at(strconv.Itoa(src)).text()
			if len(key) == 0 || len(key) >= 512 {
				continue
			}
			if out.parentHashes == nil {
				out.parentHashes = map[int]string{}
			}
			out.parentHashes[dest] = key
		}
		out.ParentCount = len(out.parentHashes)
	}
	if f := previewPlugin(card, "orange.spork.advikplugin"); f != nil {
		out.IK = modelFields{}
		for _, k := range strings.Fields("BreathingEnabled ShoulderRotatorEnabled IndependentShoulders ReverseShoulderL ReverseShoulderR EnableSpineFKHints EnableShoulderFKHints EnableToeFKHints EnableHeelzHoverAll EnableHeelzHoverLeftFoot EnableHeelzHoverRightFoot") {
			if v := f.at(k); v != nil {
				out.IK[k] = v.truth()
			}
		}
		for _, k := range strings.Fields("BreathingBPM BreathingIntakePause BreathingHoldPause BreathingInhalePercentage BreathingShoulderDampeningFactor NeckMotionDampeningFactor MagnitudeFactor ShoulderWeight ShoulderRightWeight ShoulderOffset ShoulderRightOffset SpineStiffness") {
			if n, ok := modelNumber(f.at(k)); ok {
				out.IK[k] = n
			}
		}
		for _, k := range strings.Fields("BreathingMagnitude BreathingUpperChestScaling BreathingLowerChestScaling BreathingAbdomenScaling") {
			for _, axis := range []string{".x", ".y", ".z"} {
				if n, ok := modelNumber(f.at(k + axis)); ok {
					out.IK[k+axis] = n
				}
			}
		}
	}
	shape := previewPlugin(card, "KK_PregnancyPlus")
	if shape == nil {
		shape = previewPlugin(card, "KKS_PregnancyPlus")
	}
	// A saved slider value alone does not establish that the maker applied it.
	// Keep unflagged presets available for manual preview. Explicitly disabled
	// profiles retain their old behaviour and never enter the preview.
	enabled := shape.at("GameplayEnabled")
	if size, ok := modelNumber(shape.at("inflationSize")); ok && size > 0 && (enabled == nil || enabled.truth()) {
		out.Shape = modelFields{"size": size, "enabled": enabled != nil}
		for _, k := range strings.Fields("MoveY MoveZ StretchX StretchY ShiftY ShiftZ TaperY TaperZ Multiplier ClothOffset Roundness Drop") {
			if n, ok := modelNumber(shape.at("inflation" + k)); ok {
				out.Shape[k] = n
			}
		}
	}
	return out
}

// The parent plugin keys a transform by the concatenated names from the
// leaf up to the character root, using SHA-1 as a format identifier.
func (out *modelCompatibility) resolveParents(nodes []modelRigNode) {
	if len(out.parentHashes) == 0 {
		return
	}
	targets := map[string]string{}
	add := func(key, name string) {
		if prev, ok := targets[key]; ok && prev != name {
			targets[key] = ""
		} else if !ok {
			targets[key] = name
		}
	}
	for i, node := range nodes {
		if node.Name == "" {
			continue
		}
		add(node.Name, node.Name)
		h := sha1.New()
		for j, depth := i, 0; j >= 0 && j < len(nodes) && depth < 96; depth++ {
			_, _ = h.Write([]byte(nodes[j].Name))
			if nodes[j].Parent < 0 || j > 0 && nodes[j].Parent == 0 {
				add(hex.EncodeToString(h.Sum(nil)), node.Name)
			}
			if nodes[j].Parent >= j {
				break
			}
			j = nodes[j].Parent
		}
	}
	out.Parents = map[int]string{}
	for slot, key := range out.parentHashes {
		if name := targets[key]; name != "" {
			out.Parents[slot] = name
		}
	}
}
