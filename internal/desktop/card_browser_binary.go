package desktop

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"hash/crc32"
	"io"
	"os"
	"strings"
)

// JSON remains authoritative for older releases. A mismatched pair (e.g.
// a crash between renames) is a cache miss. Never decode the sidecar alone.
const browserBinaryMagic = "OPCB02"
const browserBinaryMin = 1024

var browserCRC = crc32.MakeTable(crc32.Castagnoli)

func browserBinaryPath(path string) string { return strings.TrimSuffix(path, ".json") + ".bin" }

func stageBrowserIndex(path string, snapshot indexSnapshot) (string, string, error) {
	if len(snapshot.Files) < browserBinaryMin {
		tmp, err := stageJSON(path, snapshot)
		return tmp, "", err
	}
	h := crc32.New(browserCRC)
	tmp, err := stageIndexFile(path, func(f *os.File) error {
		return json.NewEncoder(io.MultiWriter(f, h)).Encode(snapshot)
	})
	if err != nil {
		return "", "", err
	}
	return tmp, stageBrowserBinary(path, snapshot, h.Sum32()), nil
}

// A concurrent scan may have published a newer cache. A hard link commits
// only to an absent path. On volumes without hard links the next refresh
// will still create the binary cache through the normal scan path.
func warmBrowserBinary(path string, snapshot indexSnapshot, source []byte) {
	target := browserBinaryPath(path)
	if _, err := os.Lstat(target); !os.IsNotExist(err) {
		return
	}
	tmp := stageBrowserBinary(path, snapshot, crc32.Checksum(source, browserCRC))
	if tmp != "" {
		defer os.Remove(tmp)
		if _, err := os.Stat(path); err == nil {
			_ = os.Link(tmp, target)
		}
	}
}

func stageBrowserBinary(path string, snapshot indexSnapshot, checksum uint32) string {
	fast, _ := stageInExistingDir(path, ".pending-*.bin", func(f *os.File) error {
		data, err := encodeBrowserBinary(snapshot, checksum)
		if err != nil {
			return err
		}
		_, err = f.Write(data)
		return err
	})
	return fast
}

// Only the large, repetitive file table needs a binary representation.
func encodeBrowserBinary(s indexSnapshot, checksum uint32) ([]byte, error) {
	files := s.Files
	s.Files = nil
	header, err := json.Marshal(s)
	if err != nil {
		return nil, err
	}
	b := make([]byte, 0, len(files)*112+len(header)+32)
	b = append(b, browserBinaryMagic...)
	number := func(n int64) { b = binary.AppendVarint(b, n) }
	field := func(str string) { number(int64(len(str))); b = append(b, str...) }
	field(string(header))
	number(int64(len(files)))
	for name, file := range files {
		field(name)
		number(file.Bytes)
		stamp, err := file.Modified.MarshalBinary()
		if err != nil {
			return nil, err
		}
		number(int64(len(stamp)))
		b = append(b, stamp...)
		m := file.Card
		if m == nil {
			number(0)
			continue
		}
		number(m.PNGBytes)
		number(int64(m.Width))
		number(int64(m.Height))
		field(m.Kind)
		field(m.Game)
		field(m.Version)
		field(m.Title)
		field(m.Nickname)
		field(m.Gender)
	}
	return binary.LittleEndian.AppendUint32(b, crc32.Update(checksum, browserCRC, b)), nil
}

func readBrowserBinary(path string, source []byte) (indexSnapshot, bool) {
	var empty indexSnapshot
	f, err := os.Open(browserBinaryPath(path))
	if err != nil {
		return empty, false
	}
	defer f.Close()
	// The packed table is smaller than its JSON source.
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() > int64(len(source)) || st.Size() < int64(len(browserBinaryMagic)+4) {
		return empty, false
	}
	data := make([]byte, st.Size())
	if _, err := io.ReadFull(f, data); err != nil {
		return empty, false
	}
	payload := data[:len(data)-4]
	if !bytes.HasPrefix(payload, []byte(browserBinaryMagic)) || crc32.Update(crc32.Checksum(source, browserCRC), browserCRC, payload) != binary.LittleEndian.Uint32(data[len(payload):]) {
		return empty, false
	}
	return decodeBrowserTable(payload[len(browserBinaryMagic):])
}

func decodeBrowserTable(b []byte) (indexSnapshot, bool) {
	var s, empty indexSnapshot
	valid := true
	number := func() int64 {
		value, n := binary.Varint(b)
		if n <= 0 {
			valid = false
			return 0
		}
		b = b[n:]
		return value
	}
	field := func() []byte {
		n := number()
		if n < 0 || n > int64(len(b)) {
			valid = false
			return nil
		}
		value := b[:n]
		b = b[n:]
		return value
	}
	if json.Unmarshal(field(), &s) != nil || s.Files != nil {
		return empty, false
	}
	count := number()
	// Each entry contains a time.Time binary payload (at least 15 bytes).
	if !valid || count < 0 || count > int64(len(b))/19 {
		return empty, false
	}
	s.Files = make(map[string]indexedFile, min(count, 100000))
	for range count {
		name := string(field())
		file := indexedFile{Bytes: number()}
		if !valid || file.Modified.UnmarshalBinary(field()) != nil {
			return empty, false
		}
		if png := number(); png != 0 {
			file.Card = &cardMetadata{
				PNGBytes: png, Width: int(number()), Height: int(number()),
				Kind: string(field()), Game: string(field()), Version: string(field()),
				Title: string(field()), Nickname: string(field()), Gender: string(field()),
			}
		}
		if !valid {
			return empty, false
		}
		s.Files[name] = file
	}
	return s, len(b) == 0 && int64(len(s.Files)) == count
}
