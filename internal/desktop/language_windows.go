package desktop

import "golang.org/x/sys/windows"

func systemLanguage() string {
	proc := windows.NewLazySystemDLL("kernel32.dll").NewProc("GetUserDefaultUILanguage")
	id, _, _ := proc.Call()
	switch id & 0x3ff {
	case 4:
		switch id {
		case 0x0404, 0x0c04, 0x1404, 0x7c04:
			return "zh-Hant"
		}
		return "zh-Hans"
	case 17:
		return "ja"
	case 18:
		return "ko"
	case 25:
		return "ru"
	default:
		return "en"
	}
}
