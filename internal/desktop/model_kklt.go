package desktop

import (
	"archive/zip"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"sync"
)

// The offline generator consumes the same reviewed version/manifest/bundle
// triples for the player and the two JS renderers. Never trust a file name
// or the version string from an arbitrary mod.
//
//go:embed kklt_packages.json
var kkltPinsJSON []byte

var kkltPins = sync.OnceValue(func() map[string][2]string {
	var pins [][3]string
	if err := json.Unmarshal(kkltPinsJSON, &pins); err != nil {
		panic(err)
	}
	result := make(map[string][2]string, len(pins))
	for _, pin := range pins {
		result[pin[1]] = [2]string{pin[0], pin[2]}
	}
	return result
})

const kkltBundle = "abdata/shader/kklt/kklt.unity3d"

func kkltDigest(file *zip.File, limit int64) string {
	if file == nil || file.UncompressedSize64 > uint64(limit) {
		return ""
	}
	r, err := file.Open()
	if err != nil {
		return ""
	}
	defer r.Close()
	h := sha256.New()
	n, err := io.Copy(h, io.LimitReader(r, limit+1))
	if err != nil || n > limit || uint64(n) != file.UncompressedSize64 {
		return ""
	}
	return hex.EncodeToString(h.Sum(nil))
}

func identifyKKLT(z *zip.Reader, pins map[string][2]string) string {
	var xml, bundle *zip.File
	for _, f := range z.File {
		switch f.Name {
		case "manifest.xml":
			if xml != nil {
				return ""
			}
			xml = f
		case kkltBundle:
			if bundle != nil {
				return ""
			}
			bundle = f
		}
	}
	pin, ok := pins[kkltDigest(xml, 2<<20)]
	if !ok || kkltDigest(bundle, 24<<20) != pin[1] {
		return ""
	}
	return pin[0]
}

// Opening a card can race player preparation. Share only the metadata
// result, never the shader bytes. Unity independently checks both pins.
type kkltCache struct {
	sync.Mutex
	path, version string
	file          os.FileInfo
}

func (c *kkltCache) versionOf(path string) string {
	c.Lock()
	defer c.Unlock()
	st, err := os.Stat(path)
	if err != nil || !st.Mode().IsRegular() || st.Size() > 32<<20 {
		return ""
	}
	if path == c.path && c.file != nil && st.Size() == c.file.Size() && st.ModTime().Equal(c.file.ModTime()) && os.SameFile(c.file, st) {
		return c.version
	}
	z, err := zip.OpenReader(path)
	if err != nil {
		return ""
	}
	defer z.Close()
	version := identifyKKLT(&z.Reader, kkltPins())
	if version != "" {
		c.path, c.file, c.version = path, st, version
	}
	return version
}

type previewShaderFiles struct {
	paths []string
	kklt  []string
}

// Keep exactly one verified KKLT package. The optional preview copy is
// considered only when no compatible installed package was selected.
func (p previewShaderFiles) selectKKLT(versionOf func(string) string) ([]string, string) {
	for _, path := range p.kklt {
		if v := versionOf(path); v != "" {
			return append(p.paths, path), v
		}
	}
	return p.paths, ""
}
