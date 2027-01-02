package desktop

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"errors"
	"io"
	"path/filepath"
	"strings"

	"golang.org/x/net/html/charset"
)

const (
	cleanupMixedMod   = "混合目录，保留 manifest.xml 和 abdata，不打包"
	cleanupInvalidMod = "无法确认是独立 Mod，已保留原件"
	cleanupPackingOff = "未启用修复并打包 Mod，已保留原目录"
)

// Cleanup can remove originals, so a GUID in arbitrary plugin XML is not
// sufficient. Require a manifest with its own GUID, not a nested migration.
func cleanupManifest(in io.Reader) (modManifest, error) {
	raw, err := io.ReadAll(io.LimitReader(in, (2<<20)+1))
	if err != nil {
		return modManifest{}, err
	}
	if len(raw) > 2<<20 {
		return modManifest{}, errors.New(cleanupInvalidMod)
	}
	decoder := xml.NewDecoder(bytes.NewReader(raw))
	decoder.CharsetReader = charset.NewReaderLabel
	var root modXMLElement
	if err := decoder.Decode(&root); err != nil || !strings.EqualFold(root.Name.Local, "manifest") {
		return modManifest{}, errors.New(cleanupInvalidMod)
	}
	var guid string
	for _, attr := range root.Attrs {
		if strings.EqualFold(attr.Name.Local, "guid") {
			guid = strings.TrimSpace(attr.Value)
		}
	}
	for _, child := range root.Children {
		if strings.EqualFold(child.Name.Local, "guid") {
			guid = strings.TrimSpace(child.Text)
		}
	}
	if guid == "" {
		return modManifest{}, errors.New(cleanupInvalidMod)
	}
	m, err := parseModManifest(raw)
	if err != nil || !strings.EqualFold(guid, m.GUID) {
		return modManifest{}, errors.New(cleanupInvalidMod)
	}
	return m, nil
}

// Both loose folders and ZIPs must represent one self-contained Mod. Only
// root documentation may accompany manifest.xml and the abdata payload.
type cleanupModLayout struct {
	data, mixed bool
}

func (layout *cleanupModLayout) add(name string, size int64) {
	name = strings.ToLower(filepath.ToSlash(name))
	if name == "manifest.xml" {
		return
	}
	ext := filepath.Ext(name)
	if strings.HasPrefix(name, "abdata/") {
		switch ext {
		case ".unity3d", ".unit-y3d", ".assetbundle", ".bundle", ".assets", ".csv", ".lst", ".bytes", ".txt", ".png", ".jpg", ".jpeg", ".dds", ".tga", ".bmp", ".webp", ".ogg", ".wav", ".json", ".xml", ".anim", ".mat", ".shader", ".fbx", ".ini", "":
			if filepath.Base(name) != "manifest.xml" {
				layout.data = layout.data || size > 0
				return
			}
		}
	} else if (ext == ".txt" || ext == ".md" || ext == "") && size <= 2<<20 {
		switch strings.TrimSuffix(name, ext) {
		case "readme", "license", "changelog", "说明", "使用说明":
			return
		}
	}
	layout.mixed = true
}

func (layout cleanupModLayout) check() error {
	if layout.mixed {
		return errors.New(cleanupMixedMod)
	}
	if !layout.data {
		return errors.New(cleanupInvalidMod)
	}
	return nil
}

func (projection shareModProjection) cleanupManifest(filename string) (modManifest, error) {
	member := projection.members["manifest.xml"]
	if member == nil || member.UncompressedSize64 > 2<<20 {
		return modManifest{}, errors.New(cleanupInvalidMod)
	}
	var layout cleanupModLayout
	existing := strings.EqualFold(filepath.Ext(filename), ".zipmod")
	for name, entry := range projection.members {
		// Existing zipmods can include documentation and root thumbnails.
		// Never use these exceptions when converting a download into a Mod.
		if existing && !strings.HasPrefix(name, "abdata/") {
			switch filepath.Ext(name) {
			case ".txt", ".pdf", ".md":
				continue
			case ".png", ".jpg", ".xml":
				if !strings.Contains(name, "/") {
					continue
				}
			}
		}
		layout.add(name, entry.FileInfo().Size())
	}
	if err := layout.check(); err != nil {
		return modManifest{}, err
	}
	f, err := member.Open()
	if err != nil {
		return modManifest{}, err
	}
	defer f.Close()
	return cleanupManifest(f)
}

// A ZIP containing a zipmod is an archive of downloads, not itself a Mod.
// Read the directory and candidate manifest without extracting to disk.
func cleanupArchive(file shareInputFile) (mod modManifest, containsZipmod bool, err error) {
	in, err := file.open()
	if err != nil {
		return modManifest{}, false, err
	}
	defer in.Close()
	reader, err := zip.NewReader(in, file.info.Size())
	if err != nil {
		return modManifest{}, false, err
	}
	for _, member := range reader.File {
		if member.FileInfo().IsDir() {
			continue
		}
		name := strings.ReplaceAll(member.Name, "\\", "/")
		if strings.EqualFold(filepath.Ext(name), ".zipmod") {
			containsZipmod = true
		}
		if !strings.EqualFold(filepath.Base(name), "manifest.xml") {
			continue
		}
		projection, err := projectShareMod(reader)
		if err != nil {
			return modManifest{}, false, err
		}
		m, err := projection.cleanupManifest(file.rel)
		return m, false, err
	}
	return modManifest{}, containsZipmod, nil
}
