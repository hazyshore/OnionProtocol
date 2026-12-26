package desktop

import (
	"encoding/binary"
	"errors"
	"sort"
	"strings"

	"github.com/pierrec/lz4/v4"
)

// MessagePack-CSharp LZ4Block (extension 99) stores the decoded byte count as
// an int32 before the raw LZ4 block. The limit is independent of the card size.
func modelBoneData(data *editorMP) (*editorMP, error) {
	return decodeBoneBlock(data, false)
}

func decodeBoneBlock(data *editorMP, dictionary bool) (*editorMP, error) {
	const limit = 4 << 20
	invalid := errors.New("ABMX 骨骼数据不完整或超出上限")
	if len(data.binary()) > limit {
		return nil, invalid
	}
	root := editorUnwrap(data)
	if root == nil {
		return nil, invalid
	}
	if ext, ok := root.value.(map[string]any); ok {
		raw, _ := ext["data"].([]byte)
		if ext["__ext__"] != int8(99) || len(raw) < 6 || raw[0] != 0xd2 {
			return nil, invalid
		}
		n := binary.BigEndian.Uint32(raw[1:5])
		if n == 0 || n > limit {
			return nil, invalid
		}
		decoded := make([]byte, n)
		if written, err := lz4.UncompressBlock(raw[5:], decoded); err != nil || written != len(decoded) {
			return nil, invalid
		}
		root, _ = decodeEditorMP(decoded)
	}
	if root == nil || (dictionary && root.kind != 'm') || (!dictionary && root.kind != 'a') || len(root.items)+len(root.pairs) > 4096 {
		return nil, invalid
	}
	return root, nil
}

// Resolve the attachment rig before the reader composes the accessory matrices.
// A single modifier applies to all outfits; otherwise select the matching row.
func modelBoneModifiers(card *editorCard, outfit int) ([]modelFields, error) {
	return readBoneModifiers(card, outfit, false, false)
}

func modelWearingBones(card *editorCard, outfit int, external *modelCoordinate) ([]modelFields, error) {
	if external == nil {
		return modelBoneModifiers(card, outfit)
	}
	// Coordinate loads clear the outgoing coordinate-specific entries.
	// Single global modifiers remain until the imported outfit replaces one.
	base, err := readBoneModifiers(card, outfit, true, false)
	if err != nil || external.card == nil {
		return base, err
	}
	// Keep accessory-local adjustments on the retained hair only. Do not
	// import global modifiers a second time or bring back the outgoing outfit.
	if len(external.slots) > 0 {
		local, e := modelBoneModifiers(card, outfit)
		if e != nil {
			return base, e
		}
		for _, row := range local {
			location, _ := row["location"].(int)
			if dest, ok := external.slots[location-10]; ok {
				row["location"] = dest + 10
				base = append(base, row)
			}
		}
	}
	overlay, err := readBoneModifiers(external.card, 0, false, true)
	if err != nil {
		return base, err
	}
	type target struct {
		location int
		bone     string
	}
	key := func(item modelFields) target {
		n, _ := item["location"].(int)
		return target{n, item["bone"].(string)}
	}
	positions := map[target]int{}
	for i, item := range base {
		positions[key(item)] = i
	}
	for _, item := range overlay {
		name := key(item)
		if i, ok := positions[name]; ok {
			base[i] = item
		} else {
			positions[name] = len(base)
			base = append(base, item)
		}
	}
	return base, nil
}

