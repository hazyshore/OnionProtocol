package desktop

import (
	"bufio"
	"bytes"
	"context"
	"encoding/binary"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"math"
	"regexp"
	"strconv"
	"strings"
)

const shareTimelineMax = 64 << 20

var shareVMD = regexp.MustCompile(("(?i)" + "VMDAnimEnabled\\s*=\\s*[\"']True[\"']|Camera\\.VMDFilename\\s*=\\s*[\"'][^\"']+[\"']"))
var shareTimelineMarker = []byte("timeline")
var shareSceneInfoMarker = []byte("sceneInfo")

type shareSceneClass struct {
	bucket         string
	classification string
	timeline       bool
	duration       float64
	durationKnown  bool
	sources        []string
	error          string
}

// Most fallback windows are binary textures. Only run the full expression
// if one of its two case-insensitive VMD prefixes could be present.
func shareSceneHasVMD(chunk []byte) bool {
	for i := 0; i+3 < len(chunk); i++ {
		if chunk[i]|0x20 == 'v' && chunk[i+1]|0x20 == 'm' && chunk[i+2]|0x20 == 'd' {
			switch chunk[i+3] | 0x20 {
			case 'f', 'a':
				return shareVMD.Match(chunk)
			}
		}
	}
	return false
}

func classifyShareScenePayload(ctx context.Context, payload *io.SectionReader) shareSceneClass {
	defaultScene := shareSceneClass{bucket: "静态", classification: "static"}
	indexed, ok := shareSceneKKEx(ctx, payload)
	if ok {
		if indexed.timeline != nil {
			raw, localErr := shareSceneRead(payload, indexed.timeline[0], indexed.timeline[1])
			if localErr == nil {
				if result, parsed := parseShareTimeline(append([]byte("timeline "), raw...)); parsed && result.error == "" {
					if result.timeline {
						return result
					}
				} else {
					ok = false
				}
			} else {
				ok = false
			}
		}
	}
	if !ok {
		var offset int64 = -1
		err := scanModCard(ctx, payload, func(chunk []byte, length int, base int64) error {
			if pos := shareTimelineOffset(chunk); pos >= 0 && pos < length {
				offset = base + int64(pos)
				return io.EOF
			}
			return nil
		})
		if err != nil && !errors.Is(err, io.EOF) {
			defaultScene.error = err.Error()
			return defaultScene
		}
		if offset >= 0 {
			raw, err := shareSceneRead(payload, offset, min(shareTimelineMax+512, payload.Size()-offset))
			if err != nil {
				defaultScene.error = err.Error()
				return defaultScene
			}
			if result, parsed := parseShareTimeline(raw); parsed {
				if result.timeline || result.error != "" {
					return result
				}
			}
		}
	}
	motion := parseShareSceneMotion(ctx, payload)
	for _, source := range []string{"character_animation", "animated_item", "active_route"} {
		if motion[source] {
			defaultScene.sources = append(defaultScene.sources, source)
		}
	}
	if indexed.vmd != nil {
		if raw, e := shareSceneRead(payload, indexed.vmd[0], indexed.vmd[1]); e == nil && shareVMD.Match(raw) {
			defaultScene.sources = append(defaultScene.sources, "vmd")
		}
	} else {
		found := false
		_ = scanModCard(ctx, payload, func(chunk []byte, _ int, _ int64) error {
			if shareSceneHasVMD(chunk) {
				found = true
				return io.EOF
			}
			return nil
		})
		if found {
			defaultScene.sources = append(defaultScene.sources, "vmd")
		}
	}
	if len(defaultScene.sources) > 0 {
		defaultScene.bucket, defaultScene.classification = "动态姿势", "dynamic_pose"
	}
	return defaultScene
}

func shareTimelineOffset(raw []byte) int {
	for start := 0; start < len(raw); {
		i := bytes.Index(raw[start:], shareTimelineMarker)
		if i < 0 {
			return -1
		}
		pos := start + i
		start = pos + len(shareTimelineMarker)
		if bytes.Contains(raw[start:min(len(raw), pos+80)], shareSceneInfoMarker) {
			return pos
		}
	}
	return -1
}

