package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"io"
	"io/fs"
	"os"
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	modCardChunkSize = 4 << 20
	modCardLookahead = 512
)

var (
	modIDMarker      = regexp.MustCompile("(?i)ModID")
	modIDRecord      = regexp.MustCompile("(?i)^ModID[.\\x00-\\x20]*([^\\x00<>\\r\\n]{3,180}?)[.\\x00-\\x20]*Slot")
	modGUIDPattern   = regexp.MustCompile("(?i)\\b(?:com|org|net|jp|kk|kks|sideloader|illusionmods)[a-z0-9_.-]{5,}\\b")
	characterHeader  = regexp.MustCompile("【KoiKatuChara(?:Sun|SP|S)?】")
	characterMarker  = []byte("【KoiKatuChara")
	coordinateMarker = []byte("KKEx")
)

func readArchiveCardGUIDs(ctx context.Context, root *os.Root, rel string, info fs.FileInfo, meta *cardMetadata) (map[string]bool, error) {
	file, err := root.Open(rel)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	payload := io.NewSectionReader(file, meta.PNGBytes, info.Size()-meta.PNGBytes)
	return archiveCardGUIDs(ctx, payload, meta.Kind)
}

func archiveCardGUIDs(ctx context.Context, payload *io.SectionReader, kind string) (map[string]bool, error) {
	guids := map[string]bool{}
	switch kind {
	case "character":
		data, _, err := readModCharacter(payload, 0, false)
		if err != nil {
			return nil, err
		}
		if collectModStructured(data, "kkex", guids, 0) {
			return guids, nil
		}
	case "coordinate":
		if err := scanModCard(ctx, payload, func(chunk []byte, length int, offset int64) error {
			// The V2 regular-card reader always includes the strict raw
			// fallback for coordinates, even when the KKEx block has records.
			collectModIDRecords(chunk, length, guids, false)
			return visitModCoordinateKKEx(payload, chunk, length, offset, func(data any) { collectModExtSave(data, guids) })
		}); err != nil {
			return nil, err
		}
		return guids, nil
	case "scene":
		return archiveSceneGUIDs(ctx, payload)
	default:
		return nil, errors.New("未识别的卡片类型")
	}
	return guids, scanModIDRecords(ctx, payload, guids)
}

func visitModCoordinateKKEx(payload *io.SectionReader, chunk []byte, length int, offset int64, visit func(any)) error {
	for start := 0; start < length; {
		idx := bytes.Index(chunk[start:], coordinateMarker)
		if idx < 0 || start+idx >= length {
			break
		}
		start += idx + len(coordinateMarker)
		if start+8 > len(chunk) {
			continue
		}
		size := int64(binary.LittleEndian.Uint32(chunk[start+4 : start+8]))
		begin := offset + int64(start) + 8
		if size <= 0 || size >= cardMPMaxBlob || size > payload.Size()-begin {
			continue
		}
		raw, err := readModCardRange(payload, begin, size)
		if err != nil {
			return err
		}
		if data, err := mpDecode(raw); err == nil {
			visit(data)
		}
	}
	return nil
}

func scanModCard(ctx context.Context, payload *io.SectionReader, visit func([]byte, int, int64) error) error {
	buf := make([]byte, min(int64(modCardChunkSize+modCardLookahead), payload.Size()))
	for offset := int64(0); offset < payload.Size(); offset += modCardChunkSize {
		if err := ctx.Err(); err != nil {
			return err
		}
		length := int(min(int64(modCardChunkSize), payload.Size()-offset))
		chunk := buf[:min(int64(len(buf)), payload.Size()-offset)]
		if _, err := payload.ReadAt(chunk, offset); err != nil {
			return err
		}
		if err := visit(chunk, length, offset); err != nil {
			return err
		}
	}
	return ctx.Err()
}

func scanModIDRecords(ctx context.Context, payload *io.SectionReader, guids map[string]bool) error {
	return scanModCard(ctx, payload, func(chunk []byte, length int, _ int64) error {
		collectModIDRecords(chunk, length, guids, false)
		return nil
	})
}

