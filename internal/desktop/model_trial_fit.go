package desktop

import (
	"bytes"
	"encoding/binary"
	"errors"
	"strconv"

	"github.com/pierrec/lz4/v4"
)

// The preview reads fit and bone overrides directly from the coordinate.
// A saved character needs its own outfit-scoped representation.
func trialPluginFields(c *editorCard, key string, version int) *editorMP {
	ex := c.block("KKEx")
	if ex == nil {
		c.add("KKEx", "3", mpEditorMap())
		ex = c.block("KKEx")
	}
	fields := previewPlugin(c, key)
	if fields == nil {
		fields = mpEditorMap()
		ex.data.set(key, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(version), fields}})
	}
	ex.changed = true
	return fields
}

func saveTrialFit(c *editorCard, outfit int, trial *modelCoordinate) error {
	src, dst := previewPlugin(trial.card, pushupID), previewPlugin(c, pushupID)
	if src == nil && dst == nil {
		return nil
	}
	for _, layer := range []string{"Top", "Bra"} {
		key := "Pushup_" + layer + "Data"
		sets, err := garmentTable(dst, key, 'm')
		if err != nil {
			return err
		}
		index := strconv.Itoa(outfit)
		row := unpackPreviewField(src.at("PushupCoordinate_" + layer + "Data"))
		if row == nil && sets.at(index) == nil {
			continue
		}
		sets.remove(index)
		if row != nil && row.kind == 'm' {
			// As in fitRecord for a standalone coordinate, do not import the
			// donor's absolute body proportions into the destination character.
			row.set("UseAdvanced", mpEditorValue(false))
			sets.pairs = append(sets.pairs, editorMPPair{mpEditorValue(outfit), row})
		}
		dst = trialPluginFields(c, pushupID, 0)
		if dst.kind != 'm' {
			return errGarmentMaterial
		}
		putGarmentTable(dst, key, sets)
	}
	return nil
}

func saveTrialBones(c *editorCard, outfit, count int, trial *modelCoordinate) error {
	const key = "KKABMPlugin.ABMData"
	if count < 1 || count > 128 {
		return nil
	}
	src := previewPlugin(trial.card, key)
	dst := previewPlugin(c, key)
	if src == nil && dst == nil {
		return nil
	}
	// Keep legacy plugin blobs intact. v2 characters store one list of
	// modifiers, with one global value or one value per outfit.
	root := &editorMP{kind: 'a'}
	if dst != nil {
		version, _ := editorPluginData(c.block("KKEx").data.at(key))
		if editorVersion(version) != "2" {
			return nil
		}
		var err error
		root, err = modelBoneData(dst.at("boneData"))
		if err != nil {
			return nil
		}
	}
	wanted, err := modelWearingBones(c, outfit, trial)
	if err != nil {
		return nil
	}
	type target struct {
		name     string
		location int
	}
	type modifier struct {
		key   target
		value *editorMP
	}
	array := func(items ...*editorMP) *editorMP { return &editorMP{kind: 'a', items: items} }
	vector := func(v any) *editorMP { return materialVector(v.([]float64)) }
	neutral := array(materialVector([]float64{1, 1, 1}), mpEditorValue(float32(1)), materialVector([]float64{0, 0, 0}), materialVector([]float64{0, 0, 0}))
	var ordered []modifier
	desired := map[target]*editorMP{}
	for _, item := range wanted {
		k := target{item["bone"].(string), item["location"].(int)}
		value := array(vector(item["scale"]), mpEditorValue(float32(item["length"].(float64))), vector(item["position"]), vector(item["rotation"]))
		desired[k] = value
		ordered = append(ordered, modifier{k, value})
	}
	replace := func(sets, value *editorMP) {
		if len(sets.items) == 1 {
			prior := sets.items[0]
			sets.items = make([]*editorMP, count)
			for i := range sets.items {
				sets.items[i] = prior
			}
		}
		for len(sets.items) <= outfit {
			sets.items = append(sets.items, neutral)
		}
		sets.items[outfit] = value
	}
	for _, row := range root.items {
		if len(row.items) < 2 || row.items[1].kind != 'a' {
			continue
		}
		k := target{row.items[0].key(), 1}
		if len(row.items) > 2 {
			if location, ok := row.items[2].integer(); ok && location >= 10 {
				k.location = location
			}
		}
		sets := row.items[1]
		value := desired[k]
		if value == nil {
			value = neutral
		}
		delete(desired, k)
		if len(sets.items) == 1 && bytes.Equal(sets.items[0].append(nil), value.append(nil)) {
			continue
		}
		replace(sets, value)
	}
	for _, entry := range ordered {
		if desired[entry.key] == nil {
			continue
		}
		delete(desired, entry.key)
		sets := array(neutral)
		replace(sets, entry.value)
		row := array(mpEditorValue(entry.key.name), sets)
		if entry.key.location >= 10 {
			row.items = append(row.items, mpEditorValue(entry.key.location))
		}
		root.items = append(root.items, row)
	}
	if len(root.items) == 0 {
		return nil
	}
	raw := root.append(nil)
	if len(raw) > 4<<20 || len(root.items) > 4096 {
		return errors.New("试穿后的 ABMX 数据超出上限")
	}
	block := make([]byte, lz4.CompressBlockBound(len(raw)))
	n, err := lz4.CompressBlock(raw, block, nil)
	if err != nil {
		return err
	}
	if n > 0 {
		header := binary.BigEndian.AppendUint32([]byte{0xc9}, uint32(n+5))
		header = binary.BigEndian.AppendUint32(append(header, 99, 0xd2), uint32(len(raw)))
		raw = append(header, block[:n]...)
	}
	trialPluginFields(c, key, 2).set("boneData", mpEditorValue(raw))
	return nil
}
