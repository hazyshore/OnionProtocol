package desktop

import (
	"archive/zip"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const (
	upgradeOfficialSources     = "https://raw.githubusercontent.com/IllusionMods/KKManager/master/src/KKManager.Updater/sources.config"
	upgradeDefaultBetterRepack = "https://mod.xrmpc.com/betterrepack_crawl.ndjson"
	upgradeMaxData             = 128 << 20
)

func upgradeSourceURL(raw string) (*url.URL, error) {
	raw = strings.TrimSpace(raw)
	if strings.ContainsAny(raw, "\r\n\x00") {
		return nil, errors.New("更新源地址无效")
	}
	if strings.HasPrefix(strings.ToLower(raw), "mega://") {
		return upgradeMegaAccountURL(raw)
	}
	u, err := url.Parse(raw)
	if err != nil || u.Opaque != "" || (u.Fragment != "" && !upgradeMegaPublic(u)) {
		return nil, errors.New("更新源地址无效")
	}
	switch u.Scheme {
	case "https", "http", "ftp", "csb", "mega":
		if u.Hostname() != "" {
			return u, nil
		}
	case "file":
		if file := upgradeLocalPath(u); filepath.IsAbs(file) {
			return u, nil
		}
	}
	return nil, errors.New("不支持该更新来源")
}

func upgradeLocalPath(u *url.URL) string {
	p := u.Path
	if len(p) >= 3 && p[0] == '/' && p[2] == ':' {
		p = p[1:]
	}
	if u.Host != "" && !strings.EqualFold(u.Host, "localhost") {
		p = "//" + u.Host + p
	}
	return filepath.FromSlash(p)
}

func upgradeSourceDisplay(raw string) string {
	u, err := upgradeSourceURL(raw)
	if err != nil {
		return ""
	}
	if u.Scheme == "mega" {
		return upgradeMegaAddress(u)
	}
	u.User = nil
	if !upgradeMegaPublic(u) {
		u.Fragment = ""
	}
	if upgradeSensitiveQuery(u) {
		values := u.Query()
		for key := range values {
			if upgradeSensitiveKey(key) {
				values.Del(key)
			}
		}
		u.RawQuery = values.Encode()
	}
	return u.String()
}

func upgradeSensitiveKey(key string) bool {
	switch strings.ToLower(key) {
	case "password", "passwd", "secret", "secret_key", "access_key", "token", "session", "signature", "credential", "x-amz-signature", "x-amz-credential", "x-amz-security-token":
		return true
	}
	return false
}

func upgradeSensitiveQuery(u *url.URL) bool {
	for key := range u.Query() {
		if upgradeSensitiveKey(key) {
			return true
		}
	}
	return false
}

func upgradeSourceRef(raw string) string {
	u, err := upgradeSourceURL(raw)
	if err != nil {
		return ""
	}
	u.User, u.RawQuery, u.Fragment, u.RawPath = nil, "", "", ""
	u.Host = strings.ToLower(u.Host)
	u.Path = strings.TrimRight(u.Path, "/")
	if u.Scheme == "mega" {
		return upgradeMegaAddress(u)
	}
	return u.String()
}

func (a *App) upgradeOpen(ctx context.Context, client *http.Client, raw string) (io.ReadCloser, error) {
	if strings.HasPrefix(raw, "archive:") {
		u, err := url.Parse(raw)
		if err != nil {
			return nil, errors.New("压缩包来源地址无效")
		}
		if q := u.Query(); upgradeIsSeven(q.Get("archive")) {
			return a.upgradeSevenOpen(ctx, q.Get("archive"), q.Get("member"))
		}
	}
	if !strings.HasPrefix(raw, "mega-object:") {
		return upgradeOpenRemote(ctx, client, raw)
	}
	u, err := url.Parse(raw)
	if err != nil {
		return nil, errors.New("MEGA 文件来源无效")
	}
	q := u.Query()
	source, err := upgradeSourceURL(q.Get("source"))
	if err != nil {
		return nil, err
	}
	return a.upgradeMegaOpen(ctx, source, q.Get("path"))
}

func upgradeJoin(u *url.URL, relative string) string {
	next := *u
	text := strings.TrimLeft(strings.ReplaceAll(relative, "\\", "/"), "/")
	if decoded, err := url.PathUnescape(text); err == nil {
		text = decoded
	}
	next.Path = strings.TrimRight(next.Path, "/") + "/" + text
	next.RawPath, next.Fragment = "", ""
	return next.String()
}

func (a *App) upgradeClient() *http.Client {
	client := a.upgrade.http
	if client == nil {
		transport := http.DefaultTransport.(*http.Transport).Clone()
		transport.ResponseHeaderTimeout = 30 * time.Second
		client = &http.Client{Transport: transport}
	}
	result := *client
	result.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		if len(via) >= 6 || (req.URL.Scheme != "https" && req.URL.Scheme != "http") || req.URL.User != nil {
			return http.ErrUseLastResponse
		}
		original := via[0]
		if original.URL.Scheme == "https" && req.URL.Scheme != "https" {
			return http.ErrUseLastResponse
		}
		if !strings.EqualFold(req.URL.Host, original.URL.Host) {
			if original.Header.Get("x-amz-date") != "" {
				return http.ErrUseLastResponse
			}
			req.Header.Del("Authorization")
		}
		return nil
	}
	return &result
}

