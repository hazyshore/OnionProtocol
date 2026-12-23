package desktop

import (
	"archive/zip"
	"context"
	"encoding/base64"
	"io"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Only numeric pose data crosses the scene boundary. A card cannot supply
// a filename or choose a component to load.
type previewHeel struct {
	Slot      int        `json:"slot"`
	Name      string     `json:"name"`
	Source    string     `json:"source"`
	Leg       float64    `json:"leg"`
	Ankle     float64    `json:"ankle"`
	Toes      float64    `json:"toes"`
	Height    float64    `json:"height"`
	Scale     [3]float64 `json:"scale"`
	Angle     float64    `json:"angle"`
	Translate [2]float64 `json:"translate"`
	Shear     [2]float64 `json:"shear"`
}

func readHeelProfile(r io.Reader) *previewHeel {
	const limit = 8192
	raw, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil || len(raw) > limit {
		return nil
	}
	h := &previewHeel{Scale: [3]float64{1, 1, 1}}
	dst := map[string]*float64{
		"angleleg": &h.Leg, "angleankle": &h.Ankle, "angletoes": &h.Toes, "height": &h.Height,
		"shoescalex": &h.Scale[0], "shoescaley": &h.Scale[1], "shoescalez": &h.Scale[2],
		"shoeangle": &h.Angle, "shoetranslatey": &h.Translate[0], "shoetranslatez": &h.Translate[1],
		"shoesheary": &h.Shear[0], "shoeshearz": &h.Shear[1],
	}
	seen := map[string]bool{}
	for _, line := range strings.Split(strings.TrimPrefix(string(raw), "\uFEFF"), "\n") {
		key, value, ok := strings.Cut(line, "=")
		key = strings.ToLower(strings.TrimSpace(key))
		if dst[key] == nil {
			continue
		}
		f, e := strconv.ParseFloat(strings.TrimSpace(value), 64)
		if !ok || e != nil || math.IsInf(f, 0) || math.IsNaN(f) || seen[key] {
			return nil
		}
		seen[key] = true
		switch {
		case strings.HasPrefix(key, "angle"):
			if math.Abs(f) > 360 {
				return nil
			}
			f = math.Remainder(f, 360)
			if math.Abs(f) > 90 {
				return nil
			}
		case strings.HasPrefix(key, "shoescale"):
			if f == 0 {
				f = 1
			}
			if f < .25 || f > 2 {
				return nil
			}
		case strings.HasPrefix(key, "shoetranslate"):
			if math.Abs(f) > .2 {
				return nil
			}
		case key == "height":
			if f < -.1 || f > .5 {
				return nil
			}
		default:
			if math.Abs(f) > 75 {
				return nil
			}
		}
		*dst[key] = f
	}
	if !seen["height"] || (!seen["angleleg"] && !seen["angleankle"]) {
		return nil
	}
	return h
}

func heelFile(root, name string) *previewHeel {
	if root == "" || !safeHeelName(name) {
		return nil
	}
	f, e := os.OpenInRoot(root, filepath.Join("BepInEx", "config", "Stiletto", "Heels", name+".txt"))
	if e != nil {
		return nil
	}
	defer f.Close()
	if st, e := f.Stat(); e != nil || !st.Mode().IsRegular() {
		return nil
	}
	return readHeelProfile(f)
}

func safeHeelName(name string) bool {
	return name != "" && len(name) <= 512 && filepath.IsLocal(name+".txt") && !strings.ContainsAny(name, "/\\:\x00\r\n") && name != "." && name != ".."
}

func heelFromArchive(row ModRow, name string) *previewHeel {
	if !row.Enabled || !safeHeelName(name) {
		return nil
	}
	f, e := modOpenIndexed(row)
	if e != nil {
		return nil
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil {
		return nil
	}
	ar, e := zip.NewReader(f, st.Size())
	if e != nil {
		return nil
	}
	for _, prefix := range []string{"BepInEx/config/Stiletto/Heels/", "BepInEx/Stiletto/Heels/", "BepInEx/Stiletto/"} {
		var hit *zip.File
		for _, v := range ar.File {
			if !strings.EqualFold(filepath.ToSlash(v.Name), prefix+name+".txt") {
				continue
			}
			if hit != nil || !v.Mode().IsRegular() || v.UncompressedSize64 > 8192 {
				return nil
			}
			hit = v
		}
		if hit != nil {
			rd, e := hit.Open()
			if e != nil {
				return nil
			}
			defer rd.Close()
			return readHeelProfile(rd)
		}
	}
	return nil
}

func (a *App) previewShoe(ctx context.Context, root, game string, slot int, name, asset string, parts []modelFields, selected previewMaterialSlot) *previewHeel {
	if (slot != 7 && slot != 8) || selected.Missing || !safeHeelName(name) {
		return nil
	}
	use := func(h *previewHeel, src string) *previewHeel { h.Name, h.Slot, h.Source = name, slot, src; return h }
	if h := heelFile(root, name); h != nil {
		return use(h, "local")
	}
	if selected.GUID == "" || asset == "" {
		return nil
	}
	for _, p := range parts {
		if p["role"] != "clothes" || p["index"] != slot || p["guid"] != selected.GUID || p["asset"] != asset {
			continue
		}
		path, _ := p["path"].(string)
		mods := a.repository.configuredPath(game + "_mods")
		if mods == "" {
			mods = filepath.Join(root, "mods")
		}
		if h := heelFromArchive(ModRow{Root: mods, Path: path, Enabled: true}, name); h != nil {
			return use(h, "archive")
		}
	}
	// Share a profile only for the same catalog item in a second configured
	// installation. A translated name or a coincident numeric ID is insufficient.
	other := "kks"
	if game == "kks" {
		other = "kk"
	}
	base := a.repository.configuredPath(other + "_root")
	h := heelFile(base, name)
	if h == nil {
		return nil
	}
	key := other + "_mods"
	mods := a.repository.configuredPath(key)
	if mods == "" {
		mods = filepath.Join(base, "mods")
	}
	id := base64.RawURLEncoding.EncodeToString([]byte(key + "\x00" + selected.GUID))
	row, e := a.repository.find(ctx, id)
	if e != nil || !row.Enabled || !sameModPath(mods, row.Root) || !strings.EqualFold(row.Primary, selected.GUID) {
		return nil
	}
	match := modelFields{}
	if !modelZipPiece(row, 112, selected.ID, match) || match["asset"] != asset {
		return nil
	}
	list, _ := match["runtimeTextures"].(map[string]string)
	if !strings.EqualFold(list["Name"], name) {
		return nil
	}
	return use(h, other)
}
