package desktop

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"time"
	"unsafe"

	wailsruntime "github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

var (
	aboutBuildVersion   = "3.0.0-dev"
	aboutBuildDate      = ""
	aboutBuildChannel   = "dev"
	aboutDistributionID string
)

type AboutTool struct {
	Name    string `json:"name"`
	Path    string `json:"path"`
	Version string `json:"version"`
	Minimum string `json:"minimum"`
	Status  string `json:"status"`
}

type AboutInfo struct {
	Version        string               `json:"version"`
	ReleaseDate    string               `json:"releaseDate"`
	Channel        string               `json:"channel"`
	DistributionID string               `json:"distributionId,omitempty"`
	Environment    string               `json:"environment"`
	Tools          map[string]AboutTool `json:"tools"`
}

func (a *App) AboutInformation() AboutInfo {
	sevenzip, winrar := a.archiveToolPaths()
	osVersion := windows.RtlGetVersion()
	return AboutInfo{
		Version: aboutBuildVersion, ReleaseDate: aboutBuildDate, Channel: aboutBuildChannel,
		DistributionID: aboutDistributionID,
		Environment: fmt.Sprintf("Windows NT %d.%d.%d · %s · %s",
			osVersion.MajorVersion, osVersion.MinorVersion, osVersion.BuildNumber, runtime.GOARCH, runtime.Version()),
		Tools: map[string]AboutTool{
			"winrar":   aboutToolStatus("WinRAR", winrar, archiveWinRARMinimum),
			"sevenzip": aboutToolStatus("7-Zip", sevenzip, archiveSevenZipMinimum),
		},
	}
}

type AboutLibrary struct {
	Roots       []string         `json:"roots"`
	Cards       int              `json:"cards"`
	Bytes       int64            `json:"bytes"`
	Scanning    bool             `json:"scanning"`
	Scan        *cardScanSummary `json:"scan,omitempty"`
	ScanRoot    string           `json:"scanRoot,omitempty"`
	ModCount    *int             `json:"modCount"`
	ModUpdated  float64          `json:"modUpdated"`
	ModIndexDir string           `json:"modIndexDir"`
	DataDir     string           `json:"dataDir"`
}

func (l *library) aboutLibrary() AboutLibrary {
	l.mu.Lock()
	defer l.mu.Unlock()
	info := AboutLibrary{Scanning: l.state.Running}
	if current := l.visibleCatalogLocked(); current != nil {
		info.Cards, info.Bytes = current.counts["all"], current.totalBytes
		info.Scan, info.ScanRoot = current.scan, l.state.Root
	}
	if !l.managed {
		if l.state.Root != "" {
			info.Roots = []string{l.state.Root}
		}
		return info
	}
	info.Roots = append([]string(nil), l.roots...)
	for _, root := range info.Roots {
		catalog := l.rootCatalogs[root]
		if catalog != nil && catalog.scan != nil && (info.Scan == nil || catalog.scan.Completed > info.Scan.Completed) {
			info.Scan, info.ScanRoot = catalog.scan, root
		}
	}
	return info
}

func (a *App) AboutLibraryStatus() AboutLibrary {
	info := a.library.aboutLibrary()
	a.repository.mu.Lock()
	file := a.repository.database
	info.DataDir = a.repository.profile
	a.repository.mu.Unlock()
	info.ModIndexDir = filepath.Dir(file)

	// Opening About must not initialize or migrate an index.
	if _, err := os.Stat(file); err != nil {
		if os.IsNotExist(err) {
			info.ModCount = new(int)
		}
		return info
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(file, true))
	if err != nil {
		return info
	}
	defer db.Close()
	var count int
	const query = "SELECT (SELECT count(*) FROM zipmod_global_index), coalesce(max(updated_at), 0) FROM zipmod_global_sources"
	if err := db.QueryRow(query).Scan(&count, &info.ModUpdated); err == nil {
		info.ModCount = &count
	}
	return info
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
	"developer":        "https://github.com/hazyshore",
	"project":          "https://github.com/hazyshore/OnionProtocol",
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
