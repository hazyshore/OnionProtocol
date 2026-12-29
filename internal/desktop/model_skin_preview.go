package desktop

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
)

var errSkinPackage = errors.New("请选择包含 NurutekaSkin 的原始 ZIP 或 unitypackage 文件")

// Only accept the three known maps from the supported preset. Never extract
// archive paths, run scripts, import Unity assemblies, or modify game assets.
func previewSkinMaps(raw []byte) ([]byte, error) {
	const limit = 12 << 20
	if len(raw) > limit {
		return nil, errSkinPackage
	}
	if bytes.HasPrefix(raw, []byte("PK")) {
		z, err := zip.NewReader(bytes.NewReader(raw), int64(len(raw)))
		if err != nil || len(z.File) > 64 {
			return nil, errSkinPackage
		}
		var pkg []byte
		for _, entry := range z.File {
			if !strings.EqualFold(filepath.Base(entry.Name), "NurutekaSkin.unitypackage") {
				continue
			}
			if pkg != nil || entry.UncompressedSize64 > limit {
				return nil, errSkinPackage
			}
			f, err := entry.Open()
			if err != nil {
				return nil, errSkinPackage
			}
			pkg, err = io.ReadAll(io.LimitReader(f, limit+1))
			f.Close()
			if err != nil || len(pkg) > limit {
				return nil, errSkinPackage
			}
		}
		raw = pkg
	}
	gz, err := gzip.NewReader(bytes.NewReader(raw))
	if err != nil {
		return nil, errSkinPackage
	}
	defer gz.Close()
	maps := map[string]int{
		"3cbf8d5ff61a598d897eba855b105e2f8f523adb04416fc2e6e745a02c6f385e": 0,
		"b8c0b99c5b910c4078d8874b3c723f3cbe7a1cd2862259095cd85ed5e6660ba5": 1,
		"5ba3dd0383aa1c15f18e4f2ae6ba3eaa82c526652f5a1e37dbcc849fbb24346e": 2,
	}
	var images [3][]byte
	archive := tar.NewReader(io.LimitReader(gz, 24<<20))
	for count := 0; count < 128; count++ {
		header, err := archive.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, errSkinPackage
		}
		if header.Typeflag != tar.TypeReg || !strings.HasSuffix(header.Name, "/asset") || header.Size > 4<<20 {
			continue
		}
		png, err := io.ReadAll(archive)
		if err != nil {
			return nil, errSkinPackage
		}
		if index, ok := maps[fmt.Sprintf("%x", sha256.Sum256(png))]; ok {
			images[index] = png
		}
	}
	var packed []byte
	for _, png := range images {
		if len(png) == 0 {
			return nil, errSkinPackage
		}
		packed = binary.LittleEndian.AppendUint32(packed, uint32(len(png)))
		packed = append(packed, png...)
	}
	return packed, nil
}

func (s *unitySession) importPreviewSkin(w http.ResponseWriter, r *http.Request) {
	raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 12<<20))
	if err != nil {
		http.Error(w, errSkinPackage.Error(), 400)
		return
	}
	data, err := previewSkinMaps(raw)
	if err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	s.frame.RLock()
	defer s.frame.RUnlock()
	if s.surface == nil || s.work == "" {
		w.WriteHeader(410)
		return
	}
	file, err := os.CreateTemp(s.work, "skin-maps-*.tmp")
	if err == nil {
		defer os.Remove(file.Name())
		_, err = file.Write(data)
		if closeErr := file.Close(); err == nil {
			err = closeErr
		}
		if err == nil {
			err = os.Rename(file.Name(), filepath.Join(s.work, "skin-maps.bin"))
		}
	}
	if err != nil {
		http.Error(w, "无法暂存预览贴图", 500)
		return
	}
	w.WriteHeader(204)
}
