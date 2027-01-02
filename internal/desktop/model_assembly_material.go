package desktop

import (
	"errors"
	"math"
	"strconv"
)

var errGarmentMaterial = errors.New("无法安全迁移所选部件的材质或覆盖层，请改选其他部件")

func garmentTable(fields *editorMP, key string, kind byte) (*editorMP, error) {
	raw := fields.at(key)
	if raw == nil || raw.kind == 0 && raw.value == nil {
		return &editorMP{kind: kind}, nil
	}
	v := editorUnwrap(raw)
	if v == nil || v.kind != kind {
		return nil, errGarmentMaterial
	}
	return v, nil
}

func putGarmentTable(fields *editorMP, key string, value *editorMP) {
	if old := fields.at(key); old != nil && old.kind == value.kind {
		fields.set(key, value)
	} else {
		fields.set(key, mpEditorValue(value.append(nil)))
	}
}

type partKey struct{ object, slot int }
type materialTransfer struct {
	card  *editorCard
	from  int // -1 for standalone coordinate cards
	slots map[partKey][]int
}

func assembleMaterials(c *editorCard, outfit int, selected map[int]bool, sources []garmentSource) error {
	clearSlots := map[partKey]bool{}
	for i := range selected {
		clearSlots[partKey{1, i}] = true
	}
	var donors []materialTransfer
	for _, src := range sources {
		donor := materialTransfer{src.card, -1, map[partKey][]int{}}
		for i := range src.slots {
			donor.slots[partKey{1, i}] = []int{i}
		}
		donors = append(donors, donor)
	}
	return transferMaterials(c, outfit, clearSlots, donors)
}

// Texture IDs are shared by the entire card. Only import images referenced
// by the selected parts, allocating each donor image once even for copies.
func transferMaterials(c *editorCard, outfit int, selected map[partKey]bool, sources []materialTransfer) error {
	return mergeScopedMaterials(c, outfit, selected, sources, nil)
}

func mergeScopedMaterials(c *editorCard, outfit int, selected map[partKey]bool, sources []materialTransfer, kept map[int]int) error {
	keys := []string{"MaterialCopyList", "MaterialNamePropertyList", "MaterialShaderList", "RendererPropertyList", "ProjectorPropertyList", "MaterialFloatPropertyList", "MaterialKeywordPropertyList", "MaterialColorPropertyList", "MaterialTexturePropertyList"}
	dst := previewPlugin(c, editorMaterialID)
	dict, err := garmentTable(dst, "TextureDictionary", 'm')
	if err != nil {
		return err
	}
	next := 1
	for _, p := range dict.pairs {
		if id, ok := p.key.integer(); ok {
			next = max(next, id+1)
		}
	}
	lists := map[string]*editorMP{}
	changed := map[string]bool{}
	for _, key := range keys {
		list, err := garmentTable(dst, key, 'a')
		if err != nil {
			return err
		}
		lists[key] = list
		keep := list.items[:0]
		for _, row := range list.items {
			if id, ok := row.at("TexID").integer(); ok {
				next = max(next, id+1)
			}
			obj, _ := row.at("ObjectType").integer()
			slot, ok := row.at("Slot").integer()
			coord, _ := row.at("CoordinateIndex").integer()
			// Trial accessories share the output slots with retained hair. Move
			// the original rows first, without duplicating their texture IDs.
			if obj == 2 && coord == outfit && kept != nil {
				dest, retain := kept[slot]
				if !ok || !retain {
					changed[key] = true
					continue
				}
				if dest != slot {
					row.set("Slot", mpEditorValue(dest))
					changed[key] = true
				}
			} else if (obj == 3 || coord == outfit) && ok && selected[partKey{obj, slot}] {
				changed[key] = true
				continue
			}
			keep = append(keep, row)
		}
		list.items = keep
	}
	local := &localME{root: c.meRoot}
	for _, source := range sources {
		fields := previewPlugin(source.card, editorMaterialID)
		if fields == nil {
			continue
		}
		textures, err := garmentTable(fields, "TextureDictionary", 'm')
		if err != nil {
			return err
		}
		refs, err := garmentTable(fields, localMEKey, 'm')
		if err != nil {
			return err
		}
		ids := map[int]int{}
		from := -1
		for _, key := range keys {
			list, err := garmentTable(fields, key, 'a')
			if err != nil {
				return err
			}
			for _, row := range list.items {
				obj, _ := row.at("ObjectType").integer()
				slot, ok := row.at("Slot").integer()
				targets := source.slots[partKey{obj, slot}]
				if !ok || len(targets) == 0 {
					continue
				}
				coord, _ := row.at("CoordinateIndex").integer()
				if obj != 3 && source.from >= 0 && coord != source.from {
					continue
				}
				if obj != 3 && source.from < 0 {
					if coord < 0 || from >= 0 && from != coord {
						return errGarmentMaterial
					}
					from = coord
				}
				if obj != 3 {
					row.set("CoordinateIndex", mpEditorValue(outfit))
				}
				if anim := row.at("TexAnimationDef"); anim != nil && (anim.kind != 0 || anim.value != nil) {
					return errors.New("所选部件含动态贴图，暂不支持合并，请选择其他部位")
				}
				if id, ok := row.at("TexID").integer(); ok && id >= 0 {
					if _, ok := ids[id]; !ok {
						// Import only images used by the chosen parts. Local IDs
						// belong to the donor, not the destination character.
						key := strconv.Itoa(id)
						img := textures.at(key)
						if img == nil && refs.at(key) != nil {
							hash := localMEHash(refs.at(key))
							raw, ok := local.lookup(hash, true, true)
							if !ok {
								return errGarmentMaterial
							}
							img = mpEditorValue(raw)
						}
						if !changed["TextureDictionary"] && dst.at(localMEKey) != nil {
							if err = ensureEmbeddedME(c); err != nil {
								return err
							}
							dict, err = garmentTable(dst, "TextureDictionary", 'm')
							if err != nil {
								return err
							}
							for _, pair := range dict.pairs {
								if n, ok := pair.key.integer(); ok {
									next = max(next, n+1)
								}
							}
						}
						if len(img.binary()) == 0 || next > math.MaxInt32 {
							return errGarmentMaterial
						}
						dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(next), img})
						ids[id] = next
						next++
						changed["TextureDictionary"] = true
					}
					row.set("TexID", mpEditorValue(ids[id]))
				}
				for _, target := range targets {
					if len(lists[key].items) >= 65536 {
						return errGarmentMaterial
					}
					copyRow := *row
					copyRow.pairs = append([]editorMPPair(nil), row.pairs...)
					copyRow.set("Slot", mpEditorValue(target))
					lists[key].items = append(lists[key].items, &copyRow)
				}
				changed[key] = true
			}
		}
	}
	if len(changed) == 0 {
		return nil
	}
	dst, err = materialFieldsForWrite(c)
	if err != nil {
		return err
	}
	lists["TextureDictionary"] = dict
	for _, key := range append(keys, "TextureDictionary") {
		if changed[key] {
			putGarmentTable(dst, key, lists[key])
		}
	}
	return nil
}

