package desktop

import (
	"context"
	"encoding/xml"
	"image"
	"image/color"
	"os"
	"path/filepath"
	"testing"
)

func TestPreviewGameSpecificCatalog(t *testing.T) {
	root := t.TempDir()
	sample := func(version, game string) modManifest {
		return modManifest{GUID: "sample", Game: game, Version: version, Root: root, Path: filepath.Join(root, version+".zipmod"), Enabled: true}
	}
	scan := modScanSource{Source: ModSource{Root: root, Game: "kks"}, Index: map[string]modManifest{"sample": sample("v4.01", "")}, Duplicates: []modManifest{sample("5.0", "Koikatsu Sunshine"), sample("7", "Koikatsu")}}
	if got := selectPreviewMods(scan)["sample"].Version; got != "5.0" {
		t.Fatal(got)
	}
	scan.Source.Game = "kk"
	if got := selectPreviewMods(scan)["sample"].Version; got != "7" {
		t.Fatal(got)
	}
	scan.Source.Game = "kks"
	scan.Duplicates[0].Enabled = false
	if got := selectPreviewMods(scan)["sample"].Version; got != "v4.01" {
		t.Fatal(got)
	}
}
func TestPreviewMigrationRules(t *testing.T) {
	root := t.TempDir()
	const body = `<manifest schema-ver="1"><guid>new</guid><migrationInfo>
 <info guidOld="Mixed" category="ao_head" idOld="17" idNew="27"/>
 <info migrationType="MigrateAll" guidOld="all" guidNew="other"/>
 <info migrationType="MigrateAll" guidOld="builtin"/>
 <info migrationType="StripAll" guidOld="builtin"/>
 <info migrationType="MigrateAll" guidOld="ambiguous" guidNew="b"/>
 <info migrationType="MigrateAll" guidOld="ambiguous" guidNew="a"/>
 </migrationInfo></manifest>`
	var doc previewManifest
	if err := xml.Unmarshal([]byte(body), &doc); err != nil {
		t.Fatal(err)
	}
	p := filepath.Join(root, "a.zipmod")
	writeFixtureMod(t, p, body, map[string][]byte{})
	m, err := parseModManifest([]byte(body))
	if err != nil {
		t.Fatal(err)
	}
	m.Root, m.Path, m.Enabled = root, p, true
	scan := modScanSource{Source: ModSource{Game: "kks", Root: root}, Index: map[string]modManifest{"new": m, "mixed": m}}
	c := makePreviewCatalog(scan, true)
	if _, ok := c.entries["mixed"]; ok {
		t.Fatal("partial redirect leaked to other slots")
	}
	for _, tc := range []struct {
		from     string
		cat, old int
		to       string
		next     int
	}{
		{"mixed", 122, 17, "new", 27}, {"mixed", 121, 17, "mixed", 17}, {"mixed", 122, 18, "mixed", 18},
		{"all", 110, 120, "other", 120}, {"builtin", 430, 22, "", 22}, {"ambiguous", 130, 12, "ambiguous", 12},
	} {
		if g, n := c.migrate(tc.from, tc.cat, tc.old); g != tc.to || n != tc.next {
			t.Fatalf("%+v: %s %d", tc, g, n)
		}
	}
	if g, _ := makePreviewCatalog(scan, false).migrate("builtin", 430, 22); g != "builtin" {
		t.Fatal(g)
	}
	dir := filepath.Join(root, "BepInEx", "config")
	if err = os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(dir, "com.bepis.bepinex.sideloader.cfg"), []byte("# Migration enabled = true\nMigration enabled = false\r\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if previewMigrationEnabled(root) {
		t.Fatal("disabled migration")
	}
}
func TestPreviewPatternSlot(t *testing.T) {
	for _, v := range []string{"ClothesPanstPattern1", "ClothesTopPattern4", "ClothesTopPattern10", "ClothesBootsPattern1"} {
		if _, _, ok := previewPatternSlot("ChaFileClothes." + v); ok {
			t.Fatal(v)
		}
	}
	if i, j, ok := previewPatternSlot("ChaFileClothes.ClothesPantsPattern2"); !ok || i != 5 || j != 2 {
		t.Fatal(i, j)
	}
}
func TestPreviewRepositoryExactSlot(t *testing.T) {
	root := t.TempDir()
	src := ModSource{Root: root, Game: "kks"}
	archive := func(ver, slot, game string) modManifest {
		file := filepath.Join(root, ver+".zipmod")
		raw := []byte("122\nID,MainAB,MainData\n" + slot + ",chara/prop.unity3d,item" + slot + "\n")
		writeFixtureMod(t, file, "<manifest><guid>prop</guid></manifest>", map[string][]byte{"abdata/list/characustom/prop.csv": raw, "abdata/chara/prop.unity3d": []byte("mesh")})
		return modManifest{GUID: "prop", Game: game, Version: ver, Root: root, Path: file, Enabled: true}
	}
	versions := []modManifest{archive("1.2", "70", ""), archive("1.10", "80", ""), archive("2", "90", "Koikatsu")}
	p := modelFields{}
	if !previewRepositoryPiece(context.Background(), src, versions, 122, 70, p) || p["path"] != versions[0].Path || p["asset"] != "item70" {
		t.Fatal(p)
	}
	if previewRepositoryPiece(context.Background(), src, versions, 122, 90, modelFields{}) {
		t.Fatal("incompatible edition")
	}
	versions[0].Enabled = false
	if previewRepositoryPiece(context.Background(), src, versions, 122, 70, modelFields{}) {
		t.Fatal("disabled archive")
	}
}

func TestPreviewAreaMask(t *testing.T) {
	src := image.NewNRGBA(image.Rect(1, 2, 5, 4))
	for y := 2; y < 4; y++ {
		for x := 1; x < 5; x++ {
			src.SetNRGBA(x, y, color.NRGBA{uint8(30 * x), 40, 0, 0})
		}
	}
	dst := previewArea(src, 2)
	if dst.Bounds().Dx() != 2 || dst.Bounds().Dy() != 1 || dst.NRGBAAt(0, 0).R != 45 || dst.NRGBAAt(1, 0).R != 105 || dst.NRGBAAt(1, 0).A != 0 {
		t.Fatal(dst)
	}
}