func collectModIDRecords(raw []byte, length int, guids map[string]bool, formal bool) {
	source := modTextScan
	if formal {
		source = modBinaryRecovery
	}
	for start := 0; start < length; {
		location := modIDMarker.FindIndex(raw[start:])
		if location == nil || start+location[0] >= length {
			break
		}
		start += location[0]
		match := modIDRecord.FindSubmatch(raw[start:min(len(raw), start+modCardLookahead)])
		if len(match) > 0 {
			addModGUIDCandidate(guids, string(match[1]), source)
		}
		start += len("ModID")
	}
}

func archiveSceneGUIDs(ctx context.Context, payload *io.SectionReader) (map[string]bool, error) {
	guids := map[string]bool{}
	err := visitModSceneParts(ctx, payload, func(outside *io.SectionReader) error {
		return scanModIDRecords(ctx, outside, guids)
	}, func(data any) { collectModExtSave(data, guids) })
	for guid := range guids {
		if scenePluginGUID(guid) {
			delete(guids, guid)
		}
	}
	return guids, err
}

func visitModSceneParts(ctx context.Context, payload *io.SectionReader, studio func(*io.SectionReader) error, embedded func(any)) error {
	return visitModScenePartsWith(ctx, payload, studio, embedded, readModCharacter)
}

func visitModScenePartsWith(ctx context.Context, payload *io.SectionReader, studio func(*io.SectionReader) error, embedded func(any),
	read func(*io.SectionReader, int64, bool) (any, int64, error)) error {
	header, err := readModCardRange(payload, 0, min(64, payload.Size()))
	if err != nil {
		return err
	}
	if sceneVersion(header) == "" {
		return errors.New("无法读取场景卡头")
	}
	// Discover embedded cards in file order and scan only the surrounding Studio
	// data for raw ModID records. Inside a character only its KKEx UAR records count.
	scanFrom := int64(0)
	err = scanModCard(ctx, payload, func(chunk []byte, length int, offset int64) error {
		for start := 0; start < length; {
			index := bytes.Index(chunk[start:], characterMarker)
			if index < 0 || start+index >= length {
				break
			}
			marker := offset + int64(start+index)
			start += index + len(characterMarker)
			cardStart := marker - 5
			if cardStart < scanFrom {
				continue
			}
			data, cardEnd, err := read(payload, cardStart, true)
			if err != nil {
				if cardEnd > 0 {
					return err
				}
				continue
			}
			outside := io.NewSectionReader(payload, scanFrom, cardStart-scanFrom)
			if err := studio(outside); err != nil {
				return err
			}
			embedded(data)
			scanFrom = cardEnd
		}
		return nil
	})
	if err != nil {
		return err
	}
	return studio(io.NewSectionReader(payload, scanFrom, payload.Size()-scanFrom))
}

func scenePluginGUID(guid string) bool {
	if strings.ContainsRune("!-#%&", rune(guid[0])) {
		return true
	}
	for _, part := range strings.FieldsFunc(guid, func(r rune) bool { return r == '.' || r == '-' || r == '_' }) {
		switch part {
		case "bepinex", "abmdata", "abmplugin", "blendshapecreator", "clothingblendshape":
			return true
		}
	}
	return false
}

func readModCardRange(payload *io.SectionReader, offset, size int64) ([]byte, error) {
	if offset < 0 || size < 0 || size > payload.Size()-offset || size > cardMPMaxBlob {
		return nil, errors.New("卡片区块长度越界")
	}
	data := make([]byte, size)
	if len(data) != 0 {
		if _, err := payload.ReadAt(data, offset); err != nil {
			return nil, err
		}
	}
	return data, nil
}

func readModCharacter(payload *io.SectionReader, start int64, embedded bool) (any, int64, error) {
	return readModCharacterBlock(payload, start, embedded, "KKEx")
}

func readModCharacterBlock(payload *io.SectionReader, start int64, embedded bool, nameOfBlock string) (any, int64, error) {
	return readModCharacterBlockWith(payload, start, embedded, nameOfBlock, func(block *io.SectionReader) (any, error) {
		raw, err := readModCardRange(block, 0, block.Size())
		if err != nil {
			return nil, err
		}
		return mpDecode(raw)
	})
}