func assembleOverlays(c *editorCard, outfit int, selected map[int]bool, sources []garmentSource) error {
	fields := previewPlugin(c, "KCOX")
	tables, err := garmentTable(fields, "Overlays", 'm')
	if err != nil {
		return err
	}
	key := strconv.Itoa(outfit)
	table := tables.at(key)
	if table != nil && table.kind != 'm' {
		return errGarmentMaterial
	}
	if table == nil {
		table = mpEditorMap()
	}
	keys := []string{"ct_clothesTop", "ct_clothesBot", "ct_bra", "ct_shorts", "ct_gloves", "ct_panst", "ct_socks", "ct_shoes_inner", "ct_shoes_outer", "ct_top_parts_A", "ct_top_parts_B", "ct_top_parts_C", "BodyMask", "BraMask", "InnerMask"}
	changed := false
	for _, src := range append([]garmentSource{{slots: selected}}, sources...) {
		var donor *editorMP
		if src.card != nil {
			donor, err = garmentTable(previewPlugin(src.card, "KCOX"), "Overlays", 'm')
			if err != nil {
				return err
			}
		}
		for i, name := range keys {
			slot := i
			if i >= 9 {
				slot = 0
			}
			if !src.slots[slot] {
				continue
			}
			if donor == nil && table.at(name) != nil {
				table.remove(name)
				changed = true
			} else if row := donor.at(name); row != nil {
				table.set(name, row)
				changed = true
			}
		}
	}
	if !changed {
		return nil
	}
	if c.block("KKEx") == nil {
		c.add("KKEx", "3", mpEditorMap())
	}
	ex := c.block("KKEx")
	if fields == nil {
		fields = mpEditorMap()
		ex.data.set("KCOX", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	}
	if fields.kind != 'm' {
		return errGarmentMaterial
	}
	if tables.at(key) == nil {
		tables.pairs = append(tables.pairs, editorMPPair{mpEditorValue(outfit), table})
	}
	putGarmentTable(fields, "Overlays", tables)
	ex.changed = true
	return nil
}
