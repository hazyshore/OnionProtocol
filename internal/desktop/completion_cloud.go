package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"golang.org/x/sys/windows/registry"
)

type completionCloudConfig struct {
	Endpoint       string  `json:"endpoint"`
	Token          string  `json:"token,omitempty"`
	ProtectedToken []byte  `json:"protected_token,omitempty"`
	Device         string  `json:"device_hash"`
	Enabled        bool    `json:"enabled"`
	Advanced       bool    `json:"advanced_visible"`
	Timeout        float64 `json:"timeout"`
	BatchSize      int     `json:"max_guids_per_request"`
}

const defaultCompletionEndpoint = "https://mod.hazyshore.com/"

type CompletionCloudSettings struct {
	Endpoint string `json:"endpoint"`
	Enabled  bool   `json:"enabled"`
	HasToken bool   `json:"hasToken"`
	Advanced bool   `json:"advancedVisible"`
}
type CompletionCandidate struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Author  string `json:"author"`
	Version string `json:"version"`
	Size    int64  `json:"size"`
}
type completionCloudEntry struct {
	GUID             string                 `json:"guid"`
	Expect           string                 `json:"expected_guid"`
	Primary          string                 `json:"primary_guid"`
	Aliases          []string               `json:"migration_guids"`
	Kind             string                 `json:"kind"`
	Shader           string                 `json:"shader_name"`
	ExpectedShader   string                 `json:"expected_shader"`
	ExpectedCategory string                 `json:"expected_category"`
	ExpectedSlot     string                 `json:"expected_slot"`
	ExpectedProperty string                 `json:"expected_property_name"`
	Confidence       string                 `json:"match_confidence"`
	Name             string                 `json:"name"`
	Filename         string                 `json:"filename"`
	Author           string                 `json:"author"`
	Version          string                 `json:"version"`
	Status           string                 `json:"status"`
	Size             int64                  `json:"size"`
	SHA              string                 `json:"sha256"`
	Ticket           string                 `json:"ticket"`
	Link             string                 `json:"download_url"`
	URL              string                 `json:"url"`
	Expires          float64                `json:"expires_at"`
	Candidates       []completionCloudEntry `json:"candidates"`
}

func (a *App) completionCloudConfig() completionCloudConfig {
	var legacy completionCloudConfig
	var config completionCloudConfig
	_ = json.Unmarshal(a.repository.legacy["cloud_mirror"], &legacy)
	config = legacy
	if raw, err := os.ReadFile(filepath.Join(a.repository.profile, "completion-cloud.json")); err == nil {
		var saved completionCloudConfig
		if json.Unmarshal(raw, &saved) == nil {
			config = saved
			config.Device = upgradeFirst(config.Device, legacy.Device)
			if len(config.ProtectedToken) > 0 {
				plain, err := windowsUserData(config.ProtectedToken, false, "")
				config.Token = ""
				if err == nil {
					config.Token = string(plain)
					clear(plain)
				}
			}
		}
		clear(raw)
	}
	config.Endpoint = upgradeFirst(config.Endpoint, defaultCompletionEndpoint)
	if config.Timeout < 1 || config.Timeout > 120 {
		config.Timeout = 30
	}
	if config.BatchSize < 1 || config.BatchSize > 80 {
		config.BatchSize = 80
	}
	return config
}

func (a *App) CompletionCloudSettings() CompletionCloudSettings {
	config := a.completionCloudConfig()
	return CompletionCloudSettings{config.Endpoint, config.Enabled, config.Token != "", config.Advanced}
}
func completionHTTPS(raw string) (*url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Fragment != "" {
		return nil, errors.New("云端地址必须使用 HTTPS")
	}
	return u, nil
}
func (a *App) CompletionSaveCloud(enabled bool, endpoint, token string, clearToken bool) (CompletionCloudSettings, error) {
	return a.saveCompletionCloud(enabled, endpoint, token, clearToken, nil)
}

func (a *App) saveCompletionCloud(enabled bool, endpoint, token string, clearToken bool, advanced *bool) (CompletionCloudSettings, error) {
	a.completion.configMu.Lock()
	defer a.completion.configMu.Unlock()
	config := a.completionCloudConfig()
	endpoint = upgradeFirst(strings.TrimSpace(endpoint), defaultCompletionEndpoint)
	location, err := completionHTTPS(endpoint)
	if err != nil {
		return CompletionCloudSettings{}, err
	}
	if location.RawQuery != "" {
		return CompletionCloudSettings{}, errors.New("服务地址不能包含查询参数")
	}
	token = strings.TrimSpace(token)
	if len(token) > 4096 || strings.ContainsAny(token, "\x00\r\n") {
		return CompletionCloudSettings{}, errors.New("访问密钥格式无效")
	}
	if clearToken {
		config.Token = ""
	} else if token != "" {
		config.Token = token
	} else if previous, err := completionHTTPS(config.Endpoint); err != nil || !strings.EqualFold(previous.Host, location.Host) {
		config.Token = ""
	}
	config.Endpoint, config.Enabled = endpoint, enabled
	if advanced != nil {
		config.Advanced = *advanced
	}
	view := CompletionCloudSettings{config.Endpoint, config.Enabled, config.Token != "", config.Advanced}
	config.ProtectedToken = nil
	if config.Token != "" {
		plain := []byte(config.Token)
		config.ProtectedToken, err = windowsUserData(plain, true, "OnionProtocol Mod Cloud")
		clear(plain)
		if err != nil {
			return CompletionCloudSettings{}, errors.New("无法保护会员 Key")
		}
	}
	config.Token = ""
	if err := replaceJSON(filepath.Join(a.repository.profile, "completion-cloud.json"), config); err != nil {
		return CompletionCloudSettings{}, err
	}
	return view, nil
}