func readModCharacterBlockWith(payload *io.SectionReader, start int64, embedded bool, nameOfBlock string, decode func(*io.SectionReader) (any, error)) (any, int64, error) {
	layout, err := readModCharacterLayout(payload, start, embedded)
	if err != nil {
		return nil, 0, err
	}
	list, err := readModCharacterIndex(payload, layout)
	if err != nil {
		return nil, layout.end, err
	}
	for _, entry := range list {
		block, ok := entry.(map[string]any)
		if !ok || mpText(block["name"]) != nameOfBlock {
			continue
		}
		section, err := layout.block(payload, block)
		if err != nil || section.Size() == 0 {
			return nil, layout.end, err
		}
		data, err := decode(section)
		return data, layout.end, err
	}
	return nil, layout.end, nil
}

type modCharacterLayout struct {
	header, version       string
	product               uint32
	start, end            int64
	faceStart, faceSize   int64
	indexStart, indexSize int64
	dataStart, dataSize   int64
}

func readModCharacterLayout(payload *io.SectionReader, start int64, embedded bool) (modCharacterLayout, error) {
	var out modCharacterLayout
	errFormat := errors.New("无法解析角色卡区块")
	header, err := readModCardRange(payload, start, min(272, payload.Size()-start))
	if err != nil {
		return out, err
	}
	if len(header) < 5 || (embedded && binary.LittleEndian.Uint32(header[:4]) > 10000) {
		return out, errFormat
	}
	pos := 4
	readString := func() ([]byte, bool) {
		if pos >= len(header) {
			return nil, false
		}
		size := int(header[pos])
		pos++
		if size == 0 || size > 127 || size > len(header)-pos {
			return nil, false
		}
		value := header[pos : pos+size]
		pos += size
		return value, true
	}
	name, ok := readString()
	if !ok || !characterHeader.Match(name) {
		return out, errFormat
	}
	version, ok := readString()
	if !ok || pos+4 > len(header) {
		return out, errFormat
	}
	faceStart := start + int64(pos) + 4
	faceSize := int64(binary.LittleEndian.Uint32(header[pos : pos+4]))
	if embedded {
		if faceSize < 8 {
			return out, errFormat
		}
		signature, err := readModCardRange(payload, faceStart, 8)
		if err != nil || string(signature) != "\x89PNG\r\n\x1a\n" {
			return out, errFormat
		}
	}
	indexLength, err := readModCardRange(payload, faceStart+faceSize, 4)
	if err != nil {
		return out, err
	}
	indexStart := faceStart + faceSize + 4
	indexSize := int64(binary.LittleEndian.Uint32(indexLength))
	dataLength, err := readModCardRange(payload, indexStart+indexSize, 8)
	if err != nil {
		return out, err
	}
	dataStart := indexStart + indexSize + 8
	dataSize := binary.LittleEndian.Uint64(dataLength)
	if dataSize > uint64(payload.Size()-dataStart) {
		return out, errFormat
	}
	return modCharacterLayout{
		header: string(name), version: string(version), product: binary.LittleEndian.Uint32(header[:4]),
		start: start, end: dataStart + int64(dataSize), faceStart: faceStart, faceSize: faceSize,
		indexStart: indexStart, indexSize: indexSize, dataStart: dataStart, dataSize: int64(dataSize),
	}, nil
}

func readModCharacterIndex(payload *io.SectionReader, layout modCharacterLayout) ([]any, error) {
	index, err := readModCardRange(payload, layout.indexStart, layout.indexSize)
	if err != nil {
		return nil, err
	}
	decoded, err := mpDecode(index)
	if err != nil {
		return nil, err
	}
	info, _ := decoded.(map[string]any)
	list, ok := info["lstInfo"].([]any)
	if !ok {
		return nil, errors.New("无法解析角色卡区块")
	}
	return list, nil
}

func (layout modCharacterLayout) block(payload *io.SectionReader, block map[string]any) (*io.SectionReader, error) {
	position, positionOK := mpInt(block["pos"])
	size, sizeOK := mpInt(block["size"])
	if !positionOK || !sizeOK || position < 0 || size < 0 || int64(position) > layout.dataSize || int64(size) > layout.dataSize-int64(position) {
		return nil, errors.New("无法解析角色卡区块")
	}
	return io.NewSectionReader(payload, layout.dataStart+int64(position), int64(size)), nil
}

