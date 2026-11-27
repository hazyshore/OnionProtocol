package desktop

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/rand/v2"
	"net/http"
	"net/http/cookiejar"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/net/html"
	"golang.org/x/net/html/charset"
	"golang.org/x/text/encoding/simplifiedchinese"
)

const checkinAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
const checkinResponseLimit = 8 << 20

var checkinSensitiveField = regexp.MustCompile(`(?i)\b(formhash|session|token|cookie|authorization)\s*[:=]\s*[^\s,;<>]+`)

var (
	checkinScore          = regexp.MustCompile(`([0-9]+)\s*个积分`)
	checkinPostID         = regexp.MustCompile(`^[0-9]+$`)
	checkinPostIDFallback = regexp.MustCompile(`comment_post_ID[^\r\n]*?value\s*=\s*['"]([0-9]+)['"]`)
	checkinComment        = regexp.MustCompile(`^comment-([0-9]+)$`)
	checkinBadJump        = errors.New("站点重定向到了其他地址")
)

type checkinSession struct {
	site    string
	base    *url.URL
	client  *http.Client
	cookies []*http.Cookie
}

type checkinResponse struct {
	status      int
	body        []byte
	contentType string
	location    string
	url         *url.URL
}

func newCheckinSession(site, address string, secret []byte, transport *http.Client) (*checkinSession, error) {
	base, err := checkinHTTPS(address)
	if err != nil {
		return nil, err
	}
	if len(secret) == 0 {
		return nil, fmt.Errorf("Cookie 未配置，请先保存 %s Cookie", checkinSiteName(site))
	}
	pairs, err := unprotectCheckinCookie(secret, checkinOrigin(base))
	if err != nil {
		return nil, err
	}
	jar, err := cookiejar.New(nil)
	if err != nil {
		return nil, err
	}
	for _, cookie := range pairs {
		cookie.Path = "/"
		cookie.Secure = true
	}
	jar.SetCookies(base, pairs)
	client := http.Client{}
	if transport != nil {
		client = *transport
	}
	client.Jar = jar
	client.Timeout = 30 * time.Second
	client.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		if len(via) >= 5 || req.URL.User != nil || checkinOrigin(req.URL) != checkinOrigin(base) {
			return checkinBadJump
		}
		return nil
	}
	return &checkinSession{site: site, base: base, client: &client, cookies: pairs}, nil
}

func (s *checkinSession) endpoint(path string, query url.Values) *url.URL {
	u := s.base.JoinPath(path)
	u.RawQuery = query.Encode()
	return u
}

func (s *checkinSession) request(ctx context.Context, method string, target *url.URL, form url.Values, referer string, keepRedirect bool) (checkinResponse, error) {
	if target == nil || target.User != nil || checkinOrigin(target) != checkinOrigin(s.base) {
		return checkinResponse{}, errors.New("请求地址与当前站点不同源")
	}
	var body io.Reader
	if form != nil {
		body = strings.NewReader(form.Encode())
	}
	req, err := http.NewRequestWithContext(ctx, method, target.String(), body)
	if err != nil {
		return checkinResponse{}, errors.New("无法创建签到请求")
	}
	req.Header.Set("User-Agent", checkinAgent)
	if s.site == checkinMguawu {
		req.Header.Set("X-Requested-With", "XMLHttpRequest")
	}
	if form != nil {
		req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		req.Header.Set("Origin", s.base.Scheme+"://"+s.base.Host)
	}
	if referer != "" {
		req.Header.Set("Referer", referer)
	}
	client := *s.client
	if keepRedirect {
		client.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	}
	res, err := client.Do(req)
	if err != nil {
		switch {
		case errors.Is(err, checkinBadJump):
			return checkinResponse{}, checkinBadJump
		case errors.Is(err, context.Canceled):
			return checkinResponse{}, errors.New("任务已取消")
		case errors.Is(err, context.DeadlineExceeded):
			return checkinResponse{}, errors.New("连接站点超时")
		default:
			return checkinResponse{}, errors.New("无法连接站点，请检查网络和 HTTPS 证书")
		}
	}
	defer res.Body.Close()
	data, err := io.ReadAll(io.LimitReader(res.Body, checkinResponseLimit+1))
	if err != nil || len(data) > checkinResponseLimit {
		return checkinResponse{}, errors.New("无法读取站点返回结果")
	}
	return checkinResponse{res.StatusCode, data, res.Header.Get("Content-Type"), res.Header.Get("Location"), res.Request.URL}, nil
}