func completionRegistry(root registry.Key, path, name string) string {
	k, err := registry.OpenKey(root, path, registry.QUERY_VALUE)
	if err != nil {
		return ""
	}
	defer k.Close()
	val, _, _ := k.GetStringValue(name)
	return strings.TrimSpace(val)
}

func (a *App) completionDevice() string {
	a.completion.configMu.Lock()
	defer a.completion.configMu.Unlock()
	id := completionRegistry(registry.CURRENT_USER, "Software\\OnionProtocol", "DeviceId")
	if id == "" {
		id = shareID()
		k, _, err := registry.CreateKey(registry.CURRENT_USER, "Software\\OnionProtocol", registry.SET_VALUE)
		if err == nil {
			err = k.SetStringValue("DeviceId", id)
			k.Close()
		}
		if err != nil {
			dir, err := os.UserConfigDir()
			if err != nil {
				return ""
			}
			path := filepath.Join(dir, "OnionProtocol", "device_id")
			if raw, err := os.ReadFile(path); err == nil && strings.TrimSpace(string(raw)) != "" {
				id = strings.TrimSpace(string(raw))
			} else {
				if err = os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
					return ""
				}
				if err = shareWriteNew(path, func(f *os.File) error { _, err := f.WriteString(id); return err }); err != nil {
					return ""
				}
			}
		}
	}
	arch := runtime.GOARCH
	switch arch {
	case "amd64":
		arch = "amd64"
	case "386":
		arch = "x86"
	}
	machine := completionRegistry(registry.LOCAL_MACHINE, "SOFTWARE\\Microsoft\\Cryptography", "MachineGuid")
	fingerprint := strings.ToLower(strings.Join([]string{"onion-device-v1", id, machine, "windows", arch}, "|"))
	hash := sha256.Sum256([]byte(fingerprint))
	return hex.EncodeToString(hash[:])
}

type completionCloudClient struct {
	config completionCloudConfig
	base   *url.URL
	http   *http.Client
}

func (a *App) completionClient() (completionCloudClient, error) {
	config := a.completionCloudConfig()
	if !config.Enabled || config.Endpoint == "" {
		return completionCloudClient{}, errors.New("请在软件设置中启用并配置云端服务")
	}
	return a.newCompletionClient(config)
}

func (a *App) newCompletionClient(config completionCloudConfig) (completionCloudClient, error) {
	base, err := completionHTTPS(config.Endpoint)
	if err != nil {
		return completionCloudClient{}, err
	}
	if config.Device == "" {
		config.Device = a.completionDevice()
	}
	client := a.completion.cloudHTTP
	if client == nil {
		client = &http.Client{Transport: &http.Transport{Proxy: http.ProxyFromEnvironment, ResponseHeaderTimeout: time.Duration(config.Timeout * float64(time.Second))}}
	}
	clientCopy := *client
	clientCopy.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		if len(via) >= 5 || req.URL.Scheme != "https" || req.URL.User != nil {
			return http.ErrUseLastResponse
		}
		if via[0].Method == http.MethodPost && !strings.EqualFold(via[0].URL.Host, req.URL.Host) {
			return http.ErrUseLastResponse
		}
		if !strings.EqualFold(base.Host, req.URL.Host) {
			req.Header.Del("Authorization")
			req.Header.Del("X-Onion-Device")
		}
		return nil
	}
	return completionCloudClient{config, base, &clientCopy}, nil
}
func (c completionCloudClient) authenticate(req *http.Request) {
	req.Header.Set("User-Agent", "OnionProtocol CloudMirror/1.0")
	if !strings.EqualFold(req.URL.Host, c.base.Host) {
		return
	}
	if c.config.Token != "" {
		req.Header.Set("Authorization", "Bearer "+c.config.Token)
	}
	if c.config.Device != "" {
		req.Header.Set("X-Onion-Device", c.config.Device)
	}
}

var completionErrorCode = regexp.MustCompile("^[a-z0-9_]{1,64}$")
var errCompletionResponse = errors.New("云端响应格式无效")

// Count rows in the selected scope, not batches or deduplicated GUIDs.
type CompletionCloudCheck struct {
	Total     int                    `json:"total"`
	Checked   int                    `json:"checked"`
	Available int                    `json:"available"`
	Canceled  bool                   `json:"canceled"`
	Issues    []CompletionCloudIssue `json:"issues,omitempty"`
}

