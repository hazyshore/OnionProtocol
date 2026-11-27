package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unsafe"

	"golang.org/x/sys/windows"
)

type upgradeCredential struct {
	flags, kind     uint32
	target, comment *uint16
	written         windows.Filetime
	size            uint32
	blob            *uint16
	persist, count  uint32
	attributes      unsafe.Pointer
	alias, username *uint16
}

var upgradeAdvapi = windows.NewLazySystemDLL("advapi32.dll")

func upgradeMegaCredentialTarget(account string) string {
	hash := sha256.Sum256([]byte(strings.ToLower(account)))
	return "OnionProtocol/ModUpgrade/MEGA/" + hex.EncodeToString(hash[:12])
}

func upgradeValidAccount(s string) bool {
	return len(s) <= 254 && strings.Count(s, "@") == 1 && !strings.HasPrefix(s, "@") && !strings.HasSuffix(s, "@") &&
		!strings.ContainsAny(s, "/:<>\"\\?#") && !strings.ContainsFunc(s, func(r rune) bool { return unicode.IsSpace(r) || unicode.IsControl(r) })
}

func (a *App) UpgradeSaveMegaCredential(account, password string) error {
	account = strings.TrimSpace(account)
	if !upgradeValidAccount(account) || password == "" || strings.ContainsAny(password, "\r\n\x00") {
		return errors.New("请输入有效的 MEGA 账号和密码")
	}
	user, err := windows.UTF16PtrFromString(account)
	if err != nil {
		return errors.New("MEGA 账号无效")
	}
	blob, err := windows.UTF16FromString(password)
	if err != nil || len(blob) > 1281 {
		return errors.New("MEGA 密码格式无效")
	}
	target, _ := windows.UTF16PtrFromString(upgradeMegaCredentialTarget(account))
	comment, _ := windows.UTF16PtrFromString("OnionProtocol Mod Upgrade MEGA account")
	credential := upgradeCredential{kind: 1, target: target, comment: comment, size: uint32((len(blob) - 1) * 2), blob: &blob[0], persist: 2, username: user}
	ok, _, callErr := upgradeAdvapi.NewProc("CredWriteW").Call(uintptr(unsafe.Pointer(&credential)), 0)
	runtime.KeepAlive(&credential)
	clear(blob)
	if ok == 0 {
		return errors.New("无法写入 Windows 凭据管理器：" + callErr.Error())
	}
	return nil
}

func upgradeReadMegaCredential(account string) string {
	target, err := windows.UTF16PtrFromString(upgradeMegaCredentialTarget(account))
	if err != nil {
		return ""
	}
	var credential *upgradeCredential
	ok, _, _ := upgradeAdvapi.NewProc("CredReadW").Call(uintptr(unsafe.Pointer(target)), 1, 0, uintptr(unsafe.Pointer(&credential)))
	if ok == 0 || credential == nil {
		return ""
	}
	defer upgradeAdvapi.NewProc("CredFree").Call(uintptr(unsafe.Pointer(credential)))
	if credential.blob == nil || credential.size < 2 || credential.size > 2560 || credential.size%2 != 0 {
		return ""
	}
	return windows.UTF16ToString(unsafe.Slice(credential.blob, int(credential.size)/2))
}

func upgradeMegaPublic(u *url.URL) bool {
	switch strings.ToLower(u.Hostname()) {
	case "mega.nz", "www.mega.nz", "mega.co.nz":
		return u.Scheme == "https"
	}
	return false
}

func upgradeMegaAccountURL(raw string) (*url.URL, error) {
	tail := raw[len("mega://"):]
	account, remote, _ := strings.Cut(tail, "/")
	account, err := url.PathUnescape(account)
	if err != nil || !upgradeValidAccount(account) {
		return nil, errors.New("MEGA 来源地址缺少有效账号")
	}
	remote, err = url.PathUnescape(remote)
	if err != nil || strings.ContainsAny(remote, "\r\n\x00") {
		return nil, errors.New("MEGA 文件夹地址无效")
	}
	return &url.URL{Scheme: "mega", Host: account, Path: "/" + remote}, nil
}

func upgradeMegaAddress(u *url.URL) string {
	if u.Scheme != "mega" {
		return u.String()
	}
	return "mega://" + strings.ReplaceAll(url.PathEscape(u.Host), "@", "%40") + u.EscapedPath()
}

