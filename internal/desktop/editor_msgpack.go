package desktop

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"strconv"
)

type editorMPPair struct{ key, value *editorMP }
type editorMP struct {
	raw   []byte
	kind  byte
	value any
	pairs []editorMPPair
	items []*editorMP
}

func decodeEditorMP(data []byte) (*editorMP, error) {
	// Editor binary values reference the already bounded card buffer.
	d := cardMPDecoder{b: data, blobLimit: editorMaxCardBytes, borrowBinary: true}
	count := 0
	item, err := readEditorMP(&d, 0, &count)
	if err == nil && d.pos != len(data) {
		err = errors.New("MessagePack 尾部包含额外数据")
	}
	return item, err
}

func readEditorMP(d *cardMPDecoder, depth int, count *int) (*editorMP, error) {
	if depth > cardMPMaxDepth || *count > 1000000 {
		return nil, errors.New("MessagePack 项目过多或嵌套过深")
	}
	*count++
	start := d.pos
	tag, err := d.u8()
	if err != nil {
		return nil, err
	}
	out := &editorMP{}
	n := 0
	switch {
	case tag >= 0x80 && tag <= 0x8f:
		out.kind, n = 'm', int(tag&15)
	case tag >= 0x90 && tag <= 0x9f:
		out.kind, n = 'a', int(tag&15)
	case tag >= 0xdc && tag <= 0xdf:
		out.kind = 'a'
		if tag >= 0xde {
			out.kind = 'm'
		}
		width := 2
		if tag == 0xdd || tag == 0xdf {
			width = 4
		}
		raw, e := d.take(width)
		if e != nil {
			return nil, e
		}
		if width == 2 {
			n = int(binary.BigEndian.Uint16(raw))
		} else {
			n = int(binary.BigEndian.Uint32(raw))
		}
	default:
		d.pos = start
		out.value, err = d.value(depth)
		if err != nil {
			return nil, err
		}
		out.raw = d.b[start:d.pos]
		return out, nil
	}
	if n < 0 || n > cardMPMaxContainer || n > len(d.b)-d.pos {
		return nil, errors.New("MessagePack 容器长度越界")
	}
	if out.kind == 'm' {
		out.pairs = make([]editorMPPair, 0, n)
		for range n {
			key, err := readEditorMP(d, depth+1, count)
			if err != nil {
				return nil, err
			}
			value, err := readEditorMP(d, depth+1, count)
			if err != nil {
				return nil, err
			}
			out.pairs = append(out.pairs, editorMPPair{key, value})
		}
	} else {
		out.items = make([]*editorMP, 0, n)
		for range n {
			child, err := readEditorMP(d, depth+1, count)
			if err != nil {
				return nil, err
			}
			out.items = append(out.items, child)
		}
	}
	out.raw = d.b[start:d.pos]
	return out, nil
}

func editorMPLength(dst []byte, base byte, mid, large byte, length int) []byte {
	if length < 16 {
		return append(dst, base+byte(length))
	}
	if length <= math.MaxUint16 {
		return binary.BigEndian.AppendUint16(append(dst, mid), uint16(length))
	}
	return binary.BigEndian.AppendUint32(append(dst, large), uint32(length))
}

