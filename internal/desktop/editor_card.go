package desktop

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"image/png"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

const editorMaxCardBytes = 384 << 20

var errEditorTruncated = errors.New("角色卡数据被截断，仅可查看，无法保存或转换。")

type editorBlock struct {
	name, version string
	pos, size     int
	raw           []byte
	index         *editorMP
	data          *editorMP
	changed       bool
	removed       bool
	parseError    string
}
type editorCard struct {
	// Supplied by the active preview, never parsed from card data.
	meRoot                                 string
	path                                   string
	file                                   shareInputFile
	token                                  string
	product                                int32
	header, version                        string
	game                                   string
	width, height                          int
	truncated                              bool
	preview, face, indexRaw, payload, tail []byte
	index                                  *editorMP
	blocks                                 []*editorBlock
}

func readEditorCard(path string) (*editorCard, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return nil, err
	}
	if !strings.EqualFold(filepath.Ext(input.rel), ".png") {
		return nil, errors.New("请选择 PNG 角色卡")
	}
	if input.info.Size() < 33 || input.info.Size() > editorMaxCardBytes {
		return nil, errors.New("角色卡大小超出编辑器可处理范围")
	}
	file, err := input.open()
	if err != nil {
		return nil, err
	}
	defer file.Close()
	data := make([]byte, int(input.info.Size()))
	if _, err = io.ReadFull(file, data); err != nil {
		return nil, err
	}
	after, err := file.Stat()
	if err != nil || !after.ModTime().Equal(input.info.ModTime()) || after.Size() != input.info.Size() {
		return nil, errors.New("读取期间角色卡发生变化，请重新打开")
	}
	result, err := parseEditorCard(data)
	if err != nil {
		return nil, err
	}
	digest := sha256.Sum256(data)
	result.token = hex.EncodeToString(digest[:])
	result.path, result.file = input.path(), input
	return result, nil
}

func editorPNGSize(data []byte) (int, error) {
	if len(data) < 33 || !bytes.Equal(data[:8], []byte("\x89PNG\r\n\x1a\n")) || string(data[12:16]) != "IHDR" {
		return 0, errors.New("不是有效 PNG")
	}
	for offset := 8; offset+12 <= len(data); {
		size := int64(binary.BigEndian.Uint32(data[offset : offset+4]))
		if size > int64(len(data)-offset-12) {
			break
		}
		end := offset + int(size) + 12
		if string(data[offset+4:offset+8]) == "IEND" && size == 0 {
			return end, nil
		}
		offset = end
	}
	return 0, errors.New("PNG 缺少结束块")
}

type editorBuffer struct {
	data []byte
	at   int
}

func (b *editorBuffer) take(n int) ([]byte, error) {
	if n < 0 || n > len(b.data)-b.at {
		return nil, io.ErrUnexpectedEOF
	}
	out := b.data[b.at : b.at+n]
	b.at += n
	return out, nil
}
func (b *editorBuffer) spanSize(width int) (uint64, error) {
	value, err := b.take(width)
	if err != nil {
		return 0, err
	}
	var n uint64
	switch width {
	case 1:
		n = uint64(value[0])
		if n > 127 {
			return 0, errors.New("卡头字符串过长")
		}
	case 4:
		n = uint64(binary.LittleEndian.Uint32(value))
	case 8:
		n = binary.LittleEndian.Uint64(value)
	}
	return n, nil
}

func (b *editorBuffer) span(width int) ([]byte, error) {
	n, err := b.spanSize(width)
	if err != nil {
		return nil, err
	}
	if n > uint64(len(b.data)-b.at) {
		return nil, io.ErrUnexpectedEOF
	}
	return b.take(int(n))
}

