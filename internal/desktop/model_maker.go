package desktop

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"image/png"
	"io"
	"os"
	"path/filepath"
)

// Only the local Maker exporter writes these data files. No lookup by card name,
// no game paths supplied by the snapshot, and no shader code is imported.
type makerSurface struct {
	Renderer string    `json:"renderer"`
	Material string    `json:"material"`
	Shader   string    `json:"shader"`
	Queue    int       `json:"queue"`
	Shadow   []float64 `json:"shadow,omitempty"`
	Extend   *float64  `json:"extend,omitempty"`
}

func readMakerReference(dir, token string) ([]byte, []makerSurface) {
	if dir == "" || len(token) != 64 {
		return nil, nil
	}
	if _, err := hex.DecodeString(token); err != nil {
		return nil, nil
	}
	root := filepath.Join(dir, "maker", "library")
	read := func(ext string, max int64) []byte {
		f, err := os.OpenInRoot(root, token+ext)
		if err != nil {
			return nil
		}
		defer f.Close()
		if st, err := f.Stat(); err != nil || !st.Mode().IsRegular() || st.Size() > max {
			return nil
		}
		data, err := io.ReadAll(io.LimitReader(f, max+1))
		if err != nil || int64(len(data)) > max {
			return nil
		}
		return data
	}
	var record struct {
		Card     string
		Image    string
		Outfit   int
		Surfaces []makerSurface
	}
	if json.Unmarshal(read(".json", 512<<10), &record) != nil || record.Card != token || record.Outfit != 0 ||
		len(record.Surfaces) == 0 || len(record.Surfaces) > 2048 {
		return nil, nil
	}
	picture := read(".png", 4<<20)
	hash := sha256.Sum256(picture)
	if record.Image != hex.EncodeToString(hash[:]) {
		return nil, nil
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(picture))
	if err != nil || cfg.Width != 710 || cfg.Height != 900 {
		return nil, nil
	}
	return picture, record.Surfaces
}
