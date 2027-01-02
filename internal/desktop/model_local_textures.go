package desktop

import (
	"bufio"
	"bytes"
	"encoding/hex"
	"errors"
	"fmt"
	"image"
	"io"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
)

const localMEKey = "LOCAL_TextureDictionary"

// Card data supplies only a texture ID and a 16-digit lookup key. Paths
// come exclusively from the active game's installation and ME config.
func localMEFolder(root string) string {
	if root == "" {
		return ""
	}
	fallback := filepath.Join(root, "UserData", "MaterialEditor", "_LocalTextures")
	cfg, err := shareSingleFile(filepath.Join(root, "BepInEx", "config", editorMaterialID+".cfg"))
	if err != nil || cfg.info.Size() > 1<<20 {
		return fallback
	}
	f, err := cfg.open()
	if err != nil {
		return fallback
	}
	defer f.Close()
	inTextures := false
	scanner := bufio.NewScanner(io.LimitReader(f, 1<<20))
	for scanner.Scan() {
		line := strings.TrimSpace(strings.TrimPrefix(scanner.Text(), "\ufeff"))
		if strings.HasPrefix(line, "[") {
			inTextures = strings.EqualFold(line, "[Textures]")
			continue
		}
		key, value, ok := strings.Cut(line, "=")
		if !ok || !inTextures || !strings.EqualFold(strings.TrimSpace(key), "Local Texture Path Override") {
			continue
		}
		dir := strings.Trim(strings.TrimSpace(value), `"`)
		if dir == "" {
			return fallback
		}
		if !filepath.IsAbs(dir) {
			dir = filepath.Join(root, dir)
		}
		return filepath.Clean(dir)
	}
	return fallback
}

type ModelLocalTextures struct {
	Directory string              `json:"directory"`
	Total     int                 `json:"total"`
	Missing   []ModelTextureIssue `json:"missing"`
}

type ModelTextureIssue struct {
	File     string `json:"file"`
	Material string `json:"material"`
}

// A fresh lookup per open or export lets users supply missing files without
// restarting. Coordinate IDs are independent even when their hashes match.
type localME struct {
	root      string
	report    *ModelLocalTextures
	files     map[string]*localMEFile
	remaining int64
}
type localMEFile struct {
	input  shareInputFile
	data   []byte
	failed bool
}

func (l *localME) init() {
	if l.report != nil {
		return
	}
	l.report = &ModelLocalTextures{Directory: localMEFolder(l.root)}
	l.files = make(map[string]*localMEFile)
	l.remaining = editorMaxCardBytes
}

func localMEHash(value *editorMP) string {
	hash := value.key()
	if len(hash) != 16 {
		return ""
	}
	if _, err := hex.DecodeString(hash); err != nil {
		return ""
	}
	return strings.ToUpper(hash)
}

func (l *localME) lookup(hash string, load, export bool) ([]byte, bool) {
	if !filepath.IsAbs(l.root) || hash == "" {
		return nil, false
	}
	l.init()
	file, known := l.files[hash]
	if !known {
		file = &localMEFile{}
		l.files[hash] = file
		for _, ext := range []string{".png", ".jpg", ".jpeg", ".webp", ".apng"} {
			input, err := shareSingleFile(filepath.Join(l.report.Directory, "ME_LocalTex_"+hash+ext))
			if err != nil {
				continue
			}
			if file.input.info != nil {
				file.failed = true
				break
			}
			file.input = input
		}
		if file.input.info == nil || file.input.info.Size() < 12 || file.input.info.Size() > 48<<20 {
			file.failed = true
		}
	}
	if file.failed {
		return nil, false
	}
	if !load {
		return nil, true
	}
	size := file.input.info.Size()
	if size > l.remaining {
		return nil, false
	}
	// The renderer and serializer allocate by ID, even for repeated hashes.
	l.remaining -= size
	if file.data != nil {
		return file.data, true
	}
	file.failed = true
	f, err := file.input.open()
	if err != nil {
		return nil, false
	}
	defer f.Close()
	raw := make([]byte, int(size))
	if _, err = io.ReadFull(f, raw); err != nil {
		return nil, false
	}
	format, w, h := editorImageInfo(raw)
	if format == "" || w > 8192 || h > 8192 {
		return nil, false
	}
	// Some ME exports leave stale buffer contents after IEND. Only the
	// PNG stream belongs in the preview or a newly embedded card.
	if format == "PNG" {
		end, err := editorPNGSize(raw)
		if err != nil {
			return nil, false
		}
		raw = raw[:end]
	}
	if export {
		if _, _, err = image.Decode(bytes.NewReader(raw)); err != nil {
			return nil, false
		}
	}
	file.data, file.failed = raw, false
	return raw, true
}

