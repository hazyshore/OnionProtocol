package desktop

import (
	"errors"

	"maps"
	"slices"
	"strconv"
)

// A trial is a composite, never a writable view of the character alone.
// Keep just the source identity and the exact hair remap used by the renderer.
type trialEdit struct {
	path, token string
	kept        map[int]int
}

// Caller holds m.Lock. A trial needs both source versions checked on save.
func (m *modelPreview) editToken() string {
	if m.sculpt != nil && m.sculpt.trial != nil {
		return m.sculpt.token
	}
	return m.sourceToken
}

func trialAccessories(x *modelCoordinate) (*sculptCard, error) {
	return (&sculptCard{parts: editorCoordinateSegment(x.parts, 1).at("parts")}).readSlots(x.card, -1)
}

// Both UI selection and subsequent edits use the displayed (destination)
// indices. Never refer a re-homed hair piece back to an occupied suit slot.
func newTrialEdit(data modelFields, x *modelCoordinate, path string) (*trialEdit, error) {
	original, ok := data["slots"].([]ModelSlotEdit)
	ids := garmentIDs(editorCoordinateSegment(x.parts, 0))
	if !ok || ids == nil || x.card.token == "" || path == "" {
		return nil, errGarment
	}
	suit, err := trialAccessories(x)
	if err != nil {
		return nil, err
	}
	n := max(len(original), len(suit.slots))
	for _, dest := range x.slots {
		n = max(n, dest+1)
	}
	if n > previewSlotLimit {
		return nil, errSculpt
	}
	slots := make([]ModelSlotEdit, n)
	for i := range slots {
		slots[i] = ModelSlotEdit{Index: i, Source: -1, Type: 120}
		if i < len(suit.slots) && previewAccessoryType(suit.slots[i].Type) {
			slots[i] = suit.slots[i]
		}
	}
	for src, dest := range x.slots {
		if src < 0 || src >= len(original) || dest < 0 || slots[dest].Type != 120 || !previewAccessoryType(original[src].Type) {
			return nil, errSculpt
		}
		slots[dest] = original[src]
		slots[dest].Index, slots[dest].Source = dest, dest
	}
	data["slots"], data["garments"] = slots, ids
	data["extended"] = n > 20 || data["extended"] == true
	return &trialEdit{path, x.card.token, maps.Clone(x.slots)}, nil
}