func shareTimelineXML(raw []byte) ([]byte, error) {
	offset := shareTimelineOffset(raw)
	if offset < 0 {
		return nil, nil
	}
	return sceneInfoXML(raw[offset:])
}

func sceneInfoXML(raw []byte) ([]byte, error) {
	i := bytes.Index(raw, shareSceneInfoMarker)
	if i < 0 {
		return nil, errors.New("缺少 Timeline sceneInfo")
	}
	raw = raw[i+len(shareSceneInfoMarker):]
	root := bytes.Index(raw, []byte("<root"))
	if root < 0 {
		return nil, errors.New("缺少 Timeline XML 根元素")
	}
	raw = raw[root:]
	end := bytes.IndexByte(raw[:min(len(raw), 64<<10)], '>')
	if end < 0 {
		return nil, errors.New("Timeline XML 未结束")
	}
	if end > 0 && raw[end-1] == '/' {
		raw = raw[:end+1]
	} else {
		closeTag := []byte("</root>")
		p := bytes.Index(raw[end+1:], closeTag)
		if p < 0 {
			return nil, errors.New("Timeline XML 未结束")
		}
		raw = raw[:end+1+p+len(closeTag)]
	}
	return raw, nil
}

func parseShareTimeline(raw []byte) (shareSceneClass, bool) {
	out := shareSceneClass{bucket: "静态", classification: "static"}
	fail := func(text string) (shareSceneClass, bool) {
		out.error, out.classification = text, "unknown"
		return out, true
	}
	raw, err := shareTimelineXML(raw)
	if err != nil {
		return fail(err.Error())
	}
	if len(raw) == 0 {
		return out, false
	}
	decoder := xml.NewDecoder(bytes.NewReader(raw))
	key, tracks, character := false, false, false
	recognized := bytes.Contains(bytes.ToLower(raw[:min(len(raw), 64<<10)]), shareTimelineMarker)
	depth := 0
	for {
		token, err := decoder.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return fail(err.Error())
		}
		switch node := token.(type) {
		case xml.StartElement:
			depth++
			if depth == 1 {
				for _, attr := range node.Attr {
					if strings.Contains(strings.ToLower(attr.Value), "timeline") {
						recognized = true
					}
					if attr.Name.Local == "duration" {
						key = true
						if n, e := strconv.ParseFloat(attr.Value, 64); e == nil {
							out.duration, out.durationKnown = n, true
						}
					}
				}
			}
			if node.Name.Local == "interpolable" || node.Name.Local == "interpolableGroup" {
				tracks = true
			}
			if node.Name.Local == "interpolable" {
				for _, attr := range node.Attr {
					if (attr.Name.Local == "id" || attr.Name.Local == "name") && shareContains(strings.ToLower(attr.Value), "bone", "character", "animation") {
						character = true
					}
				}
			}
		case xml.EndElement:
			depth--
		}
	}
	if depth != 0 {
		return fail("Timeline XML 未结束")
	}
	if recognized || key && tracks {
		out.bucket, out.classification, out.timeline = "动态", "dynamic", true
		if character {
			out.classification = "animation"
		}
	}
	return out, true
}

func shareSceneRead(payload *io.SectionReader, at, length int64) ([]byte, error) {
	if at < 0 || at > payload.Size() || length < 0 || length > payload.Size()-at || length > shareTimelineMax+(1<<20) {
		return nil, errors.New("场景区块长度越界")
	}
	out := make([]byte, length)
	if length == 0 {
		return out, nil
	}
	_, err := payload.ReadAt(out, at)
	return out, err
}

type shareKKExIndex struct{ timeline, vmd, nodeNames, resolver *[2]int64 }

