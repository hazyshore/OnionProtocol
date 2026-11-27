package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"strconv"
	"strings"
)

// The Studio stream has nested records without a framing length. Keep the
// first failing offset so a damaged object cannot shift subsequent reads.
type sceneDecoder struct {
	*shareSceneCursor
	code int
}

type sceneDecodeError string

func sceneDecodeFailure(result *string) {
	if err := recover(); err != nil {
		if expected, ok := err.(sceneDecodeError); ok {
			*result = string(expected)
			return
		}
		panic(err)
	}
}

func (r *sceneDecoder) fail(message string) { panic(sceneDecodeError(message)) }

func (r *sceneDecoder) take(out []byte, label string) {
	if err := r.ctx.Err(); err != nil {
		r.fail(err.Error())
	}
	if int64(len(out)) > r.payload.Size()-r.pos {
		r.fail(label + " 越界")
	}
	r.read(out)
	if r.err != nil {
		r.fail(label + " 越界")
	}
}

func (r *sceneDecoder) integer() int32 {
	var b [4]byte
	r.take(b[:], "int32")
	return int32(binary.LittleEndian.Uint32(b[:]))
}

func (r *sceneDecoder) number(label string) float64 {
	var b [4]byte
	r.take(b[:], label)
	f := float64(math.Float32frombits(binary.LittleEndian.Uint32(b[:])))
	if math.IsNaN(f) || math.IsInf(f, 0) {
		return 0
	}
	return f
}

func (r *sceneDecoder) byte(label string) byte {
	var b [1]byte
	r.take(b[:], label)
	return b[0]
}

func (r *sceneDecoder) flag(label string) bool { return r.byte(label) != 0 }

func (r *sceneDecoder) countEntries(label string, limit int) int {
	n := r.integer()
	if n < 0 || int(n) > limit {
		r.fail(fmt.Sprintf("%s 数量异常：%d", label, n))
	}
	return int(n)
}

func (r *sceneDecoder) takeText(limit int) string {
	var length int64
	for shift := 0; shift < 35; shift += 7 {
		if r.pos >= r.payload.Size() {
			r.fail("字符串长度读取越界")
		}
		b := r.byte("字符串长度")
		length |= int64(b&127) << shift
		if b < 128 {
			if length > int64(limit) || length > r.payload.Size()-r.pos {
				r.fail(fmt.Sprintf("字符串长度异常：%d", length))
			}
			data := make([]byte, length)
			r.take(data, "字符串")
			return strings.ToValidUTF8(string(data), "�")
		}
	}
	r.fail("字符串长度 VarInt 异常")
	return ""
}

func (r *sceneDecoder) bytesWithLength(label string, short bool, limit int64) *io.SectionReader {
	var n int64
	if short {
		if r.pos >= r.payload.Size() {
			r.fail(label + " 长度越界")
		}
		n = int64(r.byte(label))
	} else {
		n = int64(r.integer())
	}
	if n < 0 || n > limit || n > r.payload.Size()-r.pos {
		r.fail(fmt.Sprintf("%s 长度异常：%d", label, n))
	}
	b := io.NewSectionReader(r.payload, r.pos, n)
	r.skip(n)
	if r.err != nil {
		r.fail(r.err.Error())
	}
	return b
}

func (r *sceneDecoder) vector() [3]float64 {
	return [3]float64{r.number("x"), r.number("y"), r.number("z")}
}

func sceneXYZ(v [3]float64) map[string]float64 {
	return map[string]float64{"x": v[0], "y": v[1], "z": v[2]}
}

func (r *sceneDecoder) transform() map[string]any {
	return map[string]any{"position": sceneXYZ(r.vector()), "rotation": sceneXYZ(r.vector()), "scale": sceneXYZ(r.vector())}
}

func (r *sceneDecoder) bone() map[string]any {
	return map[string]any{"dicKey": r.integer(), "changeAmount": r.transform()}
}

func sceneJSONText(text string) any {
	if text == "" {
		return nil
	}
	var value any
	if json.Unmarshal([]byte(text), &value) == nil {
		return value
	}
	return text
}

func (r *sceneDecoder) color() any { return sceneJSONText(r.takeText(1 << 20)) }
func (r *sceneDecoder) shortText(label string) string {
	raw, err := io.ReadAll(r.bytesWithLength(label, true, 4096))
	if err != nil {
		r.fail(label + " 越界")
	}
	return strings.ToValidUTF8(string(raw), "�")
}

func (r *sceneDecoder) shortColor() any { return sceneJSONText(r.shortText("color")) }

func sceneByteSummary(block *io.SectionReader) map[string]any {
	data := make([]byte, min(64, block.Size()))
	_, _ = block.ReadAt(data, 0)
	encoded := make([]string, len(data))
	for i := range data {
		encoded[i] = hex.EncodeToString(data[i : i+1])
	}
	return map[string]any{"size": block.Size(), "hex_preview": strings.Join(encoded, " ")}
}

func sceneMessagePack(block *io.SectionReader) any {
	if raw, err := readModCardRange(block, 0, block.Size()); err == nil {
		if val, err := mpDecode(raw); err == nil && val != nil {
			return sceneJSONValue(val)
		}
	}
	return sceneByteSummary(block)
}

func sceneJSONValue(value any) any {
	switch data := value.(type) {
	case []byte:
		return sceneByteSummary(io.NewSectionReader(bytes.NewReader(data), 0, int64(len(data))))
	case []any:
		size := len(data)
		data = data[:min(5000, size)]
		for i, item := range data {
			data[i] = sceneJSONValue(item)
		}
		if size > 5000 {
			return map[string]any{"count": size, "items": data, "truncated": size - len(data)}
		}
		return data
	case map[string]any:
		for key, item := range data {
			data[key] = sceneJSONValue(item)
		}
	case float64:
		if math.IsNaN(data) || math.IsInf(data, 0) {
			return nil
		}
	}
	return value
}

func (r *sceneDecoder) patternInfo() map[string]any {
	return map[string]any{
		"key": r.integer(), "file_path": r.takeText(1 << 20), "clamp": r.flag("pattern clamp"),
		"uv": r.color(), "rot": r.number("pattern rot"),
	}
}

func (r *sceneDecoder) flags(count int, label string) []bool {
	values := make([]bool, count)
	for i := range values {
		values[i] = r.flag(fmt.Sprintf("%s[%d]", label, i))
	}
	return values
}

func (r *sceneDecoder) intMap(label string) map[string]int32 {
	values := map[string]int32{}
	for n := r.countEntries(label, 200000); n > 0; n-- {
		key := strconv.Itoa(int(r.integer()))
		values[key] = r.integer()
	}
	return values
}

func (r *sceneDecoder) animationIndex() map[string]int32 {
	return map[string]int32{"group": r.integer(), "category": r.integer(), "no": r.integer()}
}
