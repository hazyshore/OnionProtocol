package desktop

import (
	"bytes"
	"encoding/binary"
	"math"
	"net/http/httptest"
	"testing"

	"github.com/pierrec/lz4/v4"
)

func objFixtureMesh(name string) []byte {
	le := binary.LittleEndian
	raw := le.AppendUint32(nil, 3)
	raw = le.AppendUint32(raw, 3)
	for _, v := range []float32{1, 0, 0, 0, 1, 0, 0, 0, 1} {
		raw = le.AppendUint32(raw, math.Float32bits(v))
	}
	for _, v := range []uint32{0, 1, 2} {
		raw = le.AppendUint32(raw, v)
	}
	for _, v := range []float32{0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 1, 0, 0} {
		raw = le.AppendUint32(raw, math.Float32bits(v))
	}
	if name != "" {
		raw = le.AppendUint32(raw, 1)
		raw = binary.AppendUvarint(raw, uint64(len(name)))
		raw = append(raw, name...)
	}
	return raw
}

func TestObjImportBinary(t *testing.T) {
	raw := append(objFixtureMesh(""), objFixtureMesh("护肩")...)
	original := bytes.Clone(raw)
	var buf []byte
	var meshes []ObjImportMesh
	if err := appendObjSlot(raw, 3, &buf, &meshes); err != nil {
		t.Fatal(err)
	}
	if len(meshes) != 2 || meshes[1].Name != "护肩" || meshes[1].Offset != 108 || meshes[1].Slot != 3 || len(buf) != 216 || !bytes.Equal(raw, original) {
		t.Fatal(meshes)
	}
	u := binary.LittleEndian.Uint32
	if math.Float32frombits(u(buf)) != -1 || math.Float32frombits(u(buf[72:])) != -1 || u(buf[40:]) != 2 || u(buf[44:]) != 1 || math.Float32frombits(u(buf[56:])) != 1 {
		t.Fatal("invalid handedness, winding or UVs")
	}
	for _, x := range []struct {
		at    int
		value uint32
	}{{0, 0xffffffff}, {4, 4}, {8, math.Float32bits(float32(math.NaN()))}, {44, 3}} {
		data := objFixtureMesh("bad")
		binary.LittleEndian.PutUint32(data[x.at:], x.value)
		if appendObjSlot(data, 0, &buf, &meshes) == nil {
			t.Fatal("invalid mesh accepted", x)
		}
	}
}

func TestObjImportOutfitAndRecovery(t *testing.T) {
	kkex, fields := mpEditorMap(), mpEditorMap()
	array := func(values ...*editorMP) *editorMP {
		return mpEditorValue((&editorMP{kind: 'a', items: values}).append(nil))
	}
	fields.set("slots0", array(mpEditorValue(3), mpEditorValue(6)))
	fields.set("meshes0", array(mpEditorValue(append(objFixtureMesh("part"), 1, 2)), mpEditorValue(objFixtureMesh("Plane.001"))))
	kkex.set(objImportGUID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(0), fields}})
	card := &editorCard{blocks: []*editorBlock{{name: "KKEx", data: kkex}}}
	meta, buf, notes := readObjImport(card, 0, 7)
	if len(notes) != 1 || len(buf) != 108 || len(meta.Meshes) != 1 || meta.Meshes[0].Offset != 0 || meta.Meshes[0].Name != "Plane.001" {
		t.Fatal(meta, notes)
	}
	other, empty, _ := readObjImport(card, 6, 7)
	if len(other.Outfits) != 1 || other.Outfits[0] != 0 || len(empty) > 0 || len(other.Meshes) > 0 {
		t.Fatal(other)
	}
	a := new(App)
	a.model.id = "current"
	a.model.objGeometry = buf
	for _, id := range []string{"current", "old"} {
		w := httptest.NewRecorder()
		a.modelData(w, httptest.NewRequest("GET", "/model/data?asset=obj&id="+id, nil))
		if id == "current" && (!bytes.Equal(w.Body.Bytes(), buf) || w.Header().Get("Cache-Control") != "no-store") || id == "old" && w.Code != 404 {
			t.Fatal(id, w.Code)
		}
	}
	a.ModelStop()
	if a.model.objGeometry != nil {
		t.Fatal("retained meshes")
	}
}

func TestModelABMXBlock(t *testing.T) {
	raw := append([]byte{0xdc, 0, 100}, bytes.Repeat([]byte{0x90}, 100)...)
	block := make([]byte, lz4.CompressBlockBound(len(raw)))
	n, err := lz4.CompressBlock(raw, block, nil)
	if err != nil || n == 0 {
		t.Fatal(n, err)
	}
	for _, head := range [][]byte{{0xc7, byte(n + 5)}, {0xc8, 0, byte(n + 5)}, {0xc9, 0, 0, 0, byte(n + 5)}} {
		data := append(head, 99, 0xd2)
		data = binary.BigEndian.AppendUint32(data, uint32(len(raw)))
		data = append(data, block[:n]...)
		got, err := modelBoneData(mpEditorValue(data))
		if err != nil || len(got.items) != 100 {
			t.Fatal(err)
		}
		binary.BigEndian.PutUint32(data[len(head)+2:], 0x7fffffff)
		if _, err := modelBoneData(mpEditorValue(data)); err == nil {
			t.Fatal("unbounded extension")
		}
	}
}