func shareSceneKKEx(ctx context.Context, payload *io.SectionReader) (shareKKExIndex, bool) {
	const chunkSize = 4 << 20
	var start int64 = -1
	var tail []byte
	marker := []byte("\x04KKEx")
	for end := payload.Size(); end > 0 && start < 0; {
		if ctx.Err() != nil {
			return shareKKExIndex{}, false
		}
		base := max(0, end-chunkSize)
		chunk, err := shareSceneRead(payload, base, end-base)
		if err != nil {
			return shareKKExIndex{}, false
		}
		window := append(chunk, tail...)
		for limit := len(window); limit > 0; {
			pos := bytes.LastIndex(window[:limit], marker)
			if pos < 0 {
				break
			}
			limit = pos
			at := base + int64(pos) + int64(len(marker))
			header, e := shareSceneRead(payload, at, 8)
			if e != nil {
				continue
			}
			dataLen := int64(int32(binary.LittleEndian.Uint32(header[4:])))
			if dataLen >= 0 && at+8+dataLen == payload.Size() {
				start = at + 8
				break
			}
		}
		tail = bytes.Clone(chunk[:min(len(chunk), len(marker)-1)])
		end = base
	}
	var result shareKKExIndex
	if start < 0 {
		return result, false
	}
	reader := newShareSceneCursor(ctx, payload)
	reader.jump(start)
	tag := reader.u8()
	var count int
	switch {
	case tag >= 0x80 && tag <= 0x8f:
		count = int(tag & 15)
	case tag == 0xde:
		count = int(reader.big(2))
	case tag == 0xdf:
		count = int(reader.big(4))
	default:
		return result, false
	}
	if count > cardMPMaxContainer {
		return result, false
	}
	for i := 0; i < count && reader.err == nil; i++ {
		keyStart := reader.pos
		reader.skipMP(0)
		keyEnd := reader.pos
		if keyEnd <= keyStart || keyEnd-keyStart > 4096 {
			return result, false
		}
		raw, err := shareSceneRead(payload, keyStart, keyEnd-keyStart)
		if err != nil {
			return result, false
		}
		key, err := mpDecode(raw)
		if err != nil {
			return result, false
		}
		reader.skipMP(0)
		value := [2]int64{keyEnd, reader.pos - keyEnd}
		if reader.err != nil {
			return result, false
		}
		switch strings.ToLower(mpText(key)) {
		case "timeline":
			if value[1] > shareTimelineMax+(1<<20) {
				return result, false
			}
			result.timeline = &value
		case "kkvmdplayextsave":
			if value[1] <= 8<<20 {
				result.vmd = &value
			}
		case "org.njaecha.plugins.treenodenaming":
			result.nodeNames = &value
		default:
			if isModResolverKey(mpText(key)) {
				result.resolver = &value
			}
		}
	}
	return result, reader.err == nil && reader.pos == payload.Size()
}

type shareSceneCursor struct {
	ctx     context.Context
	payload *io.SectionReader
	in      *bufio.Reader
	pos     int64
	err     error
}

