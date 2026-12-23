package desktop

import (
	"bytes"
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
)

func TestModelLocalGrade(t *testing.T) {
	for _, tc := range []struct {
		game, folder, file string
		dim, offset        int
	}{
		{"kk", "Koikatu_Data", "sharedassets2.assets", 16, 76},
		{"kks", "KoikatsuSunshine_Data", "sharedassets3.assets", 24, 96},
	} {
		t.Run(tc.game, func(t *testing.T) {
			root := t.TempDir()
			folder := filepath.Join(root, tc.folder)
			if err := os.Mkdir(folder, 0700); err != nil {
				t.Fatal(err)
			}
			meta := make([]byte, 160)
			copy(meta, "\x0a\x00\x00\x00Lut_Amount\x00\x00")
			pixels := bytes.Repeat([]byte{2, 3, 4}, 32768)
			for i, n := range []int{1024, 32, len(pixels), 3, 1} {
				binary.LittleEndian.PutUint32(meta[tc.dim+i*4:], uint32(n))
			}
			asset := filepath.Join(folder, tc.file)
			res := tc.file + ".resS"
			for i, n := range []int{12, len(pixels), len(res)} {
				binary.LittleEndian.PutUint32(meta[tc.offset+i*4:], uint32(n))
			}
			copy(meta[tc.offset+12:], res)
			write := func(path string, data []byte) {
				t.Helper()
				if err := os.WriteFile(path, data, 0600); err != nil {
					t.Fatal(err)
				}
			}
			write(asset, meta)
			write(asset+".resS", pixels)
			if modelGrade(root, tc.game) != nil {
				t.Fatal("truncated stream accepted")
			}
			write(asset+".resS", append(make([]byte, 12), pixels...))
			if !bytes.Equal(modelGrade(root, tc.game), pixels) {
				t.Fatal("wrong RGB bytes")
			}
			meta[tc.offset+12] = '.'
			write(asset, meta)
			if modelGrade(root, tc.game) != nil {
				t.Fatal("unexpected stream accepted")
			}
		})
	}
}
