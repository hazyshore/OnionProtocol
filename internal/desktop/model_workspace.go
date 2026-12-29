package desktop

import (
	"context"
	"fmt"
	"maps"
	"slices"
	"strings"
)

// Match indexed zipmods by GUID, category and slot. Character Core reads the
// selected paths directly, so external repositories can be on other volumes.
func (a *App) externalPreviewLookup(ctx context.Context, game string) func(string, int, int, modelFields) bool {
	external := map[string]map[string][]modManifest{}
	return func(guid string, category, slot int, candidate modelFields) bool {
		for _, key := range []string{"mod_repository", "mod_repository_2"} {
			root := a.repository.configuredPath(key)
			if root == "" {
				continue
			}
			if _, ok := external[key]; !ok {
				external[key] = nil
				db, err := a.repository.connection()
				if err != nil {
					continue
				}
				src := ModSource{Key: key, Root: root, Game: strings.ToLower(game)}
				mods, err := sourceManifests(ctx, db, src, true)
				if err != nil {
					continue
				}
				index := map[string][]modManifest{}
				for _, m := range mods {
					if m.Enabled && sameModPath(m.Root, root) {
						index[m.GUID] = append(index[m.GUID], m)
					}
				}
				external[key] = index
			}
			group := external[key][guid]
			if len(group) == 0 {
				continue
			}
			source := ModSource{Key: key, Root: root, Game: strings.ToLower(game)}
			if previewRepositoryPiece(ctx, source, group, category, slot, candidate) {
				return true
			}
		}
		return false
	}
}

// Unversioned archives and split catalog editions may contain different
// slots under one GUID. Never infer availability from the manifest alone.
func previewRepositoryPiece(ctx context.Context, src ModSource, group []modManifest, category, slot int, candidate modelFields) bool {
	allowed := make([]modManifest, 0, len(group))
	for _, m := range group {
		if previewArchiveAllowed(m, src) {
			allowed = append(allowed, m)
		}
	}
	rankPreviewMods(allowed)
	for _, m := range allowed {
		if ctx.Err() != nil {
			return false
		}
		if modelZipPiece(previewModRow(m), category, slot, candidate) {
			return true
		}
	}
	return false
}

func (a *App) modelExternalParts(ctx context.Context, character modelFields) (modelFields, map[string]bool) {
	parts := character["pieces"].([]modelFields)
	result := make([]modelFields, 0, len(parts))
	resolved := map[string]bool{}
	game, _ := character["game"].(string)
	lookup := a.externalPreviewLookup(ctx, game)
	remaining := map[string]bool{}
	for _, part := range parts {
		if part["missingZipmod"] == true {
			guid := part["guid"].(string)
			candidate := maps.Clone(part)
			if lookup(guid, part["categoryNo"].(int), part["slot"].(int), candidate) {
				delete(candidate, "warning")
				delete(candidate, "missingZipmod")
				candidate["externalPreview"] = true
				part = candidate
				resolved[guid] = true
			}
		}
		if part["missingZipmod"] == true {
			remaining[part["guid"].(string)] = true
		}
		if part["asset"] != "p_dummy" {
			result = append(result, part)
		}
	}
	if len(resolved) == 0 {
		return nil, nil
	}
	for id := range remaining {
		delete(resolved, id)
	}
	staged := maps.Clone(character)
	staged["pieces"] = result
	return staged, resolved
}

var modelResourceDirs = []string{"chara", "custom", "custom/customscenelist", "list", "list/characustom", "list/shapecorrect"}

func modelResourceFiles(game string) []string {
	prefix, player := "KK", "Koikatu"
	if game == "KKS" {
		prefix, player = "KKS", "KoikatsuSunshine"
	}
	return []string{player + "_Data/Managed/Assembly-CSharp.dll", "UserData/config/system.xml",
		"BepInEx/plugins/" + prefix + "_Plugins/" + prefix + "_AccessoryClothes.dll",
		"BepInEx/plugins/" + prefix + "_BepisPlugins/SliderUnlocker.dll", "BepInEx/plugins/IllusionFixes/" + prefix + "_Fix_HairShadows.dll"}
}

type previewMaterialSlot struct {
	GUID     string `json:"guid,omitempty"`
	ID       int    `json:"id"`
	Missing  bool   `json:"missing,omitempty"`
	OnePiece bool   `json:"onePiece,omitempty"`
	External bool   `json:"external,omitempty"`
}

// Category 107 controls whether the separate lower underlayer is worn.
// Stock rows are not in runtimeTextures. These are Coordinate=2 in the
// KK/KKS catalogs. Never apply a stock ID to a mod sharing its number.
func onePieceUnderlayer(p modelFields, game string) bool {
	if p["role"] != "clothes" || p["index"] != 2 || p["categoryNo"] != 107 || p["missingZipmod"] == true {
		return false
	}
	if row, ok := p["runtimeTextures"].(map[string]string); ok {
		return row["Coordinate"] == "2"
	}
	if guid, _ := p["guid"].(string); guid != "" {
		return false
	}
	switch p["slot"] {
	case 2, 10, 16, 17, 18, 19, 20, 21, 22, 23, 206:
		return game == "KK" || game == "KKS"
	case 300, 307:
		return game == "KKS"
	}
	return false
}

