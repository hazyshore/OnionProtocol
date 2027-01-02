package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// The first KK coordinate is the in-school uniform. KKS has no equivalent.
func previewOutfitIndex(game string, requested, saved int) int {
	switch requested {
	case -2:
		if game == "kk" {
			return 0
		}
		return saved
	case -1:
		return saved
	default:
		return requested
	}
}

func modelOutfitNames(card *editorCard, count int) []string {
	defaults := []string{"学生服（校内）", "放学制服", "运动服", "泳装", "社团服", "便服", "睡衣"}
	if card.game == "kks" {
		defaults = []string{"便服", "泳装", "睡衣", "浴衣"}
	}
	names := make([]string, count)
	for i := range names {
		if i < len(defaults) {
			names[i] = defaults[i]
		} else {
			names[i] = fmt.Sprintf("扩展方案 %d", i+1)
		}
	}
	if ex := card.block("KKEx"); ex != nil && ex.data != nil {
		for _, plugin := range ex.data.pairs {
			if !strings.EqualFold(plugin.key.key(), "com.deathweasel.bepinex.moreoutfits") {
				continue
			}
			_, fields := editorPluginData(plugin.value)
			custom := editorUnwrap(fields.at("CoordinateNames"))
			for i := range names {
				if title := editorSafeText(custom.at(strconv.Itoa(i)).key()); title != "" {
					names[i] = title
				}
			}
		}
	}
	return names
}

type ModelWardrobeItem struct {
	Path     string `json:"path"`
	Name     string `json:"name"`
	Folder   string `json:"folder"`
	Modified int64  `json:"modified"`
}

type ModelWardrobe struct {
	Root    string              `json:"root"`
	Cards   []ModelWardrobeItem `json:"cards"`
	Skipped int                 `json:"skipped"`
}

func (a *App) ModelChooseCoordinate() (string, error) {
	return a.openFileDialog(runtime.OpenDialogOptions{Title: "选择服装卡", Filters: []runtime.FileFilter{{DisplayName: "PNG 服装卡", Pattern: "*.png"}}})
}

// A dragged PNG can be either kind of card in either game's folder.
// Check just the framing, leaving full validation to the selected reader.
func (a *App) ModelDropKind(path string) (string, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return "", err
	}
	if !strings.EqualFold(filepath.Ext(path), ".png") || input.info.Size() > editorMaxCardBytes {
		return "", errors.New("请拖入 KK 或 KKS 的角色卡或服装卡 PNG")
	}
	file, err := input.open()
	if err != nil {
		return "", err
	}
	defer file.Close()
	meta, err := inspectOpenCard(file, input.info.Size(), 128)
	if err != nil || meta == nil || (meta.Kind != "coordinate" && meta.Kind != "character") {
		return "", errors.New("未识别出角色卡或服装卡，请检查 PNG 文件")
	}
	return meta.Kind, nil
}

func (a *App) modelCoordinateDir(game string) string {
	if dir := a.repository.configuredPath(game + "_coordinate"); dir != "" {
		return dir
	}
	return filepath.Join(a.repository.configuredPath(game+"_root"), "UserData", "coordinate")
}

// Inspect only the PNG framing and the short card marker. The wardrobe may
// contain hundreds of large plugin payloads. Read those only on selection.
func (a *App) ModelWardrobe(game, dir string) (ModelWardrobe, error) {
	var out ModelWardrobe
	if game != "kk" && game != "kks" {
		return out, errors.New("游戏类型无效")
	}
	if dir == "" {
		dir = a.modelCoordinateDir(game)
	}
	if !filepath.IsAbs(dir) {
		return out, errors.New("请先选择服装卡目录")
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return out, errors.New("无法打开服装卡目录，请重新选择")
	}
	defer root.Close()
	out.Root = filepath.Clean(dir)
	out.Cards = []ModelWardrobeItem{}
	err = fs.WalkDir(root.FS(), ".", func(rel string, entry fs.DirEntry, err error) error {
		if err != nil {
			out.Skipped++
			return nil
		}
		if entry.IsDir() || !entry.Type().IsRegular() || !strings.EqualFold(filepath.Ext(rel), ".png") {
			return nil
		}
		stat, err := entry.Info()
		if err != nil {
			out.Skipped++
			return nil
		}
		meta, err := inspectCardPrefix(root, filepath.FromSlash(rel), stat, 128)
		if err != nil || meta == nil || meta.Kind != "coordinate" {
			out.Skipped++
			return nil
		}
		folder := filepath.ToSlash(filepath.Dir(rel))
		out.Cards = append(out.Cards, ModelWardrobeItem{filepath.Join(dir, rel), strings.TrimSuffix(entry.Name(), filepath.Ext(entry.Name())), folder, stat.ModTime().UnixMilli()})
		return nil
	})
	return out, err
}

