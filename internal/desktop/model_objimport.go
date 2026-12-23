package desktop

import (
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"
)

const objImportGUID = "org.njaecha.plugins.objimport"
const objGeometryLimit = 64 << 20
const objMeshLimit = 256

type ObjImportMesh struct {
	Slot               int    `json:"slot"`
	Name               string `json:"name"`
	Offset             int    `json:"offset"`
	Vertices           int    `json:"vertices"`
	Indices            int    `json:"indices"`
	RecalculateNormals bool   `json:"recalculateNormals,omitempty"`
}

type ObjImportInfo struct {
	Outfits []int           `json:"outfits"`
	Meshes  []ObjImportMesh `json:"meshes"`
	Plugin  string          `json:"plugin"`
}

// Each blob contains one or more consecutive SimpleMeshSerializer meshes.
// The optional extension is a version tag and a .NET length-prefixed UTF-8
// name. Keep offsets in bytes, aligned for the viewer's typed arrays.
func appendObjSlot(raw []byte, slot int, out *[]byte, meshes *[]ObjImportMesh) error {
	if len(raw) == 0 || len(raw) > objGeometryLimit-len(*out) {
		return errors.New("网格为空或超出预览上限")
	}
	le := binary.LittleEndian
	for len(raw) > 0 {
		if len(*meshes) >= objMeshLimit || len(raw) < 8 {
			return errors.New("网格过多或缺少文件头")
		}
		vertices, indices := int64(le.Uint32(raw)), int64(le.Uint32(raw[4:]))
		size := vertices*32 + indices*4
		if vertices < 3 || indices < 3 || indices%3 != 0 || size > int64(len(raw)-8) {
			return errors.New("顶点或三角形数量无效")
		}
		blob := raw[8 : 8+size]
		raw = raw[8+size:]
		name := ""
		if len(raw) >= 4 && le.Uint32(raw) == 1 {
			raw = raw[4:]
			n, k := binary.Uvarint(raw)
			if k <= 0 || k > 5 || n > 512 || n > uint64(len(raw)-k) || !utf8.Valid(raw[k:k+int(n)]) {
				return errors.New("网格名无效")
			}
			name = strings.TrimSpace(string(raw[k : k+int(n)]))
			raw = raw[k+int(n):]
		}
		meta := ObjImportMesh{Slot: slot, Name: name, Offset: len(*out), Vertices: int(vertices), Indices: int(indices)}
		*out = append(*out, blob...)
		data := (*out)[meta.Offset:]
		indexAt := meta.Vertices * 12
		uvAt := indexAt + meta.Indices*4
		normalAt := uvAt + meta.Vertices*8
		// Mirror Unity X and reverse the winding. Never mutate the source card.
		for at := 0; at < len(data); at += 4 {
			if at >= indexAt && at < uvAt {
				if le.Uint32(data[at:]) >= uint32(vertices) {
					return errors.New("三角形引用越界")
				}
				continue
			}
			bits := le.Uint32(data[at:])
			f := math.Float32frombits(bits)
			if !(f >= -1e6 && f <= 1e6) {
				return errors.New("坐标不是有效数值")
			}
			if at < indexAt && at%12 == 0 || at >= normalAt && (at-normalAt)%12 == 0 {
				le.PutUint32(data[at:], bits^(1<<31))
				if at >= normalAt && f == 0 && le.Uint32(data[at+4:])<<1 == 0 && le.Uint32(data[at+8:])<<1 == 0 {
					meta.RecalculateNormals = true
				}
			}
		}
		for at := indexAt; at < uvAt; at += 12 {
			b, c := le.Uint32(data[at+4:]), le.Uint32(data[at+8:])
			le.PutUint32(data[at+4:], c)
			le.PutUint32(data[at+8:], b)
		}
		*meshes = append(*meshes, meta)
	}
	return nil
}

func readObjImport(card *editorCard, outfit, count int) (*ObjImportInfo, []byte, []string) {
	ex := card.block("KKEx")
	if ex == nil || ex.data == nil {
		return nil, nil, nil
	}
	var fields *editorMP
	for _, p := range ex.data.pairs {
		if pluginObservedGUID(p.key.key()) == objImportGUID {
			_, fields = editorPluginData(p.value)
			fields = editorUnwrap(fields)
			break
		}
	}
	if fields == nil {
		return nil, nil, nil
	}
	info := &ObjImportInfo{}
	for _, p := range fields.pairs {
		suffix, ok := strings.CutPrefix(p.key.key(), "meshes")
		if !ok {
			continue
		}
		i, err := strconv.Atoi(suffix)
		if err == nil && i >= 0 && i < count && fields.at("slots"+suffix) != nil {
			info.Outfits = append(info.Outfits, i)
		}
	}
	slices.Sort(info.Outfits)
	suffix := strconv.Itoa(outfit)
	if outfit == -1 {
		suffix = ""
		info.Outfits = []int{0}
	}
	a, b := fields.at("slots"+suffix), fields.at("meshes"+suffix)
	if a == nil && b == nil {
		return info, nil, nil
	}
	slots, blobs := editorUnwrap(a), editorUnwrap(b)
	if slots == nil || blobs == nil || slots.kind != 'a' || blobs.kind != 'a' || len(slots.items) != len(blobs.items) || len(slots.items) > objMeshLimit {
		return info, nil, []string{"ObjImport 槽位与网格列表不一致，保留原饰品"}
	}
	var data []byte
	var notes []string
	seen := map[int]bool{}
	for i, s := range slots.items {
		slot, ok := s.integer()
		if !ok || slot < 0 || slot >= previewSlotLimit || seen[slot] {
			notes = append(notes, "ObjImport 饰品槽无效或重复，已跳过")
			continue
		}
		start, prev := len(data), len(info.Meshes)
		if err := appendObjSlot(blobs.items[i].binary(), slot, &data, &info.Meshes); err != nil {
			data = data[:start]
			info.Meshes = info.Meshes[:prev]
			notes = append(notes, fmt.Sprintf("ObjImport 饰品 %d · %s，保留原饰品", slot+1, err))
			continue
		}
		seen[slot] = true
	}
	return info, data, notes
}

// Installed state is informational; the viewer never loads plugin DLLs.
func objImportPluginStatus(inv PluginInventory) string {
	if !inv.Scanned {
		return "未扫描"
	}
	status := "未安装"
	for _, record := range inv.Records {
		for _, guid := range pluginGUIDs(record) {
			if strings.EqualFold(guid, objImportGUID) {
				if record.Enabled {
					return "已启用"
				}
				status = "已禁用"
			}
		}
	}
	return status
}
