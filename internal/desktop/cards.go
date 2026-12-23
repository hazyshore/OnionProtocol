package desktop

import (
	"bytes"
	"encoding/binary"
	"errors"
	"image"
	"image/png"
	"io"
	"io/fs"
	"net/http"
	"os"
	"strings"

	"golang.org/x/image/draw"
)

const (
	cardProbeBytes  = 2 << 20
	cardProbePrefix = 512
	maxPreviewSize  = 16 << 20
	maxImagePixels  = 16_000_000
)

var cardMarkers = []struct {
	marker string
	kind   string
	game   string
}{
	// Match the original detector. At the same offset, longer markers win.
	{"KoiKatuCharaSun", "character", "kks"},
	{"KoiKatuCharaSP", "character", "kk"},
	{"KoiKatuCharaS", "character", "kk"},
	{"KoiKatuChara", "character", "kk"},
	{"KoiKatuClothes", "coordinate", ""},
	{"KoiKatuStudio", "scene", ""},
}

// Studio cards can begin with a length-prefixed version and object count,
// even when the first marker belongs to an embedded character.
func sceneVersion(payload []byte) string {
	length, prefix := binary.Uvarint(payload)
	if prefix <= 0 || length < 3 || length > 32 || prefix+int(length)+4 > len(payload) {
		return ""
	}
	end := prefix + int(length)
	version := string(payload[prefix:end])
	count := binary.LittleEndian.Uint32(payload[end : end+4])
	if count > 200_000 || !strings.Contains(version, ".") {
		return ""
	}
	for _, digit := range version {
		if digit != '.' && (digit < '0' || digit > '9') {
			return ""
		}
	}
	return version
}

func identifyCard(payload []byte, more bool) (kind, game, version string) {
	if version := sceneVersion(payload); version != "" {
		return "scene", "", version
	}
	earliest := len(payload)
	for _, marker := range cardMarkers {
		if offset := bytes.Index(payload, []byte(marker.marker)); offset >= 0 && offset < earliest {
			earliest, kind, game = offset, marker.kind, marker.game
		}
	}
	// A partial KoiKatuCharaSun at the boundary can look like a KK card.
	if more && earliest+len("KoiKatuCharaSun") > len(payload) {
		return "", "", ""
	}
	return kind, game, ""
}

func inspectCard(root *os.Root, path string, stat fs.FileInfo) (*cardMetadata, error) {
	return inspectCardPrefix(root, path, stat, cardProbeBytes)
}

func inspectCardPrefix(root *os.Root, path string, stat fs.FileInfo, limit int64) (*cardMetadata, error) {
	file, err := root.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return inspectOpenCard(file, stat.Size(), limit)
}

func inspectOpenCard(file io.ReaderAt, size, limit int64) (*cardMetadata, error) {
	var header [24]byte
	if _, err := file.ReadAt(header[:], 0); err != nil {
		return nil, err
	}
	if string(header[:8]) != "\x89PNG\r\n\x1a\n" || binary.BigEndian.Uint32(header[8:12]) != 13 || string(header[12:16]) != "IHDR" {
		return nil, errors.New("invalid PNG header")
	}
	width := int(binary.BigEndian.Uint32(header[16:20]))
	height := int(binary.BigEndian.Uint32(header[20:24]))
	if width <= 0 || height <= 0 {
		return nil, errors.New("invalid PNG dimensions")
	}
	// Skip compressed preview data. Only the bytes after IEND identify a card.
	position := int64(33)
	for {
		if position+12 > size {
			return nil, errors.New("PNG end chunk missing")
		}
		var chunk [8]byte
		if _, err := file.ReadAt(chunk[:], position); err != nil {
			return nil, err
		}
		length := int64(binary.BigEndian.Uint32(chunk[:4]))
		position += length + 12
		if position > size {
			return nil, errors.New("truncated PNG chunk")
		}
		if string(chunk[4:]) == "IEND" {
			if length != 0 {
				return nil, errors.New("invalid PNG end chunk")
			}
			break
		}
	}
	if position == size {
		return nil, nil
	}
	// Standard cards identify themselves immediately after IEND. Keep the
	// original search window for unusual headers and late or split markers.
	limit = min(size-position, limit)
	payload := make([]byte, min(limit, cardProbePrefix))
	if _, err := file.ReadAt(payload, position); err != nil {
		return nil, err
	}
	more := limit > int64(len(payload))
	kind, game, version := identifyCard(payload, more)
	if kind == "" && more {
		full := make([]byte, limit)
		n := copy(full, payload)
		if _, err := file.ReadAt(full[n:], position+int64(n)); err != nil {
			return nil, err
		}
		kind, game, version = identifyCard(full, false)
	}
	if kind == "" {
		return nil, nil
	}
	return &cardMetadata{Kind: kind, Game: game, Version: version, Width: width, Height: height, PNGBytes: position}, nil
}

