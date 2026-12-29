package main

import (
	"bytes"
	"encoding/binary"
	"os"
	"testing"

	"golang.org/x/sys/windows"
)

func TestWindowIconResources(t *testing.T) {
	ico, err := os.ReadFile("icon.ico")
	if err != nil {
		t.Fatal(err)
	}
	resource := func(id, kind windows.ResourceID) []byte {
		t.Helper()
		info, err := windows.FindResource(0, id, kind)
		if err != nil {
			t.Fatalf("missing Windows resource %d/%d: %v (run go generate .)", kind, id, err)
		}
		data, err := windows.LoadResourceData(0, info)
		if err != nil {
			t.Fatal(err)
		}
		return data
	}
	for _, id := range []windows.ResourceID{3, 32512} {
		group := resource(id, windows.RT_GROUP_ICON)
		if len(group) < 20 || len(ico) < 22 || !bytes.Equal(group[:6], ico[:6]) {
			t.Fatalf("invalid icon group %d", id)
		}
		count := int(binary.LittleEndian.Uint16(group[4:6]))
		if count == 0 || len(group) < 6+14*count || len(ico) < 6+16*count {
			t.Fatal("invalid icon directory")
		}
		for i := 0; i < count; i++ {
			entry := ico[6+16*i:]
			size := int(binary.LittleEndian.Uint32(entry[8:]))
			start := int(binary.LittleEndian.Uint32(entry[12:]))
			image := windows.ResourceID(binary.LittleEndian.Uint16(group[6+14*i+12:]))
			if start+size > len(ico) || !bytes.Equal(ico[start:start+size], resource(image, windows.RT_ICON)) {
				t.Fatalf("icon group %d differs from icon.ico (run go generate .)", id)
			}
		}
	}
}
