package desktop

import (
	"bytes"
	"compress/gzip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	_ "embed"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

//go:embed plugin-cloud-key.pem
var pluginPublicPEM []byte

const pluginCloudLimit = int64(32 << 20)
const pluginClientVersion = "3.0.0"

var errPluginTransport = errors.New("无法连接插件服务")

type pluginCloudConfig struct {
	Index      string  `json:"index_url"`
	API        string  `json:"api_endpoint"`
	Key        string  `json:"public_key"`
	Auth       string  `json:"auth_mode"`
	CacheDir   string  `json:"cache_dir"`
	CacheBytes int64   `json:"package_cache_bytes"`
	DeviceID   string  `json:"device_id"`
	Timeout    float64 `json:"timeout"`
}
type pluginCloudArtifact struct {
	ID   string `json:"artifact_id"`
	Size int64  `json:"size"`
	SHA  string `json:"sha256"`
}
type pluginCloudDependency struct {
	GUID    string `json:"guid"`
	Kind    string `json:"kind"`
	Minimum string `json:"minimum_version"`
	Maximum string `json:"maximum_version"`
}
type PluginCloudRelease struct {
	Package       string                  `json:"package_id"`
	ID            string                  `json:"release_id"`
	Version       string                  `json:"version"`
	Channel       string                  `json:"channel"`
	Status        string                  `json:"status"`
	Games         []string                `json:"games"`
	Changelog     string                  `json:"changelog"`
	Published     string                  `json:"published_at"`
	Processes     []string                `json:"processes"`
	MinimumClient string                  `json:"minimum_client_version"`
	GUIDs         []string                `json:"guids"`
	GUIDVersions  map[string]string       `json:"guid_versions"`
	Owned         []string                `json:"owned_paths"`
	Dependencies  []pluginCloudDependency `json:"dependencies"`
	Conflicts     []string                `json:"conflicts"`
	Artifact      pluginCloudArtifact     `json:"artifact"`
}
type PluginCloudPackage struct {
	ID          string               `json:"package_id"`
	GUID        string               `json:"primary_guid"`
	Name        string               `json:"name"`
	Author      string               `json:"author"`
	Description string               `json:"description"`
	Website     string               `json:"website"`
	Source      string               `json:"source_url"`
	License     string               `json:"license"`
	Releases    []PluginCloudRelease `json:"releases"`
}
type PluginEnvironmentFile struct {
	Path string `json:"path"`
	SHA  string `json:"sha256"`
	Size int64  `json:"size"`
}
type PluginEnvironmentComponent struct {
	ID         string                  `json:"component_id"`
	Package    string                  `json:"package_id"`
	Release    string                  `json:"release_id"`
	Importance string                  `json:"importance"`
	Name       string                  `json:"name"`
	GUIDs      []string                `json:"guids"`
	Versions   map[string]string       `json:"guid_versions"`
	Files      []PluginEnvironmentFile `json:"files"`
}
type PluginEnvironmentProfile struct {
	ID         string                       `json:"profile_id"`
	Schema     int                          `json:"schema"`
	Game       string                       `json:"game"`
	Version    string                       `json:"version"`
	Components []PluginEnvironmentComponent `json:"components"`
	Optional   []PluginEnvironmentFile      `json:"optional_files"`
}
type PluginCatalog struct {
	Schema            int                        `json:"schema"`
	Kind              string                     `json:"kind"`
	Complete          bool                       `json:"complete"`
	Packages          []PluginCloudPackage       `json:"packages"`
	Profiles          []PluginEnvironmentProfile `json:"environment_profiles"`
	Enabled           bool                       `json:"serviceEnabled"`
	Announcement      string                     `json:"announcement"`
	Cached            bool                       `json:"cached"`
	digest, generated string
}
type pluginPointer struct {
	Schema    int             `json:"schema"`
	Kind      string          `json:"kind"`
	Signed    json.RawMessage `json:"signed"`
	Signature string          `json:"signature"`
}
type pluginPointerPayload struct {
	Generated string          `json:"generated_at"`
	Catalog   upgradeArtifact `json:"catalog"`
	Service   struct {
		Enabled       *bool  `json:"enabled"`
		Announcement  string `json:"announcement"`
		MinimumClient string `json:"minimum_client_version"`
	} `json:"service"`
}
type pluginCatalogCache struct {
	Origin  string `json:"origin"`
	Pointer []byte `json:"pointer"`
	Catalog []byte `json:"catalog"`
}

func (a *App) pluginCloudConfig() pluginCloudConfig {
	cfg := pluginCloudConfig{}
	_ = json.Unmarshal(a.repository.legacy["plugin_cloud"], &cfg)
	cfg.Index = upgradeFirst(cfg.Index, "https://plugins.hazyshore.com/index/latest.json")
	cfg.API = upgradeFirst(cfg.API, "https://plugin-api.hazyshore.com/v1")
	if cfg.Timeout < 3 || cfg.Timeout > 120 {
		cfg.Timeout = 30
	}
	return cfg
}
func (a *App) pluginHTTP() *http.Client {
	client := a.plugins.client
	if client == nil {
		client = &http.Client{}
	}
	copy := *client
	copy.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		if len(via) >= 5 || req.URL.Scheme != "https" || req.URL.User != nil || via[0].Method != "GET" {
			return http.ErrUseLastResponse
		}
		if via[0].Header.Get("X-Onion-Signature") != "" && !strings.EqualFold(via[0].URL.Host, req.URL.Host) {
			return http.ErrUseLastResponse
		}
		return nil
	}
	return &copy
}
func pluginCloudURL(raw string) (*url.URL, error) {
	u, err := completionHTTPS(raw)
	if err != nil {
		return nil, errors.New("插件服务必须使用 HTTPS")
	}
	return u, nil
}
func pluginNet(ctx context.Context, client *http.Client, method, raw string, body io.Reader, headers map[string]string, length int64) (*http.Response, error) {
	u, err := pluginCloudURL(raw)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, method, u.String(), body)
	if err != nil {
		return nil, errors.New("插件服务地址无效")
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	if length >= 0 {
		req.ContentLength = length
	}
	res, err := client.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		var expired x509.CertificateInvalidError
		if errors.As(err, &expired) && expired.Reason == x509.Expired {
			return nil, errors.New("插件服务的 HTTPS 证书不在有效期内")
		}
		var authority x509.UnknownAuthorityError
		if errors.As(err, &authority) {
			return nil, errors.New("插件服务的 HTTPS 证书验证失败")
		}
		return nil, errPluginTransport
	}
	if res.StatusCode < 200 || res.StatusCode >= 300 {
		defer res.Body.Close()
		var e struct {
			Code string `json:"error"`
		}
		_ = json.NewDecoder(io.LimitReader(res.Body, 8<<10)).Decode(&e)
		if completionErrorCode.MatchString(e.Code) {
			return nil, fmt.Errorf("插件服务 HTTP %d · %s", res.StatusCode, e.Code)
		}
		return nil, fmt.Errorf("插件服务 HTTP %d", res.StatusCode)
	}
	return res, nil
}
func pluginGet(ctx context.Context, client *http.Client, address string, limit int64) ([]byte, error) {
	res, err := pluginNet(ctx, client, "GET", address, nil, nil, -1)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	return upgradeReadLimited(res.Body, limit)
}
func pluginCanonical(raw []byte) ([]byte, error) {
	var obj any
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	if err := d.Decode(&obj); err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	e := json.NewEncoder(&buf)
	e.SetEscapeHTML(false)
	if err := e.Encode(obj); err != nil {
		return nil, err
	}
	return bytes.TrimSuffix(buf.Bytes(), []byte{'\n'}), nil
}
func pluginVerifyPointer(raw, key []byte) (pluginPointerPayload, error) {
	var ptr pluginPointer
	out := pluginPointerPayload{}
	if json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &ptr) != nil || ptr.Schema != 1 || ptr.Kind != "onionprotocol_plugin_index_pointer" {
		return out, errors.New("云端插件索引格式无效")
	}
	block, _ := pem.Decode(key)
	if block == nil {
		return out, errors.New("云端插件公钥无效")
	}
	v, err := x509.ParsePKIXPublicKey(block.Bytes)
	if err != nil {
		return out, err
	}
	pub, ok := v.(ed25519.PublicKey)
	canonical, err := pluginCanonical(ptr.Signed)
	sig, sigErr := base64.StdEncoding.DecodeString(ptr.Signature)
	if !ok || err != nil || sigErr != nil || !ed25519.Verify(pub, canonical, sig) {
		return out, errors.New("云端插件索引签名未通过验证")
	}
	if json.Unmarshal(ptr.Signed, &out) != nil || out.Catalog.Bytes <= 0 || out.Catalog.Bytes > pluginCloudLimit || !pluginValidSHA(out.Catalog.SHA) {
		return out, errors.New("签名清单数据无效")
	}
	return out, nil
}
func pluginValidSHA(value string) bool {
	raw, err := hex.DecodeString(value)
	return err == nil && len(raw) == sha256.Size
}

