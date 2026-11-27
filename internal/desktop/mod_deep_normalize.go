package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"image"
	"image/draw"
	"io"
	"path/filepath"
	"slices"
	"strings"
	"unicode/utf8"

	_ "golang.org/x/image/bmp"
	"golang.org/x/net/html/charset"
)

const modDeepNormalizationLimit = 256 << 20

type modDeepEntry struct {
	Name   string `json:"name"`
	Kind   string `json:"kind"`
	Digest string `json:"digest"`
}

func digestModEntry(ctx context.Context, entry *zip.File) (modDeepEntry, error) {
	name := modArchiveName(entry.Name)
	result := modDeepEntry{Name: name, Kind: "raw"}
	if err := ctx.Err(); err != nil {
		return result, err
	}
	stream, err := entry.Open()
	if err != nil {
		return result, err
	}
	defer stream.Close()
	reader := &modContextReader{ctx: ctx, reader: stream}
	if entry.UncompressedSize64 > modDeepNormalizationLimit || !normalizableModEntry(name) {
		digest := sha256.New()
		if _, err := io.Copy(digest, reader); err != nil {
			return result, err
		}
		result.Digest = hex.EncodeToString(digest.Sum(nil))
		return result, nil
	}
	data, err := io.ReadAll(io.LimitReader(reader, modDeepNormalizationLimit+1))
	if err != nil {
		return result, err
	}
	if len(data) > modDeepNormalizationLimit {
		return result, fmt.Errorf("资源 %s 超过声明大小", name)
	}
	widthHeight, pixels, ok := modNormalizedImage(name, data)
	if ok {
		digest := sha256.New()
		fmt.Fprint(digest, widthHeight, "\x00")
		_, _ = digest.Write(pixels)
		result.Kind, result.Digest = "image", hex.EncodeToString(digest.Sum(nil))
		return result, nil
	}
	canonical, kind := modNormalizedText(name, data)
	result.Kind, result.Digest = kind, fmt.Sprintf("%x", sha256.Sum256(canonical))
	return result, nil
}

func normalizableModEntry(name string) bool {
	switch filepath.Ext(name) {
	case ".xml", ".json", ".bytes", ".csv", ".ini", ".md", ".txt", ".bmp", ".jpg", ".jpeg", ".png", ".webp":
		return true
	}
	return false
}

func modNormalizedImage(name string, data []byte) (string, []byte, bool) {
	switch filepath.Ext(name) {
	case ".bmp", ".jpg", ".jpeg", ".png", ".webp":
	default:
		return "", nil, false
	}
	config, _, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || config.Width <= 0 || config.Height <= 0 || int64(config.Width)*int64(config.Height) > 32_000_000 {
		return "", nil, false
	}
	img, _, err := image.Decode(bytes.NewReader(data))
	if err != nil {
		return "", nil, false
	}
	canvas := image.NewNRGBA(image.Rect(0, 0, config.Width, config.Height))
	draw.Draw(canvas, canvas.Bounds(), img, img.Bounds().Min, draw.Src)
	return fmt.Sprintf("%dx%d", config.Width, config.Height), canvas.Pix, true
}

func modNormalizedText(name string, data []byte) ([]byte, string) {
	withoutBOM := bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})
	switch filepath.Ext(name) {
	case ".xml":
		parser := xml.NewDecoder(bytes.NewReader(withoutBOM))
		parser.CharsetReader = charset.NewReaderLabel
		var root modXMLElement
		if parser.Decode(&root) == nil {
			var tree func(modXMLElement) any
			tree = func(node modXMLElement) any {
				attrs := make([][]string, 0, len(node.Attrs))
				for _, attribute := range node.Attrs {
					if attribute.Name.Space == "xmlns" || attribute.Name.Local == "xmlns" {
						continue
					}
					attrs = append(attrs, []string{attribute.Name.Space, attribute.Name.Local, attribute.Value})
				}
				slices.SortFunc(attrs, func(a, b []string) int { return slices.Compare(a, b) })
				children := make([]any, 0, len(node.Children))
				for _, child := range node.Children {
					children = append(children, tree(child))
				}
				return []any{node.Name.Space, node.Name.Local, attrs, strings.TrimSpace(node.Text), children}
			}
			return []byte(rawModJSON(tree(root))), "xml"
		}
	case ".json":
		parser := json.NewDecoder(bytes.NewReader(withoutBOM))
		parser.UseNumber()
		var value any
		if parser.Decode(&value) == nil {
			if parser.Decode(new(any)) == io.EOF {
				return []byte(rawModJSON(value)), "json"
			}
		}
	case ".bytes", ".csv", ".ini", ".md", ".txt":
		if utf8.Valid(withoutBOM) {
			return []byte(strings.NewReplacer("\r\n", "\n", "\r", "\n").Replace(string(withoutBOM))), "text"
		}
	}
	return data, "raw"
}
