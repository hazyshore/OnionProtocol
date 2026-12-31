package desktop

import (
	"bytes"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

var aboutBuildManifestURL string

type aboutUpdateConfig struct {
	Enabled        *bool    `json:"enabled,omitempty"`
	AutoCheck      *bool    `json:"auto_check,omitempty"`
	Channel        string   `json:"channel,omitempty"`
	ManifestURL    string   `json:"manifest_url,omitempty"`
	FallbackURLs   []string `json:"fallback_urls,omitempty"`
	SkippedVersion string   `json:"skipped_version,omitempty"`
	Mode           string   `json:"mode,omitempty"`
	GitHub         bool     `json:"github,omitempty"`
}

type aboutState struct {
	mu         sync.Mutex
	file       string
	manualOnly bool
	client     *http.Client
	update     AboutUpdate
	cancel     context.CancelFunc
	restart    bool
}

type AboutUpdate struct {
	Status         string `json:"status"`
	Current        string `json:"current"`
	Channel        string `json:"channel"`
	Mode           string `json:"mode"`
	GitHub         bool   `json:"github"`
	Bytes          int64  `json:"bytes,omitempty"`
	Total          int64  `json:"total,omitempty"`
	CanInstall     bool   `json:"canInstall"`
	asset          string
	installer      string
	Version        string   `json:"version,omitempty"`
	DisplayVersion string   `json:"displayVersion,omitempty"`
	ReleaseDate    string   `json:"releaseDate,omitempty"`
	Title          string   `json:"title,omitempty"`
	Notes          []string `json:"notes,omitempty"`
	SHA256         string   `json:"sha256,omitempty"`
	Mandatory      bool     `json:"mandatory"`
	CanDownload    bool     `json:"canDownload"`
	CanSkip        bool     `json:"canSkip"`
	Error          string   `json:"error,omitempty"`
	url            string
}

type aboutVersion struct {
	numbers [4]int
	before  []string
}

var aboutVersionSyntax = regexp.MustCompile(`(?i)^v?([0-9]{1,9}(?:\.[0-9]{1,9}){0,3})(?:(?:[-_ ]([0-9a-z][0-9a-z._ -]{0,63}))|([a-z][0-9a-z._ -]{0,63}))?(?:\+[a-z0-9.-]{1,48})?$`)

func parseAboutVersion(value string) (aboutVersion, bool) {
	var parsed aboutVersion
	parts := aboutVersionSyntax.FindStringSubmatch(strings.TrimSpace(value))
	if len(parts) == 0 {
		return parsed, false
	}
	for i, piece := range strings.Split(parts[1], ".") {
		parsed.numbers[i], _ = strconv.Atoi(piece)
	}
	before := strings.ToLower(upgradeFirst(parts[2], parts[3]))
	parsed.before = strings.FieldsFunc(before, func(r rune) bool { return r == '.' || r == '-' || r == '_' || r == ' ' })
	return parsed, true
}

var aboutPrereleaseRank = map[string]int{"dev": 0, "nightly": 0, "snapshot": 0, "alpha": 1, "a": 1, "preview": 1, "beta": 2, "b": 2, "rc": 3, "releasecandidate": 3}

func aboutPrereleaseKey(value string) (int, uint64) {
	if number, err := strconv.ParseUint(value, 10, 64); err == nil {
		return 10, number
	}
	if rank, ok := aboutPrereleaseRank[value]; ok {
		return rank, 0
	}
	return 1, 0
}

func compareAboutVersion(a, b aboutVersion) int {
	for i, number := range a.numbers {
		if result := cmp.Compare(number, b.numbers[i]); result != 0 {
			return result
		}
	}
	if len(a.before) == 0 || len(b.before) == 0 {
		return cmp.Compare(len(b.before), len(a.before))
	}
	for i := 0; i < max(len(a.before), len(b.before)); i++ {
		left, right := "0", "0"
		if i < len(a.before) {
			left = a.before[i]
		}
		if i < len(b.before) {
			right = b.before[i]
		}
		lr, lv := aboutPrereleaseKey(left)
		rr, rv := aboutPrereleaseKey(right)
		if result := cmp.Compare(lr, rr); result != 0 {
			return result
		}
		if lr == 10 {
			if result := cmp.Compare(lv, rv); result != 0 {
				return result
			}
		} else if result := strings.Compare(left, right); result != 0 {
			return result
		}
	}
	return 0
}

func (s *aboutState) config() (aboutUpdateConfig, error) {
	var config aboutUpdateConfig
	if s.file != "" {
		if err := readJSON(s.file, &config); err != nil && !errors.Is(err, os.ErrNotExist) {
			return config, errors.New("无法读取 V3 更新设置")
		}
	}
	config.Channel = strings.ToLower(upgradeFirst(strings.TrimSpace(config.Channel), aboutBuildChannel))
	config.ManifestURL = upgradeFirst(strings.TrimSpace(config.ManifestURL), aboutBuildManifestURL)
	if config.GitHub || (config.ManifestURL == "" && len(config.FallbackURLs) == 0) {
		config.GitHub = true
		if config.Channel != "stable" && config.Channel != "preview" {
			config.Channel = "stable"
			if strings.Contains(aboutBuildVersion, "-") {
				config.Channel = "preview"
			}
		}
	}
	if config.Mode == "" {
		config.Mode = "notify"
		if config.GitHub {
			config.Mode = "download"
			if s.manualOnly || !updatableBuild(aboutBuildVersion) {
				config.Mode = "manual"
			}
		}
		if config.AutoCheck != nil && !*config.AutoCheck {
			config.Mode = "manual"
		}
	}
	return config, nil
}

func (a *App) AboutSetUpdates(channel, mode string) (AboutUpdate, error) {
	a.about.mu.Lock()
	defer a.about.mu.Unlock()
	old := a.about.update
	if old.Status == "checking" || old.Status == "downloading" || a.about.restart {
		return old, errors.New("更新操作进行中")
	}
	if (channel != "stable" && channel != "preview") || (mode != "manual" && mode != "notify" && mode != "download" && mode != "exit") {
		return old, errors.New("无效的更新设置")
	}
	cfg, err := a.about.config()
	if err != nil {
		return old, err
	}
	if !cfg.GitHub || cfg.Channel != channel {
		cfg.SkippedVersion = ""
	}
	auto := mode != "manual"
	cfg.GitHub, cfg.Channel, cfg.Mode, cfg.Enabled, cfg.AutoCheck = true, channel, mode, nil, &auto
	if err := replaceJSON(a.about.file, cfg); err != nil {
		return old, errors.New("无法保存更新设置")
	}
	if old.GitHub && old.Channel == channel && old.Status != "" && old.Status != "disabled" {
		old.Mode = mode
		a.about.update = old
	} else {
		a.about.update = aboutInitialUpdate(cfg, nil)
	}
	return a.about.update, nil
}

func aboutUpdateURL(value string) (*url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(value))
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Opaque != "" {
		return nil, errors.New("更新地址必须使用无账号信息的 HTTPS 链接")
	}
	return u, nil
}

