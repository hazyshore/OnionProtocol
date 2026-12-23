package desktop

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestStilettoProfile(t *testing.T) {
	h := readHeelProfile(strings.NewReader("\ufeffangleLeg=24\r\nangleToes=339.5\r\nangleAnkle=0\r\nheight=0.06\r\nshoeScaleY=0\r\nshoeScaleZ=1.2\r\nshoeTranslateZ=-0.001\r\nshoeShearY=-12\r\n"))
	if h == nil || h.Toes != -20.5 || h.Leg != 24 || h.Scale != [3]float64{1, 1, 1.2} || h.Height != .06 || h.Translate[1] != -.001 || h.Shear[0] != -12 {
		t.Fatal(h)
	}
	for _, v := range []string{"height=.2", "height=NaN\nangleLeg=0", "height=0\nangleLeg=180", "height=1\nangleAnkle=9", "height=0\nangleLeg=25\nangleLeg=26", "height=.02\nangleAnkle=5\nshoeShearZ=90", "height=.02\nangleAnkle=5\n" + strings.Repeat("a", 8193)} {
		if readHeelProfile(strings.NewReader(v)) != nil {
			t.Fatal("invalid profile accepted")
		}
	}
}

func TestStilettoExactShoes(t *testing.T) {
	root := t.TempDir()
	file := filepath.Join(root, "shoe.zipmod")
	name := "Boot [A]"
	profile := []byte("height=.045\nangleAnkle=12\nangleLeg=5")
	writeFixtureMod(t, file, "<manifest><guid>demo</guid></manifest>", map[string][]byte{
		"BepInEx/Stiletto/" + name + ".txt": profile,
		"extra/path/Test.txt":               profile,
	})
	row := ModRow{Root: root, Path: file, Enabled: true}
	if heelFromArchive(row, "Test") != nil || heelFromArchive(row, "Boot") != nil {
		t.Fatal("unrelated file")
	}
	if h := heelFromArchive(row, name); h == nil || h.Ankle != 12 || h.Scale[2] != 1 {
		t.Fatal(h)
	}
	row.Enabled = false
	if heelFromArchive(row, name) != nil {
		t.Fatal("disabled archive")
	}
	dir := filepath.Join(root, "BepInEx", "config", "Stiletto", "Heels")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, name+".txt"), profile, 0600); err != nil {
		t.Fatal(err)
	}
	if h := heelFile(root, name); h == nil || h.Leg != 5 {
		t.Fatal(h)
	}
	for _, key := range []string{"../Boot", "..\\Boot", "D:Boot", "a\x00b", "../Heels/" + name} {
		if safeHeelName(key) {
			t.Fatal(key)
		}
	}
}