type CompletionCloudIssue struct {
	Kind         string   `json:"kind"`
	Status       int      `json:"status,omitempty"`
	Code         string   `json:"code,omitempty"`
	Count        int      `json:"count"`
	Dependencies []string `json:"dependencies,omitempty"`
}

func completionIssue(err error, hasKey bool) CompletionCloudIssue {
	kind, _ := classifySoftwareMemberError(err)
	issue := CompletionCloudIssue{Kind: kind, Count: 1}
	var service completionServiceError
	if errors.As(err, &service) {
		issue.Status = service.status
		// Never pass arbitrary server text, credentials or signed URLs to the UI.
		switch service.code {
		case "unauthorized", "key_revoked", "key_inactive", "device_limit_exceeded",
			"missing_device_hash", "service_not_configured", "ticket_expired",
			"rate_limited", "quota_exceeded", "daily_quota_exceeded":
			issue.Code = service.code
		}
		switch {
		case service.code == "ticket_expired":
			issue.Kind = "ticket_expired"
		case service.code == "quota_exceeded" || service.code == "daily_quota_exceeded":
			issue.Kind = "quota"
		case kind == "invalid_key" && !hasKey:
			issue.Kind = "missing_key"
		case service.status == 404 || service.status == 405:
			issue.Kind = "endpoint"
		case service.status == 408 || service.status == 504:
			issue.Kind = "timeout"
		case service.status == 400 || service.status == 422:
			issue.Kind = "request"
		}
	} else if errors.Is(err, errCompletionResponse) {
		issue.Kind = "response"
	}
	return issue
}

func (issue CompletionCloudIssue) stopsCheck() bool {
	switch issue.Kind {
	case "missing_key", "invalid_key", "inactive_key", "access_denied", "device_limit",
		"device_identity", "rate_limited", "quota", "endpoint", "tls", "dns", "connection_refused":
		return true
	}
	return issue.Code == "service_not_configured"
}

func addCompletionIssue(issues *[]CompletionCloudIssue, issue CompletionCloudIssue) {
	for i, existing := range *issues {
		if existing.Kind == issue.Kind && existing.Status == issue.Status && existing.Code == issue.Code {
			(*issues)[i].Count++
			(*issues)[i].Dependencies = append(existing.Dependencies, issue.Dependencies...)
			return
		}
	}
	*issues = append(*issues, issue)
}

type completionServiceError struct {
	status int
	code   string
}

func (e completionServiceError) Error() string {
	if e.code != "" {
		return fmt.Sprintf("云端 HTTP %d · %s", e.status, e.code)
	}
	return fmt.Sprintf("云端 HTTP %d", e.status)
}

type completionTransportError struct{ cause error }

func (e completionTransportError) Error() string { return "无法连接云端服务" }
func (e completionTransportError) Unwrap() error { return e.cause }

func completionCloudHTTPError(response *http.Response) error {
	var message struct {
		Code string `json:"error"`
	}
	_ = json.NewDecoder(io.LimitReader(response.Body, 4096)).Decode(&message)
	if !completionErrorCode.MatchString(message.Code) {
		message.Code = ""
	}
	return completionServiceError{response.StatusCode, message.Code}
}
func (c completionCloudClient) post(ctx context.Context, route string, in, out any) error {
	body, err := json.Marshal(in)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, time.Duration(c.config.Timeout*float64(time.Second)))
	defer cancel()
	addr := strings.TrimRight(c.base.String(), "/") + "/" + route
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, addr, bytes.NewReader(body))
	if err != nil {
		return errors.New("无法创建云端请求")
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	c.authenticate(req)
	resp, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return completionTransportError{err}
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		return completionCloudHTTPError(resp)
	}
	if err = json.NewDecoder(io.LimitReader(resp.Body, 16<<20)).Decode(out); err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return errCompletionResponse
	}
	return nil
}

func completionCandidateEntries(entry completionCloudEntry) []completionCloudEntry {
	add := func(c completionCloudEntry) completionCloudEntry {
		if c.GUID == "" {
			c.GUID = entry.GUID
		}
		if c.Expect == "" {
			c.Expect = entry.Expect
		}
		if c.Kind == "" {
			c.Kind = entry.Kind
		}
		if c.Shader == "" {
			c.Shader = entry.Shader
		}
		if c.ExpectedShader == "" {
			c.ExpectedShader = entry.ExpectedShader
		}
		return c
	}
	candidates := entry.Candidates
	if entry.Status == "available" && entry.SHA != "" {
		candidates = []completionCloudEntry{entry}
	}
	seen := map[string]bool{}
	var out []completionCloudEntry
	for _, candidate := range candidates {
		candidate = add(candidate)
		candidate.SHA = strings.ToLower(strings.TrimSpace(candidate.SHA))
		if raw, err := hex.DecodeString(candidate.SHA); err != nil || len(raw) != sha256.Size || seen[candidate.SHA] {
			continue
		}
		seen[candidate.SHA] = true
		out = append(out, candidate)
	}
	return out
}

