package desktop

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
)

// A direct shoe pick can inherit an unused all-white palette from the old
// slot. Keep authored dyes and patterns, and never recolor a card on open.
func requestedShoeColors(c *editorCard, outfit int, clothes *editorMP, edits []ModelGarmentEdit) map[int][][]float32 {
	var result map[int][][]float32
	parts := clothes.at("parts")
	for _, e := range edits {
		if (e.Index != 7 && e.Index != 8) || e.Path != "" || e.GUID == "" || e.ID <= 0 || parts == nil || e.Index >= len(parts.items) {
			continue
		}
		slot := parts.items[e.Index]
		if !plainShoePalette(slot.at("colorInfo")) {
			continue
		}
		records, err := garmentRecords(c)
		if err != nil {
			continue
		}
		property := fmt.Sprintf("outfit%d.ChaFileClothes.%s", outfit, garmentNames[e.Index])
		same := false
		for _, record := range records {
			row := editorUnwrap(record)
			id, _ := row.at("Slot").integer()
			if row.at("Property").text() == property && strings.EqualFold(row.at("ModID").text(), e.GUID) && id == e.ID {
				same = true
				break
			}
		}
		if !same {
			if result == nil {
				result = make(map[int][][]float32)
			}
			result[e.Index] = nil
		}
	}
	return result
}

func plainShoePalette(layers *editorMP) bool {
	if layers == nil || len(layers.items) < 3 {
		return false
	}
	for _, layer := range layers.items[:3] {
		pattern, valid := layer.at("pattern").integer()
		color := layer.at("baseColor")
		if !valid || pattern != 0 || color == nil || len(color.items) != 4 {
			return false
		}
		for _, channel := range color.items {
			if n, ok := modelNumber(channel); !ok || n != 1 {
				return false
			}
		}
	}
	return true
}

func applyShoeColors(clothes *editorMP, slot int, colors [][]float32) error {
	if len(colors) == 0 {
		return nil
	}
	parts := clothes.at("parts")
	if (slot != 7 && slot != 8) || parts == nil || slot >= len(parts.items) || len(colors) != 3 {
		return errGarment
	}
	layers := parts.items[slot].at("colorInfo")
	if !plainShoePalette(layers) {
		return errGarment
	}
	for i, color := range colors {
		if len(color) != 4 {
			return errGarment
		}
		for j, v := range color[:3] {
			if !(v >= 0 && v <= 1) {
				return errGarment
			}
			layers.items[i].at("baseColor").items[j] = mpEditorValue(v)
		}
	}
	return nil
}

// Each garment is relative to the original character. Re-read imported cards
// on save and require the same content used to construct the preview.
type ModelGarmentEdit struct {
	Index int    `json:"index"`
	ID    int    `json:"id"`
	GUID  string `json:"guid,omitempty"`
	Path  string `json:"path,omitempty"`
	Token string `json:"token,omitempty"`
}

var garmentNames = [...]string{"Top", "Bot", "Bra", "Shorts", "Gloves", "Pants", "Socks", "ShoesInner", "ShoesOuter"}
var errGarment = errors.New("衣装槽或服装卡数据不完整，无法组装")

func garmentIDs(clothes *editorMP) []int {
	parts := clothes.at("parts")
	if parts == nil || len(parts.items) != len(garmentNames) {
		return nil
	}
	ids := make([]int, len(parts.items))
	for i, p := range parts.items {
		id, ok := p.at("id").integer()
		if !ok || id < 0 {
			return nil
		}
		ids[i] = id
	}
	return ids
}

func (a *App) ModelGarmentSource(id, path string) (modelFields, error) {
	m := &a.model
	m.Lock()
	valid, game := id != "" && m.id == id && m.editToken() != "", m.unityInfo.Game
	m.Unlock()
	if !valid {
		return nil, errGarment
	}
	budget := int64(editorMaxCardBytes)
	src, err := loadCoordinateSource(path, game, &budget)
	if err != nil {
		return nil, err
	}
	ids := garmentIDs(editorCoordinateSegment(src.parts, 0))
	if ids == nil {
		return nil, errGarment
	}
	return modelFields{"token": src.card.token, "ids": ids}, nil
}

type garmentSource struct {
	card  *editorCard
	slots map[int]bool
}