func aboutInitialUpdate(config aboutUpdateConfig, err error) AboutUpdate {
	state := AboutUpdate{Status: "current", Current: aboutBuildVersion, Channel: upgradeFirst(config.Channel, aboutBuildChannel), Mode: config.Mode, GitHub: config.GitHub}
	switch {
	case err != nil:
		state.Status, state.Error = "error", err.Error()
	case config.Enabled != nil && !*config.Enabled:
		state.Status = "disabled"
	case !config.GitHub && config.ManifestURL == "" && len(config.FallbackURLs) == 0:
		state.Status = "unconfigured"
	}
	return state
}

func (a *App) AboutUpdateStatus() AboutUpdate {
	a.about.mu.Lock()
	defer a.about.mu.Unlock()
	if a.about.update.Status != "" {
		return a.about.update
	}
	return aboutInitialUpdate(a.about.config())
}

func (a *App) AboutCheckUpdate() AboutUpdate { return a.checkAboutUpdate(false) }

func (a *App) checkAboutUpdate(automatic bool) AboutUpdate {
	a.about.mu.Lock()
	if a.about.update.Status == "checking" || a.about.update.Status == "downloading" || a.about.restart {
		state := a.about.update
		a.about.mu.Unlock()
		return state
	}
	config, err := a.about.config()
	state := aboutInitialUpdate(config, err)
	if state.Status != "current" || automatic && (config.Mode == "manual" || config.AutoCheck != nil && !*config.AutoCheck) {
		a.about.update = state
		a.about.mu.Unlock()
		return state
	}
	state.Status = "checking"
	a.about.update = state
	a.about.mu.Unlock()
	a.publishAboutUpdate(state)
	ctx := a.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	if config.GitHub {
		state = a.fetchGitHubUpdate(ctx, config, state)
	} else {
		state = a.fetchAboutUpdate(ctx, config, state)
	}
	a.about.mu.Lock()
	a.about.update = state
	a.about.mu.Unlock()
	a.publishAboutUpdate(state)
	switch state.Status {
	case "available", "ignored", "up_to_date":
		if state.Status == "available" || !automatic {
			a.logs.add("关于", "V3 更新检查 · 当前 %s · 清单 %s · %s", state.Current, state.Version, state.Status)
		}
	case "error":
		a.logs.add("关于", "V3 更新检查失败 · %s", state.Error)
	}
	if automatic && state.Status == "available" && state.CanInstall && (state.Mode == "download" || state.Mode == "exit") {
		if result, err := a.AboutDownloadUpdate(state.Version); err == nil {
			return result
		}
	}
	return state
}