type completionCloudKey struct {
	GUID, Category, Slot, Property, Shader string
}

func (row CompletionRow) cloudKey() completionCloudKey {
	return completionCloudKey{row.GUID, row.Category, row.Slot, strings.ToLower(row.Property), strings.ToLower(row.Shader)}
}

func (row CompletionRow) cloudCheckable() bool {
	return row.GUID != "" && (row.Local == "not_found" || row.Local == "guid_only" || row.Local == "version_mismatch") ||
		row.Shader != "" && row.Local == "shader_unmatched" && row.kind != "scene"
}

func (key completionCloudKey) payload(property string) map[string]string {
	out := map[string]string{"guid": key.GUID}
	for field, value := range map[string]string{"category": key.Category, "slot": key.Slot, "property_name": property} {
		if value != "" {
			out[field] = value
		}
	}
	return out
}

func (entry completionCloudEntry) key() completionCloudKey {
	guid := entry.Expect
	if guid == "" {
		guid = entry.GUID
	}
	shader := entry.ExpectedShader
	if shader == "" {
		shader = entry.Shader
	}
	if entry.Kind == "shader" || shader != "" {
		return completionCloudKey{Shader: strings.ToLower(strings.TrimSpace(shader))}
	}
	return completionCloudKey{strings.ToLower(strings.TrimSpace(guid)), entry.ExpectedCategory, entry.ExpectedSlot, strings.ToLower(entry.ExpectedProperty), ""}
}

func (key completionCloudKey) sameTarget(other completionCloudKey) bool {
	return key.GUID == other.GUID && key.Shader == other.Shader
}

func (a *App) CompletionCheckCloud(id string, ids []string, selected bool) (_ CompletionReport, logErr error) {
	ctx, finish, err := a.repository.beginJob("Mod 缺失补全", "查找云端 Mod", &logErr)
	if err != nil {
		return CompletionReport{}, err
	}
	defer finish()
	client, err := a.completionClient()
	if err != nil {
		return CompletionReport{}, err
	}
	defer client.http.CloseIdleConnections()
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return CompletionReport{}, err
	}
	seen := map[completionCloudKey]bool{}
	summary := &CompletionCloudCheck{}
	var guids, shaders []completionCloudKey
	shaderLabels := map[string]string{}
	propertyLabels := map[completionCloudKey]string{}
	inScope := completionScope(ids, selected)
	for _, row := range report.Rows {
		if !row.cloudCheckable() || !inScope(row.ID) {
			continue
		}
		summary.Total++
		key := row.cloudKey()
		if seen[key] {
			continue
		}
		seen[key] = true
		if key.Shader != "" {
			shaders = append(shaders, key)
			shaderLabels[key.Shader] = row.Shader
		} else {
			guids = append(guids, key)
			propertyLabels[key] = row.Property
		}
	}
	total := max(len(guids), len(shaders))
	if total == 0 {
		return CompletionReport{}, errors.New("当前范围没有需要查询云端的 Mod")
	}
	found := map[completionCloudKey]completionCloudEntry{}
	checked := map[completionCloudKey]bool{}
	for offset := 0; offset < total; offset += client.config.BatchSize {
		if ctx.Err() != nil {
			summary.Canceled = true
			break
		}
		limit := offset + client.config.BatchSize
		a.repository.report("正在检查云端", offset, total, "")
		requirements := []map[string]string{}
		names := []string{}
		var requested []completionCloudKey
		for _, key := range guids[min(offset, len(guids)):min(limit, len(guids))] {
			requirements = append(requirements, key.payload(propertyLabels[key]))
			requested = append(requested, key)
		}
		for _, key := range shaders[min(offset, len(shaders)):min(limit, len(shaders))] {
			names = append(names, shaderLabels[key.Shader])
			requested = append(requested, key)
		}
		payload := map[string]any{"api_version": 2, "requirements": requirements, "shaders": names}
		var result struct {
			Results []completionCloudEntry `json:"results"`
			Entries []completionCloudEntry `json:"entries"`
		}
		err = client.post(ctx, "resolve", payload, &result)
		if ctx.Err() != nil {
			summary.Canceled = true
			break
		}
		if err == nil && result.Results == nil && result.Entries == nil {
			err = errCompletionResponse
		}
		if err != nil {
			issue := completionIssue(err, client.config.Token != "")
			addCompletionIssue(&summary.Issues, issue)
			if issue.stopsCheck() {
				break
			}
			continue
		}
		for _, key := range requested {
			checked[key] = true
		}
		if result.Results == nil {
			result.Results = result.Entries
		}
		for i, entry := range result.Results {
			key := entry.key()
			// The V2 Worker returns results in request order without echoing
			// the structured fields. Keep separate answers for the same GUID.
			if key.Category == "" && key.Slot == "" && key.Property == "" {
				if len(requested) == len(result.Results) && key.sameTarget(requested[i]) {
					key = requested[i]
				} else {
					var matches []completionCloudKey
					for _, expected := range requested {
						if key.sameTarget(expected) {
							matches = append(matches, expected)
						}
					}
					if len(matches) == 1 {
						key = matches[0]
					}
				}
			}
			if seen[key] {
				found[key] = entry
			}
		}
	}
	for i := range report.Rows {
		row := &report.Rows[i]
		if !row.cloudCheckable() || !inScope(row.ID) {
			continue
		}
		key := row.cloudKey()
		row.CloudPending = !checked[key]
		if row.CloudPending {
			continue
		}
		summary.Checked++
		entry := found[key]
		row.cloudCandidates = completionCandidateEntries(entry)
		if len(row.cloudCandidates) > 0 {
			summary.Available++
		}
		row.Candidates = nil
		for _, item := range row.cloudCandidates {
			name := item.Name
			if name == "" {
				name = item.Filename
			}
			row.Candidates = append(row.Candidates, CompletionCandidate{item.SHA, name, item.Author, item.Version, item.Size})
		}
		switch len(row.Candidates) {
		case 0:
			row.Cloud = "not_listed"
		case 1:
			row.Cloud = "available"
			if row.Shader != "" {
				row.Cloud = "shader_available"
			}
		default:
			row.Cloud = "multiple"
		}
		if row.Name == "" && len(row.Candidates) == 1 {
			row.Name = row.Candidates[0].Name
		}
		if entry.Confidence != "" {
			row.Diagnostic = entry.Confidence
		}
	}
	for _, issue := range summary.Issues {
		detail := issue.Kind
		if issue.Status != 0 {
			detail += fmt.Sprintf(" · HTTP %d", issue.Status)
		}
		a.logs.add("Mod 缺失补全", "云端检查异常 · %s · %d 次", detail, issue.Count)
	}
	a.logs.add("Mod 缺失补全", "本次云端已检查 %d/%d 条，云端可补 %d 条", summary.Checked, summary.Total, summary.Available)
	out := report.publish()
	out.CloudCheck = summary
	return out, nil
}