func parseEditorCard(data []byte) (*editorCard, error) {
	n, err := editorPNGSize(data)
	if err != nil {
		return nil, err
	}
	config, err := png.DecodeConfig(bytes.NewReader(data[:n]))
	if err != nil || config.Width < 1 || config.Height < 1 {
		return nil, errors.New("角色卡图片无效")
	}
	c := &editorCard{preview: data[:n], width: config.Width, height: config.Height}
	b := editorBuffer{data: data[n:]}
	product, err := b.take(4)
	if err != nil {
		return nil, errors.New("这张 PNG 不包含角色卡数据")
	}
	c.product = int32(binary.LittleEndian.Uint32(product))
	header, err := b.span(1)
	if err != nil || !bytes.Contains(header, []byte("KoiKatuChara")) {
		return nil, errors.New("只支持 KK / KKS 角色卡")
	}
	c.header = string(header)
	c.game = "kk"
	if strings.Contains(c.header, "KoiKatuCharaSun") {
		c.game = "kks"
	}
	version, err := b.span(1)
	if err != nil {
		return nil, fmt.Errorf("角色卡版本：%w", err)
	}
	c.version = string(version)
	if c.face, err = b.span(4); err != nil {
		return nil, fmt.Errorf("角色卡头像数据：%w", err)
	}
	if c.indexRaw, err = b.span(4); err != nil {
		return nil, fmt.Errorf("角色卡块索引：%w", err)
	}
	payloadSize, err := b.spanSize(8)
	if err != nil {
		return nil, fmt.Errorf("角色卡块数据：%w", err)
	}
	if payloadSize > editorMaxCardBytes {
		return nil, errors.New("角色卡块数据超出编辑器可处理范围")
	}
	available := len(b.data) - b.at
	c.truncated = int(payloadSize) > available
	c.payload, _ = b.take(min(int(payloadSize), available))
	c.tail = b.data[b.at:]
	c.index, err = decodeEditorMP(c.indexRaw)
	if err != nil {
		return nil, fmt.Errorf("角色卡块索引：%w", err)
	}
	items := c.index.at("lstInfo")
	if items == nil || items.kind != 'a' || len(items.items) == 0 {
		return nil, errors.New("角色卡缺少有效块索引")
	}
	names := map[string]bool{}
	for _, item := range items.items {
		block := &editorBlock{name: item.at("name").text(), version: item.at("version").text(), index: item}
		start, present := item.at("pos").integer()
		size, known := item.at("size").integer()
		if block.name == "" || names[block.name] || !present || !known || start < 0 || size < 0 || start > int(payloadSize) || size > int(payloadSize)-start {
			return nil, errors.New("角色卡块索引重名或越界")
		}
		names[block.name] = true
		block.pos, block.size = start, size
		if start+size > len(c.payload) {
			block.parseError = "卡片在此数据块完成前截断"
		} else {
			block.raw = c.payload[start : start+size]
			switch block.name {
			case "Parameter", "About", "Status", "KKEx":
				block.data, err = decodeEditorMP(block.raw)
				if err != nil {
					block.parseError = err.Error()
				}
			}
		}
		c.blocks = append(c.blocks, block)
	}
	at := 0
	for _, block := range c.sortedBlocks() {
		if block.pos < at {
			return nil, errors.New("角色卡数据块重叠")
		}
		at = block.pos + block.size
	}
	p := c.block("Parameter")
	if p == nil || p.data == nil || p.data.kind != 'm' {
		return nil, errors.New("无法读取 Parameter 角色字段")
	}
	return c, nil
}

func (c *editorCard) block(name string) *editorBlock {
	for _, block := range c.blocks {
		if block.name == name && !block.removed {
			return block
		}
	}
	return nil
}
func (c *editorCard) sortedBlocks() []*editorBlock {
	blocks := slices.Clone(c.blocks)
	slices.SortStableFunc(blocks, func(a, b *editorBlock) int { return a.pos - b.pos })
	return blocks
}
func (c *editorCard) add(name, version string, value *editorMP) {
	index := mpEditorMap()
	index.set("name", mpEditorValue(name))
	index.set("version", mpEditorValue(version))
	c.blocks = append(c.blocks, &editorBlock{name: name, version: version, index: index, data: value, pos: len(c.payload), changed: true})
}
func (c *editorCard) build(preview []byte) ([]byte, error) {
	return c.buildInto(preview, func(size int) ([]byte, error) {
		return make([]byte, size), nil
	})
}

