package desktop

import (
	"encoding/xml"
	"fmt"
	"io"
	"sort"
	"strconv"
	"strings"
)

// Sideloader uses a coordinate-qualified property as the actual slot key.
// Gather all sources before writing, so exchanging two slots is lossless.
func sculptResolver(c *editorCard, outfit int, targets map[int]int) error {
	ex := c.block("KKEx")
	if ex == nil {
		return nil
	}
	if ex.data == nil {
		return errSculpt
	}
	prefix := fmt.Sprintf("outfit%d.accessory", outfit)
	const suffix = ".ChaFileAccessory.PartsInfo.id"
	for _, p := range ex.data.pairs {
		if !isModResolverKey(p.key.text()) {
			continue
		}
		_, data := editorPluginData(p.value)
		info := data.at("info")
		if info == nil {
			continue
		}
		if info.kind != 'a' {
			return errSculpt
		}
		var keep []*editorMP
		sources := map[int][]*editorMP{}
		for _, item := range info.items {
			row := item
			if raw := item.binary(); len(raw) > 0 {
				if len(raw) > 65536 {
					return errSculpt
				}
				var err error
				row, err = decodeEditorMP(raw)
				if err != nil {
					return errSculpt
				}
			}
			prop := row.at("Property").text()
			if strings.HasPrefix(prop, prefix) && strings.HasSuffix(prop, suffix) {
				i, err := strconv.Atoi(strings.TrimSuffix(strings.TrimPrefix(prop, prefix), suffix))
				if err == nil {
					sources[i] = append(sources[i], item)
					if src, ok := targets[i]; ok && src != i {
						continue
					}
				}
			}
			keep = append(keep, item)
		}
		var ids []int
		for i, src := range targets {
			if i != src && src >= 0 {
				ids = append(ids, i)
			}
		}
		sort.Ints(ids)
		for _, i := range ids {
			for _, src := range sources[targets[i]] {
				raw := src.binary()
				wrapped := len(raw) > 0
				if !wrapped {
					raw = src.append(nil)
				}
				row, err := decodeEditorMP(raw)
				if err != nil {
					return errSculpt
				}
				row.set("Property", mpEditorValue(prefix+strconv.Itoa(i)+suffix))
				if wrapped {
					row = mpEditorValue(row.append(nil))
				}
				keep = append(keep, row)
			}
		}
		if len(keep) != len(info.items) || len(ids) > 0 {
			info.items = keep
			ex.changed = true
		}
	}
	return nil
}

// v1 stores slots 21+ in XML. v2 stores them in Coordinate and may
// include a compatibility mirror. Leave other sets and visibility intact.
func (r *sculptCard) writeExtra(c *editorCard, outfit int, targets map[int]int) error {
	raw := r.more.at("additionalAccessories").text()
	if raw == "" && !r.legacy {
		return nil
	}
	if len(raw) > 4<<20 || raw == "" {
		return errSculpt
	}
	dec := xml.NewDecoder(strings.NewReader(raw))
	var out strings.Builder
	enc := xml.NewEncoder(&out)
	i, depth := 20, 0
	selected, found, skip := false, false, false
	fill := func() error {
		for ; i < len(r.slots); i++ {
			if err := emitAccessory(enc, r.slots[i]); err != nil {
				return err
			}
		}
		return nil
	}
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return errSculpt
		}
		switch el := tok.(type) {
		case xml.StartElement:
			depth++
			if depth > 4 || depth == 1 && el.Name.Local != "additionalAccessories" {
				return errSculpt
			}
			if depth == 2 && el.Name.Local == "accessorySet" {
				for _, a := range el.Attr {
					if a.Name.Local == "type" && a.Value == strconv.Itoa(outfit) {
						if found {
							return errSculpt
						}
						found, selected = true, true
					}
				}
			}
			if selected && depth == 3 && el.Name.Local == "accessory" {
				if _, changed := targets[i]; changed {
					if err := emitAccessory(enc, r.slots[i]); err != nil {
						return err
					}
					skip = true
				}
				i++
			}
		case xml.EndElement:
			depth--
			if skip && depth == 2 {
				skip = false
				continue
			}
			if selected && depth == 1 {
				if err := fill(); err != nil {
					return err
				}
				selected = false
			}
			if !found && depth == 0 {
				set := xml.StartElement{Name: xml.Name{Local: "accessorySet"}, Attr: []xml.Attr{{Name: xml.Name{Local: "type"}, Value: strconv.Itoa(outfit)}}}
				if err := enc.EncodeToken(set); err != nil {
					return err
				}
				if err := fill(); err != nil {
					return err
				}
				if err := enc.EncodeToken(set.End()); err != nil {
					return err
				}
				found = true
			}
		}
		if !skip {
			if err := enc.EncodeToken(tok); err != nil {
				return err
			}
		}
	}
	if !found || enc.Close() != nil || out.Len() > 4<<20 {
		return errSculpt
	}
	r.more.set("additionalAccessories", mpEditorValue(out.String()))
	c.block("KKEx").changed = true
	return nil
}