func (r checkinResponse) html() string {
	if utf8.Valid(r.body) {
		return string(r.body)
	}
	encoding, name, certain := charset.DetermineEncoding(r.body[:min(len(r.body), 1024)], r.contentType)
	if !certain && name == "windows-1252" {
		encoding = simplifiedchinese.GB18030
	}
	reader := encoding.NewDecoder().Reader(bytes.NewReader(r.body))
	if data, err := io.ReadAll(io.LimitReader(reader, checkinResponseLimit+1)); err == nil && len(data) <= checkinResponseLimit {
		return string(data)
	}
	return strings.ToValidUTF8(string(r.body), "�")
}

func (r checkinResponse) checkStatus() error {
	if r.status < 200 || r.status >= 300 {
		return fmt.Errorf("站点返回 HTTP %d", r.status)
	}
	return nil
}

func checkinInput(text, name string) string {
	tokenizer := html.NewTokenizer(strings.NewReader(text))
	for kind := tokenizer.Next(); kind != html.ErrorToken; kind = tokenizer.Next() {
		if kind != html.StartTagToken && kind != html.SelfClosingTagToken {
			continue
		}
		tag, more := tokenizer.TagName()
		if !bytes.Equal(tag, []byte("input")) {
			continue
		}
		var field, value string
		for more {
			key, val, rest := tokenizer.TagAttr()
			switch string(key) {
			case "name":
				field = string(val)
			case "value":
				value = string(val)
			}
			more = rest
		}
		if field == name && value != "" {
			return value
		}
	}
	return ""
}

func (s *checkinSession) responseDetail(text string, limit int, secrets ...string) string {
	// Remote text may contain login values or a copy of the submitted form.
	// Keep the human-readable diagnosis and never add those values to the log.
	for _, jar := range [][]*http.Cookie{s.cookies, s.client.Jar.Cookies(s.base)} {
		for _, cookie := range jar {
			if cookie.Value == "" {
				continue
			}
			text = strings.ReplaceAll(text, cookie.Name+"="+cookie.Value, cookie.Name+"=[已隐藏]")
			if len(cookie.Value) >= 4 {
				secrets = append(secrets, cookie.Value)
			}
		}
	}
	for _, secret := range secrets {
		if secret != "" {
			text = strings.ReplaceAll(text, secret, "[已隐藏]")
			text = strings.ReplaceAll(text, url.QueryEscape(secret), "[已隐藏]")
			text = strings.ReplaceAll(text, url.PathEscape(secret), "[已隐藏]")
		}
	}
	tokenizer := html.NewTokenizer(strings.NewReader(text))
	var out strings.Builder
	var hidden string
	for kind := tokenizer.Next(); kind != html.ErrorToken; kind = tokenizer.Next() {
		switch kind {
		case html.StartTagToken:
			name, _ := tokenizer.TagName()
			if bytes.Equal(name, []byte("script")) || bytes.Equal(name, []byte("style")) {
				hidden = string(name)
			}
		case html.EndTagToken:
			name, _ := tokenizer.TagName()
			if string(name) == hidden {
				hidden = ""
			}
		case html.TextToken:
			if hidden == "" {
				out.Write(tokenizer.Text())
				out.WriteByte(' ')
			}
		}
	}
	value := strings.Join(strings.Fields(out.String()), " ")
	for _, secret := range secrets {
		if secret != "" {
			value = strings.ReplaceAll(value, secret, "[已隐藏]")
			value = strings.ReplaceAll(value, url.QueryEscape(secret), "[已隐藏]")
			value = strings.ReplaceAll(value, url.PathEscape(secret), "[已隐藏]")
		}
	}
	// A site can HTML-encode a reflected Cookie before returning it.
	for _, jar := range [][]*http.Cookie{s.cookies, s.client.Jar.Cookies(s.base)} {
		for _, cookie := range jar {
			if cookie.Value != "" {
				value = strings.ReplaceAll(value, cookie.Name+"="+cookie.Value, cookie.Name+"=[已隐藏]")
			}
		}
	}
	value = checkinSensitiveField.ReplaceAllString(value, "$1=[已隐藏]")
	runes := []rune(value)
	return string(runes[:min(len(runes), limit)])
}

