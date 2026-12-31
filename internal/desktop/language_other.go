//go:build !windows

package desktop

import (
	"os"
	"strings"
)

func systemLanguage() string {
	name := upgradeFirst(os.Getenv("LC_ALL"), os.Getenv("LC_MESSAGES"), os.Getenv("LANG"))
	locale, _, _ := strings.Cut(name, ".")
	return locale
}
