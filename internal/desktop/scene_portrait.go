package desktop

import (
	"bytes"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"io"
	"strings"

	"golang.org/x/image/draw"
	"golang.org/x/image/font"
	"golang.org/x/image/font/basicfont"
	"golang.org/x/image/math/fixed"
)

// Some Studio saves replace the portrait with a 1x1 PNG. Keep it inside
// the original record, but don't use it as the standalone card's cover.
func scenePortraitSize(face *io.SectionReader) int64 {
	if face.Size() > maxPreviewSize {
		return 0
	}
	cfg, err := png.DecodeConfig(face)
	if err != nil || cfg.Width <= 1 || cfg.Height <= 1 || int64(cfg.Width) > maxImagePixels/int64(cfg.Height) {
		return 0
	}
	// The game expects the character header immediately after IEND, even
	// when the embedded portrait field has trailing data.
	_, size, _ := scenePNGRange(face, face.Size())
	return size
}

func (card sceneEmbeddedCharacter) cover(payload io.ReaderAt) (io.ReadSeeker, error) {
	if card.coverSize > 0 {
		return io.NewSectionReader(payload, card.layout.faceStart, card.coverSize), nil
	}
	// A neutral label avoids attributing the scene's group photo to one person.
	img := image.NewRGBA(image.Rect(0, 0, 252, 352))
	paper := image.NewUniform(color.RGBA{234, 240, 247, 255})
	ink := image.NewUniform(color.RGBA{36, 59, 90, 255})
	draw.Draw(img, img.Bounds(), paper, image.Point{}, draw.Src)
	draw.Draw(img, image.Rect(0, 0, 252, 72), ink, image.Point{}, draw.Src)
	label := func(s string, y, scale int, paint image.Image) {
		line := image.NewRGBA(image.Rect(0, 0, len(s)*7, 13))
		d := font.Drawer{Dst: line, Src: paint, Face: basicfont.Face7x13, Dot: fixed.P(0, 11)}
		d.DrawString(s)
		width := line.Bounds().Dx() * scale
		x := (img.Bounds().Dx() - width) / 2
		draw.NearestNeighbor.Scale(img, image.Rect(x, y, x+width, y+13*scale), line, line.Bounds(), draw.Over, nil)
	}
	game := "KK"
	if strings.Contains(card.Header, "KoiKatuCharaSun") {
		game = "KKS"
	}
	label(game+" / STUDIO", 22, 2, paper)
	label(fmt.Sprintf("#%02d", card.Index+1), 145, 5, ink)
	label("NO PORTRAIT", 275, 2, ink)
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		return nil, err
	}
	return bytes.NewReader(buf.Bytes()), nil
}