func (s *checkinSession) signZOD(ctx context.Context, settings CheckinZODSettings, log func(string)) (string, error) {
	query := url.Values{"id": {"dsu_paulsign:sign"}}
	entry := s.endpoint("plugin.php", query)
	log("验证登录状态")
	verify, cancel := context.WithTimeout(ctx, 15*time.Second)
	page, err := s.request(verify, http.MethodGet, entry, nil, entry.String(), false)
	cancel()
	if err != nil {
		return "", fmt.Errorf("无法连接 %s：%w", s.base.Hostname(), err)
	}
	if err := page.checkStatus(); err != nil {
		return "", err
	}
	body := page.html()
	if strings.HasSuffix(page.url.Path, "/member.php") && page.url.Query().Get("mod") == "logging" || !strings.Contains(body, "formhash") {
		return "", errors.New("Cookie 已过期或登录状态无效")
	}
	log("提交签到")
	page, err = s.request(ctx, http.MethodGet, entry, nil, entry.String(), false)
	if err == nil {
		err = page.checkStatus()
	}
	if err != nil {
		return "", fmt.Errorf("获取 formhash 失败：%w", err)
	}
	hash := checkinInput(page.html(), "formhash")
	if hash == "" || len(hash) > 512 {
		return "", errors.New("获取 formhash 失败：无法提取 formhash")
	}
	note := settings.Message
	if note == "" || note == "random" {
		choices := []string{"今天也是充满希望的一天~", "签到打卡，加油！", "每日一签，积少成多", "今天心情不错~", "又是元气满满的一天",
			"坚持签到，积分多多", "打卡成功！", "早安，今天也要努力呀", "签到啦~", "新的一天，新的积分", "日拱一卒，功不唐捐",
			"签到使我快乐", "又是摸鱼签到的一天", "今天也要做个快乐的人", "签到！冲冲冲！"}
		note = choices[rand.IntN(len(choices))]
	}
	query.Set("operation", "qiandao")
	query.Set("infloat", "1")
	query.Set("inajax", "1")
	signed, err := s.request(ctx, http.MethodPost, s.endpoint("plugin.php", query), url.Values{
		"formhash": {hash}, "qdxq": {settings.Mood}, "qdmode": {"3"}, "todaysay": {note}, "faession": {"1"},
	}, entry.String(), false)
	if err != nil {
		return "", fmt.Errorf("签到请求失败：%w", err)
	}
	if err := signed.checkStatus(); err != nil {
		return "", err
	}
	body = signed.html()
	switch {
	case shareContains(body, "您今日已经签到", "已经签到", "今日已签到", "已经签过了"):
		return "今日已签到", nil
	case shareContains(body, "签到成功", "签到已得"):
		if score := checkinScore.FindStringSubmatch(body); len(score) == 2 {
			return "签到成功，获得 " + score[1] + " 积分", nil
		}
		return "签到成功", nil
	case strings.Contains(body, "succeedhandle"):
		return "签到请求已发送", nil
	default:
		return "", fmt.Errorf("签到结果不确定：%s", s.responseDetail(body, 200, hash))
	}
}

func (s *checkinSession) signMguawu(ctx context.Context, settings CheckinMguawuSettings, today string, log func(string)) (string, error) {
	log("验证登录状态")
	verify, cancel := context.WithTimeout(ctx, 20*time.Second)
	home, err := s.request(verify, http.MethodGet, s.base, nil, "", false)
	cancel()
	if err != nil {
		return "", err
	}
	if err := home.checkStatus(); err != nil {
		return "", err
	}
	if !shareContains(home.html(), "退出", "user-menu", "wp-admin-bar") {
		return "", errors.New("Cookie 已过期或登录状态无效")
	}
	log("提交签到")
	signMessage, signErr := s.submitMguawu(ctx)
	waterMessage := "水帖未启用"
	var waterErr error
	if settings.Water.Enabled {
		log("执行水帖")
		waterMessage, waterErr = s.waterPost(ctx, settings.Water, today)
	}
	if signErr != nil {
		signMessage = signErr.Error()
	}
	if waterErr != nil {
		waterMessage = waterErr.Error()
	}
	parts := []string{signMessage, "水帖：" + waterMessage}
	message := strings.Join(slices.DeleteFunc(parts, func(part string) bool { return part == "" }), " | ")
	if signErr != nil || waterErr != nil {
		return "", errors.New(message)
	}
	return message, nil
}