// Report the selected package without exposing local paths or saved fields.
func materialSlotIndex(ch modelFields) map[string]previewMaterialSlot {
	out := map[string]previewMaterialSlot{}
	game, _ := ch["game"].(string)
	for _, p := range ch["pieces"].([]modelFields) {
		role, _ := p["role"].(string)
		i, _ := p["index"].(int)
		var section int
		switch role {
		case "clothes":
			section = 1
		case "accessory":
			section = 2
		case "hair":
			section = 3
		case "head":
			section = 4
		default:
			continue
		}
		guid, _ := p["guid"].(string)
		id, _ := p["slot"].(int)
		out[fmt.Sprintf("%d/%d", section, i)] = previewMaterialSlot{
			External: p["externalPreview"] == true,
			GUID:     guid, ID: id, Missing: p["missingZipmod"] == true, OnePiece: onePieceUnderlayer(p, game),
		}
	}
	return out
}

// Group unresolved references by GUID. Keep diagnostics independent of the
// reader request, which is also used as an immutable cache key.
type previewModReport map[string][]string

func (report previewModReport) add(guid, part string) {
	guid = strings.ToLower(strings.TrimSpace(guid))
	if guid != "" && !slices.Contains(report[guid], part) {
		report[guid] = append(report[guid], part)
	}
}

func previewPartLabel(role string, index int) string {
	switch role {
	case "head":
		return "头模"
	case "hair":
		return fmt.Sprintf("头发 %d", index+1)
	case "accessory":
		return fmt.Sprintf("饰品 %d", index+1)
	case "clothesPart":
		return fmt.Sprintf("上衣部件 %d", index+1)
	case "clothes":
		labels := [...]string{"上衣", "下装", "内搭", "内裤", "手套", "裤袜", "袜子", "室内鞋", "室外鞋"}
		if index >= 0 && index < len(labels) {
			return labels[index]
		}
	}
	return "角色部件"
}

func (report previewModReport) collect(ch modelFields) {
	// Match character_core.reader.select after migrations and external lookups.
	pieces, _ := ch["pieces"].([]modelFields)
	status, _ := ch["status"].(modelFields)
	shoe, ok := status["shoesType"].(int)
	if !ok {
		shoe = 1
	}
	customTop := slices.ContainsFunc(pieces, func(p modelFields) bool {
		path, _ := p["path"].(string)
		asset, _ := p["asset"].(string)
		return p["role"] == "clothes" && p["index"] == 0 && path != "" && asset != "" && asset != "p_dummy"
	})
	for _, p := range pieces {
		role, _ := p["role"].(string)
		i, _ := p["index"].(int)
		if p["asset"] == "p_dummy" || role == "clothesPart" && customTop ||
			role == "clothes" && (i == 7 || i == 8) && i != 7+shoe {
			continue
		}
		label := previewPartLabel(role, i)
		if p["missingZipmod"] == true {
			guid, _ := p["guid"].(string)
			report.add(guid, label)
		}
		refs, _ := p["patternReferences"].(modelFields)
		for _, v := range refs {
			ref, _ := v.(modelFields)
			if ref["missingZipmod"] == true {
				guid, _ := ref["guid"].(string)
				report.add(guid, label+"图案")
			}
		}
	}
}

func (a *App) loadModelPacket(ctx context.Context, root string, character modelFields, notes []string, mark func(string), slots *map[string]previewMaterialSlot, unresolved previewModReport, crossEdition bool) ([]byte, []string, error) {
	// Character Core can read exact zipmod entries from any indexed root.
	// Cache against the original files, avoiding a second resource tree.
	staged, resolved := a.modelExternalParts(ctx, character)
	if staged != nil {
		character = staged
		for i, note := range notes {
			if guid, found := strings.CutPrefix(note, "缺失或未索引 · "); found && resolved[guid] {
				notes[i] = "外部仓库预览 · " + guid
			}
		}
	}
	request := character
	if crossEdition {
		if substitute, guid := previewStockHead(character); guid != "" {
			request = substitute
			notes = append(notes, "缺少头模 "+guid+"，本次使用原版头模，脸部外观可能不同。")
		}
	}
	packet, err := a.sessionPacket(ctx, root, scopeOutfitMasks(request), mark, nil)
	if err == nil {
		*slots = materialSlotIndex(character)
		unresolved.collect(character)
		notes = slices.DeleteFunc(notes, func(note string) bool {
			guid, missing := strings.CutPrefix(note, "缺失或未索引 · ")
			return missing && len(unresolved[strings.ToLower(strings.TrimSpace(guid))]) == 0
		})
	}
	return packet, notes, err
}
