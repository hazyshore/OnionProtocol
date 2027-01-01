package desktop

import (
	"context"
	"io"
	"maps"
	"os"
	"slices"
	"strconv"
	"strings"
)

const (
	completionCharacterFolder = "ForCharactersLoading"
	completionSceneFolder     = "ForStudioScenesLoading"
)

type completionRequirement struct {
	GUID       string              `json:"guid"`
	Category   string              `json:"category"`
	Slot       string              `json:"slot"`
	LocalSlot  string              `json:"local_slot"`
	Property   string              `json:"property_name"`
	Source     string              `json:"source"`
	OtherSlots []completionListKey `json:"other_slots,omitempty"`
}

type completionShader struct {
	Name    string   `json:"shader_name"`
	Count   int      `json:"material_count"`
	Samples []string `json:"sample_materials"`
}

func completionText(value any) string {
	if value == nil {
		return ""
	}
	return strings.TrimSpace(mpText(value))
}

func completionCardDependencies(ctx context.Context, file shareInputFile, meta *cardMetadata) (map[string]completionRequirement, map[string]completionShader, error) {
	root, err := os.OpenRoot(file.root)
	if err != nil {
		return nil, nil, err
	}
	defer root.Close()
	card, err := root.Open(file.rel)
	if err != nil {
		return nil, nil, err
	}
	defer card.Close()
	return completionOpenDependencies(ctx, card, file.info.Size(), meta)
}

func completionOpenDependencies(ctx context.Context, card io.ReaderAt, size int64, meta *cardMetadata) (map[string]completionRequirement, map[string]completionShader, error) {
	var err error
	data := io.NewSectionReader(card, meta.PNGBytes, size-meta.PNGBytes)
	reqs, shaders := map[string]completionRequirement{}, map[string]completionShader{}
	addRaw := func(guids map[string]bool, source string) {
		for guid := range guids {
			if _, found := reqs[guid]; !found {
				reqs[guid] = completionRequirement{GUID: guid, Source: source}
			}
		}
	}
	switch meta.Kind {
	case "character":
		kkex, _, _ := readModCharacterBlockWith(data, 0, false, "KKEx", completionReadKKEx)
		completionKKEx(kkex, reqs)
		shaders = completionMaterialShaders(kkex)
	case "coordinate":
		raw := map[string]bool{}
		err = scanModCard(ctx, data, func(chunk []byte, length int, offset int64) error {
			if err := visitModCoordinateKKEx(data, chunk, length, offset, func(kkex any) { completionKKEx(kkex, reqs) }); err != nil {
				return err
			}
			// Structured records supersede the raw fallback for this entire
			// card. Still visit subsequent KKEx blocks for other dependencies.
			if len(reqs) == 0 {
				collectModIDRecords(chunk, length, raw, false)
			}
			return nil
		})
		if len(reqs) == 0 {
			addRaw(raw, "queue_modid")
		}
	case "scene":
		raw, embedded := map[string]bool{}, map[string]bool{}
		err = scanModSceneDependencies(ctx, data, raw, embedded)
		addRaw(raw, "scene_modid")
		addRaw(embedded, "scene_embedded_kkex")
		maps.DeleteFunc(reqs, func(guid string, _ completionRequirement) bool { return scenePluginGUID(guid) })
	}
	if meta.Kind == "character" && len(reqs) == 0 {
		raw := map[string]bool{}
		err = scanModIDRecords(ctx, data, raw)
		addRaw(raw, "queue_modid")
	}
	return reqs, shaders, err
}

func completionKKEx(raw any, out map[string]completionRequirement) {
	plugins, _ := raw.(map[string]any)
	for id, plugin := range plugins {
		id = strings.ToLower(strings.TrimSpace(id))
		if !isModResolverKey(id) && id != "com.bepis.bepinex.sideloader" && !strings.Contains(id, "universalautoresolver") {
			continue
		}
		completionPluginRequirements(plugin, out, 0)
	}
}

func completionPluginRequirements(value any, out map[string]completionRequirement, depth int) {
	if depth > cardMPMaxDepth {
		return
	}
	switch wrapper := value.(type) {
	case map[string]any:
		if payload, ok := modMapValue(wrapper, "1", "data"); ok {
			value = payload
		}
	case []any:
		if len(wrapper) >= 2 {
			value = wrapper[1]
		} else if len(wrapper) == 1 {
			value = wrapper[0]
		}
	}
	switch data := value.(type) {
	case []byte:
		if decoded, err := mpDecode(data); err == nil {
			completionPluginRequirements(decoded, out, depth+1)
		}
	case map[string]any:
		if info, ok := modMapValue(data, "info"); ok {
			if entries, ok := info.([]any); ok {
				for _, entry := range entries {
					completionResolveInfo(entry, out, 0)
				}
			} else {
				completionResolveInfo(info, out, 0)
			}
		}
	case []any:
		for _, entry := range data {
			completionResolveInfo(entry, out, 0)
		}
	}
}

