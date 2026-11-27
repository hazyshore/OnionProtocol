package desktop

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"slices"
	"strings"
	"time"
)

const checkinZOD = "zod"
const checkinMguawu = "mguawu"
const checkinZODDefault = "https://zodgame.xyz"
const checkinMguawuDefault = "https://mguawu.org"
const checkinWaterDefault = "水帖是每日的必要完成工作"

var checkinSites = []string{checkinZOD, checkinMguawu}

type CheckinZODSettings struct {
	URL     string `json:"site_url"`
	Mood    string `json:"mood"`
	Message string `json:"todaysay"`
}

type CheckinWaterSettings struct {
	Enabled bool   `json:"enabled"`
	URL     string `json:"url"`
	Content string `json:"content"`
}

type CheckinMguawuSettings struct {
	URL   string               `json:"site_url"`
	Water CheckinWaterSettings `json:"water_post"`
}

type CheckinSettings struct {
	ZOD    CheckinZODSettings    `json:"zod"`
	Mguawu CheckinMguawuSettings `json:"mguawu"`
}

func (s CheckinSettings) siteURL(site string) string {
	if site == checkinZOD {
		return s.ZOD.URL
	}
	return s.Mguawu.URL
}

type CheckinSaveRequest struct {
	Settings CheckinSettings   `json:"settings"`
	Cookies  map[string]string `json:"cookies"`
}

type CheckinConfigView struct {
	Settings CheckinSettings   `json:"settings"`
	Saved    map[string]bool   `json:"saved"`
	LastRun  map[string]string `json:"last_run"`
}

type checkinRecord struct {
	Schema   int               `json:"schema"`
	Settings CheckinSettings   `json:"settings"`
	Cookies  map[string][]byte `json:"protected_cookies"`
	LastRun  map[string]string `json:"last_run"`
}

func defaultCheckinRecord() checkinRecord {
	return checkinRecord{
		Schema: 1, Cookies: map[string][]byte{}, LastRun: map[string]string{},
		Settings: CheckinSettings{
			ZOD:    CheckinZODSettings{URL: checkinZODDefault, Mood: "kx", Message: "random"},
			Mguawu: CheckinMguawuSettings{URL: checkinMguawuDefault, Water: CheckinWaterSettings{Content: checkinWaterDefault}},
		},
	}
}

func normalizeCheckinSettings(v CheckinSettings) CheckinSettings {
	v.ZOD.URL = upgradeFirst(v.ZOD.URL, checkinZODDefault)
	v.Mguawu.URL = upgradeFirst(v.Mguawu.URL, checkinMguawuDefault)
	v.ZOD.Message = upgradeFirst(v.ZOD.Message, "random")
	v.ZOD.Mood = strings.TrimSpace(v.ZOD.Mood)
	if !slices.Contains([]string{"kx", "ng", "yl", "wl", "fd"}, v.ZOD.Mood) {
		v.ZOD.Mood = "kx"
	}
	v.Mguawu.Water.URL = strings.TrimSpace(v.Mguawu.Water.URL)
	v.Mguawu.Water.Content = strings.TrimSpace(v.Mguawu.Water.Content)
	return v
}

func checkinSiteName(site string) string {
	if site == checkinZOD {
		return "ZODGame"
	}
	return "麻瓜屋"
}

func checkinHTTPS(raw string) (*url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.Opaque != "" || u.User != nil || u.Fragment != "" {
		return nil, errors.New("请输入有效的 HTTPS 地址")
	}
	return u, nil
}

func checkinOrigin(u *url.URL) string {
	port := upgradeFirst(u.Port(), "443")
	return u.Scheme + "://" + net.JoinHostPort(strings.ToLower(u.Hostname()), port)
}

func checkinOriginFor(raw string) string {
	u, err := checkinHTTPS(raw)
	if err != nil {
		return ""
	}
	return checkinOrigin(u)
}

func validateCheckinBase(raw string) (string, error) {
	u, err := checkinHTTPS(raw)
	if err != nil {
		return "", err
	}
	if u.RawQuery != "" || u.ForceQuery {
		return "", errors.New("站点地址不能包含查询参数")
	}
	return strings.TrimRight(u.String(), "/"), nil
}

func checkinCookies(value string) ([]*http.Cookie, error) {
	if len(value) > 32<<10 || strings.ContainsAny(value, "\r\n\x00") {
		return nil, errors.New("Cookie 格式无效，请粘贴单行 Cookie 值")
	}
	pairs, err := http.ParseCookie(strings.TrimRight(strings.TrimSpace(value), "; "))
	if err != nil || len(pairs) == 0 {
		return nil, errors.New("Cookie 格式无效，请粘贴 Cookie 字段的值")
	}
	return pairs, nil
}

type checkinCredential struct {
	Origin string `json:"origin"`
	Value  string `json:"cookie"`
}

func protectCheckinCookie(value, address string) ([]byte, error) {
	if _, err := checkinCookies(value); err != nil {
		return nil, err
	}
	origin := checkinOriginFor(address)
	if origin == "" {
		return nil, errors.New("Cookie 必须关联到有效的 HTTPS 站点")
	}
	raw, err := json.Marshal(checkinCredential{Origin: origin, Value: value})
	if err != nil {
		return nil, errors.New("无法读取 Cookie")
	}
	defer clear(raw)
	data, err := windowsUserData(raw, true, "OnionProtocol Check-in Cookie")
	if err != nil {
		return nil, errors.New("无法用当前 Windows 账户保护 Cookie")
	}
	return data, nil
}

