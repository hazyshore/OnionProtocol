package desktop

import (
	"bytes"
	"encoding/binary"
	"image"
	"image/color"
	"image/png"
)

// Unity consumes at most 2048 on the longest edge. Process one large image
// at a time, averaging straight RGBA so mask channels survive zero alpha.
func previewLargeTexture(raw []byte, w, h int) ([]byte, bool) {
	cfg, kind, err := image.DecodeConfig(bytes.NewReader(raw))
	if err != nil || w != cfg.Width || h != cfg.Height || w < 1 || h < 1 || max(w, h) > 8192 {
		return nil, false
	}
	if kind != "jpeg" && kind != "png" && kind != "webp" {
		return nil, false
	}
	src, _, err := image.Decode(bytes.NewReader(raw))
	if err != nil {
		return nil, false
	}
	dst := previewArea(src, 2048)
	var b bytes.Buffer
	enc := png.Encoder{CompressionLevel: png.BestSpeed}
	if enc.Encode(&b, dst) != nil {
		return nil, false
	}
	data := b.Bytes()
	if kind == "png" {
		// Preserve the explicit linear PNG marker used by the character shaders.
		var marker []byte
		for i := 8; i+12 <= len(raw) && i < 65536; {
			n := int(binary.BigEndian.Uint32(raw[i:]))
			if n > len(raw)-i-12 {
				break
			}
			switch string(raw[i+4 : i+8]) {
			case "iCCP", "sRGB":
				return data, true
			case "gAMA":
				if n == 4 && binary.BigEndian.Uint32(raw[i+8:]) == 100000 {
					marker = raw[i : i+16]
				}
			case "IDAT":
				if marker != nil {
					data = bytes.Join([][]byte{data[:33], marker, data[33:]}, nil)
				}
				return data, true
			}
			i += n + 12
		}
	}
	return data, true
}

func previewArea(src image.Image, limit int) *image.NRGBA {
	bounds := src.Bounds()
	w, h := bounds.Dx(), bounds.Dy()
	longest := max(limit, w, h)
	width, height := max(1, w*limit/longest), max(1, h*limit/longest)
	dst := image.NewNRGBA(image.Rect(0, 0, width, height))
	fast, _ := src.(*image.NRGBA)
	for y := 0; y < height; y++ {
		y0, y1 := y*h/height, (y+1)*h/height
		for x := 0; x < width; x++ {
			x0, x1 := x*w/width, (x+1)*w/width
			var r, g, b, a int
			n := (y1 - y0) * (x1 - x0)
			for row := y0; row < y1; row++ {
				for col := x0; col < x1; col++ {
					u, v := bounds.Min.X+col, bounds.Min.Y+row
					var pixel color.NRGBA
					if fast != nil {
						pixel = fast.NRGBAAt(u, v)
					} else {
						pixel = color.NRGBAModel.Convert(src.At(u, v)).(color.NRGBA)
					}
					r += int(pixel.R)
					g += int(pixel.G)
					b += int(pixel.B)
					a += int(pixel.A)
				}
			}
			dst.SetNRGBA(x, y, color.NRGBA{uint8((r + n/2) / n), uint8((g + n/2) / n), uint8((b + n/2) / n), uint8((a + n/2) / n)})
		}
	}
	return dst
}