func (c completionCloudClient) downloadLink(ctx context.Context, guid string, entry completionCloudEntry, renew bool) (string, error) {
	kind, shader := "guid", entry.Shader
	if shader == "" {
		shader = entry.ExpectedShader
	}
	if entry.Kind == "shader" || shader != "" {
		kind = "shader"
	}
	if entry.GUID != "" {
		guid = entry.GUID
	}
	if entry.Link == "" {
		entry.Link = entry.URL
	}
	if renew || entry.Expires > 0 && entry.Expires <= float64(time.Now().Unix()+30) {
		entry.Link, entry.Ticket = "", ""
	}
	if entry.Link != "" {
		return entry.Link, nil
	}
	if entry.Ticket == "" {
		var next completionCloudEntry
		params := map[string]string{"kind": kind, "sha256": entry.SHA}
		if kind == "shader" {
			params["shader_name"] = shader
		} else {
			params["guid"] = guid
		}
		if err := c.post(ctx, "resolve/candidate", params, &next); err != nil {
			return "", err
		}
		if next.SHA != "" && !strings.EqualFold(next.SHA, entry.SHA) {
			return "", errors.New("云端返回了不同的文件")
		}
		if next.Link == "" {
			next.Link = next.URL
		}
		if next.Link != "" {
			return next.Link, nil
		}
		entry.Ticket = next.Ticket
		if next.GUID != "" {
			guid = next.GUID
		}
	}
	if entry.Ticket == "" {
		return "", errors.New("云端未返回下载凭证")
	}
	var next completionCloudEntry
	if err := c.post(ctx, "download", map[string]string{"ticket": entry.Ticket, "guid": guid, "sha256": entry.SHA, "kind": kind, "shader_name": shader}, &next); err != nil {
		return "", err
	}
	if next.Link == "" {
		next.Link = next.URL
	}
	if next.Link == "" {
		return "", errors.New("云端未返回下载地址")
	}
	return next.Link, nil
}

const completionMaxDownload = int64(16 << 30)

func (c completionCloudClient) download(ctx context.Context, item completionCloudEntry, guid string, dest ModSource, names *completionDownloadNames, progress func(int64, int64)) (string, modManifest, error) {
	if item.Size < 0 || item.Size > completionMaxDownload {
		return "", modManifest{}, errors.New("云端 Mod 大小无效")
	}
	for attempt := 0; attempt < 2; attempt++ {
		if err := ctx.Err(); err != nil {
			return "", modManifest{}, err
		}
		link, err := c.downloadLink(ctx, guid, item, attempt > 0)
		if err != nil {
			return "", modManifest{}, err
		}
		addr, err := completionHTTPS(link)
		if err != nil {
			return "", modManifest{}, err
		}
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, addr.String(), nil)
		if err != nil {
			return "", modManifest{}, errors.New("无法创建下载请求")
		}
		c.authenticate(req)
		resp, err := c.http.Do(req)
		if err != nil {
			if ctx.Err() != nil {
				return "", modManifest{}, ctx.Err()
			}
			return "", modManifest{}, completionTransportError{err}
		}
		if resp.StatusCode != 200 {
			failure := completionCloudHTTPError(resp)
			resp.Body.Close()
			if attempt == 0 && (resp.StatusCode == 401 || resp.StatusCode == 403 || strings.HasSuffix(failure.Error(), "ticket_expired")) {
				continue
			}
			return "", modManifest{}, failure
		}
		total := item.Size
		if total == 0 && resp.ContentLength > 0 {
			total = resp.ContentLength
		}
		reader := &completionProgressReader{Reader: resp.Body, total: total, progress: progress}
		path, manifest, err := completionStoreDownloadNamed(ctx, item, guid, dest, reader, names)
		resp.Body.Close()
		return path, manifest, err
	}
	return "", modManifest{}, errors.New("云端下载凭证已失效")
}