func readBoneModifiers(card *editorCard, outfit int, globalOnly, coordinate bool) ([]modelFields, error) {
	ex := card.block("KKEx")
	if ex == nil || ex.data == nil {
		return nil, nil
	}
	version, fields := editorPluginData(ex.data.at("KKABMPlugin.ABMData"))
	if fields == nil || fields.at("boneData") == nil {
		return nil, nil
	}
	v := editorVersion(version)
	data := fields.at("boneData")
	if !coordinate && v == "1" {
		return oldBoneModifiers(data.text(), outfit, globalOnly)
	}
	dictionary := coordinate && v == "2"
	if !dictionary && ((coordinate && v != "3") || (!coordinate && v != "2")) {
		return nil, errors.New("暂不支持此 ABMX 存档版本")
	}
	root, err := decodeBoneBlock(data, dictionary)
	if err != nil {
		return nil, err
	}
	var result []modelFields
	rows := root.items
	if dictionary {
		for _, pair := range root.pairs {
			set := &editorMP{kind: 'a', items: []*editorMP{pair.value}}
			rows = append(rows, &editorMP{kind: 'a', items: []*editorMP{pair.key, set}})
		}
	}
	for _, row := range rows {
		if len(row.items) < 2 {
			continue
		}
		name := strings.TrimSpace(row.items[0].key())
		// Zero or omitted location resolves against the main rig. Explicit
		// accessory locations use slot + 10, including extended slots.
		location := 1
		if len(row.items) >= 3 {
			n, valid := row.items[2].integer()
			if !valid || n < 0 || n > 1 && (n < 10 || n >= 10+previewSlotLimit) {
				continue
			}
			if n >= 10 {
				location = n
			}
		}
		if name == "" || len(name) > 256 || (globalOnly && location >= 10) {
			continue
		}
		sets := row.items[1].items
		i := outfit
		if globalOnly && len(sets) > 1 {
			continue
		}
		if len(sets) == 1 {
			i = 0
		}
		if i < 0 || i >= len(sets) || len(sets[i].items) < 4 {
			continue
		}
		values := sets[i].items
		scale := modelVector(values[0], 3)
		length, ok := modelNumber(values[1])
		position := modelVector(values[2], 3)
		rotation := modelVector(values[3], 3)
		if !ok || len(scale) != 3 || len(position) != 3 || len(rotation) != 3 {
			continue
		}
		result = append(result, modelFields{"bone": name, "location": location, "scale": scale, "length": length, "position": position, "rotation": rotation})
	}
	return result, nil
}

func oldBoneModifiers(text string, outfit int, globalOnly bool) ([]modelFields, error) {
	if len(text) > 4<<20 {
		return nil, errors.New("旧版 ABMX 数据超出上限")
	}
	records := strings.Fields(text)
	if len(records) > 4096*8 {
		return nil, errors.New("旧版 ABMX 记录过多")
	}
	type entry struct {
		label  string
		values []float64
	}
	groups := map[string][]entry{}
	var order []string
	for _, line := range records {
		fields := strings.SplitN(line, ",", 8)
		if len(fields) < 6 {
			continue
		}
		name := fields[1]
		if len(name) >= 3 && name[len(name)-3:len(name)-1] == "__" {
			name = name[:len(name)-3]
		}
		if name == "" || len(name) > 256 {
			continue
		}
		values := []float64{1, 1, 1, 1}
		valid := true
		for i := 3; i < min(len(fields), 7); i++ {
			n, ok := modelNumber(mpEditorValue(fields[i]))
			if !ok {
				valid = false
				break
			}
			values[i-3] = n
		}
		if !valid {
			continue
		}
		if len(groups[name]) == 0 {
			order = append(order, name)
		}
		groups[name] = append(groups[name], entry{fields[1], values})
	}
	if len(order) > 4096 {
		return nil, errors.New("旧版 ABMX 骨骼过多")
	}
	var out []modelFields
	for _, name := range order {
		group := groups[name]
		sort.SliceStable(group, func(i, j int) bool { return group[i].label < group[j].label })
		idx := len(group) - 1
		if len(group) >= 7 {
			if globalOnly || outfit < 0 || outfit >= 7 {
				continue
			}
			idx = len(group) - 7 + outfit
		}
		v := group[idx].values
		out = append(out, modelFields{"bone": name, "location": 1, "scale": v[:3], "length": v[3], "position": []float64{0, 0, 0}, "rotation": []float64{0, 0, 0}})
	}
	return out, nil
}
