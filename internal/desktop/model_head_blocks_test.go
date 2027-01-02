package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"testing"

	"github.com/pierrec/lz4/v4"
)

func TestPreviewHeadBlocksRoundTrip(t *testing.T) {
	be := binary.BigEndian
	raw := bytes.Repeat([]byte("rig-vertices-textures"), 19000)
	info := make([]byte, 91)
	be.PutUint32(info[16:], 1)
	be.PutUint32(info[20:], uint32(len(raw)))
	be.PutUint32(info[24:], uint32(len(raw)))
	be.PutUint16(info[28:], 0x40)
	be.PutUint32(info[30:], 1)
	be.PutUint64(info[42:], uint64(len(raw)))
	copy(info[54:], "CAB-test")
	z := make([]byte, lz4.CompressBlockBound(len(info)))
	n, err := lz4.CompressBlock(info, z, nil)
	if err != nil || n == 0 {
		t.Fatal(err)
	}
	h := append([]byte("UnityFS\x00\x00\x00\x00\x065.x.x\x005.6.2f1\x00"), make([]byte, 20)...)
	size := uint64(len(h) + n + len(raw))
	be.PutUint64(h[26:], size)
	be.PutUint32(h[34:], uint32(n))
	be.PutUint32(h[38:], uint32(len(info)))
	be.PutUint32(h[42:], 0x43)
	bundle := append(append(h, z[:n]...), raw...)
	packed, err := packHeadBlocks(context.Background(), bytes.NewReader(bundle), size)
	if err != nil {
		t.Fatal(err)
	}
	for _, data := range [][]byte{bundle, packed} {
		if !bytes.Equal(stockBundle(bytes.NewReader(data), int64(len(data))), raw) {
			t.Fatal("stock mannequin reader failed to decode UnityFS blocks")
		}
		if stockBundle(bytes.NewReader(data[:len(data)-1]), int64(len(data))) != nil {
			t.Fatal("accepted a truncated game bundle")
		}
	}
	if be.Uint64(packed[26:]) != uint64(len(packed)) || len(packed) >= len(bundle) {
		t.Fatal("invalid compressed size")
	}
	start := 46 + int(be.Uint32(packed[34:]))
	table := make([]byte, be.Uint32(packed[38:]))
	if n, err = lz4.UncompressBlock(packed[46:start], table); err != nil || n != len(table) {
		t.Fatal(err)
	}
	count := int(be.Uint32(table[16:]))
	if count < 2 || !bytes.Equal(table[20+count*10:], info[30:]) {
		t.Fatal("changed UnityFS directory")
	}
	var got []byte
	for i := 0; i < count; i++ {
		entry := table[20+i*10:]
		end := start + int(be.Uint32(entry[4:]))
		block := packed[start:end]
		if be.Uint16(entry[8:]) == 2 {
			decoded := make([]byte, be.Uint32(entry))
			if n, err = lz4.UncompressBlock(block, decoded); err != nil || n != len(decoded) {
				t.Fatal(err)
			}
			block = decoded
		}
		got = append(got, block...)
		start = end
	}
	if !bytes.Equal(raw, got) {
		t.Fatal("serialized payload changed")
	}
	for _, invalid := range [][]byte{bundle[:40], bundle[:len(bundle)-1], append(bundle, 0)} {
		if _, err = packHeadBlocks(context.Background(), bytes.NewReader(invalid), size); err == nil {
			t.Fatal("accepted bad bundle")
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err = packHeadBlocks(ctx, bytes.NewReader(bundle), size); err != context.Canceled {
		t.Fatal(err)
	}
}