// Recreate the trial only when applying an edit or saving. Merely browsing
// coordinates never copies the character or re-encodes the texture tables.
func (t *trialEdit) compose(c *editorCard, outfit int, saving bool) (*modelCoordinate, error) {
	budget := int64(editorMaxCardBytes)
	x, err := loadCoordinateSource(t.path, c.game, &budget)
	if err != nil {
		return nil, err
	}
	if x.card.token != t.token {
		return nil, errors.New("试穿的服装卡已变化，请重新试穿后再编辑")
	}
	x.slots = maps.Clone(t.kept)
	r, err := readSculpt(c, outfit)
	if err != nil {
		return nil, err
	}
	suit, err := trialAccessories(x)
	if err != nil {
		return nil, err
	}
	donor, err := indexPartDonor(x.card, suit, -1)
	if err != nil {
		return nil, err
	}
	clothes := editorCoordinateSegment(x.parts, 0)
	ids := garmentIDs(clothes)
	if ids == nil {
		return nil, errGarment
	}
	// Keep the target's chunk offset for sculptReplace and preserve the
	// source garment's colours, flags and multi-piece uniform fields.
	for _, key := range []string{"parts", "subPartsId", "hideBraOpt", "hideShortsOpt"} {
		if v := clothes.at(key); v != nil {
			r.segments[0].set(key, v)
		}
	}
	r.garmentsChanged = true
	garments := make([]ModelGarmentEdit, len(ids))
	selected := map[int]bool{}
	clear := map[partKey]bool{}
	for i, id := range ids {
		garments[i] = ModelGarmentEdit{Index: i, ID: id, Path: t.path, Token: t.token}
		selected[i] = true
		clear[partKey{1, i}] = true
		donor.transfer.slots[partKey{1, i}] = []int{i}
	}
	sources := []garmentSource{{x.card, selected}}
	if err = assembleResolver(c, outfit, garments, sources); err != nil {
		return nil, err
	}
	if err = assembleOverlays(c, outfit, selected, sources); err != nil {
		return nil, err
	}
	if err = assembleTopMask(c, outfit, sources); err != nil {
		return nil, err
	}

	destToSource := map[int]int{}
	n := max(len(suit.slots), len(r.slots))
	for src, dest := range t.kept {
		destToSource[dest] = src
		n = max(n, dest+1)
	}
	imported := map[int]importedSlot{}
	var edits []ModelSlotEdit
	for i := 0; i < n; i++ {
		if src, ok := destToSource[i]; ok {
			if src == i {
				continue
			}
			if src < 0 || src >= len(r.slots) {
				return nil, errSculpt
			}
			s := r.slots[src]
			s.Index = i
			edits = append(edits, s)
		} else if i < len(suit.slots) && previewAccessoryType(suit.slots[i].Type) {
			s := suit.slots[i]
			s.Source = -1
			imported[i] = donor.accessory(i, i, outfit)
			donor.transfer.slots[partKey{2, i}] = []int{i}
			edits = append(edits, s)
		} else if i < len(r.slots) && r.slots[i].Type != 120 {
			edits = append(edits, ModelSlotEdit{Index: i, Type: 120, Source: -1})
		}
	}
	if err = mergeScopedMaterials(c, outfit, clear, []materialTransfer{donor.transfer}, t.kept); err != nil {
		return nil, err
	}
	if err = trialHairSettings(c, outfit, x); err != nil {
		return nil, err
	}
	if err = r.writeSlots(c, outfit, edits, imported); err != nil {
		return nil, err
	}
	if saving {
		if err = saveTrialFit(c, outfit, x); err != nil {
			return nil, err
		}
		if err = saveTrialBones(c, outfit, len(r.coordinate.items), x); err != nil {
			return nil, err
		}
	}
	return x, nil
}

// Coordinate hair settings use a flat dictionary. Character settings nest
// it under the outfit number. Remap retained entries just like their meshes.
func trialHairSettings(c *editorCard, outfit int, x *modelCoordinate) error {
	fields := previewPlugin(c, modelHairAccessoryID)
	src := previewPlugin(x.card, modelHairAccessoryID)
	if fields == nil && src == nil {
		return nil
	}
	sets, err := garmentTable(fields, "HairAccessories", 'm')
	if err != nil {
		return err
	}
	imported, err := garmentTable(src, "HairAccessories", 'm')
	if err != nil {
		return err
	}
	key := strconv.Itoa(outfit)
	old := sets.at(key)
	if old == nil && len(imported.pairs) == 0 {
		return nil
	}
	rows := mpEditorMap()
	for _, p := range imported.pairs {
		idx, ok := p.key.integer()
		if ok && idx >= 0 && idx < previewSlotLimit {
			rows.pairs = append(rows.pairs, p)
		}
	}
	for _, idx := range slices.Sorted(maps.Keys(x.slots)) {
		if value := old.at(strconv.Itoa(idx)); value != nil {
			dest := x.slots[idx]
			rows.remove(strconv.Itoa(dest))
			rows.pairs = append(rows.pairs, editorMPPair{mpEditorValue(dest), value})
		}
	}
	if old == nil {
		sets.pairs = append(sets.pairs, editorMPPair{mpEditorValue(outfit), rows})
	} else {
		sets.set(key, rows)
	}
	fields = trialPluginFields(c, modelHairAccessoryID, 0)
	if fields.kind != 'm' {
		return errors.New("无法合并发饰设置")
	}
	putGarmentTable(fields, "HairAccessories", sets)
	return nil
}
