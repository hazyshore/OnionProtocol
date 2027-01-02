package desktop

import (
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"strings"
)

// A draft is relative to the source card, never to the last generated mesh.
// The two arrays in Custom are shared across every coordinate.
type ModelShapeEdit struct {
	Area  string  `json:"area"`
	Index int     `json:"index"`
	Value float64 `json:"value"`
}
type ModelSlotEdit struct {
	Import  *ModelPartSource `json:"import,omitempty"`
	GUID    string           `json:"guid,omitempty"`
	Index   int              `json:"index"`
	Source  int              `json:"source"` // original slot or -1 for a new stock item
	Type    int              `json:"type"`
	ID      int              `json:"id"`
	Parent  string           `json:"parent"`
	Move    [][]float64      `json:"move"`
	Color   [][]float64      `json:"color"`
	Hide    int              `json:"hide"`
	NoShake bool             `json:"noShake"`
}
type ModelSculptDraft struct {
	Hair     []ModelHairEdit    `json:"hair,omitempty"`
	Garments []ModelGarmentEdit `json:"garments,omitempty"`
	Shapes   []ModelShapeEdit   `json:"shapes"`
	Slots    []ModelSlotEdit    `json:"slots"`
}
type sculptRequest struct {
	trial *trialEdit
	token string
	draft ModelSculptDraft
	// Resolved locally for a new shoe selection, never supplied by the UI.
	shoeColors map[int][][]float32
}

var errSculpt = errors.New("卡内形态或饰品槽数据不完整，已停止编辑")

func (a *App) ModelPreviewSculpt(id string, shoes int, bones, fit bool, draft ModelSculptDraft) (ModelInfo, error) {
	m := &a.model
	m.Lock()
	path, token, outfit, active := m.sourcePath, m.editToken(), m.outfit, m.id
	game := m.unityInfo.Game
	var trial *trialEdit
	if m.sculpt != nil {
		trial = m.sculpt.trial
	}
	m.Unlock()
	if id == "" || active != id || token == "" {
		return ModelInfo{}, errors.New("当前预览无法编辑，请重新打开角色卡")
	}
	if err := a.validateSculptMods(game, draft); err != nil {
		return ModelInfo{}, err
	}
	return a.previewSculpt(path, outfit, shoes, "", bones, fit, &sculptRequest{token: token, draft: draft, trial: trial})
}

// The original PNG stays read-only. Both this and the material editor use
// the exact same in-memory patch as the preview, with a version check.
func (a *App) ModelSaveSculpt(id, target string) (EditorResult, error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	m := &a.model
	m.Lock()
	root := m.root
	path, token, outfit, active, req := m.sourcePath, m.editToken(), m.outfit, m.id, m.sculpt
	m.Unlock()
	if id == "" || active != id || token == "" || req == nil || req.trial == nil && len(req.draft.Shapes)+len(req.draft.Slots)+len(req.draft.Garments)+len(req.draft.Hair) == 0 {
		return EditorResult{}, errors.New("请先应用角色调整")
	}
	c, err := editorLoadVersion(path, token)
	if err != nil {
		return EditorResult{}, err
	}
	c.meRoot = root
	if err = req.apply(c, outfit); err != nil {
		return EditorResult{}, err
	}
	return editorCommit(c, nil, target, false, []EditorChange{{"角色组装", "原卡", fmt.Sprintf("形态 %d 项，饰品 %d 槽，衣装 %d 件，发型 %d 项", len(req.draft.Shapes), len(req.draft.Slots), len(req.draft.Garments), len(req.draft.Hair))}})
}