type completionProgressReader struct {
	io.Reader
	read, total, reported int64
	progress              func(int64, int64)
}

func (r *completionProgressReader) Read(p []byte) (int, error) {
	n, err := r.Reader.Read(p)
	r.read += int64(n)
	if r.read-r.reported >= 256<<10 || err == io.EOF {
		r.progress(r.read, r.total)
		r.reported = r.read
	}
	return n, err
}

type completionDownloadNames struct {
	sync.Mutex
	used map[string]bool
}

func (n *completionDownloadNames) reserve(target string) (string, error) {
	n.Lock()
	defer n.Unlock()
	ext := filepath.Ext(target)
	base := strings.TrimSuffix(target, ext)
	for i := 0; i < 10000; i++ {
		path := target
		if i > 0 {
			path = fmt.Sprintf("%s (%d)%s", base, i, ext)
		}
		key := normalizedModKey(path)
		if n.used[key] {
			continue
		}
		_, err := os.Lstat(path)
		if errors.Is(err, os.ErrNotExist) {
			n.used[key] = true
			return path, nil
		}
		if err != nil {
			return "", err
		}
	}
	return "", errors.New("找不到可用的下载文件名")
}

func completionStoreDownload(ctx context.Context, item completionCloudEntry, guid string, dest ModSource, reader io.Reader) (string, modManifest, error) {
	names := &completionDownloadNames{used: map[string]bool{}}
	return completionStoreDownloadNamed(ctx, item, guid, dest, reader, names)
}

func completionDownloadName(item completionCloudEntry, guid string) string {
	name := item.Filename
	if name == "" {
		name = item.Name
	}
	if name == "" {
		name = guid
	}
	if name == "" {
		name = item.Shader
	}
	name = shareSafeName(name)
	if ext := strings.ToLower(filepath.Ext(name)); ext != ".zipmod" && ext != ".zip" {
		name += ".zipmod"
	}
	return name
}

func completionDownloadKey(root, sha string) string {
	return normalizedModKey(root) + "\x00" + sha
}

// Check the file on the same handle used for manifest inspection. A previous
// download may have been replaced, moved or disabled since it was recorded.
func completionCheckExisting(ctx context.Context, root, path, guid string, item completionCloudEntry) (modManifest, bool) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 || info.Size() > completionMaxDownload ||
		item.Size != 0 && info.Size() != item.Size {
		return modManifest{}, false
	}
	file, err := modOpenIndexed(ModRow{Root: root, Path: path})
	if err != nil {
		return modManifest{}, false
	}
	defer file.Close()
	hash := sha256.New()
	n, err := io.Copy(hash, io.LimitReader(shareReader{ctx, file}, info.Size()+1))
	if err != nil || n != info.Size() || hex.EncodeToString(hash.Sum(nil)) != item.SHA {
		return modManifest{}, false
	}
	manifest, err := inspectMod(file, n)
	if err != nil || !completionCloudManifestMatches(manifest, guid, item) || ctx.Err() != nil {
		return modManifest{}, false
	}
	manifest.SHA256 = item.SHA
	return manifest, true
}

func completionFindExisting(ctx context.Context, root, guid string, item completionCloudEntry, previous []string) (string, modManifest) {
	// Also handle downloads made before the history stored hashes.
	names := append(slices.Clone(previous), completionDownloadName(item, guid))
	for i, name := range names {
		ext := strings.ToLower(filepath.Ext(name))
		if (ext != ".zipmod" && ext != ".zip") || slices.Contains(names[:i], name) {
			continue
		}
		path := filepath.Join(root, name)
		if manifest, ok := completionCheckExisting(ctx, root, path, guid, item); ok {
			return path, manifest
		}
	}
	return "", modManifest{}
}