func upgradeResponse(client *http.Client, req *http.Request) (*http.Response, error) {
	reply, err := client.Do(req)
	if err != nil {
		if req.Context().Err() != nil {
			return nil, req.Context().Err()
		}
		var dns *net.DNSError
		var network net.Error
		switch {
		case errors.As(err, &dns):
			return nil, transientDownload("更新源域名解析失败")
		case errors.As(err, &network) && network.Timeout():
			return nil, transientDownload("连接更新源超时")
		}
		return nil, transientDownload("无法连接更新源")
	}
	if reply.StatusCode < 200 || reply.StatusCode >= 300 {
		reply.Body.Close()
		if reply.StatusCode == http.StatusNotFound {
			return nil, os.ErrNotExist
		}
		message := fmt.Sprintf("更新源返回 HTTP %d", reply.StatusCode)
		switch reply.StatusCode {
		case 408, 429, 500, 502, 503, 504:
			return nil, transientDownload(message)
		case 401, 403:
			message += "，访问被拒绝"
		}
		return nil, errors.New(message)
	}
	return reply, nil
}

func upgradeHTTP(ctx context.Context, client *http.Client, method, raw string) (*http.Response, error) {
	u, err := upgradeSourceURL(raw)
	if err != nil || (u.Scheme != "https" && u.Scheme != "http") {
		return nil, errors.New("HTTP 更新地址无效")
	}
	credentials := u.User
	u.User = nil
	req, err := http.NewRequestWithContext(ctx, method, u.String(), nil)
	if err != nil {
		return nil, errors.New("HTTP 更新地址无效")
	}
	req.Header.Set("User-Agent", "OnionProtocol V3 Mod Upgrade")
	if credentials != nil {
		password, _ := credentials.Password()
		req.SetBasicAuth(credentials.Username(), password)
	}
	return upgradeResponse(client, req)
}

func upgradeRead(ctx context.Context, client *http.Client, target string, limit int64) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	in, err := upgradeOpenRemote(ctx, client, target)
	if err != nil {
		return nil, err
	}
	defer in.Close()
	return upgradeReadLimited(in, limit)
}

func upgradeReadLimited(in io.Reader, limit int64) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(in, limit+1))
	if err == nil && int64(len(data)) > limit {
		err = errors.New("更新源数据超过大小限制")
	}
	return data, err
}

type upgradeArchiveStream struct {
	io.ReadCloser
	archive *zip.ReadCloser
}

func (s upgradeArchiveStream) Close() error {
	return errors.Join(s.ReadCloser.Close(), s.archive.Close())
}