func collectModExtSave(data any, guids map[string]bool) {
	plugins, _ := data.(map[string]any)
	for key, plugin := range plugins {
		if isModResolverKey(key) {
			collectModPluginData(plugin, guids, 0)
		}
	}
}

func isModResolverKey(key string) bool {
	switch strings.ToLower(strings.TrimSpace(key)) {
	case "com.bepis.sideloader.universalautoresolver", "ec.core.sideloader.universalautoresolver":
		return true
	}
	return false
}

func collectModStructured(value any, source string, guids map[string]bool, depth int) (formal bool) {
	if depth > cardMPMaxDepth {
		return false
	}
	pluginList := strings.Contains(source, "pluginlist")
	zipmodSource := !pluginList && (strings.Contains(source, "universalautoresolver") || strings.Contains(source, "uar_") ||
		strings.Contains(source, "uar:") || strings.Contains(source, "uar modid") || strings.Contains(source, "modid"))
	collectText := func(text string) {
		for _, guid := range modGUIDPattern.FindAllString(text, -1) {
			addModGUID(guids, guid, false)
		}
	}
	switch data := value.(type) {
	case map[string]any:
		if !pluginList {
			for _, key := range []string{"modid", "mod_id", "guid", "modguid", "modguidid"} {
				if entry, ok := modMapValue(data, key); ok {
					if key != "guid" || zipmodSource {
						addModGUID(guids, modGUIDText(entry), false)
					}
					break
				}
			}
		}
		if info, _ := modMapValue(data, "info"); info != nil {
			if records, ok := info.([]any); ok {
				for _, record := range records {
					if raw, ok := record.([]byte); ok {
						resolved := map[string]bool{}
						collectModResolveInfo(raw, resolved, 0)
						// Other plugins can also have an "info" array. Only a
						// resolver's own entries are evidence for a short ID.
						if !zipmodSource {
							for guid := range resolved {
								if shortModID(guid) {
									delete(resolved, guid)
								}
							}
						}
						for guid := range resolved {
							guids[guid] = true
						}
						if len(resolved) > 0 {
							formal = true
							continue
						}
					}
					formal = collectModStructured(record, "uar_info", guids, depth+1) || formal
				}
			}
		}
		for key, entry := range data {
			if isModResolverKey(key) {
				resolved := map[string]bool{}
				collectModPluginData(entry, resolved, 0)
				for guid := range resolved {
					guids[guid] = true
				}
				formal = formal || len(resolved) > 0
			} else {
				formal = collectModStructured(entry, source+":"+strings.ToLower(key), guids, depth+1) || formal
			}
		}
	case []any:
		for _, entry := range data {
			formal = collectModStructured(entry, source, guids, depth+1) || formal
		}
	case []byte:
		if decoded, err := mpDecode(data); err == nil {
			formal = collectModStructured(decoded, source+":msgpack", guids, depth+1)
		}
		if zipmodSource {
			collectText(string(data))
		}
	case string:
		if zipmodSource {
			collectText(data)
		}
	}
	return formal
}

func collectModPluginData(value any, guids map[string]bool, depth int) {
	if depth > cardMPMaxDepth {
		return
	}
	switch wrapper := value.(type) {
	case map[string]any:
		if payload, ok := modMapValue(wrapper, "1", "data"); ok {
			value = payload
		}
	case []any:
		if len(wrapper) >= 2 {
			value = wrapper[1]
		} else if len(wrapper) == 1 {
			value = wrapper[0]
		}
	}
	switch data := value.(type) {
	case []byte:
		if parsed, err := mpDecode(data); err == nil {
			collectModPluginData(parsed, guids, depth+1)
		}
	case map[string]any:
		if info, ok := modMapValue(data, "info"); ok {
			if items, ok := info.([]any); ok {
				for _, entry := range items {
					collectModResolveInfo(entry, guids, 0)
				}
			} else {
				collectModResolveInfo(info, guids, 0)
			}
		}
	case []any:
		for _, entry := range data {
			collectModResolveInfo(entry, guids, 0)
		}
	}
}

