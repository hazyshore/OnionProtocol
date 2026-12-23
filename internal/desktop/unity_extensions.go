package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"strconv"
)

// Transfer complete, bounded KKEx records without letting a card name a CLR
// type or assembly. Nested values are left to the existing preview adapters.
func unityExtensions(card *editorCard) []byte {
	out := make([]modelFields, 0)
	used := 0
	if block := card.block("KKEx"); block != nil && block.data != nil {
		for _, item := range block.data.pairs {
			id, ok := item.key.value.(string)
			version, fields := editorPluginData(item.value)
			v, valid := version.integer()
			if !ok || id == "" || len(id) > 512 || !valid || fields == nil || fields.kind != 'm' || len(fields.pairs) > 512 || len(out) >= 256 {
				continue
			}
			values := make([]modelFields, 0, len(fields.pairs))
			size := len(id)
			for _, f := range fields.pairs {
				k, isString := f.key.value.(string)
				x := f.value
				if !isString || k == "" || len(k) > 512 || x.kind != 0 || len(x.raw) == 0 || len(x.raw) > 2<<20 {
					break
				}
				size += len(k) + len(x.raw)
				if size+used > 4<<20 {
					break
				}
				var t string
				var data any
				switch x.raw[0] {
				case 0xc0:
					t = "nil"
				case 0xc2, 0xc3:
					t = "bool"
					data = strconv.FormatBool(x.raw[0] == 0xc3)
				case 0xc4, 0xc5, 0xc6:
					t = "binary"
					data = x.binary()
				case 0xca, 0xcb:
					if len(x.raw) == 5 {
						t = "single"
						data = strconv.FormatUint(uint64(binary.BigEndian.Uint32(x.raw[1:])), 10)
					} else if len(x.raw) == 9 {
						t = "double"
						data = strconv.FormatUint(binary.BigEndian.Uint64(x.raw[1:]), 10)
					}
				default:
					if str, ok := x.value.(string); ok {
						t = "text"
						data = str
					} else if n, ok := x.integer(); ok {
						t = "int"
						data = strconv.Itoa(n)
					}
				}
				if t == "" {
					break
				}
				values = append(values, modelFields{"key": k, "kind": t, "value": data})
			}
			if len(values) != len(fields.pairs) {
				continue
			}
			used += size
			out = append(out, modelFields{"id": id, "version": v, "fields": values})
		}
	}
	var b bytes.Buffer
	encoder := json.NewEncoder(&b)
	encoder.SetEscapeHTML(false)
	if encoder.Encode(modelFields{"hash": card.token, "records": out}) != nil || b.Len() > 8<<20 {
		return nil
	}
	return b.Bytes()
}