func sculptSlot(i int, part *editorMP) (s ModelSlotEdit) {
	s.Index, s.Source = i, i
	s.Type, _ = part.at("type").integer()
	s.ID, _ = part.at("id").integer()
	s.Parent = part.at("parentKey").text()
	s.NoShake = part.at("noShake").truth()
	s.Hide, _ = part.at("hideCategory").integer()
	if m := part.at("addMove"); m != nil && len(m.items) == 3 && m.items[2] != nil {
		for _, v := range m.items[2].items {
			s.Move = append(s.Move, modelVector(v, 3))
		}
	}
	if a := part.at("color"); a != nil {
		for _, v := range a.items {
			s.Color = append(s.Color, modelVector(v, 4))
		}
	}
	return
}

type sculptCard struct {
	garmentsChanged   bool
	custom            []*editorMP
	coordinate, parts *editorMP
	segments          []*editorMP
	slots             []ModelSlotEdit
	more              *editorMP
	legacy            bool
}

func readSculpt(c *editorCard, outfit int) (*sculptCard, error) {
	if c.truncated || c.block("Custom") == nil || c.block("Coordinate") == nil {
		return nil, errSculpt
	}
	r := &sculptCard{custom: editorNestedChunks(c.block("Custom").raw)}
	if len(r.custom) < 3 {
		return nil, errSculpt
	}
	root, err := decodeEditorMP(c.block("Coordinate").raw)
	if err != nil || outfit < 0 || outfit >= len(root.items) {
		return nil, errSculpt
	}
	r.coordinate = root
	r.segments = editorNestedChunks(root.items[outfit].binary())
	if len(r.segments) < 2 {
		return nil, errSculpt
	}
	r.parts = r.segments[1].at("parts")
	return r.readSlots(c, outfit)
}
func (r *sculptCard) readSlots(c *editorCard, outfit int) (*sculptCard, error) {
	if r.parts == nil || len(r.parts.items) < 20 || len(r.parts.items) > previewSlotLimit {
		return nil, errSculpt
	}
	if ex := c.block("KKEx"); ex != nil && ex.data != nil {
		for _, p := range ex.data.pairs {
			if strings.EqualFold(p.key.key(), "moreAccessories") {
				v, data := editorPluginData(p.value)
				r.more = data
				r.legacy = editorVersion(v) != "2"
			}
		}
	}
	for i, x := range r.parts.items {
		r.slots = append(r.slots, sculptSlot(i, x))
	}
	for _, x := range moreAccessoryParts(c, outfit) {
		for len(r.slots) <= x.index {
			r.slots = append(r.slots, ModelSlotEdit{Index: len(r.slots), Source: -1, Type: 120})
		}
		if r.legacy || r.slots[x.index].Type == 120 {
			s := ModelSlotEdit{Index: x.index, Source: x.index, Type: x.kind, ID: x.id, Parent: x.fields["parentKey"].(string), NoShake: x.fields["noShake"].(bool), Hide: x.fields["hideCategory"].(int), Move: x.fields["addMove"].([]any)[2].([][]float64), Color: x.fields["color"].([][]float64)}
			r.slots[x.index] = s
		}
	}
	return r, nil
}

func sculptBase(c *editorCard, outfit int) modelFields {
	r, err := readSculpt(c, outfit)
	if err != nil {
		return nil
	}
	face, body := modelVector(r.custom[0].at("shapeValueFace"), 52), modelVector(r.custom[1].at("shapeValueBody"), 44)
	if face == nil && body == nil {
		return nil
	}
	return modelFields{"face": face, "body": body, "slots": r.slots, "extended": r.more != nil || len(r.slots) > 20, "hair": hairIDs(r.custom[2]), "garments": garmentIDs(r.segments[0])}
}

