package desktop

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

// Limit the request to prefabs selected by this coordinate and this exact
// package entry. A zipmod can contain unrelated bundles with identical names.
func accessoryRootPrefabs(pieces []modelFields, wanted map[int]bool, path, bundle string) string {
	var names []string
	seen := make(map[string]bool)
	for _, piece := range pieces {
		slot, ok := piece["index"].(int)
		if !ok || !wanted[slot] || piece["role"] != "accessory" || piece["path"] != path || piece["bundle"] != bundle {
			continue
		}
		name, _ := piece["asset"].(string)
		if name != "" && len(name) <= 512 && !seen[name] {
			seen[name] = true
			names = append(names, name)
		}
	}
	if len(names) == 0 || len(names) > 512 {
		return ""
	}
	raw, err := json.Marshal(names)
	if err != nil || len(raw) > 16384 {
		return ""
	}
	return string(raw)
}

const accessoryPhysicsID = "com.deathweasel.bepinex.dynamicboneeditor"

type modelAccessoryEdit struct {
	Slot   int             `json:"slot"`
	Name   string          `json:"name"`
	Values map[int]float64 `json:"values,omitempty"`
	Axis   *int            `json:"axis,omitempty"`
	Weight *float64        `json:"weight,omitempty"`
}
type modelBoneRoot struct {
	File       string              `json:"file"`
	Component  string              `json:"component"`
	Name       string              `json:"name"`
	Curves     map[int][][]float64 `json:"curves,omitempty"`
	Parent     string              `json:"parent,omitempty"`
	Parameters []float64           `json:"parameters,omitempty"`
	Axis       int                 `json:"axis,omitempty"`
	Slots      []modelRootSlot     `json:"slots,omitempty"`
}
type modelRootSlot struct {
	Renderer string `json:"renderer"`
	Mesh     string `json:"mesh"`
	Index    int    `json:"index"`
}

func readAccessoryPhysics(card *editorCard, outfit int) []modelAccessoryEdit {
	list := unpackPreviewField(previewPlugin(card, accessoryPhysicsID).at("AccessoryDynamicBoneData"))
	if list == nil || len(list.items) > 4096 {
		return nil
	}
	var out []modelAccessoryEdit
	for _, item := range list.items {
		index, ok := item.at("CoordinateIndex").integer()
		if outfit >= 0 && (!ok || index != outfit) {
			continue
		}
		slot, valid := item.at("Slot").integer()
		name := item.at("BoneName").text()
		if !valid || slot < 0 || slot >= previewSlotLimit || name == "" || len(name) > 1024 {
			continue
		}
		e := modelAccessoryEdit{Slot: slot, Name: name, Values: map[int]float64{}}
		if axis, ok := item.at("FreezeAxis").integer(); ok && axis >= 0 && axis <= 3 {
			e.Axis = &axis
		}
		if v, ok := fitValue(item.at("Weight")); ok && v >= 0 && v <= 1 {
			e.Weight = &v
		}
		for i, key := range []string{"Damping", "Elasticity", "Stiffness", "Inertia", "Radius"} {
			if v, ok := fitValue(item.at(key)); ok && v >= 0 && v <= 1 {
				e.Values[i] = v
			}
		}
		if len(e.Values) > 0 || e.Axis != nil || e.Weight != nil {
			out = append(out, e)
		}
	}
	return out
}

// The worker preserves CAB and component IDs, but many accessory chains
// are flattened to a common head driver. Resolve their names from the
// original local bundle. Never guess a correspondence by array position.
func (a *App) accessoryRoots(ctx context.Context, character modelFields, edits []modelAccessoryEdit) []modelBoneRoot {
	dir := unityExecutableDir()
	if dir == "" {
		return nil
	}
	exe := filepath.Join(dir, "OnionBindings", "OnionBindings.exe")
	if st, err := os.Lstat(exe); err != nil || !st.Mode().IsRegular() {
		return nil
	}
	mods := a.repository.configuredPath("kk_mods")
	if mods == "" {
		mods = filepath.Join(a.repository.configuredPath("kk_root"), "mods")
	}
	wanted := map[int]bool{}
	names := map[string]bool{}
	for _, e := range edits {
		wanted[e.Slot] = true
		names[e.Name] = true
	}
	limited, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	seen := map[string]bool{}
	var roots []modelBoneRoot
	pieces := character["pieces"].([]modelFields)
	for _, piece := range pieces {
		if limited.Err() != nil || len(seen) >= 12 {
			break
		}
		slot, ok := piece["index"].(int)
		if piece["role"] != "accessory" || !ok || !wanted[slot] {
			continue
		}
		path, _ := piece["path"].(string)
		bundle, _ := piece["bundle"].(string)
		key := path + "\x00" + bundle
		if path == "" || bundle == "" || seen[key] {
			continue
		}
		seen[key] = true
		args := []string{"--roots"}
		if names := accessoryRootPrefabs(pieces, wanted, path, bundle); names != "" {
			args = append(args, names)
		}
		data, err := readAccessoryData(limited, exe, mods, piece, args...)
		var rows []modelBoneRoot
		if err != nil || len(data) > 3<<20 || json.Unmarshal(data, &rows) != nil || len(rows) > 1024 {
			continue
		}
		parents := map[string]bool{}
		for _, row := range rows {
			if names[row.Name] {
				parents[row.File+"\x00"+row.Component] = true
			}
		}
		for _, row := range rows {
			if row.File != "" && row.Component != "" && (names[row.Name] || row.Parent != "" && parents[row.File+"\x00"+row.Parent]) {
				roots = append(roots, row)
			}
		}
	}
	return roots
}