type modelCoordinate struct {
	parts   *editorMP
	payload []byte
	card    *editorCard
	hair    []modelFields
	slots   map[int]int
}

func readModelCoordinate(path, game string) (*modelCoordinate, error) {
	return loadCoordinateSource(path, game, nil)
}

func loadCoordinateSource(path, game string, budget *int64) (*modelCoordinate, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return nil, err
	}
	if !strings.EqualFold(filepath.Ext(path), ".png") || input.info.Size() > editorMaxCardBytes {
		return nil, errors.New("请选择大小受支持的 PNG 服装卡")
	}
	if budget != nil {
		*budget -= input.info.Size()
		if *budget < 0 {
			return nil, errors.New("组装所用的服装卡合计超过 384 MB，请减少来源")
		}
	}
	f, err := input.open()
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data := make([]byte, int(input.info.Size()))
	if _, err = io.ReadFull(f, data); err != nil {
		return nil, err
	}
	x, err := parseModelCoordinate(data, game)
	if err == nil && budget != nil {
		x.card.token = fmt.Sprintf("%x", sha256.Sum256(data))
	}
	return x, err
}

func parseModelCoordinate(data []byte, game string) (*modelCoordinate, error) {
	bad := errors.New("服装卡数据不完整或格式不受支持")
	n, err := editorPNGSize(data)
	if err != nil {
		return nil, err
	}
	b := editorBuffer{data: data[n:]}
	if _, err = b.take(4); err != nil {
		return nil, bad
	}
	marker, err := b.span(1)
	if err != nil || !bytes.Contains(marker, []byte("KoiKatuClothes")) {
		return nil, errors.New("请选择服装卡 PNG")
	}
	if _, err = b.span(1); err != nil {
		return nil, bad
	}
	// KK and KKS share this marker. The optional coordinate name is a
	// BinaryWriter string with a 7-bit encoded UTF-8 byte count.
	// Also accept older layouts with just a single flag or no name field.
	skips := []int{1, 0}
	rest := b.data[b.at:]
	if size, width := binary.Uvarint(rest); width > 0 && width <= 5 && size <= uint64(len(rest)-width) {
		end := width + int(size)
		if end > 1 && utf8.Valid(rest[width:end]) {
			skips = []int{end, 1, 0}
		}
	}
	var parts *editorMP
	var payload []byte
	for _, skip := range skips {
		test := b
		if _, err = test.take(skip); err != nil {
			continue
		}
		raw, e := test.span(4)
		if e != nil || len(raw) == 0 {
			continue
		}
		nested := editorUnpackNested(mpEditorValue(raw), 0)
		if nested == nil || nested.kind != 'a' || len(nested.items) < 2 {
			continue
		}
		clothes := editorCoordinateSegment(nested, 0).at("parts")
		if clothes == nil || len(clothes.items) < 7 {
			continue
		}
		parts = nested
		payload = raw
		b = test
		break
	}
	if parts == nil {
		return nil, bad
	}
	coordinate := &editorCard{game: game}
	if bytes.HasPrefix(b.data[b.at:], []byte("\x04KKEx")) {
		if _, err = b.take(9); err != nil {
			return nil, bad
		}
		raw, err := b.span(4)
		if err != nil {
			return nil, bad
		}
		plugins, err := decodeEditorMP(raw)
		if err != nil || plugins.kind != 'm' {
			return nil, bad
		}
		coordinate.blocks = []*editorBlock{{name: "KKEx", data: plugins}}
	}
	return &modelCoordinate{parts: parts, payload: payload, card: coordinate}, nil
}

