package desktop

import (
	"archive/zip"
	"encoding/csv"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

const filterBytes = 32 * 32 * 32 * 3
const maxFilterBundle = 32 << 20

type studioFilter struct {
	GUID   string `json:"guid"`
	Name   string `json:"name"`
	Bundle string `json:"bundle"`
	Asset  string `json:"asset"`
}

// A request can select only a bundle declared by a Studio Filter_*.csv
// inside this same enabled archive. Never resolve CSV paths on disk.
func readStudioFilters(mod ModRow, want string) ([]studioFilter, []byte) {
	f, err := modOpenIndexed(mod)
	if err != nil {
		return nil, nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return nil, nil
	}
	z, err := zip.NewReader(f, info.Size())
	if err != nil {
		return nil, nil
	}
	entries := map[string]*zip.File{}
	var lists []*zip.File
	for _, e := range z.File {
		name := strings.ToLower(strings.ReplaceAll(e.Name, "\\", "/"))
		if !strings.HasPrefix(name, "abdata/") || path.Clean(name) != name {
			continue
		}
		if strings.HasSuffix(name, ".unity3d") && e.UncompressedSize64 > 0 && e.UncompressedSize64 <= maxFilterBundle {
			entries[name] = e
		}
		if strings.HasPrefix(name, "abdata/studio/info/") && strings.HasPrefix(path.Base(name), "filter_") && strings.HasSuffix(name, ".csv") && len(lists) < 32 && e.UncompressedSize64 <= 256<<10 {
			lists = append(lists, e)
		}
	}
	var out []studioFilter
	for _, e := range lists {
		stream, err := e.Open()
		if err != nil {
			continue
		}
		rd := csv.NewReader(io.LimitReader(stream, 256<<10))
		rd.FieldsPerRecord = -1
		for len(out) < 1024 {
			row, err := rd.Read()
			if err != nil {
				break
			}
			if len(row) < 4 {
				continue
			}
			key := "abdata/" + strings.ToLower(strings.ReplaceAll(strings.TrimSpace(row[2]), "\\", "/"))
			asset, label := strings.TrimSpace(row[3]), strings.TrimSpace(row[1])
			bundle := entries[key]
			if bundle == nil || len(key) > 512 || asset == "" || label == "" || len(label) > 256 || len(asset) > 256 {
				continue
			}
			if want == "" {
				out = append(out, studioFilter{mod.GUID, label, key, asset})
				continue
			}
			if want != key {
				continue
			}
			data, err := bundle.Open()
			if err != nil {
				break
			}
			raw, err := io.ReadAll(io.LimitReader(data, maxFilterBundle+1))
			data.Close()
			stream.Close()
			if err != nil || uint64(len(raw)) != bundle.UncompressedSize64 {
				return nil, nil
			}
			return nil, raw
		}
		stream.Close()
	}
	return out, nil
}

func (a *App) modelFilters(w http.ResponseWriter, r *http.Request, root, game string) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if root == "" || game != "kk" && game != "kks" {
		http.NotFound(w, r)
		return
	}
	q := r.URL.Query()
	if q.Has("studio") {
		f, err := os.OpenInRoot(root, "abdata/studio/filter/00.unity3d")
		if err != nil {
			http.NotFound(w, r)
			return
		}
		defer f.Close()
		st, err := f.Stat()
		if err != nil || !st.Mode().IsRegular() || st.Size() <= 0 || st.Size() > maxFilterBundle {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		_, _ = io.CopyN(w, f, st.Size())
		return
	}
	guid, bundle := q.Get("guid"), q.Get("bundle")
	if (guid == "") != (bundle == "") {
		http.NotFound(w, r)
		return
	}
	var sources []ModRow
	if sameModPath(root, a.repository.configuredPath(game+"_root")) {
		mods := a.repository.configuredPath(game + "_mods")
		if mods == "" {
			mods = filepath.Join(root, "mods")
		}
		if catalog, err := a.previewMods(r.Context(), game, mods); err == nil && catalog != nil {
			sources = catalog.filterSources
		}
	}
	result := []studioFilter{}
	for _, mod := range sources {
		if r.Context().Err() != nil {
			return
		}
		if guid != "" && mod.GUID != guid {
			continue
		}
		rows, raw := readStudioFilters(mod, bundle)
		if raw != nil {
			w.Header().Set("Content-Type", "application/octet-stream")
			w.Write(raw)
			return
		}
		result = append(result, rows...)
		if len(result) >= 4096 {
			break
		}
	}
	if guid != "" || bundle != "" {
		http.NotFound(w, r)
		return
	}
	sort.Slice(result, func(i, j int) bool { return result[i].Name < result[j].Name })
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(result)
}