func (a *App) publishAboutUpdate(state AboutUpdate) {
	if a.ctx != nil {
		runtime.EventsEmit(a.ctx, "about:update", state)
	}
}

func (a *App) fetchAboutUpdate(ctx context.Context, config aboutUpdateConfig, state AboutUpdate) AboutUpdate {
	state.Status = "error"
	state.Error = "暂时无法读取 V3 更新清单"
	client := http.Client{}
	if a.about.client != nil {
		client = *a.about.client
	}
	client.Timeout = 8 * time.Second
	client.CheckRedirect = func(req *http.Request, prior []*http.Request) error {
		if len(prior) > 3 {
			return http.ErrUseLastResponse
		}
		if _, err := aboutUpdateURL(req.URL.String()); err != nil {
			return http.ErrUseLastResponse
		}
		return nil
	}
	seen := map[string]bool{}
	for _, address := range append([]string{config.ManifestURL}, config.FallbackURLs...) {
		if address == "" || seen[address] || len(seen) >= 3 || ctx.Err() != nil {
			continue
		}
		seen[address] = true
		payload, err := readAboutManifest(ctx, &client, address, config.Channel)
		if err != nil {
			state.Error = err.Error()
			continue
		}
		result, err := decodeAboutManifest(payload, config, a.SettingsActiveLanguage(), state)
		if err != nil {
			state.Error = err.Error()
			continue
		}
		return result
	}
	return state
}

func readAboutManifest(ctx context.Context, client *http.Client, address, channel string) (map[string]json.RawMessage, error) {
	u, err := aboutUpdateURL(address)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return nil, errors.New("无法构造更新检查请求")
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", "OnionProtocol-V3/"+aboutBuildVersion)
	response, err := client.Do(req)
	if err != nil {
		return nil, errors.New("无法连接 V3 更新源")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("更新源返回 HTTP %d", response.StatusCode)
	}
	const limit = 1 << 20
	body, err := io.ReadAll(io.LimitReader(response.Body, limit+1))
	if err != nil || len(body) > limit {
		return nil, errors.New("更新清单读取失败或超出大小限制")
	}
	var payload map[string]json.RawMessage
	if json.Unmarshal(bytes.TrimPrefix(body, []byte{0xef, 0xbb, 0xbf}), &payload) != nil || payload == nil {
		return nil, errors.New("更新清单格式无效")
	}
	if raw, ok := payload["channels"]; ok {
		var choices map[string]map[string]json.RawMessage
		if json.Unmarshal(raw, &choices) != nil || choices == nil {
			return nil, errors.New("更新通道格式无效")
		}
		selected := choices[channel]
		if len(selected) == 0 {
			selected = choices["stable"]
		}
		if len(selected) == 0 {
			return nil, errors.New("更新清单中没有对应通道")
		}
		for key, value := range selected {
			payload[key] = value
		}
	}
	return payload, nil
}

