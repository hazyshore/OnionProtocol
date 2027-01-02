package desktop

import (
	"bytes"
	"encoding/binary"
	"image/color"
	"testing"
)

func TestOutfitFrameAsset(t *testing.T) {
	raw := makeEditorPNG(t, 528, 720, color.RGBA{R: 255, A: 255})
	bundle := []byte("UnityFS\x00header")
	tag := "coorde_frame_back_f"
	bundle = binary.LittleEndian.AppendUint32(bundle, uint32(len(tag)))
	bundle = append(bundle, tag...)
	bundle = append(bundle, 0)
	bundle = binary.LittleEndian.AppendUint32(bundle, uint32(len(raw)))
	bundle = append(bundle, raw...)
	if !bytes.Equal(outfitFrame(bundle, tag), raw) {
		t.Fatal("lost named frame")
	}
	if outfitFrame(bundle, "coorde_frame_front_f") != nil || outfitFrame(bundle[:len(bundle)-1], tag) != nil {
		t.Fatal("accepted missing or truncated layer")
	}
	if stockTextAsset([]byte("mannequin"), "mannequin") != nil {
		t.Fatal("accepted asset without lengths")
	}
	if stockBundle(bytes.NewReader(nil), 1<<30) != nil {
		t.Fatal("oversized game bundle")
	}
}