func completionResolveInfo(value any, out map[string]completionRequirement, depth int) bool {
	if depth > cardMPMaxDepth {
		return false
	}
	var req completionRequirement
	req.Source = "uar_modid"
	rawGUID := ""
	switch data := value.(type) {
	case []byte:
		if decoded, err := mpDecode(data); err == nil && completionResolveInfo(decoded, out, depth+1) {
			return true
		}
		guids := map[string]bool{}
		collectModResolveInfo(data, guids, 0)
		for guid := range guids {
			if _, ok := out[guid]; !ok {
				out[guid] = completionRequirement{GUID: guid, Source: "uar_modid_binary"}
			}
		}
		return len(guids) > 0
	case map[string]any:
		get := func(keys ...string) string { field, _ := modMapValue(data, keys...); return completionText(field) }
		id, _ := modMapValue(data, "modid", "mod_id", "modguid", "modguidid")
		rawGUID = modGUIDText(id)
		req.Category, req.Slot, req.LocalSlot, req.Property = get("categoryno", "category", "category_no"), get("slot"), get("localslot", "local_slot"), get("property")
	case []any:
		var fields [5]string
		if len(data) == 0 {
			return false
		}
		rawGUID = modGUIDText(data[0])
		for i := 1; i < min(len(data), len(fields)); i++ {
			fields[i] = completionText(data[i])
		}
		req.Slot, req.LocalSlot, req.Property, req.Category = fields[1], fields[2], fields[3], fields[4]
	}
	guids := map[string]bool{}
	if !addModGUID(guids, rawGUID, true) {
		return false
	}
	for guid := range guids {
		req.GUID = guid
		previous, found := out[guid]
		if !found {
			out[guid] = req
			continue
		}
		// Keep one display row per GUID, but an item migration must cover
		// every distinct category and slot the card actually references.
		best, other := previous, req
		if completionRequirementRank(req) > completionRequirementRank(previous) {
			best, other = req, previous
		}
		best.OtherSlots = previous.OtherSlots
		if other.Source == "uar_modid" && (best.Category != other.Category || best.Slot != other.Slot) {
			slot, err := strconv.Atoi(other.Slot)
			if err != nil {
				slot = -1
			}
			ref := completionListKey{previewCategory(other.Category), slot}
			if !slices.Contains(best.OtherSlots, ref) {
				best.OtherSlots = append(best.OtherSlots, ref)
			}
		}
		out[guid] = best
	}
	return true
}

func completionRequirementRank(r completionRequirement) int {
	score := 0
	for _, field := range []string{r.Slot, r.LocalSlot, r.Category, r.Property} {
		if field != "" {
			score += 2
		}
	}
	if r.Source == "uar_modid" {
		score += 16
	}
	// One zipmod can supply both the head and dozens of outfit slots.
	// Show the head as the representative when records are equally complete.
	if strings.EqualFold(r.Property, "ChaFileFace.headId") {
		score++
	}
	return score
}

var completionBuiltinShaders = strings.FieldsFunc(`koikano/hair_main_sun
koikano/hair_main_sun_front
koikano/main_clothes_alpha
koikano/main_clothes_item
koikano/main_clothes_opaque
koikano/main_color
koikano/main_eyew
koikano/main_nose
koikano/main_skin
shader forge/main_alpha
shader forge/main_color
shader forge/main_emblem
shader forge/main_emblem_clothes
shader forge/main_hair
shader forge/main_hair_front
shader forge/main_item
shader forge/main_item_ditherd
shader forge/main_item_emission
shader forge/main_item_studio
shader forge/main_item_studio_alpha
shader forge/main_opaque
shader forge/main_opaque2
shader forge/main_skin
shader forge/main_standardmdk_studio
shader forge/main_texture
shader forge/main_texture_studio
shader forge/toon_eye_lod0
shader forge/toon_eyew_lod0
shader forge/toon_glasses_lod0
shader forge/toon_nose_lod0
shader forge/toon_textureanimation`, func(r rune) bool { return r == '\n' })

func completionMaterialShaders(raw any) map[string]completionShader {
	out := map[string]completionShader{}
	plugins, _ := raw.(map[string]any)
	plugin := plugins[editorMaterialID]
	if wrapper, ok := plugin.([]any); ok && len(wrapper) > 1 {
		plugin = wrapper[1]
	}
	payload, _ := plugin.(map[string]any)
	if wrapped, ok := modMapValue(payload, "1", "data"); ok {
		payload, _ = wrapped.(map[string]any)
	}
	packed, _ := payload["MaterialShaderList"].([]byte)
	decoded, _ := mpDecode(packed)
	items, _ := decoded.([]any)
	for _, item := range items {
		row, _ := item.(map[string]any)
		name := completionText(row["ShaderName"])
		if name == "" {
			continue
		}
		key := strings.ToLower(name)
		shader := out[key]
		if shader.Count == 0 {
			shader.Name = name
		}
		shader.Count++
		material := completionText(row["MaterialName"])
		if material != "" && len(shader.Samples) < 6 {
			seen := false
			for _, sample := range shader.Samples {
				seen = seen || sample == material
			}
			if !seen {
				shader.Samples = append(shader.Samples, material)
			}
		}
		out[key] = shader
	}
	return out
}
