package desktop

import (
	"errors"
	"fmt"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// Negative outfit identifies a standalone coordinate. Character hair is
// global, while accessory and clothing records belong to a specific outfit.
type ModelPartSource struct {
	Path   string `json:"path"`
	Token  string `json:"token"`
	Outfit int    `json:"outfit"`
	Index  int    `json:"index"`
}
type ModelHairEdit struct {
	Index  int              `json:"index"`
	ID     int              `json:"id"`
	GUID   string           `json:"guid,omitempty"`
	Import *ModelPartSource `json:"import,omitempty"`
}
type importedSlot struct{ base, record *editorMP }
type partDonor struct {
	*sculptCard
	transfer materialTransfer
	records  map[string]*editorMP
}

var hairKeys = [...]string{"ChaFileHair.HairBack", "ChaFileHair.HairFront", "ChaFileHair.HairSide", "ChaFileHair.HairOption"}

func hairIDs(hair *editorMP) []int {
	parts := hair.at("parts")
	if parts == nil || len(parts.items) != 4 {
		return nil
	}
	ids := make([]int, 4)
	for i, p := range parts.items {
		id, ok := p.at("id").integer()
		if !ok || id < 0 {
			return nil
		}
		ids[i] = id
	}
	return ids
}
func accessoryKey(index int) string {
	return fmt.Sprintf("accessory%d.ChaFileAccessory.PartsInfo.id", index)
}

func readPartDonor(path, game string, outfit int, budget *int64) (*partDonor, error) {
	var c *editorCard
	var r *sculptCard
	var err error
	if outfit == -1 {
		x, e := loadCoordinateSource(path, game, budget)
		if e != nil {
			return nil, e
		}
		c = x.card
		r, err = (&sculptCard{parts: editorCoordinateSegment(x.parts, 1).at("parts")}).readSlots(c, -1)
	} else {
		file, e := shareSingleFile(path)
		if e != nil {
			return nil, e
		}
		*budget -= file.info.Size()
		if *budget < 0 {
			return nil, errors.New("部件来源卡合计超过 384 MB，请减少来源")
		}
		c, e = readEditorCard(path)
		if e != nil {
			return nil, e
		}
		r, err = readSculpt(c, outfit)
	}
	if err != nil {
		return nil, err
	}
	return indexPartDonor(c, r, outfit)
}

func indexPartDonor(c *editorCard, r *sculptCard, outfit int) (*partDonor, error) {
	rows, err := garmentRecords(c)
	if err != nil {
		return nil, err
	}
	d := &partDonor{r, materialTransfer{c, outfit, map[partKey][]int{}}, map[string]*editorMP{}}
	for _, raw := range rows {
		if len(raw.binary()) > 65536 {
			return nil, errSculpt
		}
		row := editorUnwrap(raw)
		prop := row.at("Property").text()
		if outfit >= 0 {
			prop = strings.TrimPrefix(prop, fmt.Sprintf("outfit%d.", outfit))
		}
		if strings.HasPrefix(prop, "accessory") || strings.HasPrefix(prop, "ChaFileHair.") {
			d.records[prop] = row
		}
	}
	return d, nil
}
func (a *App) ModelChoosePartCard() (string, error) {
	return a.openFileDialog(runtime.OpenDialogOptions{Title: "选择来源角色卡或服装卡", Filters: []runtime.FileFilter{{DisplayName: "PNG 卡片", Pattern: "*.png"}}})
}
func (a *App) ModelPartSource(id, path string, outfit int) (modelFields, error) {
	m := &a.model
	m.Lock()
	valid, game := id != "" && m.id == id && m.editToken() != "", m.unityInfo.Game
	m.Unlock()
	if !valid {
		return nil, errSculpt
	}
	kind, err := a.ModelDropKind(path)
	if err != nil {
		return nil, err
	}
	if kind == "coordinate" {
		outfit = -1
	} else if outfit < 0 {
		outfit = 0
	}
	budget := int64(editorMaxCardBytes)
	d, err := readPartDonor(path, game, outfit, &budget)
	if err != nil {
		return nil, err
	}
	c := d.transfer.card
	result := modelFields{"token": c.token, "outfit": outfit, "slots": d.slots}
	titles := map[string]string{}
	for prop, row := range d.records {
		titles[prop] = row.at("ModID").text()
	}
	result["mods"] = titles
	if outfit >= 0 {
		result["outfits"] = modelOutfitNames(c, len(d.coordinate.items))
		result["hair"] = hairIDs(d.custom[2])
	}
	return result, nil
}

func (r *sculptCard) assembleParts(c *editorCard, outfit int, d ModelSculptDraft) (map[int]importedSlot, error) {
	var donors []*partDonor
	budget := int64(editorMaxCardBytes)
	load := func(ref *ModelPartSource) (*partDonor, error) {
		if ref.Token == "" || ref.Index < 0 || ref.Outfit < -1 {
			return nil, errSculpt
		}
		for _, src := range donors {
			if src.transfer.from == ref.Outfit && src.transfer.card.token == ref.Token && src.transfer.card.path == ref.Path {
				return src, nil
			}
		}
		if len(donors) >= 32 {
			return nil, errors.New("单次最多使用 32 组来源部件")
		}
		src, err := readPartDonor(ref.Path, c.game, ref.Outfit, &budget)
		if err != nil {
			return nil, err
		}
		if src.transfer.card.token != ref.Token {
			return nil, errors.New("来源卡已更改，请重新选取部件")
		}
		src.transfer.card.path = ref.Path
		donors = append(donors, src)
		return src, nil
	}
	clearSlots := map[partKey]bool{}
	if len(d.Hair) > 0 {
		if len(d.Hair) > 4 || hairIDs(r.custom[2]) == nil {
			return nil, errSculpt
		}
		parts := r.custom[2].at("parts")
		info, err := sculptResolverInfo(c)
		if err != nil {
			return nil, err
		}
		for _, h := range d.Hair {
			i := h.Index
			key := partKey{3, i}
			if i < 0 || i >= 4 || clearSlots[key] || h.ID < 0 {
				return nil, errSculpt
			}
			clearSlots[key] = true
			prop := hairKeys[i]
			keep := info.items[:0]
			for _, raw := range info.items {
				row := editorUnwrap(raw)
				if row == nil {
					return nil, errSculpt
				}
				if row.at("Property").text() != prop {
					keep = append(keep, raw)
				}
			}
			info.items = keep
			var record *editorMP
			if h.Import != nil {
				if h.GUID != "" || h.Import.Outfit < 0 || h.Import.Index != i {
					return nil, errSculpt
				}
				src, err := load(h.Import)
				if err != nil {
					return nil, err
				}
				ids := hairIDs(src.custom[2])
				if ids == nil || ids[i] != h.ID {
					return nil, errSculpt
				}
				parts.items[i] = src.custom[2].at("parts").items[i]
				record = src.records[prop]
				src.transfer.slots[key] = []int{i}
			} else {
				if (h.ID == 0) != (h.GUID == "") {
					return nil, errSculpt
				}
				parts.items[i].set("id", mpEditorValue(h.ID))
				if h.GUID != "" {
					record = sculptModRow(h.GUID, prop, h.ID, 101+i)
				}
			}
			if record != nil {
				info.items = append(info.items, mpEditorValue(record.append(nil)))
			}
		}
	}
	imported := map[int]importedSlot{}
	for _, s := range d.Slots {
		ref := s.Import
		if ref == nil {
			if s.Source < 0 {
				clearSlots[partKey{2, s.Index}] = true
			}
			continue
		}
		if s.Source != -1 || s.GUID != "" || !previewAccessoryType(s.Type) || s.Index < 0 || s.Index >= previewSlotLimit {
			return nil, errSculpt
		}
		src, err := load(ref)
		if err != nil {
			return nil, err
		}
		j := ref.Index
		if j >= len(src.slots) || src.slots[j].Type != s.Type || src.slots[j].ID != s.ID {
			return nil, errSculpt
		}
		clearSlots[partKey{2, s.Index}] = true
		key := partKey{2, j}
		src.transfer.slots[key] = append(src.transfer.slots[key], s.Index)
		imported[s.Index] = src.accessory(j, s.Index, outfit)
	}
	if len(clearSlots) == 0 {
		return nil, nil
	}
	var transfers []materialTransfer
	for _, src := range donors {
		transfers = append(transfers, src.transfer)
	}
	return imported, transferMaterials(c, outfit, clearSlots, transfers)
}

func (src *partDonor) accessory(j, dest, outfit int) importedSlot {
	var slot importedSlot
	if j < len(src.parts.items) && (j < 20 || !src.legacy) {
		slot.base = src.parts.items[j]
	}
	if rec := src.records[accessoryKey(j)]; rec != nil {
		row := *rec
		row.pairs = append([]editorMPPair(nil), rec.pairs...)
		row.set("Property", mpEditorValue(fmt.Sprintf("outfit%d.%s", outfit, accessoryKey(dest))))
		slot.record = mpEditorValue(row.append(nil))
	}
	return slot
}