func completionStoreDownloadNamed(ctx context.Context, item completionCloudEntry, guid string, dest ModSource, reader io.Reader, names *completionDownloadNames) (string, modManifest, error) {
	target, err := names.reserve(filepath.Join(dest.Root, completionDownloadName(item, guid)))
	if err != nil {
		return "", modManifest{}, err
	}
	var manifest modManifest
	err = shareWriteNew(target, func(f *os.File) error {
		hash := sha256.New()
		limit := completionMaxDownload
		if item.Size > completionMaxDownload {
			return errors.New("下载文件超过大小限制")
		}
		if item.Size > 0 {
			limit = item.Size
		}
		n, err := io.Copy(io.MultiWriter(f, hash), io.LimitReader(shareReader{ctx, reader}, limit+1))
		if err != nil {
			return err
		}
		if n == 0 || n > limit || item.Size > 0 && n != item.Size {
			return errors.New("下载文件大小不符")
		}
		if hex.EncodeToString(hash.Sum(nil)) != item.SHA {
			return errors.New("下载文件 SHA256 校验失败")
		}
		manifest, err = inspectMod(f, n)
		if err != nil || !completionCloudManifestMatches(manifest, guid, item) {
			return errors.New("下载文件不符合所选 GUID 或 Shader")
		}
		manifest.SHA256 = item.SHA
		return ctx.Err()
	})
	return target, manifest, err
}

func completionCloudManifestMatches(manifest modManifest, guid string, item completionCloudEntry) bool {
	shader := item.ExpectedShader
	if shader == "" {
		shader = item.Shader
	}
	if shader != "" {
		if !completionManifestHasShader(manifest, shader) {
			return false
		}
		if item.GUID == "" && item.Primary == "" && len(item.Aliases) == 0 {
			return true
		}
	}
	return completionManifestMatches(manifest, guid) ||
		item.GUID != "" && completionManifestMatches(manifest, item.GUID) ||
		item.Primary != "" && completionManifestMatches(manifest, item.Primary) ||
		slices.Contains(item.Aliases, manifest.GUID)
}

func (a *App) CompletionDownload(id string, ids []string, selected bool, choices map[string]string) (CompletionResult, error) {
	multiple := make(map[string][]string, len(choices))
	for key, choice := range choices {
		if choice != "" {
			multiple[key] = []string{choice}
		}
	}
	return a.CompletionDownloadSelection(id, ids, selected, multiple)
}

type completionDownloadRequirement struct {
	row   int
	entry completionCloudEntry
}
type completionDownloadJob struct {
	dest         ModSource
	requirements []completionDownloadRequirement
}
type completionDownloaded struct {
	job      int
	path     string
	manifest modManifest
	err      error
	reused   bool
}

func (a *App) CompletionDownloadSelection(id string, ids []string, selected bool, choices map[string][]string) (CompletionResult, error) {
	return a.completionDownloadSelection(id, ids, selected, choices, "", nil)
}

func (a *App) completionDownloadSelection(id string, ids []string, selected bool, choices map[string][]string, mode string, preview map[string]string) (_ CompletionResult, logErr error) {
	ctx, finish, err := a.repository.beginJob("Mod 缺失补全", "下载缺失 Mod", &logErr)
	if err != nil {
		return CompletionResult{}, err
	}
	defer finish()
	client, err := a.completionClient()
	if err != nil {
		return CompletionResult{}, err
	}
	defer client.http.CloseIdleConnections()
	if err = a.repository.gamesClosed(); err != nil {
		return CompletionResult{}, err
	}
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return CompletionResult{}, err
	}
	result := CompletionResult{Warnings: []string{}}
	var custom ModSource
	if mode == "custom" {
		root, ok := modDownloadRoot(report.customRoot)
		if !ok || !sameModPath(root, report.customRoot) {
			return CompletionResult{}, errors.New("下载位置已改变，请重新确认")
		}
		custom = ModSource{Game: "custom", Root: root}
	}
	var jobs []completionDownloadJob
	byKey := map[string]int{}
	inScope := completionScope(ids, selected)
	for i := range report.Rows {
		row := &report.Rows[i]
		if !row.cloudCheckable() || len(row.cloudCandidates) == 0 || !inScope(row.ID) {
			continue
		}
		if ctx.Err() != nil {
			result.Canceled = true
			break
		}
		shas := choices[row.ID]
		if len(shas) == 0 && len(row.cloudCandidates) == 1 {
			shas = []string{row.cloudCandidates[0].SHA}
		}
		if len(shas) == 0 {
			result.Warnings = append(result.Warnings, row.dependency()+" · 请先选择云端文件")
			continue
		}
		var dest ModSource
		if mode != "" {
			if mode == "custom" {
				dest = custom
			} else {
				dest, err = completionDestination(a.repository, *row, mode)
			}
			if err != nil || !sameModPath(dest.Root, preview[row.ID]) {
				return CompletionResult{}, errors.New("下载位置已改变，请重新确认")
			}
		} else {
			dest, err = completionDownloadDestination(a.repository, *row)
		}
		if err != nil {
			result.Warnings = append(result.Warnings, row.dependency()+" · "+err.Error())
			continue
		}
		seen := map[string]bool{}
		for _, sha := range shas {
			if seen[sha] {
				continue
			}
			seen[sha] = true
			position := slices.IndexFunc(row.cloudCandidates, func(x completionCloudEntry) bool { return x.SHA == sha })
			if position < 0 {
				result.Warnings = append(result.Warnings, row.dependency()+" · 所选文件已失效")
				continue
			}
			entry := row.cloudCandidates[position]
			if row.Shader != "" && entry.ExpectedShader == "" {
				entry.ExpectedShader = row.Shader
			}
			key := completionDownloadKey(dest.Root, entry.SHA)
			j, exists := byKey[key]
			if !exists {
				j = len(jobs)
				byKey[key] = j
				jobs = append(jobs, completionDownloadJob{dest: dest})
			}
			jobs[j].requirements = append(jobs[j].requirements, completionDownloadRequirement{i, entry})
		}
	}
	report.customRoot = ""
	if len(jobs) > 0 {
		a.completionDownloadJobs(ctx, client, report, jobs, &result)
	}
	result.Report = report.publish()
	return result, nil
}

