package desktop

import (
	"bytes"
	"encoding/binary"
	"io"
	"os"
	"path/filepath"
)

// Read the maker's RGB24 color lookup directly from the configured installation.
// Only these two serialized Texture2D layouts are supported. Never follow a
// path supplied by a card or the serialized asset. Other builds use the fallback.
func modelGrade(root, game string) []byte {
	dir, asset, dimensions, stream := "Koikatu_Data", "sharedassets2.assets", 16, 76
	switch game {
	case "kk":
	case "kks":
		dir, asset, dimensions, stream = "KoikatsuSunshine_Data", "sharedassets3.assets", 24, 96
	default:
		return nil
	}
	if root == "" {
		return nil
	}
	folder, err := os.OpenRoot(filepath.Join(root, dir))
	if err != nil {
		return nil
	}
	defer folder.Close()
	f, err := folder.Open(asset)
	if err != nil {
		return nil
	}
	defer f.Close()
	header, err := io.ReadAll(io.LimitReader(f, 2<<20))
	if err != nil {
		return nil
	}
	const size = 32 * 32 * 32 * 3
	resource := asset + ".resS"
	tag := []byte("\x0a\x00\x00\x00Lut_Amount\x00\x00")
	for {
		pos := bytes.Index(header, tag)
		if pos < 0 || pos+stream+12+len(resource) > len(header) {
			return nil
		}
		entry := header[pos:]
		header = entry[len(tag):]
		u32 := func(at int) int { return int(binary.LittleEndian.Uint32(entry[at:])) }
		if u32(dimensions) != 1024 || u32(dimensions+4) != 32 || u32(dimensions+8) != size ||
			u32(dimensions+12) != 3 || u32(dimensions+16) != 1 || u32(stream+4) != size ||
			u32(stream+8) != len(resource) || !bytes.HasPrefix(entry[stream+12:], []byte(resource)) {
			continue
		}
		res, err := folder.Open(resource)
		if err != nil {
			return nil
		}
		defer res.Close()
		pixels := make([]byte, size)
		if _, err := res.ReadAt(pixels, int64(u32(stream))); err != nil {
			return nil
		}
		return pixels
	}
}