func (l *library) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	path := strings.Split(r.URL.Path, "/")
	if r.Method != http.MethodGet || len(path) != 4 || path[1] != "media" || (path[2] != "thumb" && path[2] != "tile" && path[2] != "preview") {
		http.NotFound(w, r)
		return
	}
	l.mu.Lock()
	current, folder := l.browserListingLocked(), l.state.Root
	l.mu.Unlock()
	if current == nil {
		http.NotFound(w, r)
		return
	}
	card, exists := current.cardByID(path[3])
	if !exists {
		http.NotFound(w, r)
		return
	}
	if card.Root != "" {
		folder = card.Root
	}
	if card.pngBytes > maxPreviewSize || int64(card.Width) > maxImagePixels/int64(card.Height) {
		http.Error(w, "preview is too large", http.StatusRequestEntityTooLarge)
		return
	}
	// Browser tiles can use a small embedded preview verbatim. Never expose
	// the data after IEND, or let high-resolution previews inflate WebView RAM.
	thumb := path[2] == "thumb" || path[2] == "tile" && (card.pngBytes > 512<<10 || int64(card.Width)*int64(card.Height) > 512*512)
	// Check the file even on cache hits. A pending folder notification must
	// never let a replaced/deleted card serve the old thumbnail.
	var cached []byte
	if thumb {
		cached = l.thumbCache.get(card.ID)
	}
	if thumb && cached == nil {
		select {
		case l.thumbJobs <- struct{}{}:
			defer func() { <-l.thumbJobs }()
		case <-r.Context().Done():
			return
		}
	}
	if r.Context().Err() != nil {
		return
	}
	root, err := os.OpenRoot(folder)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer root.Close()
	file, err := root.Open(card.File)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer file.Close()
	if info, err := file.Stat(); err != nil || info.Size() != card.Bytes || !info.ModTime().Equal(card.Modified) {
		http.NotFound(w, r)
		return
	}
	preview := io.NewSectionReader(file, 0, card.pngBytes)
	if thumb {
		if cached == nil {
			if r.Context().Err() != nil {
				return
			}
			cached, err = l.thumbCache.load(card.ID, preview)
			if err != nil {
				http.Error(w, "invalid preview", http.StatusUnprocessableEntity)
				return
			}
		}
		preview = io.NewSectionReader(bytes.NewReader(cached), 0, int64(len(cached)))
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("Cache-Control", "private, max-age=86400")
	http.ServeContent(w, r, "preview.png", card.Modified, preview)
}

func encodeThumbnail(out io.Writer, source io.Reader) error {
	img, err := png.Decode(source)
	if err != nil {
		return err
	}
	bounds := img.Bounds()
	scale := min(1, 192/float64(bounds.Dx()), 272/float64(bounds.Dy()))
	if scale == 1 {
		return png.Encode(out, img)
	}
	result := image.NewRGBA(image.Rect(0, 0, max(1, int(float64(bounds.Dx())*scale)), max(1, int(float64(bounds.Dy())*scale))))
	draw.ApproxBiLinear.Scale(result, result.Bounds(), img, bounds, draw.Src, nil)
	return png.Encode(out, result)
}
