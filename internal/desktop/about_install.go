package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"golang.org/x/sys/windows"
)

func validUpdateAsset(s AboutUpdate) bool {
	return s.GitHub && s.CanInstall && releaseVersion.MatchString(s.Version) && s.asset == setupURL(s.Version) &&
		aboutSHA256.MatchString(s.SHA256) && s.Total > 0 && s.Total <= maxSetupBytes
}

func (a *App) AboutDownloadUpdate(version string) (AboutUpdate, error) {
	a.about.mu.Lock()
	state := a.about.update
	if (state.Status != "available" && state.Status != "ignored") || state.Version != version || !validUpdateAsset(state) {
		a.about.mu.Unlock()
		return state, errors.New("此版本没有可验证的安装包，请重新检查更新")
	}
	parent := a.ctx
	if parent == nil {
		parent = context.Background()
	}
	ctx, cancel := context.WithTimeout(parent, 30*time.Minute)
	defer cancel()
	a.about.cancel = cancel
	prior := state.Status
	state.Status, state.Bytes, state.Error = "downloading", 0, ""
	a.about.update = state
	a.about.mu.Unlock()
	a.publishAboutUpdate(state)
	file, err := a.downloadSetup(ctx, state, func(n int64) {
		state.Bytes = n
		a.about.mu.Lock()
		a.about.update = state
		a.about.mu.Unlock()
		a.publishAboutUpdate(state)
	})
	a.about.mu.Lock()
	a.about.cancel = nil
	if err == nil && ctx.Err() == nil {
		state.Status, state.Bytes, state.installer = "ready", state.Total, file
	} else {
		state.Status, state.Bytes = prior, 0
		switch ctx.Err() {
		case context.Canceled:
		case context.DeadlineExceeded:
			state.Error = "下载超时，请重试"
		default:
			state.Error = err.Error()
		}
	}
	a.about.update = state
	a.about.mu.Unlock()
	a.publishAboutUpdate(state)
	return state, nil
}

func (a *App) AboutCancelDownload() {
	a.about.mu.Lock()
	defer a.about.mu.Unlock()
	if a.about.cancel != nil {
		a.about.cancel()
	}
}

func (a *App) updateRoot() string { return filepath.Join(filepath.Dir(a.about.file), "updates") }

// Only delete files created by this updater. Do not traverse links or
// touch a user's downloads, game files or similarly named siblings.
func (a *App) cleanUpdateCache() {
	root, err := os.OpenRoot(a.updateRoot())
	if err != nil {
		return
	}
	defer root.Close()
	entries, err := os.ReadDir(a.updateRoot())
	if err != nil {
		return
	}
	for _, entry := range entries {
		name := entry.Name()
		if entry.Type().IsRegular() {
			pkg := strings.HasSuffix(name, ".pkg") && aboutSHA256.MatchString(strings.TrimSuffix(name, ".pkg"))
			part := strings.HasPrefix(name, "download-") && strings.HasSuffix(name, ".part")
			if info, e := entry.Info(); e == nil && (part || pkg && time.Since(info.ModTime()) > 7*24*time.Hour) {
				_ = root.Remove(name)
			}
		} else if entry.IsDir() && strings.HasPrefix(name, "install-") {
			dir, e := root.Open(name)
			if e != nil {
				continue
			}
			files, e := dir.ReadDir(2)
			dir.Close()
			if e != nil {
				continue
			}
			if len(files) == 1 && files[0].Type().IsRegular() {
				file := files[0].Name()
				version := strings.TrimSuffix(strings.TrimPrefix(file, "OnionProtocol.V3.Setup-"), ".exe")
				if releaseVersion.MatchString(version) && file == setupName(version) {
					_ = root.Remove(filepath.Join(name, file))
				}
			}
			_ = root.Remove(name)
		}
	}
}

// Only the release API can supply the expected digest. No URL, digest or
// executable path received from the WebView is ever passed to a process.
func (a *App) downloadSetup(ctx context.Context, state AboutUpdate, progress func(int64)) (string, error) {
	if !validUpdateAsset(state) {
		return "", errors.New("安装包信息无效")
	}
	root := a.updateRoot()
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", errors.New("无法创建更新缓存目录")
	}
	target := filepath.Join(root, state.SHA256+".pkg")
	if f, err := verifiedSetup(target, state); err == nil {
		f.Close()
		return target, nil
	}
	client := http.Client{}
	if a.about.client != nil {
		client = *a.about.client
	}
	client.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		u := req.URL
		if len(via) > 4 || u.Scheme != "https" || u.User != nil ||
			(u.Host != "release-assets.githubusercontent.com" && u.Host != "objects.githubusercontent.com" && u.Host != "github.com") {
			return http.ErrUseLastResponse
		}
		return nil
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, state.asset, nil)
	if err != nil {
		return "", errors.New("安装包地址无效")
	}
	req.Header.Set("User-Agent", "OnionProtocol-V3/"+aboutBuildVersion)
	resp, err := client.Do(req)
	if err != nil {
		return "", errors.New("连接 GitHub 下载服务失败，请重试或打开发布页")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("安装包下载失败，HTTP %d", resp.StatusCode)
	}
	if resp.ContentLength >= 0 && resp.ContentLength != state.Total {
		return "", errors.New("安装包长度与发布信息不符")
	}
	f, err := os.CreateTemp(root, "download-*.part")
	if err != nil {
		return "", errors.New("无法写入更新缓存")
	}
	defer os.Remove(f.Name())
	defer f.Close()
	h := sha256.New()
	reader := io.LimitReader(resp.Body, state.Total+1)
	buf := make([]byte, 128<<10)
	var n int64
	last := time.Now()
	for {
		count, e := reader.Read(buf)
		if count > 0 {
			if _, err = f.Write(buf[:count]); err != nil {
				return "", errors.New("写入更新缓存失败，请检查磁盘空间")
			}
			h.Write(buf[:count])
			n += int64(count)
			if time.Since(last) >= 250*time.Millisecond {
				progress(n)
				last = time.Now()
			}
		}
		if e == io.EOF {
			break
		}
		if e != nil {
			return "", errors.New("安装包下载中断，请重试")
		}
	}
	if n != state.Total || fmt.Sprintf("%x", h.Sum(nil)) != state.SHA256 {
		return "", errors.New("安装包大小或 SHA-256 校验失败，已丢弃")
	}
	if f.Sync() != nil || f.Close() != nil || os.Rename(f.Name(), target) != nil {
		return "", errors.New("保存更新安装包失败")
	}
	return target, nil
}

