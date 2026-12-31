package desktop

// Bounded MessagePack reader reused from OnionProtocol's Go NAS browser.

import (
	"encoding/binary"
	"fmt"
	"math"
	"strconv"
)

// The card tools need a small MessagePack reader, but the browser must never
// trust lengths supplied by a third-party card.  Limits are intentionally
// conservative and are applied before allocating containers or byte strings.
const (
	cardMPMaxDepth     = 32
	cardMPMaxContainer = 200000
	cardMPMaxBlob      = 64 * 1024 * 1024
	cardMPMaxString    = 1 * 1024 * 1024
)

type cardMPDecoder struct {
	b            []byte
	pos          int
	blobLimit    int
	borrowBinary bool
}

func (d *cardMPDecoder) maxBlob() int {
	if d.blobLimit > 0 {
		return d.blobLimit
	}
	return cardMPMaxBlob
}

func (d *cardMPDecoder) take(n int) ([]byte, error) {
	if n < 0 || n > len(d.b)-d.pos {
		return nil, fmt.Errorf("MessagePack 长度越界")
	}
	v := d.b[d.pos : d.pos+n]
	d.pos += n
	return v, nil
}
func (d *cardMPDecoder) u8() (byte, error) {
	b, e := d.take(1)
	if e != nil {
		return 0, e
	}
	return b[0], nil
}
func (d *cardMPDecoder) value(depth int) (any, error) {
	if depth > cardMPMaxDepth {
		return nil, fmt.Errorf("MessagePack 嵌套过深")
	}
	c, err := d.u8()
	if err != nil {
		return nil, err
	}
	switch {
	case c <= 0x7f:
		return int64(c), nil
	case c >= 0xe0:
		return int64(int8(c)), nil
	case c >= 0xa0 && c <= 0xbf:
		n := int(c & 0x1f)
		if n > cardMPMaxString {
			return nil, fmt.Errorf("字符串过大")
		}
		b, e := d.take(n)
		return string(b), e
	case c >= 0x90 && c <= 0x9f:
		return d.array(int(c&0x0f), depth)
	case c >= 0x80 && c <= 0x8f:
		return d.mapv(int(c&0x0f), depth)
	}
	switch c {
	case 0xc0:
		return nil, nil
	case 0xc2:
		return false, nil
	case 0xc3:
		return true, nil
	case 0xca:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		return math.Float32frombits(binary.BigEndian.Uint32(b)), nil
	case 0xcb:
		b, e := d.take(8)
		if e != nil {
			return nil, e
		}
		return math.Float64frombits(binary.BigEndian.Uint64(b)), nil
	case 0xcc:
		b, e := d.take(1)
		if e != nil {
			return nil, e
		}
		return int64(b[0]), nil
	case 0xcd:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return int64(binary.BigEndian.Uint16(b)), nil
	case 0xce:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		return int64(binary.BigEndian.Uint32(b)), nil
	case 0xcf:
		b, e := d.take(8)
		if e != nil {
			return nil, e
		}
		return int64(binary.BigEndian.Uint64(b)), nil
	case 0xd0:
		b, e := d.take(1)
		if e != nil {
			return nil, e
		}
		return int64(int8(b[0])), nil
	case 0xd1:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return int64(int16(binary.BigEndian.Uint16(b))), nil
	case 0xd2:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		return int64(int32(binary.BigEndian.Uint32(b))), nil
	case 0xd3:
		b, e := d.take(8)
		if e != nil {
			return nil, e
		}
		return int64(binary.BigEndian.Uint64(b)), nil
	case 0xd9:
		b, e := d.take(1)
		if e != nil {
			return nil, e
		}
		return d.str(int(b[0]))
	case 0xda:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return d.str(int(binary.BigEndian.Uint16(b)))
	case 0xdb:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		n := uint64(binary.BigEndian.Uint32(b))
		if n > uint64(cardMPMaxString) {
			return nil, fmt.Errorf("字符串过大")
		}
		return d.str(int(n))
	case 0xc4:
		b, e := d.take(1)
		if e != nil {
			return nil, e
		}
		return d.bin(int(b[0]))
	case 0xc5:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return d.bin(int(binary.BigEndian.Uint16(b)))
	case 0xc6:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		n := uint64(binary.BigEndian.Uint32(b))
		if n > uint64(d.maxBlob()) {
			return nil, fmt.Errorf("二进制数据过大")
		}
		return d.bin(int(n))
	case 0xdc:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return d.array(int(binary.BigEndian.Uint16(b)), depth)
	case 0xdd:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		n := uint64(binary.BigEndian.Uint32(b))
		if n > cardMPMaxContainer {
			return nil, fmt.Errorf("数组过大")
		}
		return d.array(int(n), depth)
	case 0xde:
		b, e := d.take(2)
		if e != nil {
			return nil, e
		}
		return d.mapv(int(binary.BigEndian.Uint16(b)), depth)
	case 0xdf:
		b, e := d.take(4)
		if e != nil {
			return nil, e
		}
		n := uint64(binary.BigEndian.Uint32(b))
		if n > cardMPMaxContainer {
			return nil, fmt.Errorf("字典过大")
		}
		return d.mapv(int(n), depth)
	case 0xc7, 0xc8, 0xc9: // ext; preserve bytes but do not interpret plugin-specific objects.
		n := 0
		if c == 0xc7 {
			nb, e := d.u8()
			if e != nil {
				return nil, e
			}
			n = int(nb)
		}
		if c == 0xc8 {
			b, e := d.take(2)
			if e != nil {
				return nil, e
			}
			n = int(binary.BigEndian.Uint16(b))
		}
		if c == 0xc9 {
			b, e := d.take(4)
			if e != nil {
				return nil, e
			}
			nn := uint64(binary.BigEndian.Uint32(b))
			if nn > uint64(d.maxBlob()) {
				return nil, fmt.Errorf("扩展数据过大")
			}
			n = int(nn)
		}
		typ, e := d.take(1)
		if e != nil {
			return nil, e
		}
		raw, e := d.take(n)
		if e != nil {
			return nil, e
		}
		return map[string]any{"__ext__": int8(typ[0]), "data": d.binaryValue(raw)}, nil
	case 0xd4:
		_, e := d.take(2)
		return nil, e
	case 0xd5:
		_, e := d.take(3)
		return nil, e
	case 0xd6:
		_, e := d.take(5)
		return nil, e
	case 0xd7:
		_, e := d.take(9)
		return nil, e
	case 0xd8:
		_, e := d.take(17)
		return nil, e
	default:
		return nil, fmt.Errorf("不支持的 MessagePack 类型 0x%02x", c)
	}
}
func (d *cardMPDecoder) str(n int) (any, error) {
	if n < 0 || n > cardMPMaxString {
		return nil, fmt.Errorf("字符串过大")
	}
	b, e := d.take(n)
	return string(b), e
}
func (d *cardMPDecoder) bin(n int) (any, error) {
	if n < 0 || n > d.maxBlob() {
		return nil, fmt.Errorf("二进制数据过大")
	}
	b, e := d.take(n)
	return d.binaryValue(b), e
}