// Preserve the opaque coordinate suffix (including the extra flags byte)
// and untouched chunks byte for byte. Never re-encode the entire card tree.
func sculptReplace(raw []byte, chunks []*editorMP, edits map[int]bool) ([]byte, error) {
	var out []byte
	start := 0
	for i, x := range chunks {
		if len(x.raw) == 0 {
			return nil, errSculpt
		}
		if !edits[i] {
			continue
		}
		pos := -1
		for j := start + 4; j < len(raw); j++ {
			if &raw[j] == &x.raw[0] {
				pos = j
				break
			}
		}
		if pos < 4 || int(binary.LittleEndian.Uint32(raw[pos-4:])) != len(x.raw) {
			return nil, errSculpt
		}
		next := x.append(nil)
		out = append(out, raw[start:pos-4]...)
		out = binary.LittleEndian.AppendUint32(out, uint32(len(next)))
		out = append(out, next...)
		start = pos + len(x.raw)
	}
	return append(out, raw[start:]...), nil
}

func (req *sculptRequest) apply(c *editorCard, outfit int) error {
	return req.applyWithTrial(c, outfit, nil)
}

func (req *sculptRequest) applyWithTrial(c *editorCard, outfit int, effects **modelCoordinate) error {
	if req == nil {
		return nil
	}
	if req.token != c.token {
		return errors.New("原卡已变化，请重新打开")
	}
	if req.trial != nil {
		source, err := req.trial.compose(c, outfit, effects == nil)
		if err != nil {
			return err
		}
		if effects != nil {
			*effects = source
		}
	}
	d := req.draft
	if len(d.Shapes) > 96 || len(d.Slots) > previewSlotLimit {
		return errSculpt
	}
	r, err := readSculpt(c, outfit)
	if err != nil {
		return err
	}
	changed := map[int]bool{}
	var seen [2][52]bool
	for _, e := range d.Shapes {
		n, key, maxN := 0, "shapeValueFace", 52
		if e.Area == "body" {
			n, key, maxN = 1, "shapeValueBody", 44
		} else if e.Area != "face" {
			return errSculpt
		}
		list := r.custom[n].at(key)
		if list == nil || len(list.items) != maxN || e.Index < 0 || e.Index >= maxN || seen[n][e.Index] || !sculptFinite(e.Value, 5) {
			return errSculpt
		}
		seen[n][e.Index] = true
		list.items[e.Index] = mpEditorValue(float32(e.Value))
		changed[n] = true
	}
	if len(d.Hair) > 0 {
		changed[2] = true
	}
	imported, err := r.assembleParts(c, outfit, d)
	if err != nil {
		return err
	}
	if len(changed) > 0 {
		b := c.block("Custom")
		raw, err := sculptReplace(b.raw, r.custom, changed)
		if err != nil {
			return err
		}
		b.raw = raw
	}
	if len(d.Garments) > 0 {
		if effects != nil {
			req.shoeColors = requestedShoeColors(c, outfit, r.segments[0], d.Garments)
		} else {
			for slot, colors := range req.shoeColors {
				if err := applyShoeColors(r.segments[0], slot, colors); err != nil {
					return err
				}
			}
		}
		if err := r.writeGarments(c, outfit, d.Garments); err != nil {
			return err
		}
	}
	if len(d.Slots) > 0 {
		return r.writeSlots(c, outfit, d.Slots, imported)
	}
	if len(d.Garments) > 0 {
		return r.writeCoordinate(c, outfit, false)
	}
	return nil
}

