package desktop

import (
	"bytes"
	"context"
	"maps"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

var previewMaskNames = []string{"BodyMask", "BraMask", "InnerMask"}

func (s *modelMaterialSet) maskTexture(kind string, data []byte) string {
	return s.outfitTexture("coverage-"+kind, data)
}

func (s *modelMaterialSet) outfitTexture(id string, data []byte) string {
	if len(data) == 0 || len(data) > 32<<20 {
		return ""
	}
	format, w, h := editorImageInfo(data)
	if format != "PNG" || w < 1 || h < 1 || w > 8192 || h > 8192 || int64(w)*int64(h) > 32<<20 {
		return ""
	}
	if s.textures == nil {
		s.textures = map[string]modelTexture{}
	}
	s.textures[id] = modelTexture{bytes.Clone(data), "image/png"}
	return id
}

type outfitLayer struct {
	Texture  string `json:"texture"`
	Override bool   `json:"override,omitempty"`
	Linear   bool   `json:"linear,omitempty"`
}

// KCOX uses separate tables per outfit in a character card and a single
// table in a coordinate card. Only the main colour entries are overlays.
func outfitOverlayTable(card *editorCard, outfit int, external *modelCoordinate) *editorMP {
	source := card
	if external != nil {
		source = external.card
	}
	if source == nil {
		return nil
	}
	blob := previewPlugin(source, "KCOX").at("Overlays")
	if len(blob.binary()) > 64<<20 {
		return nil
	}
	table := editorUnwrap(blob)
	if external == nil {
		table = table.at(strconv.Itoa(outfit))
	}
	return table
}

func (s *modelMaterialSet) garmentLayers(table *editorMP) map[string]outfitLayer {
	out := map[string]outfitLayer{}
	for i, name := range []string{"ct_clothesTop", "ct_clothesBot", "ct_bra", "ct_shorts", "ct_gloves", "ct_panst", "ct_socks", "ct_shoes_inner", "ct_shoes_outer", "ct_top_parts_A", "ct_top_parts_B", "ct_top_parts_C"} {
		row := table.at(name)
		if row == nil || len(row.items) < 1 {
			continue
		}
		var layer outfitLayer
		if len(row.items) > 1 {
			layer.Override = row.items[1].truth()
		}
		if len(row.items) > 2 {
			mode, _ := row.items[2].integer()
			layer.Linear = mode == 1
		}
		layer.Texture = s.outfitTexture("cloth-"+name, row.items[0].binary())
		if layer.Texture == "" {
			continue
		}
		slot := "clothes/" + strconv.Itoa(i)
		if i >= 9 {
			slot = "clothesPart/" + strconv.Itoa(i-9)
		}
		out[slot] = layer
	}
	return out
}

func (s *modelMaterialSet) outfitMasks(table *editorMP) map[string]string {
	result := map[string]string{}
	for _, name := range previewMaskNames {
		row := table.at(name)
		if row == nil || len(row.items) == 0 {
			continue
		}
		if id := s.maskTexture(name, row.items[0].binary()); id != "" {
			result[name] = id
		}
	}
	return result
}

// Some lists point to a second bundle inside the same indexed zipmod.
// The asset name may differ from the Texture2D name only by case. Never
// substitute a mask by proximity, filename similarity or another outfit.
func (a *App) recoverOutfitMasks(ctx context.Context, root string, ch modelFields, materials *modelMaterialSet, masks map[string]string, warnings []string) (recovered []string) {
	dir := unityExecutableDir()
	if dir == "" || ch["game"] != "KK" {
		return nil
	}
	mods := a.repository.configuredPath("kk_mods")
	if mods == "" {
		mods = filepath.Join(root, "mods")
	}
	exe := filepath.Join(dir, "OnionBindings", "OnionBindings.exe")
	limited, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	for _, p := range ch["pieces"].([]modelFields) {
		if p["role"] != "clothes" && p["role"] != "clothesPart" {
			continue
		}
		fields, _ := p["runtimeTextures"].(map[string]string)
		for _, kind := range previewMaskNames {
			if masks[kind] != "" || limited.Err() != nil {
				continue
			}
			if p["index"] != 0 && !(p["role"] == "clothesPart" && p["index"] == 1 && kind == "InnerMask") {
				continue
			}
			ab, asset := fields["Over"+kind+"AB"], fields["Over"+kind]
			if ab == "" || ab == "0" || asset == "" || asset == "0" || len(asset) > 256 || strings.ContainsAny(asset, "\x00/\\") {
				continue
			}
			missing := false
			for _, warning := range warnings {
				if strings.Contains(warning, "遮罩") && strings.HasSuffix(strings.ToLower(warning), strings.ToLower(ab)) {
					missing = true
					break
				}
			}
			if !missing {
				continue
			}
			ref := maps.Clone(p)
			ref["bundle"] = "abdata/" + filepath.ToSlash(ab)
			data, err := readAccessoryData(limited, exe, mods, ref, "--mask", asset)
			if err == nil {
				if id := materials.maskTexture(kind, data); id != "" {
					masks[kind] = id
					recovered = append(recovered, ab)
				}
			}
		}
	}
	return recovered
}