var pluginIdentifier = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,192}$`)

func pluginCloudIdentifier(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && utf8.RuneCountInString(value) <= 200 &&
		!strings.ContainsAny(value, "\\/:") && !strings.ContainsFunc(value, unicode.IsControl)
}

func pluginDecodeCatalog(body []byte, p pluginPointerPayload) (PluginCatalog, error) {
	out := PluginCatalog{}
	if int64(len(body)) != p.Catalog.Bytes || !strings.EqualFold(fmt.Sprintf("%x", sha256.Sum256(body)), p.Catalog.SHA) {
		return out, errors.New("插件清单大小或 SHA-256 不匹配")
	}
	in, err := gzip.NewReader(bytes.NewReader(body))
	if err != nil {
		return out, err
	}
	defer in.Close()
	plain, err := upgradeReadLimited(in, pluginCloudLimit)
	if err != nil {
		return out, err
	}
	if json.Unmarshal(bytes.TrimPrefix(plain, []byte{0xef, 0xbb, 0xbf}), &out) != nil || out.Schema != 1 || out.Kind != "onionprotocol_plugin_catalog" || !out.Complete {
		return out, errors.New("云端插件清单不完整")
	}
	seen := map[string]bool{}
	for i := range out.Packages {
		entry := &out.Packages[i]
		key := strings.ToLower(entry.ID)
		if !pluginCloudIdentifier(entry.ID) || !pluginCloudIdentifier(entry.GUID) || seen[key] || len(entry.Releases) == 0 {
			return out, errors.New("云端插件清单包含重复或无效的包")
		}
		seen[key] = true
		entry.Name = upgradeFirst(entry.Name, entry.ID)
		releaseIDs := map[string]bool{}
		for j := range entry.Releases {
			release := &entry.Releases[j]
			release.Package = entry.ID
			release.Version = strings.TrimSpace(release.Version)
			release.Channel = strings.ToLower(upgradeFirst(release.Channel, "stable"))
			release.Status = strings.ToLower(upgradeFirst(release.Status, "active"))
			for k := range release.Games {
				release.Games[k] = strings.ToLower(release.Games[k])
			}
			release.Games = slices.DeleteFunc(release.Games, func(game string) bool { return game != "kk" && game != "kks" })
			id := strings.ToLower(release.ID)
			if !pluginCloudIdentifier(release.ID) || releaseIDs[id] || release.Version == "" ||
				!slices.Contains([]string{"stable", "beta", "legacy"}, release.Channel) ||
				!slices.Contains([]string{"active", "deprecated", "hidden", "withdrawn", "security_blocked"}, release.Status) ||
				len(release.Games) == 0 || !pluginValidSHA(release.Artifact.SHA) || release.Artifact.Size <= 0 || release.Artifact.Size > pluginInstallLimit ||
				len(release.Owned) == 0 || !slices.ContainsFunc(release.GUIDs, func(guid string) bool { return strings.EqualFold(guid, entry.GUID) }) {
				return out, errors.New("云端版本数据无效")
			}
			releaseIDs[id] = true
			for k := range release.Dependencies {
				release.Dependencies[k].Kind = strings.ToLower(upgradeFirst(release.Dependencies[k].Kind, "hard"))
			}
			for _, file := range release.Owned {
				if _, err := pluginSignedRelative(file); err != nil {
					return out, err
				}
			}
		}
	}
	out.Enabled = p.Service.Enabled == nil || *p.Service.Enabled
	if p.Service.MinimumClient != "" {
		order, known := pluginVersionOrder(pluginClientVersion, p.Service.MinimumClient)
		out.Enabled = out.Enabled && known && order >= 0
	}
	out.Announcement, out.digest, out.generated = p.Service.Announcement, p.Catalog.SHA, p.Generated
	return out, nil
}

func (a *App) PluginCloudRefresh(force bool) (_ PluginCatalog, logErr error) {
	ctx, done, err := a.repository.beginJob("插件管理器", "刷新云端插件索引", &logErr)
	if err != nil {
		return PluginCatalog{}, err
	}
	defer done()
	cfg := a.pluginCloudConfig()
	out, err := a.pluginLoadCatalog(ctx, cfg, force)
	if err == nil {
		a.plugins.mu.Lock()
		a.plugins.catalog = &out
		a.plugins.mu.Unlock()
	}
	return out, err
}
func (a *App) pluginLoadCatalog(ctx context.Context, cfg pluginCloudConfig, force bool) (PluginCatalog, error) {
	key := pluginPublicPEM
	if cfg.Key != "" {
		if strings.Contains(cfg.Key, "-----BEGIN PUBLIC KEY-----") {
			key = []byte(cfg.Key)
		} else {
			content, err := os.ReadFile(cfg.Key)
			if err != nil {
				return PluginCatalog{}, err
			}
			key = content
		}
	}
	origin, err := pluginCloudURL(cfg.Index)
	if err != nil {
		return PluginCatalog{}, err
	}
	cache := filepath.Join(a.repository.profile, "plugin-catalog.json")
	identity := fmt.Sprintf("%x", sha256.Sum256(append([]byte(origin.String()), key...)))
	var old *PluginCatalog
	var cachedAt time.Time
	if stat, err := os.Stat(cache); err == nil && stat.Size() < 48<<20 {
		var raw pluginCatalogCache
		if readJSON(cache, &raw) == nil && raw.Origin == identity {
			if p, e := pluginVerifyPointer(raw.Pointer, key); e == nil {
				if catalog, e := pluginDecodeCatalog(raw.Catalog, p); e == nil {
					catalog.Cached = true
					old = &catalog
					cachedAt = stat.ModTime()
				}
			}
		}
	}
	if legacy, at := a.pluginReadV2Catalog(cfg, key); legacy != nil && (old == nil || legacy.generated > old.generated || legacy.generated == old.generated && at.After(cachedAt)) {
		old, cachedAt = legacy, at
	}
	if old != nil && !force && time.Since(cachedAt) < 30*time.Minute {
		return *old, nil
	}
	client := a.pluginHTTP()
	ctx, cancel := context.WithTimeout(ctx, time.Duration(cfg.Timeout*float64(time.Second)))
	defer cancel()
	fetch := func() (PluginCatalog, error) {
		a.repository.report("正在验证云端插件索引", 0, 2, "")
		raw, err := pluginGet(ctx, client, origin.String(), 1<<20)
		if err != nil {
			return PluginCatalog{}, err
		}
		p, err := pluginVerifyPointer(raw, key)
		if err != nil {
			return PluginCatalog{}, err
		}
		if old != nil && p.Generated != "" && old.generated != "" && p.Generated < old.generated {
			return PluginCatalog{}, errors.New("云端索引比本地已验证版本旧")
		}
		catalogPath, err := upgradeRelative(p.Catalog.Key, false)
		if err != nil || strings.ContainsAny(catalogPath, "?#%") {
			return PluginCatalog{}, errors.New("插件清单位置无效")
		}
		origin.Path, origin.RawPath, origin.RawQuery = "/"+catalogPath, "", ""
		body, err := pluginGet(ctx, client, origin.String(), pluginCloudLimit)
		if err != nil {
			return PluginCatalog{}, err
		}
		out, err := pluginDecodeCatalog(body, p)
		if err != nil {
			return out, err
		}
		writeUpgradeCheckCache(cache, pluginCatalogCache{Origin: identity, Pointer: raw, Catalog: body})
		return out, nil
	}
	out, err := fetch()
	if err != nil && old != nil && !errors.Is(ctx.Err(), context.Canceled) {
		return *old, nil
	}
	return out, err
}

func (a *App) pluginReadV2Catalog(cfg pluginCloudConfig, key []byte) (*PluginCatalog, time.Time) {
	dir := a.pluginCloudLegacyDir(cfg)
	ptr, gz := filepath.Join(dir, "latest.json"), filepath.Join(dir, "catalog.json.gz")
	ptrInfo, err := os.Stat(ptr)
	if err != nil || !ptrInfo.Mode().IsRegular() || ptrInfo.Size() > 1<<20 {
		return nil, time.Time{}
	}
	gzInfo, err := os.Stat(gz)
	if err != nil || !gzInfo.Mode().IsRegular() || gzInfo.Size() > pluginCloudLimit {
		return nil, time.Time{}
	}
	raw, err := os.ReadFile(ptr)
	if err != nil {
		return nil, time.Time{}
	}
	payload, err := pluginVerifyPointer(raw, key)
	if err != nil {
		return nil, time.Time{}
	}
	content, err := os.ReadFile(gz)
	if err != nil {
		return nil, time.Time{}
	}
	catalog, err := pluginDecodeCatalog(content, payload)
	if err != nil {
		return nil, time.Time{}
	}
	catalog.Cached = true
	at := ptrInfo.ModTime()
	if gzInfo.ModTime().After(at) {
		at = gzInfo.ModTime()
	}
	return &catalog, at
}

func (a *App) pluginCloudLegacyDir(cfg pluginCloudConfig) string {
	if cfg.CacheDir != "" {
		return cfg.CacheDir
	}
	return filepath.Join(filepath.Dir(a.repository.profile), "plugin_cloud")
}

func (a *App) pluginAPI(ctx context.Context, cfg pluginCloudConfig, method, route string, payload any, output any, anonymous bool) error {
	var identity *pluginDeviceIdentity
	if !anonymous && cfg.Auth != "" && !strings.EqualFold(cfg.Auth, "none") {
		var err error
		identity, err = a.pluginDevice(ctx, cfg)
		if err != nil {
			return err
		}
		defer clear(identity.key)
	}
	return a.pluginAPIRequest(ctx, cfg, method, route, payload, output, identity, false)
}

func (a *App) pluginAPIRequest(ctx context.Context, cfg pluginCloudConfig, method, route string, payload, output any, identity *pluginDeviceIdentity, registration bool) error {
	base, err := pluginCloudURL(cfg.API)
	if err != nil {
		return err
	}
	if base.RawQuery != "" {
		return errors.New("插件 API 地址无效")
	}
	ctx, cancel := context.WithTimeout(ctx, time.Duration(cfg.Timeout*float64(time.Second)))
	defer cancel()
	var body io.Reader
	length := int64(-1)
	var raw []byte
	if payload != nil {
		raw, err = json.Marshal(payload)
		if err != nil {
			return err
		}
		body, length = bytes.NewReader(raw), int64(len(raw))
	}
	headers := map[string]string{"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "OnionProtocol PluginCloud/1.0"}
	if identity != nil {
		identity.sign(headers, method, route, raw, registration)
	}
	res, err := pluginNet(ctx, a.pluginHTTP(), method, strings.TrimRight(base.String(), "/")+"/"+strings.TrimLeft(route, "/"), body, headers, length)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	data, err := upgradeReadLimited(res.Body, 1<<20)
	if err != nil {
		if errors.Is(err, io.ErrUnexpectedEOF) {
			return errPluginTransport
		}
		return err
	}
	var outcome struct {
		Error string `json:"error"`
	}
	if json.Unmarshal(data, &outcome) != nil || json.Unmarshal(data, output) != nil {
		return errors.New("插件服务响应格式无效")
	}
	if outcome.Error != "" {
		if completionErrorCode.MatchString(outcome.Error) {
			return fmt.Errorf("插件服务 · %s", outcome.Error)
		}
		return errors.New("插件服务未接受请求")
	}
	return nil
}

func (a *App) PluginCloudPrepare(game, packageID, releaseID string) (_ PluginInstallPlan, logErr error) {
	ctx, done, err := a.repository.beginJob("插件管理器", "准备云端插件安装", &logErr)
	if err != nil {
		return PluginInstallPlan{}, err
	}
	defer done()
	inv := a.PluginInventory(game)
	if !inv.Scanned {
		return PluginInstallPlan{}, errors.New("请先扫描本地插件")
	}
	a.plugins.mu.Lock()
	catalog := a.plugins.catalog
	a.plugins.mu.Unlock()
	if catalog == nil || !catalog.Enabled {
		return PluginInstallPlan{}, errors.New("云端下载未启用")
	}
	var selected *PluginCloudRelease
	for _, pkg := range catalog.Packages {
		if pkg.ID != packageID {
			continue
		}
		for _, release := range pkg.Releases {
			if release.ID == releaseID && slices.Contains(release.Games, game) {
				selected = &release
			}
		}
	}
	if selected == nil || !slices.Contains([]string{"active", "deprecated"}, selected.Status) {
		return PluginInstallPlan{}, errors.New("该版本不可下载")
	}
	if selected.MinimumClient != "" {
		if order, known := pluginVersionOrder(pluginClientVersion, selected.MinimumClient); !known || order < 0 {
			return PluginInstallPlan{}, errors.New("当前客户端版本低于此插件版本的最低要求")
		}
	}
	file, err := a.pluginDownloadPackage(ctx, a.pluginCloudConfig(), *catalog, *selected)
	if err != nil {
		return PluginInstallPlan{}, err
	}
	plan, err := a.buildPluginInstall(ctx, inv, file, selected)
	if err != nil {
		return plan, err
	}
	plan.Source = packageID + ".zip"
	a.storePluginPlan(&plan)
	return plan, nil
}

func pluginSignedRelative(file string) (string, error) {
	rel, err := upgradeRelative(file, false)
	if err != nil {
		return "", err
	}
	base, tail, found := strings.Cut(rel, "/")
	if !found || !strings.EqualFold(base, "BepInEx") || !pluginManagedRelative(tail) || strings.HasPrefix(strings.ToLower(tail), "config/") {
		return "", errors.New("云端包目标必须为 BepInEx/plugins 或 patchers")
	}
	return tail, nil
}

type pluginSignedFile struct {
	Path  string `json:"path"`
	Size  int64  `json:"size"`
	SHA   string `json:"sha256"`
	Entry bool   `json:"entrypoint"`
	Role  string `json:"role"`
}

func pluginValidateSignedPackage(members []pluginMember, release PluginCloudRelease, game string) (map[string]pluginSignedFile, error) {
	var manifest struct {
		Schema       int                `json:"schema"`
		Package      string             `json:"package_id"`
		Release      string             `json:"release_id"`
		Version      string             `json:"version"`
		Games        []string           `json:"games"`
		GUIDs        []string           `json:"guids"`
		GUIDVersions map[string]string  `json:"guid_versions"`
		Files        []pluginSignedFile `json:"files"`
	}
	for _, m := range members {
		if m.name != "plugin-package.json" {
			continue
		}
		in, err := m.open()
		if err != nil {
			return nil, err
		}
		raw, err := upgradeReadLimited(in, 1<<20)
		in.Close()
		if err != nil {
			return nil, err
		}
		if json.Unmarshal(raw, &manifest) != nil {
			return nil, errors.New("包内清单无效")
		}
	}
	if manifest.Schema != 1 || !strings.EqualFold(manifest.Package, release.Package) || !strings.EqualFold(manifest.Release, release.ID) || manifest.Version != release.Version ||
		!slices.Contains(manifest.Games, game) || slices.ContainsFunc(manifest.Games, func(game string) bool { return !slices.Contains(release.Games, game) }) ||
		!pluginSameTextSet(manifest.GUIDs, release.GUIDs) || !pluginSameVersionMap(manifest.GUIDVersions, release.GUIDVersions) {
		return nil, errors.New("包内清单与签名版本不符")
	}
	out := map[string]pluginSignedFile{}
	var paths []string
	for _, p := range manifest.Files {
		rel, err := pluginSignedRelative(p.Path)
		if err != nil || !pluginValidSHA(p.SHA) || p.Size < 0 {
			return nil, errors.New("包内文件校验信息无效")
		}
		key := strings.ToLower(rel)
		if _, exists := out[key]; exists {
			return nil, errors.New("云端包包含重复路径")
		}
		p.SHA = strings.ToLower(p.SHA)
		out[key] = p
		paths = append(paths, p.Path)
	}
	if !pluginSameTextSet(paths, release.Owned) || len(members) != len(out)+1 {
		return nil, errors.New("包内文件与签名路径不符")
	}
	for _, m := range members {
		if m.name != "plugin-package.json" {
			file, ok := strings.CutPrefix(m.name, "payload/")
			rel, err := pluginSignedRelative(file)
			p, exists := out[strings.ToLower(rel)]
			if !ok || err != nil || !exists || m.size != p.Size {
				return nil, errors.New("云端包 payload 与清单不符")
			}
		}
	}
	return out, nil
}
func pluginSameTextSet(a, b []string) bool {
	set := func(values []string) map[string]bool {
		out := map[string]bool{}
		for _, value := range values {
			out[strings.ToLower(value)] = true
		}
		return out
	}
	as, bs := set(a), set(b)
	if len(as) != len(bs) {
		return false
	}
	for key := range as {
		if !bs[key] {
			return false
		}
	}
	return true
}

func pluginSameVersionMap(a, b map[string]string) bool {
	if len(a) != len(b) {
		return false
	}
	for guid, version := range a {
		match := false
		for other, want := range b {
			if strings.EqualFold(guid, other) && version == want {
				match = true
				break
			}
		}
		if !match {
			return false
		}
	}
	return true
}