func aboutLocalizedField(raw json.RawMessage, locale string) json.RawMessage {
	var choices map[string]json.RawMessage
	if json.Unmarshal(raw, &choices) != nil || choices == nil {
		return raw
	}
	for _, language := range []string{locale, strings.ReplaceAll(locale, "-", "_"), "default", "zh-CN", "zh_CN", "en-US", "en_US"} {
		if value := choices[language]; len(value) > 0 {
			return value
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	if _, err := decoder.Token(); err == nil && decoder.More() {
		if key, err := decoder.Token(); err == nil {
			if name, ok := key.(string); ok {
				return choices[name]
			}
		}
	}
	return nil
}

var aboutSHA256 = regexp.MustCompile(`(?i)^[0-9a-f]{64}$`)

func decodeAboutManifest(payload map[string]json.RawMessage, config aboutUpdateConfig, locale string, state AboutUpdate) (AboutUpdate, error) {
	version := modConfigString(payload, "version")
	remote, valid := parseAboutVersion(version)
	local, localValid := parseAboutVersion(state.Current)
	if !valid || !localValid {
		return state, errors.New("更新清单或客户端版本号无效")
	}
	if remote.numbers[0] < 3 {
		return state, errors.New("此清单属于旧版洋葱协议，请配置 V3 更新源")
	}
	state.Version = version
	state.DisplayVersion = upgradeFirst(modConfigString(payload, "display_version"), modConfigString(payload, "version_name"), version)
	state.Channel = config.Channel
	state.Error = ""
	if compareAboutVersion(remote, local) <= 0 {
		state.Status = "up_to_date"
		return state, nil
	}
	state.Status = "available"
	state.ReleaseDate = upgradeFirst(modConfigString(payload, "release_date"), modConfigString(payload, "date"))
	_ = json.Unmarshal(aboutLocalizedField(payload["title"], locale), &state.Title)
	var notes []string
	raw := aboutLocalizedField(payload["notes"], locale)
	if len(raw) == 0 {
		raw = aboutLocalizedField(payload["changelog"], locale)
	}
	if json.Unmarshal(raw, &notes) != nil {
		var text string
		if json.Unmarshal(raw, &text) == nil {
			notes = strings.Split(text, "\n")
			for i, note := range notes {
				notes[i] = strings.TrimFunc(note, func(r rune) bool { return r == '-' || unicode.IsSpace(r) })
			}
		}
	}
	for _, note := range notes {
		if clean := strings.TrimSpace(note); clean != "" && len(state.Notes) < 7 {
			state.Notes = append(state.Notes, clean)
		}
	}
	var required, mandatory bool
	_ = json.Unmarshal(payload["required"], &required)
	_ = json.Unmarshal(payload["mandatory"], &mandatory)
	state.Mandatory = required || mandatory
	if hash := modConfigString(payload, "sha256"); aboutSHA256.MatchString(hash) {
		state.SHA256 = strings.ToLower(hash)
	}
	for _, key := range []string{"download_url", "page_url", "release_url"} {
		if link, err := aboutUpdateURL(modConfigString(payload, key)); err == nil {
			state.url = link.String()
			break
		}
	}
	state.CanDownload = state.url != ""
	if !state.Mandatory {
		state.CanSkip = true
		if strings.TrimSpace(config.SkippedVersion) == version {
			state.Status = "ignored"
		}
	}
	return state, nil
}

func (a *App) AboutSkipUpdate(version string) (AboutUpdate, error) {
	a.about.mu.Lock()
	defer a.about.mu.Unlock()
	state := a.about.update
	if (state.Status != "available" && state.Status != "ignored" && state.Status != "ready") || !state.CanSkip || state.Mandatory || state.Version != version || a.about.restart {
		return state, errors.New("当前更新不能忽略")
	}
	if state.Status == "ignored" {
		return state, nil
	}
	config, err := a.about.config()
	if err != nil {
		return state, err
	}
	config.SkippedVersion = state.Version
	if err := replaceJSON(a.about.file, config); err != nil {
		return state, errors.New("无法保存忽略的版本")
	}
	state.Status = "ignored"
	state.Error = ""
	if state.installer != "" {
		_ = os.Remove(state.installer)
		state.installer = ""
		state.Bytes = 0
	}
	a.about.update = state
	a.logs.add("关于", "已忽略版本 %s", state.DisplayVersion)
	return state, nil
}

func (a *App) AboutOpenUpdate(version string) error {
	state := a.AboutUpdateStatus()
	if (state.Status != "available" && state.Status != "ignored" && state.Status != "ready") || state.Version != version || !state.CanDownload || state.url == "" {
		return errors.New("当前更新没有可打开的下载地址")
	}
	if a.ctx == nil {
		return errors.New("桌面窗口尚未就绪")
	}
	runtime.BrowserOpenURL(a.ctx, state.url)
	return nil
}