func newShareSceneCursor(ctx context.Context, payload *io.SectionReader) *shareSceneCursor {
	return &shareSceneCursor{ctx: ctx, payload: payload, in: bufio.NewReader(io.NewSectionReader(payload, 0, payload.Size()))}
}
func (s *shareSceneCursor) jump(to int64) {
	if s.err != nil {
		return
	}
	if to < 0 || to > s.payload.Size() {
		s.err = io.ErrUnexpectedEOF
		return
	}
	s.in.Reset(io.NewSectionReader(s.payload, to, s.payload.Size()-to))
	s.pos = to
}
func (s *shareSceneCursor) read(out []byte) {
	if s.err != nil {
		return
	}
	_, s.err = io.ReadFull(s.in, out)
	if s.err == nil {
		s.pos += int64(len(out))
	}
}
func (s *shareSceneCursor) u8() byte { var b [1]byte; s.read(b[:]); return b[0] }
func (s *shareSceneCursor) i32() int32 {
	var b [4]byte
	s.read(b[:])
	return int32(binary.LittleEndian.Uint32(b[:]))
}
func (s *shareSceneCursor) f32() float64 { return float64(math.Float32frombits(uint32(s.i32()))) }
func (s *shareSceneCursor) big(width int) uint64 {
	var raw [8]byte
	s.read(raw[8-width:])
	return binary.BigEndian.Uint64(raw[:])
}
func (s *shareSceneCursor) skip(length int64) {
	if s.err != nil {
		return
	}
	if length < 0 || length > s.payload.Size()-s.pos {
		s.err = io.ErrUnexpectedEOF
		return
	}
	if length <= int64(s.in.Buffered()) {
		_, s.err = s.in.Discard(int(length))
		if s.err == nil {
			s.pos += length
		}
	} else {
		s.jump(s.pos + length)
	}
}
func (s *shareSceneCursor) variable() int64 {
	var n int64
	for shift := 0; shift < 35 && s.err == nil; shift += 7 {
		b := s.u8()
		n |= int64(b&127) << shift
		if b < 128 {
			return n
		}
	}
	if s.err == nil {
		s.err = errors.New("无效的场景字符串长度")
	}
	return 0
}
func (s *shareSceneCursor) str() {
	length := s.variable()
	if length > 1<<20 {
		s.err = errors.New("场景字符串过长")
	}
	s.skip(length)
}
func (s *shareSceneCursor) count(limit int) int {
	n := int(s.i32())
	if n < 0 || n > limit {
		s.err = errors.New("场景条目数量无效")
		return 0
	}
	return n
}
func (s *shareSceneCursor) skipMP(depth int) {
	if s.err != nil {
		return
	}
	if depth > cardMPMaxDepth {
		s.err = errors.New("场景插件索引嵌套过深")
		return
	}
	tag := s.u8()
	var n uint64
	switch {
	case tag <= 0x7f || tag >= 0xe0:
	case tag >= 0xa0 && tag <= 0xbf:
		s.skip(int64(tag & 31))
	case tag >= 0x90 && tag <= 0x9f:
		n = uint64(tag & 15)
	case tag >= 0x80 && tag <= 0x8f:
		n = uint64(tag&15) * 2
	default:
		switch tag {
		case 0xc0, 0xc2, 0xc3:
		case 0xcc, 0xd0:
			s.skip(1)
		case 0xcd, 0xd1:
			s.skip(2)
		case 0xca, 0xce, 0xd2:
			s.skip(4)
		case 0xcb, 0xcf, 0xd3:
			s.skip(8)
		case 0xc4, 0xd9:
			s.skip(int64(s.big(1)))
		case 0xc5, 0xda:
			s.skip(int64(s.big(2)))
		case 0xc6, 0xdb:
			s.skip(int64(s.big(4)))
		case 0xc7:
			s.skip(int64(s.big(1)) + 1)
		case 0xc8:
			s.skip(int64(s.big(2)) + 1)
		case 0xc9:
			s.skip(int64(s.big(4)) + 1)
		case 0xd4:
			s.skip(2)
		case 0xd5:
			s.skip(3)
		case 0xd6:
			s.skip(5)
		case 0xd7:
			s.skip(9)
		case 0xd8:
			s.skip(17)
		case 0xdc:
			n = s.big(2)
		case 0xdd:
			n = s.big(4)
		case 0xde:
			n = s.big(2) * 2
		case 0xdf:
			n = s.big(4) * 2
		default:
			s.err = fmt.Errorf("未知的场景插件数据类型 0x%x", tag)
		}
	}
	if n > 2*cardMPMaxContainer {
		s.err = errors.New("场景插件索引过大")
		return
	}
	for i := uint64(0); i < n && s.err == nil; i++ {
		if i%256 == 0 && s.ctx.Err() != nil {
			s.err = s.ctx.Err()
			break
		}
		s.skipMP(depth + 1)
	}
}

func shareSceneVersionCode(text string) int {
	parts := strings.Split(text, ".")
	if len(parts) > 4 {
		return -1
	}
	code := 0
	for i := 0; i < 4; i++ {
		part := 0
		if i < len(parts) {
			var e error
			part, e = strconv.Atoi(parts[i])
			if e != nil || part < 0 || part > 99 {
				return -1
			}
		}
		code = code*100 + part
	}
	return code
}

func parseShareSceneMotion(ctx context.Context, payload *io.SectionReader) map[string]bool {
	observed := map[string]bool{}
	s := newShareSceneCursor(ctx, payload)
	n := s.variable()
	if n < 1 || n > 64 {
		return observed
	}
	version := make([]byte, n)
	s.read(version)
	code := shareSceneVersionCode(string(version))
	if code < 0 {
		return observed
	}
	count := s.count(50000)
	for i := 0; i < count && s.err == nil; i++ {
		s.skip(4)
		object := s.i32()
		unit := map[string]bool{}
		s.objectMotion(code, object, 0, unit)
		if s.err == nil {
			for key := range unit {
				observed[key] = true
			}
		}
	}
	return observed
}