func (a *App) completionDownloadJobs(ctx context.Context, client completionCloudClient, report *CompletionReport, jobs []completionDownloadJob, result *CompletionResult) {
	previous := a.completionPreviousDownloads()
	pending := make(chan int, len(jobs))
	finished := make(chan completionDownloaded)
	names := &completionDownloadNames{used: map[string]bool{}}
	var done atomic.Int64
	guid := make([]string, len(jobs))
	label := make([]string, len(jobs))
	for i, job := range jobs {
		row := report.Rows[job.requirements[0].row]
		guid[i], label[i] = row.GUID, row.dependency()
		pending <- i
	}
	close(pending)
	for range min(3, len(jobs)) {
		go func() {
			for i := range pending {
				job := jobs[i]
				a.repository.report("正在下载云端 Mod", int(done.Load()), len(jobs), label[i])
				entry := job.requirements[0].entry
				key := completionDownloadKey(job.dest.Root, entry.SHA)
				if path, manifest := completionFindExisting(ctx, job.dest.Root, guid[i], entry, previous[key]); path != "" {
					done.Add(1)
					finished <- completionDownloaded{job: i, path: path, manifest: manifest, reused: true}
					continue
				}
				path, manifest, err := client.download(ctx, entry, guid[i], job.dest, names, func(read, total int64) {
					text := fmt.Sprintf("%s · %.1f MiB", label[i], float64(read)/(1<<20))
					if total > 0 {
						text += fmt.Sprintf(" / %.1f MiB", float64(total)/(1<<20))
					}
					a.repository.report("正在下载云端 Mod", int(done.Load()), len(jobs), text)
				})
				done.Add(1)
				finished <- completionDownloaded{job: i, path: path, manifest: manifest, err: err}
			}
		}()
	}
	var saved []CompletionDownloadRecord
	batch := shareID()
	for range jobs {
		file := <-finished
		job := jobs[file.job]
		if file.err != nil {
			if ctx.Err() == nil {
				issue := completionIssue(file.err, client.config.Token != "")
				if issue.Kind != "unknown" || issue.Status != 0 {
					issue.Dependencies = []string{label[file.job]}
					addCompletionIssue(&result.CloudIssues, issue)
				} else {
					result.Warnings = append(result.Warnings, label[file.job]+" · "+file.err.Error())
				}
			}
			continue
		}
		if file.reused {
			result.Reused++
		} else {
			result.Count++
			// Only newly written files belong in the latest download batch.
			saved = append(saved, completionDownloadRecord(batch, file, job, report))
			dir := filepath.Dir(file.path)
			if !slices.Contains(result.SavedFolders, dir) {
				result.SavedFolders = append(result.SavedFolders, dir)
			}
		}
		if job.dest.Key != "" {
			if err := completionRegistered(a.repository, context.Background(), job.dest, file.path, file.manifest); err != nil {
				result.Warnings = append(result.Warnings, filepath.Base(file.path)+" · "+err.Error())
			}
		}
		for i, requirement := range job.requirements {
			row := &report.Rows[requirement.row]
			if !completionCloudManifestMatches(file.manifest, row.GUID, requirement.entry) {
				result.Warnings = append(result.Warnings, row.dependency()+" · 下载文件的 GUID 或 Shader 不匹配")
				continue
			}
			if i > 0 {
				result.Skipped++
			}
			row.Local, row.Cloud, row.ModPath = "downloaded", "downloaded", file.path
			row.DownloadDirectory = job.dest.Root
			if job.dest.Game == "card" {
				row.Local = "downloaded_to_card"
			} else if job.dest.Game == "custom" {
				row.Local = "downloaded_to_custom"
			}
			row.CloudPending = false
			if job.dest.Game == "repository" {
				row.Local = "downloaded_to_repository"
				row.candidate = &shareCatalogMod{Source: job.dest.Key, ModRow: ModRow{Path: file.path, Root: job.dest.Root, Name: requirement.entry.Name}}
				if dest, err := completionTarget(a.repository, row.Game, false); err == nil {
					row.CopyDirectory = filepath.Join(dest.Root, completionCopyRelative(row.TargetFolder, file.manifest.Author))
				}
			}
		}
	}
	if ctx.Err() != nil {
		result.Canceled = true
	}
	if len(saved) > 0 {
		slices.Sort(result.SavedFolders)
		if err := a.saveCompletionDownloads(saved); err != nil {
			result.Warnings = append(result.Warnings, "文件已保存，但下载记录未能写入磁盘。请在退出前查看本次下载。")
		}
	}
}
