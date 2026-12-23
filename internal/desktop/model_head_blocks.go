package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"io"

	"github.com/pierrec/lz4/v4"
)

func packHeadBlocks(ctx context.Context, r io.Reader, size uint64) ([]byte, error) {
	return packRawUnityBlocks(ctx, r, size, 256<<20)
}

func packRawUnityBlocks(ctx context.Context, r io.Reader, size, limit uint64) ([]byte, error) {
	bad := errors.New("unsupported UnityFS head layout")
	const prefix = "UnityFS\x00\x00\x00\x00\x065.x.x\x005.6.2f1\x00"
	const chunk = 128 << 10
	header := make([]byte, len(prefix)+20)
	if _, err := io.ReadFull(r, header); err != nil {
		return nil, err
	}
	be := binary.BigEndian
	fields := header[len(prefix):]
	if !bytes.HasPrefix(header, []byte(prefix)) || be.Uint64(fields) != size || be.Uint32(fields[16:]) != 0x43 {
		return nil, bad
	}
	encoded, decoded := be.Uint32(fields[8:]), be.Uint32(fields[12:])
	if encoded == 0 || encoded > 65536 || decoded < 55 || decoded > 65536 {
		return nil, bad
	}
	src, info := make([]byte, encoded), make([]byte, decoded)
	if _, err := io.ReadFull(r, src); err != nil {
		return nil, err
	}
	n, err := lz4.UncompressBlock(src, info)
	if err != nil || n != len(info) || be.Uint32(info[16:]) != 1 || be.Uint16(info[28:]) != 0x40 {
		return nil, bad
	}
	left := int(be.Uint32(info[20:]))
	if left == 0 || uint64(left) > limit || uint64(left+len(header)+len(src)) != size || uint32(left) != be.Uint32(info[24:]) {
		return nil, bad
	}
	count := (left + chunk - 1) / chunk
	table := make([]byte, len(info)+10*(count-1))
	copy(table, info[:16])
	be.PutUint32(table[16:], uint32(count))
	copy(table[20+10*count:], info[30:])
	raw, compressed := make([]byte, chunk), make([]byte, lz4.CompressBlockBound(chunk))
	var payload bytes.Buffer
	var compressor lz4.Compressor
	for i := 0; i < count; i++ {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		block := raw[:min(left, chunk)]
		if _, err = io.ReadFull(r, block); err != nil {
			return nil, err
		}
		left -= len(block)
		n, err = compressor.CompressBlock(block, compressed)
		if err != nil {
			return nil, err
		}
		stored, flags := block, uint16(0)
		if n > 0 && n < len(block) {
			stored, flags = compressed[:n], 2
		}
		entry := table[20+i*10:]
		be.PutUint32(entry, uint32(len(block)))
		be.PutUint32(entry[4:], uint32(len(stored)))
		be.PutUint16(entry[8:], flags)
		payload.Write(stored)
		if payload.Len() > 128<<20 {
			return nil, bad
		}
	}
	// Force archive CRC verification before publishing the replacement.
	if n, err = r.Read(raw[:1]); n != 0 || err != io.EOF {
		return nil, bad
	}
	packed := make([]byte, lz4.CompressBlockBound(len(table)))
	n, err = lz4.CompressBlock(table, packed, nil)
	if err != nil || n == 0 {
		return nil, bad
	}
	be.PutUint64(fields, uint64(len(header)+n+payload.Len()))
	be.PutUint32(fields[8:], uint32(n))
	be.PutUint32(fields[12:], uint32(len(table)))
	be.PutUint32(fields[16:], 0x42)
	return append(append(header, packed[:n]...), payload.Bytes()...), nil
}