func unprotectCheckinCookie(secret []byte, origin string) ([]*http.Cookie, error) {
	plain, err := windowsUserData(secret, false, "")
	if err != nil {
		return nil, errors.New("无法读取 Cookie，请重新填写并保存")
	}
	defer clear(plain)
	var credential checkinCredential
	if json.Unmarshal(plain, &credential) != nil || credential.Origin != origin {
		return nil, errors.New("Cookie 与站点地址不匹配，请重新填写并保存")
	}
	return checkinCookies(credential.Value)
}

func (r checkinRecord) view() CheckinConfigView {
	view := CheckinConfigView{Settings: r.Settings, Saved: map[string]bool{}, LastRun: map[string]string{}}
	for _, site := range checkinSites {
		view.Saved[site] = len(r.Cookies[site]) != 0
		view.LastRun[site] = r.LastRun[site]
	}
	return view
}

func (s *checkinState) loadLocked() error {
	if s.loaded {
		return nil
	}
	r := defaultCheckinRecord()
	if err := readJSON(s.file, &r); err != nil {
		if !errors.Is(err, os.ErrNotExist) {
			return errors.New("无法读取 V3 签到配置")
		}
		var importErr error
		r, importErr = loadLegacyCheckin(s.legacyFiles)
		if importErr != nil {
			return importErr
		}
	}
	if r.Schema != 1 {
		return errors.New("签到配置版本不受支持")
	}
	r.Settings = normalizeCheckinSettings(r.Settings)
	if r.Cookies == nil {
		r.Cookies = map[string][]byte{}
	}
	if r.LastRun == nil {
		r.LastRun = map[string]string{}
	}
	s.record, s.loaded = r, true
	return nil
}

func loadLegacyCheckin(files []string) (checkinRecord, error) {
	out := defaultCheckinRecord()
	for _, file := range files {
		data, err := os.ReadFile(file)
		if err != nil {
			continue
		}
		var envelope struct {
			Checkin json.RawMessage `json:"checkin"`
		}
		err = json.Unmarshal(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf}), &envelope)
		clear(data)
		if err != nil || len(envelope.Checkin) == 0 {
			continue
		}
		legacy := struct {
			ZOD struct {
				CheckinZODSettings
				Cookie string `json:"cookie"`
			} `json:"zod"`
			Mguawu struct {
				CheckinMguawuSettings
				Cookie string `json:"cookie"`
			} `json:"mguawu"`
			LastRun map[string]string `json:"last_run"`
		}{}
		legacy.ZOD.CheckinZODSettings, legacy.Mguawu.CheckinMguawuSettings = out.Settings.ZOD, out.Settings.Mguawu
		err = json.Unmarshal(envelope.Checkin, &legacy)
		clear(envelope.Checkin)
		if err != nil {
			continue
		}
		out.Settings = normalizeCheckinSettings(CheckinSettings{legacy.ZOD.CheckinZODSettings, legacy.Mguawu.CheckinMguawuSettings})
		for _, site := range checkinSites {
			if stamp := strings.TrimSpace(legacy.LastRun[site]); stamp != "" {
				if _, err := time.Parse(time.DateOnly, stamp); err == nil {
					out.LastRun[site] = stamp
				}
			}
			value := legacy.ZOD.Cookie
			if site == checkinMguawu {
				value = legacy.Mguawu.Cookie
			}
			value = strings.TrimSpace(value)
			if value != "" && checkinOriginFor(out.Settings.siteURL(site)) != "" {
				if _, err := checkinCookies(value); err != nil {
					continue
				}
				data, err := protectCheckinCookie(value, out.Settings.siteURL(site))
				if err != nil {
					return out, err
				}
				out.Cookies[site] = data
			}
		}
		break
	}
	return out, nil
}

func (s *checkinState) saveLocked(next checkinRecord) error {
	tmp, err := stageJSON(s.file, next)
	if err != nil {
		return errors.New("无法写入 V3 签到配置")
	}
	defer os.Remove(tmp)
	if err = os.Rename(tmp, s.file); err != nil {
		return errors.New("无法替换 V3 签到配置")
	}
	s.record = next
	return nil
}

func (s *checkinState) applyLocked(req CheckinSaveRequest) error {
	next := s.record
	next.Settings = normalizeCheckinSettings(req.Settings)
	next.Cookies = maps.Clone(next.Cookies)
	next.LastRun = maps.Clone(next.LastRun)
	for _, site := range checkinSites {
		address, err := validateCheckinBase(next.Settings.siteURL(site))
		if err != nil {
			return fmt.Errorf("%s：%w", checkinSiteName(site), err)
		}
		if site == checkinZOD {
			next.Settings.ZOD.URL = address
		} else {
			next.Settings.Mguawu.URL = address
		}
		changedOrigin := checkinOriginFor(s.record.Settings.siteURL(site)) != checkinOriginFor(address)
		if changedOrigin {
			delete(next.LastRun, site)
			delete(next.Cookies, site)
		}
		if value := strings.TrimSpace(req.Cookies[site]); value != "" {
			raw, err := protectCheckinCookie(value, address)
			if err != nil {
				return fmt.Errorf("%s：%w", checkinSiteName(site), err)
			}
			next.Cookies[site] = raw
		}
	}
	water := next.Settings.Mguawu.Water
	if water.Enabled && water.URL != "" {
		if checkinOriginFor(water.URL) != checkinOriginFor(next.Settings.Mguawu.URL) {
			return errors.New("水帖 URL 必须与麻瓜屋站点地址同源")
		}
	}
	return s.saveLocked(next)
}
