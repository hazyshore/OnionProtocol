package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"testing"
)

func TestSculptLocalCards(t *testing.T) {
	var rows []struct{ Root, File string }
	manifest := os.Getenv("ONION_SCULPT_CARDS")
	if manifest == "" {
		t.Skip("optional local KK/KKS integration sample")
	}
	b, e := os.ReadFile(manifest)
	if e != nil || json.Unmarshal(b, &rows) != nil || len(rows) == 0 {
		t.Fatal("missing fixtures", e)
	}
	for n := range rows {
		c, e := readEditorCard(rows[n].Root + "/" + rows[n].File)
		if e != nil {
			t.Fatal(e)
		}
		raw := append([]byte{}, c.block("Coordinate").raw...)
		r, err := readSculpt(c, 0)
		if err != nil {
			t.Fatal(n, err)
		}
		t.Log(n, c.game, len(r.slots), r.legacy, r.more != nil)
		slot := ModelSlotEdit{Type: 121, ID: 3, Parent: "a_n_hair_pin", Source: -1, Index: 19, Move: [][]float64{{1, 2, 3}, {0, 0, 0}, {2, 2, 2}, {0, 0, 0}, {0, 0, 0}, {1, 1, 1}}, Color: [][]float64{{1, 0, 0, 1}, {1, 1, 1, 1}, {1, 1, 1, 1}, {1, 1, 1, 1}}}
		dest := slot
		dest.Index = 27
		if r.slots[0].Type != 120 {
			dest = r.slots[0]
			dest.Index = 27
		}
		req := &sculptRequest{token: c.token, draft: ModelSculptDraft{Shapes: []ModelShapeEdit{{"face", 0, .88}, {"body", 0, .2}, {"face", 19, .95}}, Slots: []ModelSlotEdit{slot, dest, {Type: 120, Source: -1, Index: 0}}}}
		if err := req.apply(c, 0); err != nil {
			t.Fatal(n, err)
		}
		path := filepath.Join(t.TempDir(), "after.png")
		if _, err := editorCommit(c, nil, path, false, nil); err != nil {
			t.Fatal(n, err)
		}
		saved, err := readEditorCard(path)
		if err != nil {
			t.Fatal(err)
		}
		next, err := readSculpt(saved, 0)
		if err != nil {
			t.Fatal(err)
		}
		if len(next.slots) < 28 || next.slots[27].ID != dest.ID || next.slots[19].Move[0][0] != 1 || next.slots[0].Type != 120 {
			t.Fatal(n, len(next.slots))
		}
		if f, _ := modelNumber(next.custom[0].at("shapeValueFace").items[0]); f < .879 || f > .881 {
			t.Fatal(f)
		}
		old, _ := decodeEditorMP(raw)
		for i := 1; i < len(old.items); i++ {
			if !bytes.Equal(old.items[i].binary(), next.coordinate.items[i].binary()) {
				t.Fatal("other outfit")
			}
		}
	}
}
func TestSculptSlotResolverAndShapeBounds(t *testing.T) {
	chunk := func(x *editorMP) []byte {
		b := x.append(nil)
		return append(binary.LittleEndian.AppendUint32(nil, uint32(len(b))), b...)
	}
	face, body := mpEditorMap(), mpEditorMap()
	face.set("shapeValueFace", materialVector(make([]float64, 52)))
	body.set("shapeValueBody", materialVector(make([]float64, 44)))
	custom := append(append(chunk(face), chunk(body)...), chunk(mpEditorMap())...)
	parts := &editorMP{kind: 'a'}
	for i := 0; i < 20; i++ {
		x, _ := (ModelSlotEdit{Type: 120}).part(nil)
		parts.items = append(parts.items, x)
	}
	ac := mpEditorMap()
	ac.set("parts", parts)
	tail := append([]byte{0}, chunk(mpEditorMap())...)
	coord := append(append(chunk(mpEditorMap()), chunk(ac)...), tail...)
	root := &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(coord), mpEditorValue(coord)}}
	c := &editorCard{token: "token", blocks: []*editorBlock{{name: "Custom", raw: custom}, {name: "Coordinate", raw: root.append(nil)}}}
	patch := func(slots ...ModelSlotEdit) error {
		return (&sculptRequest{token: c.token, draft: ModelSculptDraft{Slots: slots}}).apply(c, 0)
	}
	for _, bad := range []ModelShapeEdit{{"face", 52, 1}, {"body", -1, 0}, {"test", 2, 1}, {"face", 1, math.NaN()}} {
		if (&sculptRequest{token: c.token, draft: ModelSculptDraft{Shapes: []ModelShapeEdit{bad}}}).apply(c, 0) == nil {
			t.Fatal(bad)
		}
	}
	if (&sculptRequest{token: "stale"}).apply(c, 0) == nil {
		t.Fatal("stale card")
	}
	if patch(ModelSlotEdit{Index: 512}) == nil {
		t.Fatal("unbounded index")
	}
	x := sculptSlot(0, parts.items[0])
	x.Source = -1
	x.Type = 123
	x.ID = 15
	x.GUID = "Example.Glasses"
	y := x
	y.Index = 1
	y.GUID = "Example.Second"
	if err := patch(x, y); err != nil {
		t.Fatal(err)
	}
	r, err := readSculpt(c, 0)
	if err != nil {
		t.Fatal(err)
	}
	first, second := r.slots[0], r.slots[1]
	first.Index = 1
	second.Index = 0
	if err := patch(first, second); err != nil {
		t.Fatal(err)
	}
	list := previewPlugin(c, "com.bepis.sideloader.universalautoresolver").at("info")
	if list == nil || len(list.items) != 2 {
		t.Fatal("wrong resolver count")
	}
	for i, id := range []string{"Example.Second", "Example.Glasses"} {
		row, err := decodeEditorMP(list.items[i].binary())
		if err != nil || row.at("ModID").text() != id {
			t.Fatal("wrong GUID", i)
		}
	}
	if err := patch(ModelSlotEdit{Index: 1, Type: 120, Source: -1}); err != nil {
		t.Fatal(err)
	}
	if len(list.items) != 1 {
		t.Fatal("stale resolver")
	}
	next, err := readSculpt(c, 0)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(next.coordinate.items[1].binary(), coord) || !bytes.HasSuffix(next.coordinate.items[0].binary(), tail) {
		t.Fatal("changed other coordinate or tail")
	}
}
