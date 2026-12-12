package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestArchivePreviewExpandsOnlyUnpackFolders(t *testing.T) {
	root := t.TempDir()
	folder := filepath.Join(root, "待处理目录")
	if err := os.MkdirAll(filepath.Join(folder, "子目录"), 0o700); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(folder, "子目录", "示例.zip")
	if err := os.WriteFile(file, []byte("preview fixture"), 0o600); err != nil {
		t.Fatal(err)
	}
	paths := []string{folder, file, filepath.Join(root, "不存在")}
	unpack, err := archivePreviewEntries("unpack", paths)
	if err != nil || len(unpack) != 1 || unpack[0].Directory || unpack[0].Relative != "子目录" || unpack[0].Name != "示例.zip" {
		t.Fatalf("unpack items = %+v, %v", unpack, err)
	}
	if unpack[0].Size == nil || *unpack[0].Size != int64(len("preview fixture")) {
		t.Fatalf("unpack file size = %v", unpack[0].Size)
	}
	pack, err := archivePreviewEntries("pack", paths)
	if err != nil || len(pack) != 1 || !pack[0].Directory || pack[0].Name != "待处理目录" || pack[0].Size != nil {
		t.Fatalf("pack items = %+v, %v", pack, err)
	}
}
