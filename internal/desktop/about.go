package desktop

import (
	"context"
	"errors"
	"fmt"
	"regexp"
	"runtime"
	"time"
	"unsafe"

	wailsruntime "github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

var (
	aboutBuildVersion = "3.0.0-dev"
	aboutBuildDate    = ""
	aboutBuildChannel = "dev"
)

type AboutTool struct {
	Name    string `json:"name"`
	Path    string `json:"path"`
	Version string `json:"version"`
	Minimum string `json:"minimum"`
	Status  string `json:"status"`
}

type AboutInfo struct {
	Version     string               `json:"version"`
	ReleaseDate string               `json:"releaseDate"`
	Channel     string               `json:"channel"`
	Tools       map[string]AboutTool `json:"tools"`
}

func (a *App) AboutInformation() AboutInfo {
	sevenzip, winrar := a.archiveToolPaths()
	return AboutInfo{Version: aboutBuildVersion, ReleaseDate: aboutBuildDate, Channel: aboutBuildChannel,
		Tools: map[string]AboutTool{
			"winrar":   aboutToolStatus("WinRAR", winrar, archiveWinRARMinimum),
			"sevenzip": aboutToolStatus("7-Zip", sevenzip, archiveSevenZipMinimum),
		}}
}

func aboutToolStatus(name, file, minimum string) AboutTool {
	state := AboutTool{Name: name, Path: file, Minimum: minimum, Status: "missing"}
	if file == "" {
		return state
	}
	state.Version = compressionToolVersion(file)
	state.Status = "unknown"
	if version, ok := parseAboutVersion(state.Version); ok {
		limit, _ := parseAboutVersion(minimum)
		state.Status = "ok"
		if compareAboutVersion(version, limit) < 0 {
			state.Status = "old"
		}
	}
	return state
}

var aboutSevenZipRelease = regexp.MustCompile(`(?im)^[\t ]*7-Zip(?:\s+\(a\))?\s+([0-9]+(?:\.[0-9]+){1,3})\b`)

func compressionToolVersion(file string) string {
	if version := aboutSevenZipBanner(file); version != "" {
		return version
	}
	return aboutExecutableVersion(file)
}

func aboutSevenZipBanner(file string) string {
	if !validSoftwareTool(file, "7z.exe") {
		return ""
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	output, err := runArchiveTool(ctx, file, "", "i")
	if err != nil {
		return ""
	}
	if match := aboutSevenZipRelease.FindSubmatch(output); len(match) != 0 {
		return string(match[1])
	}
	return ""
}

func aboutExecutableVersion(file string) string {
	size, err := windows.GetFileVersionInfoSize(file, nil)
	if err != nil || size == 0 || size > 4<<20 {
		return ""
	}
	data := make([]byte, size)
	buffer := unsafe.Pointer(&data[0])
	if err := windows.GetFileVersionInfo(file, 0, size, buffer); err != nil {
		return ""
	}
	var fixed *windows.VS_FIXEDFILEINFO
	var length uint32
	if err := windows.VerQueryValue(buffer, `\`, unsafe.Pointer(&fixed), &length); err != nil ||
		fixed == nil || uintptr(length) < unsafe.Sizeof(*fixed) || fixed.Signature != 0xfeef04bd {
		return ""
	}
	major, minor := fixed.FileVersionMS>>16, fixed.FileVersionMS&0xffff
	patch, build := fixed.FileVersionLS>>16, fixed.FileVersionLS&0xffff
	runtime.KeepAlive(data)
	version := fmt.Sprintf("%d.%d", major, minor)
	if build != 0 {
		return fmt.Sprintf("%s.%d.%d", version, patch, build)
	}
	if patch != 0 {
		return fmt.Sprintf("%s.%d", version, patch)
	}
	return version
}

var aboutExternalPages = map[string]string{
	"afdian-subscribe": "https://www.ifdian.net/a/hazyshore",
	"afdian-claim":     defaultCompletionEndpoint + "afdian/claim",
	"kofi-subscribe":   "https://ko-fi.com/hazyshore",
	"kofi-claim":       defaultCompletionEndpoint + "kofi/claim",
	"developer":        "https://space.bilibili.com/58672844",
	"qq":               "https://qm.qq.com/cgi-bin/qm/qr?k=KPzBbAVoMOy1HMuLOANEadpnD1evW9J5&jump_from=webapi&authKey=ptXjvx4SvmUipcx615O7gLBNPYdutoatFzDg4Aa/anyUYup7kp03os63OY8QqX1x",
}

func (a *App) AboutOpenLink(key string) error {
	address := aboutExternalPages[key]
	if address == "" {
		return errors.New("未知的关于页面链接")
	}
	if a.ctx == nil {
		return errors.New("桌面窗口尚未就绪")
	}
	wailsruntime.BrowserOpenURL(a.ctx, address)
	return nil
}