func (d *cardMPDecoder) binaryValue(value []byte) []byte {
	if len(value) == 0 {
		return nil
	}
	if d.borrowBinary {
		return value[:len(value):len(value)]
	}
	return append([]byte(nil), value...)
}
func (d *cardMPDecoder) array(n, depth int) (any, error) {
	if n < 0 || n > cardMPMaxContainer {
		return nil, fmt.Errorf("数组过大")
	}
	out := make([]any, n)
	for i := range out {
		v, e := d.value(depth + 1)
		if e != nil {
			return nil, e
		}
		out[i] = v
	}
	return out, nil
}
func (d *cardMPDecoder) mapv(n, depth int) (any, error) {
	if n < 0 || n > cardMPMaxContainer {
		return nil, fmt.Errorf("字典过大")
	}
	out := make(map[string]any, n)
	for i := 0; i < n; i++ {
		k, e := d.value(depth + 1)
		if e != nil {
			return nil, e
		}
		v, e := d.value(depth + 1)
		if e != nil {
			return nil, e
		}
		out[mpText(k)] = v
	}
	return out, nil
}
func mpDecode(b []byte) (any, error) {
	d := cardMPDecoder{b: b}
	return d.decode()
}

// Binary values alias b. Only use for read-only visitors that finish before
// the underlying buffer is reused.
func mpDecodeBorrowed(b []byte) (any, error) {
	d := cardMPDecoder{b: b, borrowBinary: true}
	return d.decode()
}

func (d *cardMPDecoder) decode() (any, error) {
	v, e := d.value(0)
	if e != nil {
		return nil, e
	}
	if d.pos != len(d.b) {
		return nil, fmt.Errorf("MessagePack 尾部数据无效")
	}
	return v, nil
}
func mpText(v any) string {
	switch x := v.(type) {
	case string:
		return x
	case []byte:
		return string(x)
	case int64:
		return strconv.FormatInt(x, 10)
	case uint64:
		return strconv.FormatUint(x, 10)
	default:
		return fmt.Sprint(x)
	}
}
func mpInt(v any) (int, bool) {
	switch x := v.(type) {
	case int64:
		return int(x), true
	case int:
		return x, true
	case uint64:
		if x <= uint64(^uint(0)>>1) {
			return int(x), true
		}
	case float64:
		return int(x), true
	case float32:
		return int(x), true
	}
	return 0, false
}
