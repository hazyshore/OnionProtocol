package desktop

import (
	"archive/zip"
	"encoding/xml"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Resolve only declarations in enabled manifests. In particular, the
// repository's fuzzy GUID aliases are not slot migration instructions.
type previewCatalog struct {
	entries       map[string]ModRow
	rules         map[previewID]previewID
	rampSources   []modelFields
	filterSources []ModRow
}
type previewID struct {
	guid           string
	category, slot int
}

func previewMigrationEnabled(gameRoot string) bool {
	f, err := os.Open(filepath.Join(gameRoot, "BepInEx", "config", "com.bepis.bepinex.sideloader.cfg"))
	if err != nil {
		return true
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, 1<<20))
	if err != nil {
		return true
	}
	for _, line := range strings.Split(string(raw), "\n") {
		k, v, ok := strings.Cut(line, "=")
		if ok && strings.EqualFold(strings.TrimSpace(k), "Migration enabled") {
			enabled, err := strconv.ParseBool(strings.ToLower(strings.TrimSpace(v)))
			return err != nil || enabled
		}
	}
	return true
}

func previewCategory(label string) int {
	if v, err := strconv.Atoi(label); err == nil && v > 0 {
		return v
	}
	for base, set := range map[int]string{
		100: "bo_head bo_hair_b bo_hair_f bo_hair_s bo_hair_o co_top co_bot co_bra co_shorts co_gloves co_panst co_socks co_shoes",
		120: "ao_none ao_hair ao_head ao_face ao_neck ao_body ao_waist ao_leg ao_arm ao_hand ao_kokan",
		200: "cpo_sailor_a cpo_sailor_b cpo_sailor_c", 210: "cpo_jacket_a cpo_jacket_b cpo_jacket_c",
		400: "mt_face_detail mt_eyeshadow mt_cheek mt_lip mt_lipline mt_face_paint mt_eyebrow mt_eye_white mt_eye mt_eye_gradation mt_eye_hi_up mt_eye_hi_down mt_eyeline_up mt_eyeline_down mt_nose mt_mole face_preset",
		420: "mt_body_detail mt_body_paint mt_sunburn mt_nip mt_underhair",
		430: "mt_pattern mt_emblem mt_ramp mt_hairgloss",
	} {
		for i, name := range strings.Fields(set) {
			if strings.EqualFold(label, name) {
				return base + i
			}
		}
	}
	return -1
}

type previewManifest struct {
	XMLName xml.Name `xml:"manifest"`
	Schema  string   `xml:"schema-ver,attr"`
	Games   []string `xml:"game"`
	Rules   []struct {
		Kind     string `xml:"migrationType,attr"`
		From     string `xml:"guidOld,attr"`
		To       string `xml:"guidNew,attr"`
		Category string `xml:"category,attr"`
		Old      string `xml:"idOld,attr"`
		New      string `xml:"idNew,attr"`
	} `xml:"migrationInfo>info"`
}

func readPreviewManifest(m modManifest) previewManifest {
	m.ManifestPath = "manifest.xml"
	doc := readSideloaderManifest(m)
	if doc.Schema != "1" {
		return previewManifest{}
	}
	return doc
}

func readSideloaderManifest(m modManifest) previewManifest {
	var doc previewManifest
	f, err := modOpenIndexed(ModRow{Root: m.Root, Path: m.Path, Enabled: m.Enabled, Size: m.Size})
	if err != nil {
		return doc
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return doc
	}
	z, err := zip.NewReader(f, st.Size())
	if err != nil {
		return doc
	}
	for _, entry := range z.File {
		name := m.ManifestPath
		if name == "" {
			name = "manifest.xml"
		}
		if !strings.EqualFold(entry.Name, name) || entry.UncompressedSize64 > 2<<20 {
			continue
		}
		r, e := entry.Open()
		if e != nil {
			break
		}
		raw, e := io.ReadAll(io.LimitReader(r, 2<<20))
		r.Close()
		if e == nil && xml.Unmarshal(raw, &doc) == nil && (doc.Schema == "" || doc.Schema == "1") {
			return doc
		}
		break
	}
	return previewManifest{}
}
func (c *previewCatalog) addRules(owner string, doc previewManifest) {
	for _, r := range doc.Rules {
		src := previewID{strings.ToLower(strings.TrimSpace(r.From)), 0, 0}
		dst := previewID{strings.ToLower(strings.TrimSpace(r.To)), 0, 0}
		if src.guid == "" {
			continue
		}
		if dst.guid == "" {
			dst.guid = owner
		}
		switch strings.ToLower(strings.TrimSpace(r.Kind)) {
		case "stripall":
			dst.guid = ""
		case "migrateall":
		case "", "migrate":
			cat := previewCategory(strings.TrimSpace(r.Category))
			old, e := strconv.ParseInt(strings.TrimSpace(r.Old), 10, 32)
			next, e2 := strconv.ParseInt(strings.TrimSpace(r.New), 10, 32)
			if cat < 1 || e != nil || e2 != nil || old < 0 || next < 0 {
				continue
			}
			src.category, src.slot, dst.category, dst.slot = cat, int(old), cat, int(next)
		default:
			continue
		}
		if prev, exists := c.rules[src]; exists && prev != dst && dst.guid != "" {
			if prev.guid == "" {
				continue
			}
			// Two incompatible redirects cannot be resolved by map order.
			dst = src
		}
		c.rules[src] = dst
	}
}
func (c *previewCatalog) migrate(guid string, cat, slot int) (string, int) {
	if c == nil {
		return guid, slot
	}
	all, ok := c.rules[previewID{guid, 0, 0}]
	if ok && all.guid == "" {
		return "", slot
	}
	if dst, has := c.rules[previewID{guid, cat, slot}]; has {
		return dst.guid, dst.slot
	}
	if ok {
		return all.guid, slot
	}
	return guid, slot
}
