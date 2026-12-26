package desktop

import (
	"encoding/json"
	"maps"
	"slices"
	"strings"
)

type splitTargets map[int]map[string]bool

func accessoryObjects(meshes []accessoryMesh) splitTargets {
	bySlot := splitTargets{}
	for _, mesh := range meshes {
		if mesh.PreviewPart.Role != "accessory" {
			continue
		}
		slot := mesh.PreviewPart.PartIndex
		if bySlot[slot] == nil {
			bySlot[slot] = map[string]bool{}
		}
		name := mesh.Object
		if name == "" {
			name = mesh.Name
		}
		bySlot[slot][name] = true
	}
	return bySlot
}

// Only consider an archive already selected for the same virtual bundle
// and category in this outfit. The original catalog entry owns the slot.
func previewSplitCandidate(ch modelFields, meshes []accessoryMesh, raw []byte) (modelFields, splitTargets) {
	if len(raw) == 0 {
		return nil, nil
	}
	pieces, _ := ch["pieces"].([]modelFields)
	type key struct {
		bundle   string
		category int
	}
	files := map[key]map[string]modelFields{}
	shared := false
	for _, p := range pieces {
		path, _ := p["path"].(string)
		bundle, _ := p["bundle"].(string)
		category, _ := p["categoryNo"].(int)
		k := key{previewBundleKey(bundle), category}
		if p["role"] != "accessory" || path == "" || k.bundle == "" || p["missingZipmod"] == true {
			continue
		}
		if files[k] == nil {
			files[k] = map[string]modelFields{}
		}
		files[k][path] = p
		shared = shared || len(files[k]) > 1
	}
	if !shared {
		return nil, nil
	}
	var edits []modelEdit
	if json.Unmarshal(raw, &edits) != nil {
		return nil, nil
	}
	names := accessoryObjects(meshes)
	wanted := splitTargets{}
	for _, e := range edits {
		if e.Kind != "renderer" || e.Object != 2 || e.Name == "" || len(names[e.Slot]) == 0 {
			continue
		}
		if wanted[e.Slot] == nil {
			wanted[e.Slot] = map[string]bool{}
		}
		wanted[e.Slot][e.Name] = true
	}
	targets := splitTargets{}
	next := slices.Clone(pieces)
	for i, p := range pieces {
		if p["role"] != "accessory" {
			continue
		}
		slot, _ := p["index"].(int)
		bundle, _ := p["bundle"].(string)
		category, _ := p["categoryNo"].(int)
		path, _ := p["path"].(string)
		group := files[key{previewBundleKey(bundle), category}]
		if len(group) != 2 || group[path] == nil || len(wanted[slot]) == 0 {
			continue
		}
		if !missingRendererSplit(names[slot], wanted[slot]) {
			continue
		}
		for other, src := range group {
			if other == path {
				continue
			}
			copyPart := maps.Clone(p)
			for _, field := range []string{"path", "bundle", "size", "modified"} {
				copyPart[field] = src[field]
			}
			next[i] = copyPart
			targets[slot] = wanted[slot]
		}
	}
	if len(targets) == 0 {
		return nil, nil
	}
	alt := maps.Clone(ch)
	alt["pieces"] = next
	return alt, targets
}

func missingRendererSplit(names, wanted map[string]bool) bool {
	for target := range wanted {
		if names[target] {
			continue
		}
		for parent := range names {
			if parent != "" && strings.HasPrefix(target, parent+"_") {
				return true
			}
		}
	}
	return false
}

func previewSplitMatches(meshes []accessoryMesh, targets splitTargets) bool {
	found := accessoryObjects(meshes)
	for slot, expected := range targets {
		for name := range expected {
			if !found[slot][name] {
				return false
			}
		}
	}
	return len(targets) > 0
}