func (s *shareSceneCursor) children(code, depth int, observed map[string]bool) {
	for n := s.count(50000); n > 0 && s.err == nil; n-- {
		s.objectMotion(code, s.i32(), depth+1, observed)
	}
}
func (s *shareSceneCursor) pattern() { s.skip(4); s.str(); s.skip(1); s.str(); s.skip(4) }

func (s *shareSceneCursor) objectMotion(code int, object int32, depth int, observed map[string]bool) {
	if s.err != nil {
		return
	}
	if depth > 128 || s.ctx.Err() != nil {
		s.err = errors.New("场景对象扫描已停止")
		return
	}
	s.skip(45)
	switch object {
	case 0:
		s.skip(4)
		layout, err := readModCharacterLayout(s.payload, s.pos, true)
		if err != nil {
			s.err = err
			return
		}
		s.jump(layout.end)
		s.skip(int64(s.count(200000)) * 44)
		s.skip(int64(s.count(200000)) * 44)
		for groups := s.count(50000); groups > 0 && s.err == nil; groups-- {
			s.skip(4)
			s.children(code, depth, observed)
		}
		s.skip(4)
		a, b, c := s.i32(), s.i32(), s.i32()
		s.skip(8 + 4 + 5 + 4 + 1 + 40 + 6 + 8)
		if code >= 900 {
			s.skip(8)
		} else {
			s.skip(4)
		}
		speed := s.f32()
		s.skip(5)
		loop := s.u8() != 0
		s.skip(int64(s.count(200000)) * 12)
		s.skip(4 + 1 + 4 + 1)
		s.skip(int64(s.u8()))
		s.skip(8)
		s.skip(int64(s.i32()))
		s.skip(int64(s.i32()))
		progress := s.f32()
		s.skip(int64(s.count(200000)) * 8)
		s.skip(int64(s.count(200000)) * 8)
		if loop || (max(a, b, c) > 0 && math.Abs(speed) > 1e-6 && math.Abs(progress) > 1e-6) {
			observed["character_animation"] = true
		}
	case 1:
		a, b, c := s.i32(), s.i32(), s.i32()
		if code >= 1010100 {
			s.skip(4)
		}
		speed := s.f32()
		colors := 7
		if code >= 300 {
			colors++
		}
		for range colors {
			s.str()
		}
		for range 3 {
			s.pattern()
		}
		s.skip(4)
		if code >= 400 {
			s.str()
			s.skip(4)
		}
		if code >= 700 {
			s.str()
			s.skip(8)
		}
		if code >= 600 {
			s.pattern()
		}
		s.skip(1)
		for bones := s.count(200000); bones > 0 && s.err == nil; bones-- {
			s.str()
			s.skip(40)
		}
		if code >= 1000100 {
			s.skip(1)
		}
		progress := s.f32()
		if max(a, b, c) > 0 && math.Abs(speed) > 1e-6 && math.Abs(progress) > 1e-6 {
			observed["animated_item"] = true
		}
		s.children(code, depth, observed)
	case 2:
		s.skip(4 + 16 + 12 + 3)
	case 3:
		s.str()
		s.children(code, depth, observed)
	case 4:
		s.str()
		s.children(code, depth, observed)
		points := s.count(200000)
		width := 48
		if code == 1000300 {
			width++
		}
		if code >= 1000401 {
			width += 45
		}
		if code >= 1000402 {
			width++
		}
		s.skip(int64(points) * int64(width))
		if code >= 1000300 {
			if s.u8() != 0 {
				observed["active_route"] = true
			}
			s.skip(2)
		}
		if code >= 1000400 {
			s.skip(4)
		}
		if code >= 1000401 {
			s.str()
		}
	case 5:
		s.str()
		s.skip(1)
	case 7:
		s.skip(4)
		s.str()
		s.str()
		s.skip(4)
		s.skip(int64(s.i32()))
	default:
		s.err = fmt.Errorf("未知的场景对象类型 %d", object)
	}
}