func upgradeArchiveURL(archive, member string) string {
	values := url.Values{"archive": {archive}, "member": {member}}
	return "archive:///?" + values.Encode()
}

func upgradeOpenRemote(ctx context.Context, client *http.Client, raw string) (io.ReadCloser, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return nil, errors.New("文件来源地址无效")
	}
	switch u.Scheme {
	case "http", "https":
		resp, err := upgradeHTTP(ctx, client, http.MethodGet, raw)
		if err != nil {
			return nil, err
		}
		return resp.Body, nil
	case "ftp":
		return upgradeFTP(ctx, u)
	case "file":
		file := upgradeLocalPath(u)
		if !filepath.IsAbs(file) {
			return nil, errors.New("本地文件来源无效")
		}
		stat, err := os.Stat(file)
		if err != nil {
			return nil, err
		}
		if !stat.Mode().IsRegular() {
			return nil, errors.New("更新来源不是普通文件")
		}
		return os.Open(file)
	case "archive":
		values := u.Query()
		if !filepath.IsAbs(values.Get("archive")) {
			return nil, errors.New("本地 ZIP 来源无效")
		}
		z, err := zip.OpenReader(values.Get("archive"))
		if err != nil {
			return nil, err
		}
		entry := values.Get("member")
		for _, f := range z.File {
			if strings.EqualFold(f.Name, entry) && f.Mode().IsRegular() {
				in, err := f.Open()
				if err == nil {
					return upgradeArchiveStream{in, z}, nil
				}
				z.Close()
				return nil, err
			}
		}
		z.Close()
		return nil, os.ErrNotExist
	case "csb-object":
		source, err := upgradeSourceURL(u.Query().Get("source"))
		if err != nil {
			return nil, errors.New("对象存储更新源缺少配置")
		}
		return upgradeS3(ctx, client, source, u.Query().Get("key"), nil)
	}
	return nil, errors.New("当前版本不支持此文件传输方式")
}

type upgradeProcessStream struct {
	pipe    io.ReadCloser
	cmd     *exec.Cmd
	waited  bool
	failure string
}

func (s *upgradeProcessStream) Read(p []byte) (int, error) {
	n, err := s.pipe.Read(p)
	if err == io.EOF && !s.waited {
		s.waited = true
		if err := s.cmd.Wait(); err != nil {
			var status *exec.ExitError
			if s.failure == "FTP 文件读取失败" && errors.As(err, &status) {
				return n, upgradeFTPError(status.ExitCode())
			}
			return n, errors.New(s.failure)
		}
	}
	return n, err
}

func (s *upgradeProcessStream) Close() error {
	err := s.pipe.Close()
	if !s.waited {
		s.waited = true
		_ = s.cmd.Process.Kill()
		_ = s.cmd.Wait()
	}
	return err
}

func upgradeFTP(ctx context.Context, u *url.URL) (io.ReadCloser, error) {
	return upgradeFTPRequest(ctx, u, false)
}

func upgradeFTPRequest(ctx context.Context, u *url.URL, recursive bool) (io.ReadCloser, error) {
	if u.Hostname() == "" || u.Scheme != "ftp" || strings.ContainsAny(u.String(), "\n\r") {
		return nil, errors.New("FTP 更新地址无效")
	}
	system := os.Getenv("SystemRoot")
	if !filepath.IsAbs(system) {
		return nil, errors.New("Windows 系统目录不可用")
	}
	binary := filepath.Join(system, "System32", "curl.exe")
	// The URL is passed over stdin so inherited FTP credentials do not appear
	// in arguments, logs or the upgrade plan sent to the frontend.
	config := "url = \"" + strings.NewReplacer("\\", "\\\\", "\"", "\\\"").Replace(u.String()) + "\"\n"
	args := []string{"--disable", "--globoff", "--silent", "--fail", "--proto", "=ftp", "--connect-timeout", "30", "--speed-limit", "1", "--speed-time", "45", "--config", "-"}
	// Catalogs, directory listings and torrent descriptors also use FTP.
	if u.User != nil && !upgradeIsPublicFTP(ctx, u) {
		args = append(args, "--ssl-reqd")
	}
	if recursive {
		args = append(args, "--request", "LIST -R")
	}
	cmd := exec.CommandContext(ctx, binary, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	cmd.Stdin = strings.NewReader(config)
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		pipe.Close()
		return nil, errors.New("无法启动 Windows FTP 传输")
	}
	return &upgradeProcessStream{pipe: pipe, cmd: cmd, failure: "FTP 文件读取失败"}, nil
}