func (s *checkinSession) submitMguawu(ctx context.Context) (string, error) {
	res, err := s.request(ctx, http.MethodPost, s.endpoint("wp-admin/admin-ajax.php", nil), url.Values{"action": {"user_checkin"}}, s.base.String(), false)
	if err != nil {
		return "", fmt.Errorf("签到请求失败：%w", err)
	}
	if err := res.checkStatus(); err != nil {
		return "", err
	}
	var reply struct {
		Error json.RawMessage `json:"error"`
		Msg   string          `json:"msg"`
	}
	if json.Unmarshal(res.body, &reply) != nil {
		return "", errors.New("签到请求失败：站点返回的签到结果无法识别")
	}
	message := s.responseDetail(reply.Msg, 200)
	var code float64
	zero := len(reply.Error) > 0 && !bytes.Equal(reply.Error, []byte("null")) && json.Unmarshal(reply.Error, &code) == nil && code == 0
	if strings.Contains(reply.Msg, "已签到") || zero || bytes.Equal(reply.Error, []byte("false")) || strings.Contains(reply.Msg, "成功") {
		return message, nil
	}
	return "", fmt.Errorf("签到异常：%s", message)
}

func (s *checkinSession) waterPost(ctx context.Context, config CheckinWaterSettings, today string) (string, error) {
	if config.URL == "" {
		return "", errors.New("未配置水帖 URL")
	}
	target, err := checkinHTTPS(config.URL)
	if err != nil || checkinOrigin(target) != checkinOrigin(s.base) {
		return "", errors.New("水帖 URL 必须与麻瓜屋站点地址同源")
	}
	page, err := s.request(ctx, http.MethodGet, target, nil, s.base.String(), false)
	if err != nil {
		return "", fmt.Errorf("访问水帖失败：%w", err)
	}
	if err := page.checkStatus(); err != nil {
		return "", err
	}
	body := page.html()
	postID := checkinInput(body, "comment_post_ID")
	if postID == "" {
		if match := checkinPostIDFallback.FindStringSubmatch(body); len(match) == 2 {
			postID = match[1]
		}
	}
	if !checkinPostID.MatchString(postID) {
		return "", errors.New("无法提取帖子 ID")
	}
	content := upgradeFirst(config.Content, checkinWaterDefault)
	content = strings.NewReplacer("{{date}}", today, "{date}", today).Replace(content)
	if !strings.Contains(content, today) {
		content += " " + today
	}
	res, err := s.request(ctx, http.MethodPost, s.endpoint("wp-comments-post.php", nil), url.Values{
		"comment": {content}, "submit": {"发布评论"}, "comment_post_ID": {postID}, "comment_parent": {"0"},
	}, target.String(), true)
	if err != nil {
		return "", fmt.Errorf("提交评论失败：%w", err)
	}
	switch res.status {
	case http.StatusFound:
		if res.location == "" {
			return "水帖已发布", nil
		}
		location, err := res.url.Parse(res.location)
		if err != nil || location.User != nil || checkinOrigin(location) != checkinOrigin(s.base) || shareContains(strings.ToLower(location.Path), "login", "signin") {
			return "", errors.New("站点未确认发布结果")
		}
		if id := checkinComment.FindStringSubmatch(location.Fragment); len(id) == 2 {
			return "水帖已发布 (comment-" + id[1] + ")", nil
		}
		return "水帖已发布", nil
	case http.StatusConflict:
		if detail := s.responseDetail(res.html(), 120); detail != "" {
			return "", fmt.Errorf("水帖内容重复或被站点拦截，请换一条内容：%s", detail)
		}
		return "", errors.New("水帖内容重复或被站点拦截，请换一条内容")
	default:
		return "", fmt.Errorf("水帖异常 (HTTP %d)", res.status)
	}
}
