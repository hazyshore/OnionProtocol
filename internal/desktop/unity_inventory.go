//go:build unityprobe

package desktop

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Inventory is probe-only. Never stage assemblies, render or change a source card.
func previewInventoryEntry(path string) (map[string]any, error) {
	c, e := readEditorCard(path)
	if e != nil {
		return nil, e
	}
	if c.block("Parameter") == nil {
		return nil, fmt.Errorf("missing Parameter")
	}
	char, _, e := modelCharacterWearing(c, 0, nil)
	if e != nil {
		return nil, e
	}
	plugins := []string{}
	mods := 0
	head := false
	if x := c.block("KKEx"); x != nil && x.data != nil {
		for _, row := range x.data.pairs {
			k := row.key.text()
			plugins = append(plugins, k)
			if !isModResolverKey(k) {
				continue
			}
			_, fields := editorPluginData(row.value)
			if refs := fields.at("info"); refs != nil {
				mods += len(refs.items)
				for _, rec := range refs.items {
					if b := rec.binary(); len(b) > 0 && len(b) < 65536 {
						rec, _ = decodeEditorMP(b)
					}
					if cat, _ := rec.at("CategoryNo").integer(); cat == 100 {
						head = true
					}
				}
			}
		}
	}
	pieces := char["pieces"].([]modelFields)
	top, extra := false, 0
	for _, p := range pieces {
		if p["categoryNo"] == 105 {
			top = true
		}
		if p["role"] == "accessory" {
			extra++
		}
	}
	materials, _ := modelMaterials(c, 0)
	var edits []modelEdit
	if len(materials.edits) > 0 {
		if err := json.Unmarshal(materials.edits, &edits); err != nil {
			return nil, err
		}
	}
	shaders := map[string]int{}
	for _, edit := range edits {
		if edit.Kind == "shader" {
			if k, ok := edit.Value.(string); ok {
				shaders[k]++
			}
		}
	}
	h := sha256.New()
	h.Write(c.payload)
	h.Write(c.tail)
	return map[string]any{"path": path, "hash": fmt.Sprintf("%x", h.Sum(nil)), "game": c.game, "head": head, "top": top, "accessories": extra, "plugins": plugins, "mods": mods, "edits": len(edits), "shaders": shaders, "pieces": len(pieces)}, nil
}

func InventoryPreviewCards(roots []string) error {
	enc := json.NewEncoder(os.Stdout)
	for _, root := range roots {
		err := filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if d.IsDir() || d.Type()&os.ModeSymlink != 0 || !strings.EqualFold(filepath.Ext(path), ".png") {
				return nil
			}
			row, e := previewInventoryEntry(path)
			if e != nil {
				row = map[string]any{"path": path, "error": e.Error()}
			}
			return enc.Encode(row)
		})
		if err != nil {
			return err
		}
	}
	return nil
}