func sculptResolverInfo(c *editorCard) (*editorMP, error) {
	ex := c.block("KKEx")
	if ex == nil {
		c.add("KKEx", "3", mpEditorMap())
		ex = c.block("KKEx")
	}
	if ex.data == nil || ex.data.kind != 'm' {
		return nil, errSculpt
	}
	ex.changed = true
	var data *editorMP
	for _, p := range ex.data.pairs {
		if !isModResolverKey(p.key.text()) {
			continue
		}
		if data != nil {
			return nil, errSculpt
		}
		_, data = editorPluginData(p.value)
		if data == nil || data.kind != 'm' {
			return nil, errSculpt
		}
	}
	if data == nil {
		data = mpEditorMap()
		ex.data.set("com.bepis.sideloader.universalautoresolver", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(0), data}})
	}
	info := data.at("info")
	if info == nil {
		info = &editorMP{kind: 'a'}
		data.set("info", info)
	}
	if info.kind != 'a' {
		return nil, errSculpt
	}
	return info, nil
}
func addSculptMods(c *editorCard, outfit int, edits []ModelSlotEdit) error {
	var info *editorMP
	for _, s := range edits {
		if s.GUID == "" {
			continue
		}
		if info == nil {
			var err error
			info, err = sculptResolverInfo(c)
			if err != nil {
				return err
			}
		}
		row := sculptModRow(s.GUID, fmt.Sprintf("outfit%d.accessory%d.ChaFileAccessory.PartsInfo.id", outfit, s.Index), s.ID, s.Type)
		info.items = append(info.items, mpEditorValue(row.append(nil)))
	}
	return nil
}
func sculptModRow(guid, property string, id, category int) *editorMP {
	row := mpEditorMap()
	row.set("ModID", mpEditorValue(guid))
	row.set("Slot", mpEditorValue(id))
	// Runtime-local IDs are allocated by Sideloader on load.
	row.set("LocalSlot", mpEditorValue(0))
	row.set("Property", mpEditorValue(property))
	row.set("CategoryNo", mpEditorValue(category))
	for _, k := range []string{"Author", "Name", "Website"} {
		row.set(k, mpEditorValue(""))
	}
	return row
}

func emitAccessory(enc *xml.Encoder, s ModelSlotEdit) error {
	el := xml.StartElement{Name: xml.Name{Local: "accessory"}}
	add := func(k, v string) { el.Attr = append(el.Attr, xml.Attr{Name: xml.Name{Local: k}, Value: v}) }
	f := func(n float64) string { return strconv.FormatFloat(n, 'g', -1, 32) }
	add("type", strconv.Itoa(s.Type))
	if s.Type != 120 {
		add("id", strconv.Itoa(s.ID))
		add("parentKey", s.Parent)
		for i, row := range s.Move {
			for j, n := range row {
				add(fmt.Sprintf("addMove%d%d%c", i/3, i%3, "xyz"[j]), f(n))
			}
		}
		for i, row := range s.Color {
			for j, n := range row {
				add(fmt.Sprintf("color%d%c", i, "rgba"[j]), f(n))
			}
		}
		add("hideCategory", strconv.Itoa(s.Hide))
		add("noShake", strconv.FormatBool(s.NoShake))
	}
	if err := enc.EncodeToken(el); err != nil {
		return err
	}
	return enc.EncodeToken(el.End())
}