func (r *sculptCard) writeGarments(c *editorCard, outfit int, edits []ModelGarmentEdit) error {
	dst := r.segments[0]
	if garmentIDs(dst) == nil || len(edits) > 9 {
		return errGarment
	}
	selected := map[int]bool{}
	sources := []garmentSource{}
	paths := map[string]int{}
	var clothesBySource []*editorMP
	budget := int64(editorMaxCardBytes)
	for _, e := range edits {
		i := e.Index
		if i < 0 || i >= 9 || selected[i] {
			return errGarment
		}
		selected[i] = true
		if e.Path == "" {
			if e.Token != "" || e.ID < 0 || (e.GUID == "") != (e.ID == 0) {
				return errGarment
			}
			// A direct item change keeps the user's dyes and fabric patterns.
			dst.at("parts").items[i].set("id", mpEditorValue(e.ID))
			continue
		}
		if e.GUID != "" || e.Token == "" {
			return errGarment
		}
		pos, seen := paths[e.Path]
		if !seen {
			src, err := loadCoordinateSource(e.Path, c.game, &budget)
			if err != nil {
				return err
			}
			clothes := editorCoordinateSegment(src.parts, 0)
			if garmentIDs(clothes) == nil {
				return errGarment
			}
			pos = len(sources)
			paths[e.Path] = pos
			sources = append(sources, garmentSource{src.card, map[int]bool{}})
			clothesBySource = append(clothesBySource, clothes)
		}
		src := sources[pos]
		if src.card.token != e.Token {
			return errors.New("服装卡已更改，请重新选择该服装卡")
		}
		clothes := clothesBySource[pos]
		dst.at("parts").items[i] = clothes.at("parts").items[i]
		if field := map[int]string{0: "subPartsId", 2: "hideBraOpt", 3: "hideShortsOpt"}[i]; field != "" && clothes.at(field) != nil {
			dst.set(field, clothes.at(field))
		}
		if id, ok := dst.at("parts").items[i].at("id").integer(); !ok || id != e.ID {
			return errGarment
		}
		src.slots[i] = true
	}
	if err := assembleResolver(c, outfit, edits, sources); err != nil {
		return err
	}
	if err := assembleMaterials(c, outfit, selected, sources); err != nil {
		return err
	}
	if err := assembleOverlays(c, outfit, selected, sources); err != nil {
		return err
	}
	if selected[0] {
		if err := assembleTopMask(c, outfit, sources); err != nil {
			return err
		}
	}
	r.garmentsChanged = true
	return nil
}

// Properties on standalone coordinate cards lack the outfitN. prefix.
// Match by property, including the two separate shoe slots in category 112.
// Never treat clothing converted to an accessory as a normal garment.
func garmentProperty(prop string, category int) (int, bool) {
	if !strings.HasPrefix(prop, "ChaFileClothes.") {
		return -1, false
	}
	for i, name := range garmentNames {
		if prop == "ChaFileClothes.Clothes"+name {
			return i, false
		}
	}
	if i, _, ok := previewPatternSlot(prop); ok {
		return i, true
	}
	if category >= 200 && category <= 202 || category >= 210 && category <= 212 {
		return 0, false
	}
	return -1, false
}

func garmentRecords(c *editorCard) ([]*editorMP, error) {
	ex := c.block("KKEx")
	if ex == nil {
		return nil, nil
	}
	if ex.data == nil || ex.data.kind != 'm' {
		return nil, errGarment
	}
	var records []*editorMP
	for _, p := range ex.data.pairs {
		if isModResolverKey(p.key.text()) {
			_, data := editorPluginData(p.value)
			info := data.at("info")
			if info == nil {
				continue
			}
			if info.kind != 'a' || records != nil {
				return nil, errGarment
			}
			records = info.items
		}
	}
	return records, nil
}
func assembleResolver(c *editorCard, outfit int, edits []ModelGarmentEdit, sources []garmentSource) error {
	prefix := fmt.Sprintf("outfit%d.", outfit)
	replace := map[int]bool{}
	for _, e := range edits {
		replace[e.Index] = e.Path != ""
	}
	original, err := garmentRecords(c)
	if err != nil {
		return err
	}
	var rows []*editorMP
	changed := false
	for _, src := range append([]garmentSource{{card: c}}, sources...) {
		records := original
		if src.card != c {
			records, err = garmentRecords(src.card)
			if err != nil {
				return err
			}
		}
		for _, raw := range records {
			if len(raw.binary()) > 65536 {
				return errGarment
			}
			row := editorUnwrap(raw)
			if row == nil || row.kind != 'm' {
				return errGarment
			}
			prop := row.at("Property").text()
			cat, _ := row.at("CategoryNo").integer()
			if src.card == c {
				tail, match := strings.CutPrefix(prop, prefix)
				i, pattern := garmentProperty(tail, cat)
				if card, ok := replace[i]; match && ok && (!pattern || card) {
					changed = true
					continue
				}
				rows = append(rows, raw)
			} else {
				if strings.HasPrefix(prop, "outfit") {
					head, tail, ok := strings.Cut(prop, ".")
					if _, err := strconv.Atoi(head[6:]); !ok || err != nil {
						continue
					}
					prop = tail
				}
				i, _ := garmentProperty(prop, cat)
				if !src.slots[i] {
					continue
				}
				row.set("Property", mpEditorValue(prefix+prop))
				rows = append(rows, mpEditorValue(row.append(nil)))
				changed = true
			}
		}
	}
	for _, e := range edits {
		if e.GUID == "" {
			continue
		}
		row := sculptModRow(e.GUID, prefix+"ChaFileClothes.Clothes"+garmentNames[e.Index], e.ID, 105+min(7, e.Index))
		rows = append(rows, mpEditorValue(row.append(nil)))
		changed = true
	}
	if changed {
		info, err := sculptResolverInfo(c)
		if err != nil {
			return err
		}
		info.items = rows
	}
	return nil
}
