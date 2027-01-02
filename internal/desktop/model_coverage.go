package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/xml"
	"image/png"
	"io"
	"maps"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

// ChaAlphaMask declarations live in the owning zipmod, separate from
// the ordinary top-only OverBodyMask columns. A mask belongs to exactly
// one category/slot and may point to a second bundle in the same archive.
type garmentBodyMask struct {
	Category int    `xml:"category"`
	ID       int    `xml:"id"`
	Bundle   string `xml:"abPath"`
	Asset    string `xml:"abBodyMaskName"`
}

func garmentBodyMaskFor(z *zip.Reader, category, slot int) *garmentBodyMask {
	if category < 105 || category > 112 || slot <= 0 {
		return nil
	}
	for _, entry := range z.File {
		if !strings.EqualFold(entry.Name, "manifest.xml") || entry.UncompressedSize64 > 2<<20 {
			continue
		}
		f, err := entry.Open()
		if err != nil {
			return nil
		}
		defer f.Close()
		var manifest struct {
			Masks []garmentBodyMask `xml:"ChaAlphaMask>mask"`
		}
		if xml.NewDecoder(io.LimitReader(f, 2<<20)).Decode(&manifest) != nil {
			return nil
		}
		var found *garmentBodyMask
		for _, m := range manifest.Masks {
			if m.Category != category || m.ID != slot {
				continue
			}
			m.Asset = strings.TrimSpace(m.Asset)
			m.Bundle = previewBundleKey("abdata/" + strings.TrimSpace(m.Bundle))
			if m.Asset == "" || m.Asset == "0" || len(m.Asset) > 256 || strings.ContainsAny(m.Asset, "\x00/\\") || m.Bundle == "" || found != nil {
				return nil
			}
			found = &m
		}
		return found
	}
	return nil
}

func (a *App) garmentBodyMasks(ctx context.Context, root, game string, ch modelFields, materials *modelMaterialSet) map[int]string {
	dir := unityExecutableDir()
	if dir == "" {
		return nil
	}
	mods := a.repository.configuredPath(game + "_mods")
	if mods == "" {
		mods = filepath.Join(root, "mods")
	}
	exe := filepath.Join(dir, "OnionBindings", "OnionBindings.exe")
	limited, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	result := map[int]string{}
	for _, p := range ch["pieces"].([]modelFields) {
		mask, _ := p["chaBodyMask"].(*garmentBodyMask)
		index, ok := p["index"].(int)
		if !ok || index < 0 || index > 8 || mask == nil || p["role"] != "clothes" || p["slot"] != mask.ID || p["categoryNo"] != mask.Category || limited.Err() != nil {
			continue
		}
		ref := maps.Clone(p)
		ref["bundle"] = mask.Bundle
		data, err := readAccessoryData(limited, exe, mods, ref, "--mask", mask.Asset)
		if err != nil {
			continue
		}
		// ChaAlphaMask and PPCAM both paint the hidden region white.
		if id := materials.outfitTexture("coverage-cha-"+strconv.Itoa(index), ppcamVisibility(data)); id != "" {
			result[index] = id
		}
	}
	return result
}

var previewMaskNames = []string{"BodyMask", "BraMask", "InnerMask"}

// A collar or cape can carry a full set of copied shirt columns, even
// when no shirt is worn. Only the owning controller applies each mask.
func ownsOutfitMask(piece modelFields, kind string) bool {
	switch kind {
	case "BodyMask", "BraMask":
		return piece["index"] == 0 && (piece["role"] == "clothes" || piece["role"] == "clothesPart")
	case "InnerMask":
		return piece["role"] == "clothesPart" && piece["index"] == 1
	}
	return false
}

// Scope resolved metadata before the worker cache lookup. Installed readers
// may take the first mask on any subpart. Never edit shared catalog rows.
func scopeOutfitMasks(character modelFields) modelFields {
	pieces, _ := character["pieces"].([]modelFields)
	var scoped []modelFields
	for i, p := range pieces {
		if p["role"] != "clothesPart" && p["role"] != "clothes" {
			continue
		}
		row, _ := p["runtimeTextures"].(map[string]string)
		var filtered map[string]string
		for _, kind := range previewMaskNames {
			key := "Over" + kind
			if ownsOutfitMask(p, kind) || row[key] == "" || row[key] == "0" {
				continue
			}
			if filtered == nil {
				filtered = maps.Clone(row)
			}
			delete(filtered, key)
			delete(filtered, key+"AB")
		}
		if filtered != nil {
			if scoped == nil {
				scoped = slices.Clone(pieces)
			}
			scoped[i] = maps.Clone(p)
			scoped[i]["runtimeTextures"] = filtered
		}
	}
	if scoped != nil {
		character = maps.Clone(character)
		character["pieces"] = scoped
	}
	return character
}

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
		// KCOX clears the base before drawing the optional overlay.
		// [nil, true] is intentional. Do not clear on an invalid PNG.
		tex := row.items[0]
		layer.Texture = s.outfitTexture("cloth-"+name, tex.binary())
		if layer.Texture == "" && !(layer.Override && tex != nil && tex.kind == 0 && tex.value == nil) {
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

// KCOX can supply a small constant mask to suppress the entire inner
// layer. Only a completely black normal-state channel proves full coverage.
func fullBraMask(data []byte) bool {
	if len(data) == 0 || len(data) > 64<<10 {
		return false
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width > 64 || cfg.Height > 64 {
		return false
	}
	img, err := png.Decode(bytes.NewReader(data))
	if err != nil {
		return false
	}
	for y := range cfg.Height {
		for x := range cfg.Width {
			r, _, _, a := img.At(x, y).RGBA()
			if r != 0 || a != 0xffff {
				return false
			}
		}
	}
	return true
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
			if !ownsOutfitMask(p, kind) {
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