// Keep the Windows handle locked against replacement through CreateProcess.
func verifiedSetup(path string, state AboutUpdate) (*os.File, error) {
	bad := errors.New("更新文件已变化，请重新下载")
	if !validUpdateAsset(state) {
		return nil, bad
	}
	name, e := windows.UTF16PtrFromString(path)
	if e != nil {
		return nil, bad
	}
	handle, e := windows.CreateFile(name, windows.GENERIC_READ, windows.FILE_SHARE_READ, nil, windows.OPEN_EXISTING, windows.FILE_FLAG_OPEN_REPARSE_POINT, 0)
	if e != nil {
		return nil, bad
	}
	f := os.NewFile(uintptr(handle), path)
	info, e := f.Stat()
	if e == nil && info.Mode().IsRegular() && info.Size() == state.Total {
		h := sha256.New()
		if n, e := io.Copy(h, f); e == nil && n == state.Total && fmt.Sprintf("%x", h.Sum(nil)) == state.SHA256 {
			return f, nil
		}
	}
	f.Close()
	return nil, bad
}

func (a *App) AboutInstallUpdate(version string) error {
	a.about.mu.Lock()
	defer a.about.mu.Unlock()
	state := a.about.update
	if state.Status != "ready" || state.Version != version || !validUpdateAsset(state) || a.about.restart {
		return errors.New("更新未就绪")
	}
	f, err := verifiedSetup(state.installer, state)
	if err != nil {
		return err
	}
	f.Close()
	a.about.restart = true
	return nil
}

func setupArgs(dir string, restart bool) []string {
	args := []string{"/SILENT", "/NORESTART", "/NOCLOSEAPPLICATIONS", "/DIR=" + dir, "/OPUPDATE=1"}
	installed := false
	entries, _ := os.ReadDir(dir)
	for _, entry := range entries {
		file := entry.Name()
		if len(file) == 12 && strings.HasPrefix(file, "unins") && strings.HasSuffix(file, ".dat") {
			if info, err := os.Stat(filepath.Join(dir, strings.TrimSuffix(file, ".dat")+".exe")); err == nil && info.Mode().IsRegular() {
				installed = true
				break
			}
		}
	}
	if !installed {
		args = append(args, "/OPPORTABLE=1")
	}
	if restart {
		args = append(args, "/OPRESTART=1")
	}
	return args
}

// The installer requires this exact target. In particular, go run uses a
// temporary executable that cannot be updated in place.
func updateProgramDir() string {
	exe, err := os.Executable()
	if err != nil || !strings.EqualFold(filepath.Base(exe), "OnionProtocol.V3.exe") {
		return ""
	}
	return filepath.Dir(exe)
}

// Called only after the normal close guards have accepted shutdown.
func (a *App) finishAboutUpdate() error {
	a.about.mu.Lock()
	state, restart := a.about.update, a.about.restart
	if a.about.cancel != nil {
		a.about.cancel()
	}
	a.about.mu.Unlock()
	if state.Status != "ready" || (!restart && state.Mode != "exit") {
		return nil
	}
	dir := updateProgramDir()
	if dir == "" || !validUpdateAsset(state) {
		return errors.New("当前程序目录无法自动更新")
	}
	// Run from a fresh private directory, separate from other downloads.
	folder, err := os.MkdirTemp(a.updateRoot(), "install-")
	if err != nil {
		return err
	}
	path := filepath.Join(folder, setupName(state.Version))
	if err = os.Rename(state.installer, path); err != nil {
		os.Remove(folder)
		return err
	}
	f, err := verifiedSetup(path, state)
	if err != nil {
		os.Remove(path)
		os.Remove(folder)
		return err
	}
	defer f.Close()
	cmd := exec.Command(path, setupArgs(dir, restart)...)
	cmd.Dir = folder
	if err = cmd.Start(); err != nil {
		return err
	}
	return cmd.Process.Release()
}
