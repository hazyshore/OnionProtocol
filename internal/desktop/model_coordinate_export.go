package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/xml"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// One variant per call keeps memory bounded and lets the editor stop
// between files. ModelExportCoordinate still verifies the source token,
// round-trips KKEx and publishes with a no-replace rename.
func (a *App) ModelExportVariant(id, dir, name string, cover []byte, changes []ModelMaterialChange) (EditorResult, error) {
	if !filepath.IsAbs(dir) || !filepath.IsLocal(name) || filepath.Base(name) != name ||
		strings.ContainsAny(name, `\/:*?"<>|`) || !strings.EqualFold(filepath.Ext(name), ".png") ||
		strings.TrimSpace(name[:len(name)-4]) == "" {
		return EditorResult{}, errors.New("请打开可编辑的角色并选择新的 PNG 文件")
	}
	target := filepath.Join(dir, name)
	if _, err := os.Lstat(target); err == nil {
		return EditorResult{Output: target}, nil
	} else if !errors.Is(err, os.ErrNotExist) {
		return EditorResult{}, err
	}
	return a.ModelExportCoordinate(id, target, cover, changes)
}

func (a *App) ModelExportCoordinate(id, target string, cover []byte, changes []ModelMaterialChange) (EditorResult, error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	data, err := a.outfitData(id, target, cover, changes)
	if err != nil {
		return EditorResult{}, err
	}
	if err = editorVerifiedPut(target, data, false); err != nil {
		return EditorResult{}, err
	}
	return EditorResult{Output: target, Verified: true}, nil
}

func (a *App) outfitData(id, target string, cover []byte, changes []ModelMaterialChange) ([]byte, error) {
	m := &a.model
	m.Lock()
	root := m.root
	path, token, outfit, active, draft := m.sourcePath, m.editToken(), m.outfit, m.id, m.sculpt
	m.Unlock()
	if id == "" || id != active || token == "" || !strings.EqualFold(filepath.Ext(target), ".png") {
		return nil, errors.New("请打开可编辑的角色并选择新的 PNG 文件")
	}
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return nil, err
	}
	card.meRoot = root
	if err = draft.apply(card, outfit); err != nil {
		return nil, err
	}
	if len(changes) > 0 {
		if err = applyMaterialChanges(card, outfit, changes); err != nil {
			return nil, err
		}
	}
	name := strings.TrimSuffix(filepath.Base(target), filepath.Ext(target))
	return coordinatePNG(card, outfit, name, cover)
}

// Construct a new coordinate from the selected set only. Never embed the
// character payload, personal data, global skin, hair or unrelated textures.
func coordinatePNG(c *editorCard, outfit int, name string, cover []byte) ([]byte, error) {
	if err := editorValidImage(cover, true); err != nil {
		return nil, err
	}
	r, err := readSculpt(c, outfit)
	if err != nil {
		return nil, err
	}
	raw := r.coordinate.items[outfit].binary()
	result := &editorCard{game: c.game, meRoot: c.meRoot}
	ex := mpEditorMap()
	result.add("KKEx", "3", ex)
	rows, err := garmentRecords(c)
	if err != nil {
		return nil, err
	}
	prefix := fmt.Sprintf("outfit%d.", outfit)
	info, err := sculptResolverInfo(result)
	if err != nil {
		return nil, err
	}
	for _, v := range rows {
		if len(v.binary()) > 65536 {
			return nil, errSculpt
		}
		row := editorUnwrap(v)
		prop, ok := strings.CutPrefix(row.at("Property").text(), prefix)
		if !ok || (!strings.HasPrefix(prop, "accessory") && !strings.HasPrefix(prop, "ChaFileClothes.")) {
			continue
		}
		clone := *row
		clone.pairs = append([]editorMPPair(nil), row.pairs...)
		clone.set("Property", mpEditorValue(prop))
		info.items = append(info.items, mpEditorValue(clone.append(nil)))
	}
	donor := materialTransfer{c, outfit, map[partKey][]int{}}
	for i := range garmentNames {
		donor.slots[partKey{1, i}] = []int{i}
	}
	for i, s := range r.slots {
		if s.Type != 120 {
			donor.slots[partKey{2, i}] = []int{i}
		}
	}
	if err = transferMaterials(result, 0, nil, []materialTransfer{donor}); err != nil {
		return nil, err
	}
	if overlays := outfitOverlayTable(c, outfit, nil); overlays != nil {
		if overlays.kind != 'm' {
			return nil, errGarmentMaterial
		}
		fields := mpEditorMap()
		putGarmentTable(fields, "Overlays", overlays)
		ex.set("KCOX", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	}
	if err = exportPPCAM(c, outfit, result); err != nil {
		return nil, err
	}
	if len(r.slots) > 20 {
		var text strings.Builder
		enc := xml.NewEncoder(&text)
		root := xml.StartElement{Name: xml.Name{Local: "additionalAccessories"}, Attr: []xml.Attr{{Name: xml.Name{Local: "version"}, Value: "1.1.0.7"}}}
		if err = enc.EncodeToken(root); err != nil {
			return nil, err
		}
		for _, s := range r.slots[20:] {
			if err = emitAccessory(enc, s); err != nil {
				return nil, err
			}
		}
		if enc.EncodeToken(root.End()) != nil || enc.Close() != nil {
			return nil, errSculpt
		}
		fields := mpEditorMap()
		fields.set("additionalAccessories", mpEditorValue(text.String()))
		version := 2
		if r.legacy {
			version = 1
		}
		ex.set("moreAccessories", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(version), fields}})
	}
	data := binary.LittleEndian.AppendUint32(bytes.Clone(cover), 100)
	for _, s := range []string{"【KoiKatuClothes】", "0.0.0", name} {
		data = binary.AppendUvarint(data, uint64(len(s)))
		data = append(data, s...)
	}
	data = binary.LittleEndian.AppendUint32(data, uint32(len(raw)))
	data = append(data, raw...)
	data = append(data, "\x04KKEx\x03\x00\x00\x00"...)
	plugins := ex.append(nil)
	if len(data)+4+len(plugins) > editorMaxCardBytes {
		return nil, errors.New("服装卡超过大小上限")
	}
	data = binary.LittleEndian.AppendUint32(data, uint32(len(plugins)))
	data = append(data, plugins...)
	check, err := parseModelCoordinate(data, c.game)
	if err != nil {
		return nil, err
	}
	if !bytes.Equal(check.payload, raw) ||
		check.card.block("KKEx") == nil || !bytes.Equal(check.card.block("KKEx").data.append(nil), plugins) {
		return nil, errors.New("服装卡回读校验失败，未写入文件")
	}
	return data, nil
}