func (x *editorMP) append(dst []byte) []byte {
	if x == nil {
		return append(dst, 0xc0)
	}
	// Container children can change without altering their sibling records.
	switch x.kind {
	case 'm':
		dst = editorMPLength(dst, 0x80, 0xde, 0xdf, len(x.pairs))
		for _, p := range x.pairs {
			dst = p.key.append(dst)
			dst = p.value.append(dst)
		}
	case 'a':
		dst = editorMPLength(dst, 0x90, 0xdc, 0xdd, len(x.items))
		for _, v := range x.items {
			dst = v.append(dst)
		}
	default:
		if x.raw != nil {
			return append(dst, x.raw...)
		}
		switch v := x.value.(type) {
		case nil:
			return append(dst, 0xc0)
		case float32:
			return binary.BigEndian.AppendUint32(append(dst, 0xca), math.Float32bits(v))
		case bool:
			if v {
				return append(dst, 0xc3)
			}
			return append(dst, 0xc2)
		case int:
			if v >= 0 && v <= 127 {
				return append(dst, byte(v))
			}
			if v >= -32 && v < 0 {
				return append(dst, byte(int8(v)))
			}
			if v >= math.MinInt32 && v <= math.MaxInt32 {
				return binary.BigEndian.AppendUint32(append(dst, 0xd2), uint32(int32(v)))
			}
			return binary.BigEndian.AppendUint64(append(dst, 0xd3), uint64(int64(v)))
		case string:
			n := len(v)
			switch {
			case n < 32:
				dst = append(dst, 0xa0+byte(n))
			case n <= 255:
				dst = append(dst, 0xd9, byte(n))
			case n <= math.MaxUint16:
				dst = binary.BigEndian.AppendUint16(append(dst, 0xda), uint16(n))
			default:
				dst = binary.BigEndian.AppendUint32(append(dst, 0xdb), uint32(n))
			}
			return append(dst, v...)
		case []byte:
			n := len(v)
			switch {
			case n <= 255:
				dst = append(dst, 0xc4, byte(n))
			case n <= math.MaxUint16:
				dst = binary.BigEndian.AppendUint16(append(dst, 0xc5), uint16(n))
			default:
				dst = binary.BigEndian.AppendUint32(append(dst, 0xc6), uint32(n))
			}
			return append(dst, v...)
		default:
			panic(fmt.Sprintf("unexpected generated editor value %T", v))
		}
	}
	return dst
}

func mpEditorValue(value any) *editorMP { return &editorMP{value: value} }
func mpEditorMap() *editorMP            { return &editorMP{kind: 'm'} }
func (x *editorMP) at(key string) *editorMP {
	if x != nil {
		for _, p := range x.pairs {
			if p.key.key() == key {
				return p.value
			}
		}
	}
	return nil
}
func (x *editorMP) find(keys ...string) (string, *editorMP) {
	for _, key := range keys {
		if item := x.at(key); item != nil {
			return key, item
		}
	}
	return "", nil
}
func (x *editorMP) set(key string, value *editorMP) {
	for i, p := range x.pairs {
		if p.key.key() == key {
			x.pairs[i].value = value
			return
		}
	}
	x.pairs = append(x.pairs, editorMPPair{mpEditorValue(key), value})
}
func (x *editorMP) remove(key string) {
	for i, p := range x.pairs {
		if p.key.key() == key {
			x.pairs = append(x.pairs[:i], x.pairs[i+1:]...)
			return
		}
	}
}
func (x *editorMP) key() string {
	if x == nil {
		return ""
	}
	if v, ok := x.value.(string); ok {
		return v
	}
	if n, ok := x.integer(); ok {
		return strconv.Itoa(n)
	}
	return ""
}
func (x *editorMP) integer() (int, bool) {
	if x == nil {
		return 0, false
	}
	switch v := x.value.(type) {
	case int:
		return v, true
	case int64:
		if v >= math.MinInt32 && v <= math.MaxInt32 {
			return int(v), true
		}
	case uint64:
		if v <= math.MaxInt32 {
			return int(v), true
		}
	case string:
		n, err := strconv.Atoi(v)
		return n, err == nil
	}
	return 0, false
}
func (x *editorMP) text() string {
	if x == nil {
		return ""
	}
	return modGUIDText(x.value)
}
func (x *editorMP) binary() []byte {
	if x == nil {
		return nil
	}
	value, _ := x.value.([]byte)
	if len(x.raw) > 0 && (x.raw[0] < 0xc4 || x.raw[0] > 0xc6) {
		return nil
	}
	return value
}
func (x *editorMP) truth() bool {
	if x == nil {
		return false
	}
	if v, ok := x.value.(bool); ok {
		return v
	}
	if n, ok := x.integer(); ok {
		return n != 0
	}
	return x.text() != "" || len(x.items) > 0 || len(x.pairs) > 0
}
func (x *editorMP) scalarEqual(value any) bool {
	if x == nil {
		return false
	}
	switch v := value.(type) {
	case string:
		return x.text() == v
	case bool:
		return x.truth() == v
	case int:
		n, ok := x.integer()
		return ok && n == v
	}
	return bytes.Equal(x.append(nil), mpEditorValue(value).append(nil))
}