func upgradeS3Parts(source *url.URL) (string, string, error) {
	if source.Scheme != "csb" || source.User == nil || source.Hostname() == "" {
		return "", "", errors.New("对象存储更新源缺少身份配置")
	}
	bucket, prefix, _ := strings.Cut(strings.Trim(source.Path, "/"), "/")
	if bucket == "" {
		return "", "", errors.New("对象存储更新源缺少存储桶")
	}
	return bucket, prefix, nil
}

func upgradeS3Object(source *url.URL, key string) string {
	values := url.Values{"source": {source.String()}, "key": {key}}
	return "csb-object:///?" + values.Encode()
}

func upgradeS3(ctx context.Context, client *http.Client, source *url.URL, key string, query url.Values) (io.ReadCloser, error) {
	bucket, _, err := upgradeS3Parts(source)
	if err != nil {
		return nil, err
	}
	access := source.User.Username()
	secret, ok := source.User.Password()
	if !ok || secret == "" || access == "" {
		return nil, errors.New("对象存储更新源缺少身份配置")
	}
	endpoint := url.URL{Scheme: "https", Host: source.Host, Path: "/" + bucket}
	if ip := net.ParseIP(source.Hostname()); ip != nil && ip.IsLoopback() || strings.EqualFold(source.Hostname(), "localhost") {
		endpoint.Scheme = "http"
	}
	if key != "" {
		endpoint.Path += "/" + strings.TrimLeft(key, "/")
	}
	parts := strings.Split(endpoint.Path, "/")
	for i, part := range parts {
		parts[i] = strings.ReplaceAll(url.QueryEscape(part), "+", "%20")
	}
	endpoint.RawPath = strings.Join(parts, "/")
	endpoint.RawQuery = strings.ReplaceAll(query.Encode(), "+", "%20")
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint.String(), nil)
	if err != nil {
		return nil, errors.New("对象存储更新地址无效")
	}
	now := time.Now().UTC()
	date := now.Format("20060102")
	stamp := now.Format("20060102T150405Z")
	scope := date + "/us-east-1/s3/aws4_request"
	const signed = "host;x-amz-content-sha256;x-amz-date"
	const unsigned = "UNSIGNED-PAYLOAD"
	headers := "host:" + endpoint.Host + "\nx-amz-content-sha256:" + unsigned + "\nx-amz-date:" + stamp + "\n"
	material := strings.Join([]string{"GET", endpoint.EscapedPath(), endpoint.RawQuery, headers, signed, unsigned}, "\n")
	digest := sha256.Sum256([]byte(material))
	toSign := "AWS4-HMAC-SHA256\n" + stamp + "\n" + scope + "\n" + hex.EncodeToString(digest[:])
	sign := func(key []byte, value string) []byte {
		h := hmac.New(sha256.New, key)
		_, _ = io.WriteString(h, value)
		return h.Sum(nil)
	}
	signing := sign(sign(sign(sign([]byte("AWS4"+secret), date), "us-east-1"), "s3"), "aws4_request")
	req.Header.Set("x-amz-date", stamp)
	req.Header.Set("x-amz-content-sha256", unsigned)
	req.Header.Set("Authorization", "AWS4-HMAC-SHA256 Credential="+access+"/"+scope+", SignedHeaders="+signed+", Signature="+hex.EncodeToString(sign(signing, toSign)))
	resp, err := upgradeResponse(client, req)
	if err != nil {
		return nil, err
	}
	return resp.Body, nil
}