func upgradeMegaObject(source *url.URL, remote string) string {
	query := url.Values{"source": {upgradeMegaAddress(source)}, "path": {remote}}
	return "mega-object:///?" + query.Encode()
}

func upgradeMegaRemoteRoot(source *url.URL, prefix string) (string, error) {
	prefix, err := upgradeRemotePrefix(prefix)
	if err != nil {
		return "", err
	}
	root := "/"
	if source.Scheme == "mega" {
		root = source.Path
	}
	return path.Join(root, prefix), nil
}

func upgradeMegaArgument(value string) string {
	return `"` + strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(value) + `"`
}

// MEGAcmd has one login context per server. Serialize calls so a listing or
// download always uses the same account or exported folder as its command.
var upgradeMegaSlot = make(chan struct{}, 1)
var upgradeMegaLimit = int64(32 << 20)

func (a *App) upgradeMegaShell(ctx context.Context, source *url.URL, command string) ([]byte, error) {
	binary := a.upgradeHelper("megacmd")
	if binary == "" {
		return nil, errors.New("未找到 MEGAcmd 运行组件")
	}
	select {
	case upgradeMegaSlot <- struct{}{}:
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	defer func() { <-upgradeMegaSlot }()
	session := upgradeMegaAddress(source)
	a.upgrade.mu.Lock()
	current := a.upgrade.megaSession
	a.upgrade.mu.Unlock()
	var login []string
	if source.Scheme == "mega" {
		password := upgradeReadMegaCredential(source.Host)
		if password == "" {
			return nil, errors.New("请先在 Windows 凭据管理器保存 MEGA 登录")
		}
		login = []string{"login " + upgradeMegaArgument(source.Host), password}
	} else if upgradeMegaPublic(source) {
		login = []string{"login " + upgradeMegaArgument(source.String())}
	} else {
		return nil, errors.New("MEGA 来源地址无效")
	}
	if current != session {
		output, err := a.runUpgradeMega(ctx, binary, append(login, "whoami"))
		if err != nil {
			return nil, err
		}
		if upgradeMegaLoginFailed(output) && (source.Scheme != "mega" || !upgradeMegaAccountMatches(output, source.Host)) {
			return nil, errors.New("MEGA 登录失败或当前已有其他会话")
		}
		a.upgrade.mu.Lock()
		a.upgrade.megaSession = session
		a.upgrade.mu.Unlock()
	}
	output, err := a.runUpgradeMega(ctx, binary, []string{command})
	if err != nil || upgradeMegaLoginFailed(output) {
		a.upgrade.mu.Lock()
		a.upgrade.megaSession = ""
		a.upgrade.mu.Unlock()
		if err == nil {
			err = errors.New("MEGA 会话不可用")
		}
		return nil, err
	}
	return output, nil
}

type upgradeMegaErrLog struct{ bytes.Buffer }

func (l *upgradeMegaErrLog) Write(data []byte) (int, error) {
	if left := (64 << 10) - l.Len(); left > 0 {
		_, _ = l.Buffer.Write(data[:min(left, len(data))])
	}
	return len(data), nil
}

func (a *App) runUpgradeMega(ctx context.Context, binary string, commands []string) ([]byte, error) {
	commands = append(commands, "quit --only-shell")
	cmd := upgradeHiddenCommand(ctx, binary)
	cmd.Dir = filepath.Dir(binary)
	cmd.Stdin = strings.NewReader(strings.Join(commands, "\n") + "\n")
	var stderr upgradeMegaErrLog
	cmd.Stderr = &stderr
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, errors.New("无法启动 MEGAcmd")
	}
	written, err := upgradeReadLimited(stdout, upgradeMegaLimit)
	if err != nil {
		_ = cmd.Process.Kill()
	}
	if wait := cmd.Wait(); err != nil || wait != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, errors.New("MEGAcmd 传输失败")
	}
	return append(append(written, '\n'), stderr.Bytes()...), nil
}

