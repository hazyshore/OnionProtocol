package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"hash/crc32"
	"io"
	"os"
	"path/filepath"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/simplifiedchinese"
)

type legacyStoredVolume struct {
	name   string
	offset int64
	size   int64
	crc    uint32
}

func legacyStoredEntry(file *os.File, offset, end int64) (legacyStoredVolume, bool) {
	var head [30]byte
	if _, err := file.ReadAt(head[:], offset); err != nil {
		return legacyStoredVolume{}, false
	}
	flags := binary.LittleEndian.Uint16(head[6:8])
	method := binary.LittleEndian.Uint16(head[8:10])
	nameSize := int64(binary.LittleEndian.Uint16(head[26:28]))
	extraSize := int64(binary.LittleEndian.Uint16(head[28:30]))
	data := offset + 30 + nameSize + extraSize
	if flags&9 != 0 || method != 0 || nameSize == 0 || data > end {
		return legacyStoredVolume{}, false
	}
	extra := make([]byte, nameSize+extraSize)
	if _, err := file.ReadAt(extra, offset+30); err != nil {
		return legacyStoredVolume{}, false
	}
	name := string(extra[:nameSize])
	if !utf8.ValidString(name) && flags&0x800 == 0 {
		name, _ = simplifiedchinese.GBK.NewDecoder().String(name)
	}
	normalized, err := archiveSafeMember(name)
	if err != nil || strings.Contains(normalized, "/") || !archiveFileCandidate(name) || archiveMediaFile(name) {
		return legacyStoredVolume{}, false
	}
	size := uint64(binary.LittleEndian.Uint32(head[18:22]))
	plain := uint64(binary.LittleEndian.Uint32(head[22:26]))
	const extended = 0xffffffff
	if size == extended || plain == extended {
		for fields := extra[nameSize:]; len(fields) >= 4; {
			kind := binary.LittleEndian.Uint16(fields[:2])
			length := int(binary.LittleEndian.Uint16(fields[2:4]))
			fields = fields[4:]
			if length > len(fields) {
				break
			}
			if kind == 1 {
				value := fields[:length]
				if plain == extended && len(value) >= 8 {
					plain = binary.LittleEndian.Uint64(value)
					value = value[8:]
				}
				if size == extended && len(value) >= 8 {
					size = binary.LittleEndian.Uint64(value)
				}
				break
			}
			fields = fields[length:]
		}
	}
	if size == 0 || size != plain || size > uint64(end-data) {
		return legacyStoredVolume{}, false
	}
	return legacyStoredVolume{name, data, int64(size), binary.LittleEndian.Uint32(head[14:18])}, true
}

func findLegacyStoredVolume(ctx context.Context, file *os.File) (legacyStoredVolume, error) {
	info, err := file.Stat()
	if err != nil {
		return legacyStoredVolume{}, err
	}
	signature := []byte("PK\x03\x04")
	const chunk = 1 << 20
	buffer := make([]byte, chunk+len(signature)-1)
	for offset := int64(0); offset < info.Size(); offset += chunk {
		if err := ctx.Err(); err != nil {
			return legacyStoredVolume{}, err
		}
		n, err := file.ReadAt(buffer, offset)
		if err != nil && !errors.Is(err, io.EOF) {
			return legacyStoredVolume{}, err
		}
		for cursor := 0; cursor < min(chunk, n); {
			p := bytes.Index(buffer[cursor:n], signature)
			if p < 0 || cursor+p >= chunk {
				break
			}
			cursor += p
			if entry, ok := legacyStoredEntry(file, offset+int64(cursor), info.Size()); ok {
				return entry, nil
			}
			cursor += len(signature)
		}
	}
	return legacyStoredVolume{}, nil
}

func recoverLegacyVolume(ctx context.Context, source, staging string) (string, error) {
	file, err := os.Open(source)
	if err != nil {
		return "", err
	}
	defer file.Close()
	entry, err := findLegacyStoredVolume(ctx, file)
	if err != nil || entry.name == "" {
		return "", err
	}
	target := filepath.Join(staging, entry.name)
	err = shareWriteNew(target, func(out *os.File) error {
		reader := io.NewSectionReader(file, entry.offset, entry.size)
		digest := crc32.NewIEEE()
		written, err := io.Copy(io.MultiWriter(out, digest), shareReader{ctx, reader})
		if err != nil {
			return err
		}
		if written != entry.size || digest.Sum32() != entry.crc {
			return errors.New("媒体中的分卷未通过 CRC 校验")
		}
		return ctx.Err()
	})
	return target, err
}
