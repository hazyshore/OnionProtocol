package desktop

import (
	"errors"
	"unsafe"

	"golang.org/x/sys/windows"
)

func windowsUserData(raw []byte, protect bool, description string) ([]byte, error) {
	const noUI = 1
	if len(raw) == 0 || len(raw) > 128<<10 {
		return nil, errors.New("Windows 保护的数据大小无效")
	}
	in := windows.DataBlob{Size: uint32(len(raw)), Data: &raw[0]}
	var out windows.DataBlob
	var err error
	if protect {
		label, labelErr := windows.UTF16PtrFromString(description)
		if labelErr != nil {
			return nil, labelErr
		}
		err = windows.CryptProtectData(&in, label, nil, 0, nil, noUI, &out)
	} else {
		err = windows.CryptUnprotectData(&in, nil, nil, 0, nil, noUI, &out)
	}
	if err != nil {
		return nil, err
	}
	if out.Data == nil {
		return nil, errors.New("Windows 未返回保护数据")
	}
	defer windows.LocalFree(windows.Handle(uintptr(unsafe.Pointer(out.Data))))
	value := unsafe.Slice(out.Data, int(out.Size))
	defer clear(value)
	return append([]byte(nil), value...), nil
}