func upgradeMegaAccountMatches(output []byte, account string) bool {
	for _, line := range strings.Split(strings.ToLower(string(output)), "\n") {
		line = strings.TrimSpace(line)
		for _, prefix := range []string{"account:", "you are logged in as", "logged in as"} {
			if _, value, ok := strings.Cut(line, prefix); ok && strings.Trim(strings.TrimSpace(value), ": \"'") == strings.ToLower(account) {
				return true
			}
		}
	}
	return false
}
func upgradeMegaLoginFailed(raw []byte) bool {
	lower := bytes.ToLower(raw)
	for _, word := range []string{"login failed", "not logged in", "already logged in", "login error", "invalid email", "invalid password", "invalid credentials", "error logging in", "authentication required", "multi-factor authentication"} {
		if bytes.Contains(lower, []byte(word)) {
			return true
		}
	}
	return false
}

type upgradeMegaStream struct {
	*os.File
	dir  string
	once sync.Once
}

func (s *upgradeMegaStream) Close() error {
	err := s.File.Close()
	s.once.Do(func() { _ = os.RemoveAll(s.dir) })
	return err
}

func (a *App) upgradeMegaOpen(ctx context.Context, source *url.URL, remote string) (io.ReadCloser, error) {
	if !strings.HasPrefix(remote, "/") || strings.ContainsAny(remote, "\r\n\x00") {
		return nil, errors.New("MEGA 文件地址无效")
	}
	dir, err := os.MkdirTemp("", "onion-upgrade-mega-")
	if err != nil {
		return nil, err
	}
	success := false
	defer func() {
		if !success {
			_ = os.RemoveAll(dir)
		}
	}()
	if _, err := a.upgradeMegaShell(ctx, source, "get "+upgradeMegaArgument(remote)+" "+upgradeMegaArgument(dir)); err != nil {
		return nil, err
	}
	name, err := upgradeRelative(path.Base(remote), false)
	if err != nil || strings.Contains(name, "/") {
		return nil, errors.New("MEGA 文件名无效")
	}
	file := filepath.Join(dir, name)
	info, err := os.Lstat(file)
	if err != nil || !info.Mode().IsRegular() {
		return nil, errors.New("MEGA 未返回所选文件")
	}
	in, err := os.Open(file)
	if err != nil {
		return nil, err
	}
	success = true
	return &upgradeMegaStream{File: in, dir: dir}, nil
}

var upgradeMegaLongLine = regexp.MustCompile(`^[-\w]{4}\s+\d+\s+(\d+)\s+(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\s+(.+)$`)

func upgradeParseMegaFiles(raw []byte, source *url.URL, root string, recursive bool) []upgradeRemote {
	var files []upgradeRemote
	for _, text := range strings.Split(string(raw), "\n") {
		line := strings.TrimSpace(text)
		size, modified := int64(-1), float64(0)
		if row := upgradeMegaLongLine.FindStringSubmatch(line); row != nil {
			if n, err := strconv.ParseInt(row[1], 10, 64); err == nil {
				size = n
			}
			date, _ := time.Parse("2006-01-02T15:04:05", row[2])
			modified, line = upgradeTime(date), strings.TrimSpace(row[3])
		}
		if !strings.HasPrefix(line, "/") {
			continue
		}
		relative, inside := upgradeUnderPrefix(line, strings.TrimRight(root, "/"))
		relative = strings.TrimLeft(relative, "/")
		if !inside || relative == "" || (!recursive && strings.Contains(relative, "/")) {
			continue
		}
		if _, err := upgradeRelative(relative, false); err != nil {
			continue
		}
		files = append(files, upgradeRemote{Path: relative, URL: upgradeMegaObject(source, line), Size: size, Modified: modified})
	}
	return files
}

func (a *App) upgradeMegaList(ctx context.Context, source *url.URL, prefix string, recursive bool) ([]upgradeRemote, error) {
	root, err := upgradeMegaRemoteRoot(source, prefix)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	raw, err := a.upgradeMegaShell(ctx, source, "find "+upgradeMegaArgument(root)+" --type=f -l --time-format=ISO6081_WITH_TIME")
	if err != nil {
		return nil, err
	}
	if files := upgradeParseMegaFiles(raw, source, root, recursive); len(files) > 0 {
		return files, nil
	}
	return nil, errors.New("MEGA 更新目录没有可读取的文件")
}

func (a *App) upgradeMegaRead(ctx context.Context, source *url.URL, remote string, limit int64) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	in, err := a.upgradeMegaOpen(ctx, source, remote)
	if err != nil {
		return nil, err
	}
	defer in.Close()
	return upgradeReadLimited(in, limit)
}