func modMapValue(data map[string]any, names ...string) (any, bool) {
	for _, name := range names {
		if value, ok := data[name]; ok {
			return value, true
		}
		for field, value := range data {
			if strings.EqualFold(field, name) {
				return value, true
			}
		}
	}
	return nil, false
}

func collectModResolveInfo(value any, guids map[string]bool, depth int) bool {
	if depth > cardMPMaxDepth {
		return false
	}
	switch data := value.(type) {
	case []byte:
		if decoded, err := mpDecode(data); err == nil && collectModResolveInfo(decoded, guids, depth+1) {
			return true
		}
		if len(data) > 8 {
			if end := bytes.Index(data[8:], []byte("\xa4Slot")); end > 0 {
				addModGUIDCandidate(guids, string(data[8:8+end]), modBinaryRecovery)
			}
		}
		collectModIDRecords(data, len(data), guids, true)
	case []any:
		if len(data) > 0 {
			return addModGUID(guids, modGUIDText(data[0]), true)
		}
	case map[string]any:
		if value, ok := modMapValue(data, "modid", "mod_id", "modguid", "modguidid"); ok {
			return addModGUID(guids, modGUIDText(value), true)
		}
	}
	return false
}

func modGUIDText(value any) string {
	switch value := value.(type) {
	case string:
		return value
	case []byte:
		return string(value)
	default:
		return ""
	}
}

type modIDSource uint8

const (
	modTextScan modIDSource = iota
	modBinaryRecovery
	modResolverID
)

func addModGUID(guids map[string]bool, raw string, formal bool) bool {
	if formal {
		return addModGUIDCandidate(guids, raw, modResolverID)
	}
	return addModGUIDCandidate(guids, raw, modTextScan)
}

func modIDAlnum(guid string) int {
	n := 0
	for _, r := range guid {
		if unicode.IsLetter(r) || unicode.IsNumber(r) {
			n++
		}
	}
	return n
}

func shortModID(guid string) bool { return modIDAlnum(guid) < 6 }

// An explicit Sideloader ResolveInfo.ModID can be as short as one letter.
// A binary recovery or text scan needs stronger evidence to avoid reporting
// arbitrary strings from textures and unrelated plugins as missing mods.
func addModGUIDCandidate(guids map[string]bool, raw string, source modIDSource) bool {
	guid := strings.Trim(strings.ToLower(strings.ToValidUTF8(raw, "")), "\x00\r\n\t .,;:'\"{}()<>/\\")
	if inner, ok := strings.CutPrefix(guid, "["); ok {
		if inner, ok := strings.CutSuffix(inner, "]"); ok && strings.TrimSpace(inner) != "" && !strings.ContainsAny(inner, "[]") {
			guid = strings.TrimSpace(inner)
		}
	}
	if strings.Count(guid, ".") >= 2 {
		for _, suffix := range []string{".slot", ".localslot", ".categoryno", ".property", ".modid"} {
			if trimmed, ok := strings.CutSuffix(guid, suffix); ok {
				guid = trimmed
				break
			}
		}
	}
	length := utf8.RuneCountInString(guid)
	if length == 0 || length > 180 || (source == modTextScan && (length < 8 || !strings.Contains(guid, "."))) || strings.HasPrefix(guid, "com.bepis.sideloader") {
		return false
	}
	switch guid {
	case "modid", "slot", "localslot", "property", "categoryno", "parameter", "coordinate", "status", "custom", "about", "info", "lstinfo", "version",
		"com.bepis.bepinex.sideloader", "com.deathweasel.bepinex.materialeditor", "com.deathweasel.bepinex.accessorystates",
		"com.deathweasel.bepinex.dynamicboneeditor", "com.deathweasel.bepinex.pushup", "com.deathweasel.bepinex.uncensorselector",
		"com.jim60105.koiclothesoverlayx", "com.jim60105.koiskinoverlayx":
		return false
	}
	if n := modIDAlnum(guid); n == 0 || source != modResolverID && n < 6 {
		return false
	}
	guids[guid] = true
	return true
}
