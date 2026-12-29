package desktop

import (
	"bytes"
	"errors"
	"image"
	"image/png"
	"math"
	"strconv"
	"strings"
)

const ppcamID = "madevil.kk.PPCAM"
const ppcamTexture = "coverage-ppcam-top"

// PlusPack ChaAlphaMask v1 stores eight texture references per outfit.
// The coordinate form stores one flat row. Texture IDs are local to the
// owning card and are independent of MaterialEditor and KCOX.
type ppcamData struct {
	fields, sets, row, textures *editorMP
}

func readPPCAM(c *editorCard, outfit int) (ppcamData, error) {
	var p ppcamData
	ex := c.block("KKEx")
	if ex == nil || ex.data == nil {
		return p, nil
	}
	for _, pair := range ex.data.pairs {
		if !strings.EqualFold(pair.key.text(), ppcamID) {
			continue
		}
		version, fields := editorPluginData(pair.value)
		if editorVersion(version) != "1" || fields == nil || fields.kind != 'm' {
			return p, errors.New("无法识别 PPCAM 衣装遮罩版本")
		}
		p.fields = fields
		break
	}
	if p.fields == nil {
		return p, nil
	}
	var err error
	if outfit < 0 {
		p.row, err = garmentTable(p.fields, "BodyMaskList", 'a')
	} else {
		p.sets, err = garmentTable(p.fields, "BodyMaskList", 'm')
		if err == nil {
			p.row = p.sets.at(strconv.Itoa(outfit))
		}
	}
	if err != nil || p.row != nil && (p.row.kind != 'a' || len(p.row.items) != 8) {
		return p, errGarmentMaterial
	}
	p.textures, err = garmentTable(p.fields, "TextureDictionary", 'm')
	return p, err
}

func (p ppcamData) top() []byte {
	if p.row == nil || len(p.row.items) != 8 {
		return nil
	}
	id, ok := p.row.items[0].integer()
	if !ok || id < 0 {
		return nil
	}
	return p.textures.at(strconv.Itoa(id)).binary()
}

// The authored white region conceals skin. The viewer samples a visibility
// map instead, so convert once when the outfit loads. Keep the card PNG intact.
func ppcamVisibility(data []byte) []byte {
	if len(data) == 0 || len(data) > 32<<20 {
		return nil
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width > 8192 || cfg.Height > 8192 || int64(cfg.Width)*int64(cfg.Height) > 32<<20 {
		return nil
	}
	src, err := png.Decode(bytes.NewReader(data))
	if err != nil {
		return nil
	}
	step := (max(cfg.Width, cfg.Height) + 2047) / 2048
	w, h := (cfg.Width+step-1)/step, (cfg.Height+step-1)/step
	mask := image.NewGray(image.Rect(0, 0, w, h))
	cut := 0
	for y := 0; y < h; y++ {
		sy := min(cfg.Height-1, y*step+step/2)
		for x := 0; x < w; x++ {
			sx := min(cfg.Width-1, x*step+step/2)
			var red byte
			switch img := src.(type) {
			case *image.RGBA:
				red = img.RGBAAt(sx, sy).R
			case *image.Gray:
				red = img.GrayAt(sx, sy).Y
			default:
				r, _, _, _ := src.At(sx, sy).RGBA()
				red = byte(r >> 8)
			}
			mask.Pix[y*mask.Stride+x] = 255 - red
			if red >= 128 {
				cut++
			}
		}
	}
	if cut == 0 || cut == w*h {
		return nil
	}
	var out bytes.Buffer
	enc := png.Encoder{CompressionLevel: png.BestSpeed}
	if enc.Encode(&out, mask) != nil {
		return nil
	}
	return out.Bytes()
}

func (s *modelMaterialSet) topBodyMask(c *editorCard, outfit int, trial *modelCoordinate, coverage map[string]string) bool {
	if coverage["BodyMask"] != "" {
		return false
	}
	if trial != nil {
		c, outfit = trial.card, -1
	}
	p, err := readPPCAM(c, outfit)
	if err != nil {
		return false
	}
	raw := ppcamVisibility(p.top())
	if len(raw) == 0 {
		return false
	}
	coverage["BodyMask"] = s.outfitTexture(ppcamTexture, raw)
	return coverage["BodyMask"] != ""
}

func ppcamFields(c *editorCard) *editorMP {
	ex := c.block("KKEx")
	if ex == nil {
		c.add("KKEx", "3", mpEditorMap())
		ex = c.block("KKEx")
	}
	ex.changed = true
	fields := previewPlugin(c, ppcamID)
	if fields == nil {
		fields = mpEditorMap()
		ex.data.set(ppcamID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(1), fields}})
	}
	return fields
}

// Replacing the top must also retire its old mask. Other coordinates may
// still share the old texture, so never overwrite a dictionary entry.
func assembleTopMask(c *editorCard, outfit int, sources []garmentSource) error {
	dst, err := readPPCAM(c, outfit)
	if err != nil {
		return err
	}
	var data []byte
	for _, src := range sources {
		if !src.slots[0] {
			continue
		}
		p, err := readPPCAM(src.card, -1)
		if err != nil {
			return err
		}
		data = p.top()
		break
	}
	if len(data) == 0 && (dst.row == nil || dst.row.items[0].value == nil) {
		return nil
	}
	fields := ppcamFields(c)
	if dst.sets == nil {
		dst.sets = mpEditorMap()
		dst.textures = mpEditorMap()
	}
	if dst.row == nil {
		dst.row = &editorMP{kind: 'a', items: make([]*editorMP, 8)}
		dst.sets.pairs = append(dst.sets.pairs, editorMPPair{mpEditorValue(outfit), dst.row})
	}
	dst.row.items[0] = mpEditorValue(nil)
	if len(data) > 0 {
		id := 1
		for _, pair := range dst.textures.pairs {
			n, ok := pair.key.integer()
			if !ok || n < 0 {
				return errGarmentMaterial
			}
			if bytes.Equal(pair.value.binary(), data) {
				dst.row.items[0] = mpEditorValue(n)
				break
			}
			id = max(id, n+1)
		}
		if dst.row.items[0].value == nil {
			if id > math.MaxInt32 {
				return errGarmentMaterial
			}
			dst.textures.pairs = append(dst.textures.pairs, editorMPPair{mpEditorValue(id), mpEditorValue(data)})
			dst.row.items[0] = mpEditorValue(id)
			putGarmentTable(fields, "TextureDictionary", dst.textures)
		}
	}
	putGarmentTable(fields, "BodyMaskList", dst.sets)
	return nil
}

func exportPPCAM(c *editorCard, outfit int, result *editorCard) error {
	p, err := readPPCAM(c, outfit)
	if err != nil || p.row == nil {
		return err
	}
	dict := mpEditorMap()
	for _, v := range p.row.items {
		if v == nil || v.value == nil {
			continue
		}
		id, ok := v.integer()
		if !ok || id < 0 {
			return errGarmentMaterial
		}
		key := strconv.Itoa(id)
		data := p.textures.at(key)
		if len(data.binary()) == 0 {
			return errGarmentMaterial
		}
		if dict.at(key) == nil {
			dict.pairs = append(dict.pairs, editorMPPair{mpEditorValue(id), data})
		}
	}
	if len(dict.pairs) == 0 {
		return nil
	}
	fields := ppcamFields(result)
	putGarmentTable(fields, "BodyMaskList", p.row)
	putGarmentTable(fields, "TextureDictionary", dict)
	return nil
}