func sculptFinite(x, limit float64) bool { return !math.IsNaN(x) && math.Abs(x) <= limit }
func (s ModelSlotEdit) part(base *editorMP) (*editorMP, error) {
	if s.Type == 120 {
		s = ModelSlotEdit{Type: 120, Move: [][]float64{{0, 0, 0}, {0, 0, 0}, {1, 1, 1}, {0, 0, 0}, {0, 0, 0}, {1, 1, 1}}, Color: [][]float64{{1, 1, 1, 1}, {1, 1, 1, 1}, {1, 1, 1, 1}, {1, 1, 1, 1}}}
		base = nil
	}
	if len(s.Move) != 6 || len(s.Color) != 4 || s.Hide < 0 || s.Hide > 255 || len(s.Parent) > 128 || strings.ContainsAny(s.Parent, "\x00\r\n\t") {
		return nil, errSculpt
	}
	if base == nil {
		base = mpEditorMap()
	} else {
		clone, err := decodeEditorMP(base.append(nil))
		if err != nil || clone.kind != 'm' {
			return nil, errSculpt
		}
		base = clone
	}
	moves, colors := &editorMP{kind: 'a'}, &editorMP{kind: 'a'}
	for i, group := range [][][]float64{s.Move, s.Color} {
		for _, row := range group {
			if len(row) != 3+i {
				return nil, errSculpt
			}
			for _, v := range row {
				if !sculptFinite(v, 10000) {
					return nil, errSculpt
				}
			}
			if i == 0 {
				moves.items = append(moves.items, materialVector(row))
			} else {
				colors.items = append(colors.items, materialVector(row))
			}
		}
	}
	base.set("type", mpEditorValue(s.Type))
	base.set("id", mpEditorValue(s.ID))
	base.set("parentKey", mpEditorValue(s.Parent))
	base.set("addMove", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(2), mpEditorValue(3), moves}})
	base.set("color", colors)
	base.set("hideCategory", mpEditorValue(s.Hide))
	base.set("noShake", mpEditorValue(s.NoShake))
	return base, nil
}

func (r *sculptCard) writeSlots(c *editorCard, outfit int, edits []ModelSlotEdit, imported map[int]importedSlot) error {
	targets := map[int]int{}
	native, extra := false, false
	sources := append([]ModelSlotEdit(nil), r.slots...)
	orig := append([]*editorMP(nil), r.parts.items...)
	for _, s := range edits {
		i := s.Index
		if _, dup := targets[i]; dup || i < 0 || i >= previewSlotLimit || s.Source < -1 || s.Source >= len(sources) {
			return errSculpt
		}
		var base *editorMP
		if src, ok := imported[i]; ok {
			base = src.base
		} else if s.Source >= 0 {
			old := sources[s.Source]
			if !previewAccessoryType(s.Type) || old.Type != s.Type || old.ID != s.ID {
				return errSculpt
			}
			if s.Source < len(orig) {
				base = orig[s.Source]
			}
		} else if s.Type != 120 && (s.Type < 121 || s.Type > 130 || s.ID < 0 || s.ID >= 100000000 && s.GUID == "") {
			return errSculpt
		}
		x, err := s.part(base)
		if err != nil {
			return err
		}
		targets[i] = s.Source
		if i >= 20 {
			extra = true
		}
		for len(r.slots) <= i {
			r.slots = append(r.slots, ModelSlotEdit{Type: 120, Source: -1})
		}
		r.slots[i] = sculptSlot(i, x)
		if i < 20 || !r.legacy {
			for len(r.parts.items) <= i {
				empty, _ := (ModelSlotEdit{Type: 120}).part(nil)
				r.parts.items = append(r.parts.items, empty)
			}
			r.parts.items[i] = x
			native = true
		}
	}
	if extra && r.more != nil {
		if err := r.writeExtra(c, outfit, targets); err != nil {
			return err
		}
	}
	if err := sculptResolver(c, outfit, targets); err != nil {
		return err
	}
	if err := addSculptMods(c, outfit, edits); err != nil {
		return err
	}
	for _, s := range edits {
		if row := imported[s.Index].record; row != nil {
			list, err := sculptResolverInfo(c)
			if err != nil {
				return err
			}
			list.items = append(list.items, row)
		}
	}
	return r.writeCoordinate(c, outfit, native)
}

func (r *sculptCard) writeCoordinate(c *editorCard, outfit int, native bool) error {
	if native || r.garmentsChanged {
		raw, err := sculptReplace(r.coordinate.items[outfit].binary(), r.segments, map[int]bool{0: r.garmentsChanged, 1: native})
		if err != nil {
			return err
		}
		r.coordinate.items[outfit] = mpEditorValue(raw)
		c.block("Coordinate").raw = r.coordinate.append(nil)
	}
	return nil
}
