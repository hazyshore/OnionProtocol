package desktop

import (
	"strconv"
	"strings"
)

// DBDE stores a MessagePack list of independently packed property values.
// Its parameter indices differ from the preview worker's particle order.
type modelDynamicEdit struct {
	Slot      int                 `json:"slot"`
	Path      string              `json:"path"`
	Active    *bool               `json:"active,omitempty"`
	Weight    *float64            `json:"weight,omitempty"`
	Values    map[int]float64     `json:"values,omitempty"`
	Curves    map[int][][]float64 `json:"curves,omitempty"`
	Gravity   []float64           `json:"gravity,omitempty"`
	Force     []float64           `json:"force,omitempty"`
	Axis      int                 `json:"axis,omitempty"`
	ClearAxis bool                `json:"clearAxis,omitempty"`
}

func readDynamicEdits(card *editorCard, coord int) []modelDynamicEdit {
	f := previewPlugin(card, "org.njaecha.plugins.dbde")
	suffix := ""
	if coord >= 0 {
		suffix = strconv.Itoa(coord)
	}
	var out []modelDynamicEdit
	for _, key := range []string{"AccessoryEdits", "NormalEdits"} {
		list := unpackPreviewField(f.at(key + suffix))
		if list == nil || len(list.items) > 2048 {
			continue
		}
		for _, pair := range list.items {
			if len(pair.items) != 2 {
				continue
			}
			name := pair.items[0]
			slot := -1
			if key == "AccessoryEdits" {
				if len(name.items) != 2 {
					continue
				}
				n, ok := name.items[0].integer()
				if !ok || n < 0 || n >= previewSlotLimit {
					continue
				}
				slot, name = n, name.items[1]
			}
			path := strings.TrimSpace(name.text())
			if path == "" || len(path) > 2048 {
				continue
			}
			edit := unpackPreviewField(pair.items[1])
			if edit == nil || len(edit.items) < 8 {
				continue
			}
			e := modelDynamicEdit{Slot: slot, Path: path, Values: map[int]float64{}, Curves: map[int][][]float64{}}
			part := func(i int) *editorMP { return unpackPreviewField(edit.items[i]) }
			if active := part(6); active != nil {
				if b, ok := active.value.(bool); ok {
					e.Active = &b
				}
			}
			if w, ok := modelNumber(part(7)); ok {
				e.Weight = &w
			}
			if axis, ok := part(5).integer(); ok && axis >= 0 && axis <= 3 {
				e.Axis = axis
				e.ClearAxis = axis == 0
			}
			e.Gravity = modelVector(part(2), 3)
			e.Force = modelVector(part(3), 3)
			curves, values := part(0), part(1)
			for i, index := range []int{0, 1, 3, 4, 2} {
				id := strconv.Itoa(i)
				if n, ok := modelNumber(values.at(id)); ok {
					e.Values[index] = n
				}
				curve := curves.at(id)
				if curve == nil || len(curve.items) > 256 {
					continue
				}
				for _, point := range curve.items {
					v := modelVector(point, 4)
					if len(v) == 0 {
						v = modelVector(&editorMP{items: []*editorMP{point.at("time"), point.at("value"), point.at("inTangent"), point.at("outTangent")}}, 4)
					}
					if len(v) > 0 {
						e.Curves[index] = append(e.Curves[index], v)
					}
				}
			}
			out = append(out, e)
		}
	}
	return out
}
