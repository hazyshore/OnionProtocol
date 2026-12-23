package desktop

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Read the active installation without loading third-party assemblies.
// If the inventory has not run yet, check only known installation paths.
func modelSliderUnlocker(root, game string, inv PluginInventory) bool {
	if inv.Scanned && inv.Game == game {
		for _, p := range inv.Records {
			if p.Enabled && !p.ProcessMismatch && strings.EqualFold(p.GUID, "com.bepis.bepinex.sliderunlocker") {
				return true
			}
		}
		return false
	}
	dir := inv.BepInEx
	if dir == "" {
		dir = filepath.Join(root, "BepInEx")
	}
	prefix := strings.ToUpper(game)
	for _, folder := range []string{prefix + "_BepisPlugins", ""} {
		for _, name := range []string{prefix + "_SliderUnlocker.dll", "SliderUnlocker.dll"} {
			if st, err := os.Lstat(filepath.Join(dir, "plugins", folder, name)); err == nil && st.Mode().IsRegular() {
				return true
			}
		}
	}
	return false
}

// A KKEx record identifies saved plugin data, not an executable module.
// Keep the local inventory separate from the preview adapter's result.
type modelPluginEntry struct {
	ID         string `json:"id"`
	Version    string `json:"version,omitempty"`
	Coordinate bool   `json:"coordinate,omitempty"`
	Local      string `json:"local"`
	Detail     string `json:"detail,omitempty"`
}

func modelPluginEntries(card *editorCard, trial *modelCoordinate, inventory PluginInventory) []modelPluginEntry {
	local := make(map[string]string)
	for _, record := range inventory.Records {
		ids := pluginGUIDs(record)
		if record.GUID != "" {
			ids = append(ids, record.GUID)
		}
		for _, id := range ids {
			key := strings.ToLower(id)
			if record.Enabled {
				local[key] = "已启用"
			} else if local[key] == "" {
				local[key] = "已禁用"
			}
		}
	}
	var entries []modelPluginEntry
	add := func(c *editorCard, coordinate bool) {
		for _, p := range c.plugins() {
			if p.Name == "" || len(p.Name) > 512 || len(entries) >= 512 {
				continue
			}
			key := strings.ToLower(p.Name)
			status := local[key]
			if status == "" && key == parentDataID {
				status = local["starstorm.aaaaaaaaaaaa"]
			}
			if !inventory.Scanned || inventory.Game != c.game {
				status = "未扫描"
			} else if status == "" {
				status = "未匹配"
			}
			entries = append(entries, modelPluginEntry{ID: p.Name, Version: p.Version, Coordinate: coordinate, Local: status, Detail: previewRecordDetail(c, p.Name)})
		}
	}
	add(card, false)
	if trial != nil {
		add(trial.card, true)
	}
	return entries
}

const modelHairAccessoryID = "com.deathweasel.bepinex.hairaccessorycustomizer"

// Hair worn in a head accessory slot has a separate palette. In particular
// MoreAccessories stores a 2D float array instead of an editor snapshot.
func modelSurfaceChoices(character modelFields) (map[int][]float64, map[string]bool) {
	tints := make(map[int][]float64)
	pieces, _ := character["pieces"].([]modelFields)
	for _, piece := range pieces {
		index, ok := piece["index"].(int)
		if !ok || piece["role"] != "accessory" || piece["categoryNo"] != 122 {
			continue
		}
		fields, _ := piece["fields"].(modelFields)
		var color []float64
		switch rows := fields["color"].(type) {
		case [][]float64:
			if len(rows) > 0 {
				color = rows[0]
			}
		case []any:
			if len(rows) > 0 {
				if values, ok := rows[0].([]any); ok && len(values) == 4 {
					for _, item := range values {
						n, valid := modelNumber(mpEditorValue(item))
						if !valid {
							break
						}
						color = append(color, n)
					}
				}
			}
		}
		if len(color) == 4 {
			tints[index] = color
		}
	}
	empty := make(map[string]bool)
	refs, _ := character["faceReferences"].([]modelFields)
	for _, ref := range refs {
		if ref["categoryNo"] != 408 {
			continue
		}
		row, _ := ref["reference"].(map[string]string)
		switch strings.ToLower(strings.TrimSpace(row["EyeTex"])) {
		case "none", "cw_t_hitomi_hi_none", "cw_t_hitomi_none":
			switch ref["property"] {
			case "ChaFileFace.Pupil1":
				empty["L"] = true
			case "ChaFileFace.Pupil2":
				empty["R"] = true
			}
		}
	}
	return tints, empty
}

type modelHairAccessory struct {
	Match   bool      `json:"match"`
	Gloss   *bool     `json:"gloss,omitempty"`
	Outline []float64 `json:"outline,omitempty"`
	Color   []float64 `json:"color,omitempty"`
}

// Character cards index the plugin's map by coordinate, then accessory slot.
// A standalone coordinate contains only its own slot map.
func modelHairAccessories(card *editorCard, outfit int) map[int]modelHairAccessory {
	ex := card.block("KKEx")
	if ex == nil || ex.data == nil {
		return nil
	}
	_, fields := editorPluginData(ex.data.at(modelHairAccessoryID))
	data := fields.at("HairAccessories")
	if data == nil || len(data.binary()) > 4<<20 {
		return nil
	}
	rows := editorUnwrap(data)
	if outfit >= 0 {
		rows = rows.at(strconv.Itoa(outfit))
	}
	if rows == nil || len(rows.pairs) > 1024 {
		return nil
	}
	result := make(map[int]modelHairAccessory)
	for _, pair := range rows.pairs {
		slot, err := strconv.Atoi(pair.key.key())
		if err != nil || slot < 0 || slot > 1023 {
			continue
		}
		row := pair.value
		match, gloss := row.at("ColorMatch"), row.at("HairGloss")
		outline := modelVector(row.at("OutlineColor"), 4)
		color := modelVector(row.at("AccessoryColor"), 4)
		if match == nil && gloss == nil && len(outline) == 0 && len(color) == 0 {
			continue
		}
		accessory := modelHairAccessory{Match: match.truth(), Outline: outline, Color: color}
		if gloss != nil {
			on := gloss.truth()
			accessory.Gloss = &on
		}
		result[slot] = accessory
	}
	return result
}
