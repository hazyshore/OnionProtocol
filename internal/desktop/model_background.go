package desktop

import (
	"encoding/json"
	"image"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Keep the list and the file endpoint scoped to the active preview. Only
// numbered ADV bundles and direct children of UserData/bg are addressable.
func backgroundType(kind, name string) string {
	if name == "" || filepath.Base(name) != name || strings.ContainsAny(name, "/\\:") {
		return ""
	}
	if kind == "adv" {
		if len(name) == len("00.unity3d") && name[0] >= '0' && name[0] <= '9' && name[1] >= '0' && name[1] <= '9' && strings.EqualFold(name[2:], ".unity3d") {
			return "application/octet-stream"
		}
	} else if kind == "bg" {
		switch strings.ToLower(filepath.Ext(name)) {
		case ".png":
			return "image/png"
		case ".jpg", ".jpeg":
			return "image/jpeg"
		case ".webp":
			return "image/webp"
		}
	}
	return ""
}

func modelBackground(w http.ResponseWriter, r *http.Request, root string) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	folder, err := os.OpenRoot(root)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer folder.Close()
	dirs := map[string]string{"adv": "abdata/adv/bg", "bg": "UserData/bg"}
	const maxBytes = 64 << 20
	q := r.URL.Query()
	kind, name := q.Get("kind"), q.Get("name")
	if kind == "" && name == "" {
		list := map[string][]string{"adv": {}, "bg": {}}
		for k, path := range dirs {
			d, err := folder.Open(path)
			if err != nil {
				continue
			}
			entries, _ := d.ReadDir(-1)
			d.Close()
			for _, entry := range entries {
				if backgroundType(k, entry.Name()) == "" || !entry.Type().IsRegular() {
					continue
				}
				info, err := entry.Info()
				if err == nil && info.Size() > 0 && info.Size() <= maxBytes {
					list[k] = append(list[k], entry.Name())
				}
			}
			sort.Strings(list[k])
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(list)
		return
	}
	mime := backgroundType(kind, name)
	if mime == "" {
		http.NotFound(w, r)
		return
	}
	dir, err := folder.OpenRoot(dirs[kind])
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer dir.Close()
	f, err := dir.Open(name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() <= 0 || st.Size() > maxBytes {
		http.NotFound(w, r)
		return
	}
	if kind == "bg" {
		cfg, format, err := image.DecodeConfig(io.LimitReader(f, 2<<20))
		if err != nil || "image/"+format != mime || cfg.Width <= 0 || cfg.Height <= 0 || int64(cfg.Width)*int64(cfg.Height) > 32_000_000 {
			http.NotFound(w, r)
			return
		}
	}
	w.Header().Set("Content-Type", mime)
	_, _ = io.Copy(w, io.NewSectionReader(f, 0, st.Size()))
}
