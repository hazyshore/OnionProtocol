package desktop

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"unsafe"

	"golang.org/x/sys/windows"
)

// Bound to a single surface, not to the reusable player. The original file
// remains the authority for the source digest, edits, and KKEx records.
type unityEditionView struct {
	session string
	handle  windows.Handle
}

const editionHeaderBytes = 4 + 2*sha256.Size*2 // size, source and view SHA-256 in hex

func (v *unityEditionView) close() {
	if v.handle != 0 {
		windows.CloseHandle(v.handle)
		v.handle = 0
	}
}

func (v *unityEditionView) publish(source *editorCard, target string) error {
	if v.session == "" || v.handle != 0 || len(source.token) != sha256.Size*2 {
		return errors.New("无效的跨版本预览会话")
	}
	if _, err := source.convert(target); err != nil {
		return err
	}
	name, err := windows.UTF16PtrFromString("Local\\OnionPreview-" + v.session + "-card")
	if err != nil {
		return err
	}
	var addr uintptr
	var header []byte
	defer func() {
		if addr != 0 {
			windows.UnmapViewOfFile(addr)
		}
	}()
	card, err := source.buildInto(nil, func(n int) ([]byte, error) {
		size := editionHeaderBytes + n
		h, e := windows.CreateFileMapping(windows.InvalidHandle, nil, windows.PAGE_READWRITE, 0, uint32(size), name)
		v.handle = h
		if e != nil {
			return nil, e
		}
		addr, e = windows.MapViewOfFile(h, windows.FILE_MAP_WRITE, 0, 0, uintptr(size))
		if e != nil {
			return nil, e
		}
		memory := unsafe.Slice((*byte)(unsafe.Pointer(addr)), size)
		header = memory[:editionHeaderBytes]
		return memory[editionHeaderBytes:], nil
	})
	if err != nil {
		v.close()
		return err
	}
	sum := sha256.Sum256(card)
	binary.LittleEndian.PutUint32(header, uint32(len(card)))
	copy(header[4:], source.token)
	hex.Encode(header[4+sha256.Size*2:], sum[:])
	return nil
}