// Extend a private dictionary, never the parsed card. Only read pixels
// for the selected outfit in preview. A portable copy needs every outfit.
func (l *localME) resolve(fields, embedded *editorMP, ids map[string]bool, export bool) (*editorMP, error) {
	if l == nil || !filepath.IsAbs(l.root) || fields.at(localMEKey) == nil {
		return embedded, nil
	}
	local, err := garmentTable(fields, localMEKey, 'm')
	if err != nil || len(local.pairs) > 16384 {
		return embedded, errGarmentMaterial
	}
	if len(local.pairs) == 0 {
		return embedded, nil
	}
	l.init()
	dict := mpEditorMap()
	seen := make(map[int]bool)
	if embedded != nil {
		if embedded.kind != 'm' && embedded.value != nil {
			return embedded, errGarmentMaterial
		}
		dict.pairs = append(dict.pairs, embedded.pairs...)
		for _, pair := range embedded.pairs {
			if id, ok := pair.key.integer(); ok {
				seen[id] = true
			}
		}
	}
	names := map[int]string{}
	rows, err := garmentTable(fields, "MaterialTexturePropertyList", 'a')
	if err != nil && export {
		return embedded, err
	}
	if rows != nil {
		for _, row := range rows.items {
			if id, ok := row.at("TexID").integer(); ok && id >= 0 && names[id] == "" {
				name, prop := row.at("MaterialName").key(), row.at("Property").key()
				if len(name) <= 512 && len(prop) <= 160 {
					names[id] = name + " · " + prop
				}
			}
		}
	}
	for _, pair := range local.pairs {
		id, ok := pair.key.integer()
		if !ok || id < 0 || id > 1<<31-1 {
			return embedded, errGarmentMaterial
		}
		if seen[id] {
			// An embedded ID wins for preview, but an ambiguous card must
			// not silently lose one of its two bindings on export.
			if export {
				return embedded, errGarmentMaterial
			}
			continue
		}
		seen[id] = true
		l.report.Total++
		hash := localMEHash(pair.value)
		load := export || ids[strconv.Itoa(id)]
		data, found := l.lookup(hash, load, export)
		if !found {
			file := "TexID " + strconv.Itoa(id)
			if hash != "" {
				file = "ME_LocalTex_" + hash + ".*"
			}
			l.report.Missing = append(l.report.Missing, ModelTextureIssue{File: file, Material: names[id]})
			continue
		}
		if load {
			dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(id), mpEditorValue(data)})
		}
	}
	// Orphaned texture properties cannot be made portable either.
	var orphaned []int
	for id := range names {
		if !seen[id] {
			orphaned = append(orphaned, id)
		}
	}
	slices.Sort(orphaned)
	for _, id := range orphaned {
		l.report.Total++
		l.report.Missing = append(l.report.Missing, ModelTextureIssue{File: "TexID " + strconv.Itoa(id), Material: names[id]})
	}
	return dict, nil
}

func ensureEmbeddedME(card *editorCard) error {
	table, err := garmentTable(previewPlugin(card, editorMaterialID), localMEKey, 'm')
	if err != nil || len(table.pairs) == 0 {
		return err
	}
	_, err = embedLocalME(card, card.meRoot)
	return err
}

func embedLocalME(card *editorCard, root string) (int, error) {
	fields, err := materialFieldsForWrite(card)
	if err != nil {
		return 0, err
	}
	embedded, err := garmentTable(fields, "TextureDictionary", 'm')
	if err != nil {
		return 0, err
	}
	lib := localME{root: root}
	dict, err := lib.resolve(fields, embedded, nil, true)
	if err != nil {
		return 0, err
	}
	if lib.report == nil {
		return 0, errors.New("这张角色卡没有 ME 外置贴图")
	}
	if len(lib.report.Missing) > 0 {
		return 0, fmt.Errorf("ME 外置贴图缺失或不可用：%s", lib.report.Missing[0].File)
	}
	budget := editorMaxCardBytes - len(card.payload)
	for _, entry := range dict.pairs[len(embedded.pairs):] {
		budget -= len(entry.value.binary())
		if budget < 0 {
			return 0, errors.New("角色卡大小超出编辑器可处理范围")
		}
	}
	putGarmentTable(fields, "TextureDictionary", dict)
	fields.remove(localMEKey)
	return lib.report.Total, nil
}

// Export the original character, without any transient material drafts,
// sculpting or wardrobe changes. editorCommit verifies and never overwrites.
func (a *App) ModelEmbedLocalTextures(id, target string) (EditorResult, error) {
	a.editorMu.Lock()
	defer a.editorMu.Unlock()
	m := &a.model
	m.Lock()
	path, token, active, root := m.sourcePath, m.sourceToken, m.id, m.root
	m.Unlock()
	if id == "" || id != active || token == "" || root == "" {
		return EditorResult{}, errors.New("当前预览无法编辑，请重新打开角色卡")
	}
	card, err := editorLoadVersion(path, token)
	if err != nil {
		return EditorResult{}, err
	}
	count, err := embedLocalME(card, root)
	if err != nil {
		return EditorResult{}, err
	}
	return editorCommit(card, nil, target, false, []EditorChange{{"MaterialEditor", localMEKey, fmt.Sprintf("TextureDictionary · %d", count)}})
}