func headAttachment(p modelFields) bool {
	fields, _ := p["fields"].(modelFields)
	parent, _ := fields["parentKey"].(string)
	parent = strings.ToLower(parent)
	return strings.HasPrefix(parent, "a_n_head") || strings.HasPrefix(parent, "a_n_hair") || strings.HasPrefix(parent, "cf_j_head") || strings.HasPrefix(parent, "a_n_face") || strings.HasPrefix(parent, "a_n_ear")
}

// Some characters have no hair pieces at all. Their hairstyle is assembled
// from head-mounted accessory slots, including MoreAccessories entries.
// Keep the source indices until Sideloader has resolved the original card.
func trialHair(pieces []modelFields, used map[int]bool) ([]modelFields, map[int]int) {
	var hair []modelFields
	slots := map[int]int{}
	next := 20
	for _, p := range pieces {
		category, _ := p["categoryNo"].(int)
		converted := category >= 101 && category <= 104
		fields, _ := p["fields"].(modelFields)
		parent, _ := fields["parentKey"].(string)
		hairPart := (category == 122 || category == 123) && (strings.HasPrefix(parent, "a_n_head") || strings.HasPrefix(parent, "a_n_hair") || strings.HasPrefix(parent, "cf_J_Head"))
		if p["role"] != "accessory" || (!converted && !hairPart) {
			continue
		}
		src := p["index"].(int)
		dest := src
		if used[dest] {
			for next < previewSlotLimit && used[next] {
				next++
			}
			if next == previewSlotLimit {
				continue
			}
			dest = next
		}
		used[dest] = true
		slots[src] = dest
		hair = append(hair, p)
	}
	return hair, slots
}

// A coordinate replaces only clothes/accessories. Resolve its Mod references
// in their own namespace to prevent collisions with the original outfit.
func (a *App) resolveTryOn(ctx context.Context, card *editorCard, character modelFields, outfit int, external *modelCoordinate, unresolved previewModReport, cardFeed []byte, local *localME) (modelMaterialSet, []string) {
	if external == nil {
		materials, notes := selectModelMaterials(card, outfit, 0, nil, local)
		// Publish before the mod scan. Unity can decode while the selected
		// bundles are resolved, including on the first cold catalog load.
		if cardFeed != nil && ctx.Err() == nil {
			materials.addOverlays(card, outfit)
			publishCardTextures(cardFeed, materials)
		}
		return materials, append(notes, a.modelResolveMods(ctx, card, character, materials.hairTargets, unresolved)...)
	}
	body, notes := selectModelMaterials(card, outfit, 1, external.slots, local)
	suit, warnings := selectModelMaterials(external.card, 0, 2, nil, local)
	notes = append(notes, warnings...)
	var edits []modelEdit
	for source, packet := range [][]byte{body.edits, suit.edits} {
		if len(packet) == 0 {
			continue
		}
		var rows []modelEdit
		if json.Unmarshal(packet, &rows) == nil {
			if source == 0 {
				for i := range rows {
					if rows[i].Object == 2 {
						rows[i].Slot = external.slots[rows[i].Slot]
					}
				}
			}
			edits = append(edits, rows...)
		}
	}
	if len(edits) > 0 {
		body.edits, _ = json.Marshal(edits)
	}
	if body.textures == nil {
		body.textures = map[string]modelTexture{}
	}
	for k, t := range suit.textures {
		body.textures[k] = t
	}
	var base, clothing []modelFields
	for _, piece := range character["pieces"].([]modelFields) {
		if piece["role"] == "head" || piece["role"] == "hair" {
			base = append(base, piece)
		} else {
			clothing = append(clothing, piece)
		}
	}
	character["pieces"] = append(base, external.hair...)
	notes = append(notes, a.modelResolveMods(ctx, card, character, body.hairTargets, unresolved)...)
	for _, piece := range character["pieces"].([]modelFields) {
		if piece["role"] == "accessory" {
			piece["index"] = external.slots[piece["index"].(int)]
		}
	}
	if len(external.slots) > 0 {
		notes = append(notes, fmt.Sprintf("试穿保留角色发型 · %d 个配件", len(external.slots)))
	}
	dress := modelFields{"coordinate": 0, "pieces": clothing, "externalCoordinate": true}
	notes = append(notes, a.modelResolveMods(ctx, external.card, dress, suit.hairTargets, unresolved)...)
	character["pieces"] = append(character["pieces"].([]modelFields), dress["pieces"].([]modelFields)...)
	return body, notes
}
