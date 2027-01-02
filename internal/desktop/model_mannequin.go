package desktop

import (
	"bytes"
	"encoding/binary"
	"io"
	"os"
	"path/filepath"

	"github.com/pierrec/lz4/v4"
)

// Limit reads to the stock UnityFS v6 layout shipped in KK and KKS.
// KK compresses oo_base in many LZ4 blocks; KKS stores a single raw block.
func stockBundle(r io.ReaderAt, size int64) []byte {
	const limit = 64 << 20
	if size < 48 || size > limit {
		return nil
	}
	var head [96]byte
	if _, err := r.ReadAt(head[:], 0); err != nil || string(head[:12]) != "UnityFS\x00\x00\x00\x00\x06" {
		return nil
	}
	pos := 12
	for i := 0; i < 2; i++ {
		n := bytes.IndexByte(head[pos:], 0)
		if n < 0 {
			return nil
		}
		pos += n + 1
	}
	if pos+20 > len(head) {
		return nil
	}
	be := binary.BigEndian
	h := head[pos:]
	packed, raw := int(be.Uint32(h[8:])), int(be.Uint32(h[12:]))
	flags := be.Uint32(h[16:])
	if be.Uint64(h) != uint64(size) || (flags != 0x42 && flags != 0x43) || packed < 1 || packed > 1<<20 || raw < 30 || raw > 1<<20 {
		return nil
	}
	src, table := make([]byte, packed), make([]byte, raw)
	pos += 20
	if _, err := r.ReadAt(src, int64(pos)); err != nil {
		return nil
	}
	if n, err := lz4.UncompressBlock(src, table); err != nil || n != raw {
		return nil
	}
	pos += packed
	count := int(be.Uint32(table[16:]))
	if count < 1 || count > (len(table)-20)/10 {
		return nil
	}
	blocks := table[20 : 20+10*count]
	total := 0
	for i := 0; i < len(blocks); i += 10 {
		total += int(be.Uint32(blocks[i:]))
		if total > limit {
			return nil
		}
	}
	dst := make([]byte, total)
	off := 0
	for i := 0; i < len(blocks); i += 10 {
		length, n, codec := int(be.Uint32(blocks[i:])), int(be.Uint32(blocks[i+4:])), be.Uint16(blocks[i+8:])&63
		if length <= 0 || n <= 0 || int64(pos+n) > size {
			return nil
		}
		chunk := dst[off : off+length]
		switch codec {
		case 0:
			if n != length {
				return nil
			}
			if _, err := r.ReadAt(chunk, int64(pos)); err != nil {
				return nil
			}
		case 2, 3:
			if n > lz4.CompressBlockBound(length) {
				return nil
			}
			if cap(src) < n {
				src = make([]byte, n)
			}
			if _, err := r.ReadAt(src[:n], int64(pos)); err != nil {
				return nil
			}
			if written, err := lz4.UncompressBlock(src[:n], chunk); err != nil || written != length {
				return nil
			}
		default:
			return nil
		}
		pos += n
		off += length
	}
	if int64(pos) != size {
		return nil
	}
	return dst
}

// Unity serializes a TextAsset as a padded name, length and payload.
func stockTextAsset(raw []byte, name string) []byte {
	tag := binary.LittleEndian.AppendUint32(nil, uint32(len(name)))
	tag = append(tag, name...)
	for len(tag)%4 != 0 {
		tag = append(tag, 0)
	}
	pos := bytes.Index(raw, tag)
	if pos < 0 {
		return nil
	}
	b := editorBuffer{data: raw, at: pos + len(tag)}
	data, err := b.span(4)
	if err != nil {
		return nil
	}
	return data
}

func gameMannequin(root, game string) []byte {
	f, err := os.Open(filepath.Join(root, "abdata", "chara", "oo_base.unity3d"))
	if err != nil {
		return nil
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() {
		return nil
	}
	data := stockTextAsset(stockBundle(f, st.Size()), "mannequin")
	if len(data) > 8<<20 || !validFittingCard(data, game) {
		return nil
	}
	return bytes.Clone(data)
}