// A cross-edition preview builds directly into its short-lived shared
// memory. Use exactly the same serialization and verification as the editor.
func (c *editorCard) buildInto(preview []byte, allocate func(int) ([]byte, error)) ([]byte, error) {
	if c.truncated {
		return nil, errEditorTruncated
	}
	if len(preview) == 0 {
		preview = c.preview
	}
	payload := make([][]byte, 0, len(c.blocks)*2+1)
	payloadSize := 0
	encoded := map[string][]byte{}
	indexDirty := false
	offset := 0
	for _, block := range c.sortedBlocks() {
		if gap := c.payload[offset:block.pos]; len(gap) > 0 {
			payload = append(payload, gap)
			payloadSize += len(gap)
		}
		offset = block.pos + block.size
		if block.removed {
			indexDirty = true
			continue
		}
		raw := block.raw
		if block.changed {
			raw = block.data.append(nil)
			encoded[block.name] = raw
			indexDirty = true
		}
		p, _ := block.index.at("pos").integer()
		s, _ := block.index.at("size").integer()
		if p != payloadSize || s != len(raw) {
			block.index.set("pos", mpEditorValue(payloadSize))
			block.index.set("size", mpEditorValue(len(raw)))
			indexDirty = true
		}
		if block.index.at("version").text() != block.version {
			block.index.set("version", mpEditorValue(block.version))
			indexDirty = true
		}
		payload = append(payload, raw)
		payloadSize += len(raw)
	}
	payload = append(payload, c.payload[offset:])
	payloadSize += len(c.payload) - offset
	rawIndex := c.indexRaw
	if indexDirty {
		items := &editorMP{kind: 'a'}
		for _, block := range c.blocks {
			if !block.removed {
				items.items = append(items.items, block.index)
			}
		}
		c.index.set("lstInfo", items)
		rawIndex = c.index.append(nil)
	}
	if len(c.header) > 127 || len(c.version) > 127 {
		return nil, errors.New("角色卡头部过长")
	}
	const framingSize = 4 + 1 + 1 + 4 + 4 + 8
	cardSize := framingSize + len(preview) + len(c.header) + len(c.version) + len(c.face) + len(rawIndex) + payloadSize + len(c.tail)
	if cardSize > editorMaxCardBytes {
		return nil, errors.New("生成后的角色卡超过大小上限")
	}
	storage, err := allocate(cardSize)
	if err != nil {
		return nil, err
	}
	if len(storage) != cardSize {
		return nil, io.ErrShortBuffer
	}
	result := storage[:0:cardSize]
	result = append(result, preview...)
	result = binary.LittleEndian.AppendUint32(result, uint32(c.product))
	result = append(append(result, byte(len(c.header))), c.header...)
	result = append(append(result, byte(len(c.version))), c.version...)
	result = binary.LittleEndian.AppendUint32(result, uint32(len(c.face)))
	result = append(result, c.face...)
	result = binary.LittleEndian.AppendUint32(result, uint32(len(rawIndex)))
	result = append(result, rawIndex...)
	result = binary.LittleEndian.AppendUint64(result, uint64(payloadSize))
	for _, chunk := range payload {
		result = append(result, chunk...)
	}
	result = append(result, c.tail...)
	if len(result) != cardSize {
		return nil, errors.New("角色卡序列化长度不一致")
	}
	parsed, err := parseEditorCard(result)
	if err != nil {
		return nil, fmt.Errorf("写回验证失败：%w", err)
	}
	if parsed.truncated {
		return nil, fmt.Errorf("写回验证失败：%w", errEditorTruncated)
	}
	if parsed.header != c.header || parsed.version != c.version {
		return nil, errors.New("写回验证失败：卡头不一致")
	}
	for _, block := range c.blocks {
		other := parsed.block(block.name)
		if block.removed {
			if other != nil {
				return nil, errors.New("写回验证失败：保留了应移除的块")
			}
			continue
		}
		if other == nil || other.version != block.version {
			return nil, fmt.Errorf("写回后缺少 %s", block.name)
		}
		expected := block.raw
		if block.changed {
			expected = encoded[block.name]
		}
		if !bytes.Equal(other.raw, expected) {
			return nil, fmt.Errorf("写回后 %s 不一致", block.name)
		}
	}
	return result, nil
}

func editorLoadVersion(path, token string) (*editorCard, error) {
	card, err := readEditorCard(path)
	if err != nil {
		return nil, err
	}
	if token == "" || card.token != token {
		return nil, errors.New("原卡文件已变化，请重新载入后再操作")
	}
	return card, nil
}

func editorVerifiedPut(path string, data []byte, replace bool) error {
	if !replace {
		return shareWriteNew(path, func(f *os.File) error { return editorVerifyStaged(f, data) })
	}
	parent := filepath.Dir(path)
	f, err := os.CreateTemp(parent, ".onion-editor-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	err = editorVerifyStaged(f, data)
	if err == nil {
		err = f.Sync()
	}
	err = errors.Join(err, f.Close())
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

func editorVerifyStaged(file *os.File, data []byte) error {
	if _, err := file.Write(data); err != nil {
		return err
	}
	if _, err := file.Seek(0, io.SeekStart); err != nil {
		return err
	}
	buf := make([]byte, 256<<10)
	for offset := 0; offset < len(data); {
		n := min(len(buf), len(data)-offset)
		if _, err := io.ReadFull(file, buf[:n]); err != nil {
			return err
		}
		if !bytes.Equal(buf[:n], data[offset:offset+n]) {
			return errors.New("角色卡文件写入校验失败")
		}
		offset += n
	}
	return nil
}
