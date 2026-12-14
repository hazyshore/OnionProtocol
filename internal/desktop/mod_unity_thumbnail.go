package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"image/png"
	"io"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/japanese"
)

const unityModThumbnailLimit = 96 << 20

func (r *modRepository) unityCache() string { return filepath.Join(r.profile, "mod-thumbnails") }

func (r *modRepository) unityCacheFile(row ModRow, info os.FileInfo) string {
	key := fmt.Sprintf("%s\x00%d\x00%d", row.Path, info.Size(), info.ModTime().UnixNano())
	return filepath.Join(r.unityCache(), fmt.Sprintf("%x.png", sha256.Sum256([]byte(key))))
}

func (a *App) ModRepositoryCacheUnityThumb(id, encoded string) error {
	if len(encoded) > 150_000 {
		return errors.New("缩略图过大")
	}
	data, err := base64.StdEncoding.DecodeString(encoded)
	if err != nil {
		return err
	}
	img, err := png.DecodeConfig(bytes.NewReader(data))
	if err != nil || img.Width != 112 || img.Height != 112 {
		return errors.New("缩略图尺寸无效")
	}
	r := a.repository
	row, err := r.findThumbnail(context.Background(), id)
	if err != nil {
		return err
	}
	file, err := modOpenIndexed(row)
	if err != nil {
		return err
	}
	info, err := file.Stat()
	_ = file.Close()
	if err != nil {
		return err
	}
	target := r.unityCacheFile(row, info)
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return err
	}
	stage, err := os.CreateTemp(filepath.Dir(target), ".thumbnail-*")
	if err != nil {
		return err
	}
	defer os.Remove(stage.Name())
	_, writeErr := stage.Write(data)
	closeErr := stage.Close()
	if writeErr != nil {
		return writeErr
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(stage.Name(), target)
}

type unityThumbnailPart struct {
	Textures []string `json:"textures"`
	file     *zip.File
}

func (r *modRepository) unityThumbnail(w http.ResponseWriter, req *http.Request) {
	if req.Method != http.MethodGet {
		http.NotFound(w, req)
		return
	}
	id, ok := strings.CutPrefix(req.URL.Path, "/mods/unity/")
	if !ok || len(id) > 4096 {
		http.NotFound(w, req)
		return
	}
	select {
	case r.thumbnailJobs <- struct{}{}:
		defer func() { <-r.thumbnailJobs }()
	case <-req.Context().Done():
		return
	}
	row, err := r.findThumbnail(req.Context(), id)
	if err != nil {
		http.NotFound(w, req)
		return
	}
	file, err := modOpenIndexed(row)
	if err != nil {
		http.NotFound(w, req)
		return
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil {
		http.NotFound(w, req)
		return
	}
	archive, err := zip.NewReader(file, stat.Size())
	if err != nil {
		http.NotFound(w, req)
		return
	}
	parts := unityThumbnailParts(archive)
	index := req.URL.Query().Get("part")
	if index == "" {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(parts)
		return
	}
	n, err := strconv.Atoi(index)
	if err != nil || n < 0 || n >= len(parts) {
		http.NotFound(w, req)
		return
	}
	entry := parts[n].file
	opened, err := entry.Open()
	if err != nil {
		http.NotFound(w, req)
		return
	}
	defer opened.Close()
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Content-Length", strconv.FormatUint(entry.UncompressedSize64, 10))
	_, _ = io.Copy(w, &modContextReader{ctx: req.Context(), reader: io.LimitReader(opened, unityModThumbnailLimit)})
}

func unityThumbnailParts(archive *zip.Reader) []unityThumbnailPart {
	parts := []unityThumbnailPart{}
	normalize := func(name string) string {
		return strings.Trim(strings.ToLower(strings.ReplaceAll(strings.TrimSpace(name), `\`, "/")), "/")
	}
	files := make(map[string]*zip.File)
	var lists []*zip.File
	for _, entry := range archive.File {
		if entry.FileInfo().IsDir() {
			continue
		}
		name := normalize(entry.Name)
		files[name] = entry
		if strings.HasSuffix(name, ".csv") && strings.Contains("/"+name, "/list/characustom") && entry.UncompressedSize64 <= 2<<20 {
			lists = append(lists, entry)
		}
	}
	slices.SortFunc(lists, func(a, b *zip.File) int { return strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name)) })
	resolve := func(value string) *zip.File {
		name := normalize(value)
		if name == "" {
			return nil
		}
		candidates := []string{name}
		if !strings.HasPrefix(name, "abdata/") {
			candidates = append(candidates, "abdata/"+name)
		}
		for _, item := range slices.Clone(candidates) {
			if path.Ext(item) == "" {
				candidates = append(candidates, item+".unity3d", item+".assetbundle")
			}
		}
		for _, item := range candidates {
			if entry := files[item]; entry != nil {
				return entry
			}
		}
		var unique *zip.File
		for key, entry := range files {
			for _, item := range candidates {
				if strings.HasSuffix(key, "/"+item) {
					if unique != nil && unique != entry {
						return nil
					}
					unique = entry
					break
				}
			}
		}
		return unique
	}
	for _, list := range lists {
		opened, err := list.Open()
		if err != nil {
			continue
		}
		raw, err := io.ReadAll(io.LimitReader(opened, 2<<20))
		_ = opened.Close()
		if err != nil {
			continue
		}
		if !utf8.Valid(raw) {
			if decoded, err := japanese.ShiftJIS.NewDecoder().Bytes(raw); err == nil {
				raw = decoded
			}
		}
		reader := csv.NewReader(strings.NewReader(strings.TrimPrefix(string(raw), "\ufeff")))
		reader.FieldsPerRecord = -1
		bundle, texture := -1, -1
		for {
			row, err := reader.Read()
			if err != nil {
				break
			}
			if bundle < 0 || texture < 0 {
				for i, field := range row {
					switch strings.ToLower(strings.TrimSpace(field)) {
					case "thumbab":
						bundle = i
					case "thumbtex":
						texture = i
					}
				}
				continue
			}
			if len(row) <= max(bundle, texture) {
				continue
			}
			name := strings.TrimSpace(row[texture])
			member := resolve(row[bundle])
			if name == "" || member == nil || member.UncompressedSize64 > unityModThumbnailLimit {
				continue
			}
			found := slices.IndexFunc(parts, func(part unityThumbnailPart) bool { return part.file == member })
			if found >= 0 {
				if !slices.Contains(parts[found].Textures, name) && len(parts[found].Textures) < 12 {
					parts[found].Textures = append(parts[found].Textures, name)
				}
				continue
			}
			parts = append(parts, unityThumbnailPart{Textures: []string{name}, file: member})
			if len(parts) >= 12 {
				return parts
			}
		}
	}
	return parts
}
