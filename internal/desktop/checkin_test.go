package desktop

import (
	"bytes"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func waitCheckin(t *testing.T, app *App) CheckinSnapshot {
	t.Helper()
	until := time.Now().Add(5 * time.Second)
	for time.Now().Before(until) {
		status := app.CheckinStatus()
		if !status.Busy {
			return status
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("签到任务未结束")
	return CheckinSnapshot{}
}

type checkinParityCase struct {
	Name      string  `json:"name"`
	Site      string  `json:"site"`
	LoginBody *string `json:"login_body"`
	SignPage  *string `json:"sign_page"`
	SignBody  string  `json:"sign_body"`
	Skip      bool    `json:"skip"`
	Water     bool    `json:"water"`
	WaterCode int     `json:"water_status"`
	WaterBody string  `json:"water_body"`
	Location  string  `json:"location"`
	TopicBody *string `json:"topic_body"`
}

func TestCheckinV2ProtocolParity(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_CHECKIN_V2")
	if fixture == "" {
		t.Skip("provide V2 check-in response fixtures")
	}
	var suite []struct {
		Case    checkinParityCase `json:"case"`
		Calls   []string          `json:"calls"`
		Log     []string          `json:"log"`
		Message string            `json:"message"`
		Success bool              `json:"success"`
	}
	if err := readJSON(fixture, &suite); err != nil || len(suite) == 0 {
		t.Fatalf("V2 references: %v", err)
	}
	const form = `<input name="formhash" value="a1b2c3">`
	for _, want := range suite {
		t.Run(want.Case.Name, func(t *testing.T) {
			sample := want.Case
			var requests []string
			entryGets := 0
			var requestMu sync.Mutex
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				requestMu.Lock()
				defer requestMu.Unlock()
				requests = append(requests, r.Method+" "+r.URL.Path)
				pick := func(value *string, fallback string) string {
					if value != nil {
						return *value
					}
					return fallback
				}
				switch {
				case r.URL.Path == "/plugin.php" && r.Method == http.MethodGet:
					entryGets++
					body := pick(sample.LoginBody, form)
					if entryGets > 1 {
						body = pick(sample.SignPage, form)
					}
					fmt.Fprint(w, body)
				case r.URL.Path == "/":
					fmt.Fprint(w, pick(sample.LoginBody, "wp-admin-bar"))
				case r.URL.Path == "/topic":
					fmt.Fprint(w, pick(sample.TopicBody, `<input name="comment_post_ID" value="21">`))
				case r.URL.Path == "/wp-comments-post.php":
					if sample.Location != "" {
						w.Header().Set("Location", sample.Location)
					}
					code := sample.WaterCode
					if code == 0 {
						code = http.StatusFound
					}
					w.WriteHeader(code)
					fmt.Fprint(w, sample.WaterBody)
				default:
					fmt.Fprint(w, sample.SignBody)
				}
			}))
			defer server.Close()
			settings := defaultCheckinRecord().Settings
			settings.ZOD.URL, settings.Mguawu.URL = server.URL, server.URL
			settings.Mguawu.Water = CheckinWaterSettings{Enabled: sample.Water, URL: server.URL + "/topic", Content: "测试"}
			app := &App{checkin: checkinState{file: filepath.Join(t.TempDir(), "checkin.json"), client: server.Client()}}
			input := CheckinSaveRequest{Settings: settings, Cookies: map[string]string{sample.Site: "fixture=session-demo"}}
			if sample.Skip {
				if _, err := app.CheckinSave(input); err != nil {
					t.Fatal(err)
				}
				app.checkin.record.LastRun[sample.Site] = time.Now().Format(time.DateOnly)
			}
			if _, err := app.CheckinStart(CheckinRunRequest{Form: input, Sites: []string{sample.Site}}); err != nil {
				t.Fatal(err)
			}
			status := waitCheckin(t, app)
			var log []string
			for _, event := range status.Events {
				if event.Site == sample.Site {
					log = append(log, checkinSiteName(sample.Site)+": "+event.Message)
				}
			}
			if (status.States[sample.Site] == "success") != want.Success || !slices.Equal(log, want.Log) {
				t.Fatalf("got logs %v, want V2 logs %v", log, want.Log)
			}
			requestMu.Lock()
			match := slices.Equal(requests, want.Calls)
			requestMu.Unlock()
			if !match {
				t.Fatalf("got requests %v, want V2 requests %v", requests, want.Calls)
			}
			if (status.LastRun[sample.Site] != "") != want.Success {
				t.Fatal("last run flag differs from V2")
			}
		})
	}
}

func TestCheckinDiagnosticsHideReflectedSecrets(t *testing.T) {
	marker := "test+opaque=secret"
	protected, err := protectCheckinCookie("session="+marker, checkinZODDefault)
	if err != nil {
		t.Fatal(err)
	}
	client, err := newCheckinSession(checkinZOD, checkinZODDefault, protected, nil)
	if err != nil {
		t.Fatal(err)
	}
	text := client.responseDetail(`<p>站点正在升级</p><script>script-secret</script><p>session=`+marker+
		` test%2Bopaque%3Dsecret formhash=a1b2c3</p>`, 200, "a1b2c3")
	for _, secret := range []string{marker, "test%2Bopaque%3Dsecret", "a1b2c3", "script-secret"} {
		if strings.Contains(text, secret) {
			t.Fatal("reflected session data appeared in the log")
		}
	}
	if !strings.Contains(text, "站点正在升级") {
		t.Fatal("safe diagnostic was lost")
	}
}

func TestCheckinMigratesRunsAndSkipsCompletedSites(t *testing.T) {
	const zodSecret = "session=local-zod-test"
	const mguawuSecret = "login=local-mguawu-test"
	const today = "2026-11-27"
	var zodSigned, mguawuSigned, posted atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		cookie := r.Header.Get("Cookie")
		if strings.HasPrefix(r.URL.Path, "/zod/") && cookie != zodSecret {
			t.Error("ZODGame cookie missing or wrong")
		}
		if strings.HasPrefix(r.URL.Path, "/mguawu") && cookie != mguawuSecret {
			t.Error("麻瓜屋 cookie missing or wrong")
		}
		switch {
		case r.URL.Path == "/zod/plugin.php" && r.Method == http.MethodGet:
			if r.URL.Query().Get("id") != "dsu_paulsign:sign" {
				t.Error("wrong ZODGame action")
			}
			fmt.Fprint(w, `<input value="a3b5c7" type="hidden" name="formhash"/>`)
		case r.URL.Path == "/zod/plugin.php" && r.Method == http.MethodPost:
			if r.URL.Query().Get("operation") != "qiandao" || r.FormValue("formhash") != "a3b5c7" ||
				r.FormValue("qdxq") != "ng" || r.FormValue("todaysay") != "测试签到" || r.FormValue("qdmode") != "3" {
				t.Error("wrong ZODGame form")
			}
			zodSigned.Add(1)
			fmt.Fprint(w, "签到成功，获得 6 个积分")
		case r.URL.Path == "/mguawu" && r.Method == http.MethodGet:
			fmt.Fprint(w, `<div id="wp-admin-bar">退出</div>`)
		case r.URL.Path == "/mguawu/wp-admin/admin-ajax.php" && r.Method == http.MethodPost:
			if r.FormValue("action") != "user_checkin" || r.Header.Get("X-Requested-With") != "XMLHttpRequest" {
				t.Error("wrong 麻瓜屋 action")
			}
			mguawuSigned.Add(1)
			fmt.Fprint(w, `{"error":0,"msg":"签到成功"}`)
		case r.URL.Path == "/mguawu/topic" && r.Method == http.MethodGet:
			fmt.Fprint(w, `<input value="21" type="hidden" name="comment_post_ID"/>`)
		case r.URL.Path == "/mguawu/wp-comments-post.php" && r.Method == http.MethodPost:
			if r.FormValue("comment_post_ID") != "21" || r.FormValue("comment") != "留言 "+today ||
				!strings.HasSuffix(r.Header.Get("Referer"), "/mguawu/topic") {
				t.Error("wrong comment form")
			}
			posted.Add(1)
			w.Header().Set("Location", "/mguawu/topic#comment-22")
			w.WriteHeader(http.StatusFound)
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	root := t.TempDir()
	legacyFile := filepath.Join(root, "OnionProtocol_config.json")
	legacyConfig := fmt.Sprintf(
		`{"checkin":{"zod":{"site_url":%q,"cookie":%q,"mood":"ng","todaysay":"测试签到"},"mguawu":{"site_url":%q,"cookie":%q,"water_post":{"enabled":true,"url":%q,"content":"留言 {{date}}"}}, "last_run":{"zod":"2026-11-26"}}}`,
		server.URL+"/zod", zodSecret, server.URL+"/mguawu", mguawuSecret, server.URL+"/mguawu/topic",
	)
	if err := os.WriteFile(legacyFile, []byte(legacyConfig), 0o600); err != nil {
		t.Fatal(err)
	}
	profile := filepath.Join(root, "V3", "checkin.json")
	app := &App{checkin: checkinState{file: profile, legacyFiles: []string{legacyFile}, client: server.Client(), now: func() time.Time {
		return time.Date(2026, 11, 27, 15, 30, 0, 0, time.Local)
	}}}
	app.checkin.logs = &app.logs
	view, err := app.CheckinConfig()
	if err != nil || !view.Saved[checkinZOD] || !view.Saved[checkinMguawu] ||
		view.Settings.ZOD.Mood != "ng" || view.LastRun[checkinZOD] != "2026-11-26" || !view.Settings.Mguawu.Water.Enabled {
		t.Fatalf("V2 import failed, %v", err)
	}
	if strings.Contains(rawModJSON(view), "local-zod-test") || strings.Contains(rawModJSON(view), "local-mguawu-test") {
		t.Fatal("Wails view exposed Cookie")
	}
	r := CheckinRunRequest{Form: CheckinSaveRequest{Settings: view.Settings}, Sites: []string{checkinZOD, checkinMguawu, checkinMguawu}}
	if _, err = app.CheckinStart(r); err != nil {
		t.Fatal(err)
	}
	first := waitCheckin(t, app)
	sharedLog := app.RuntimeLogRead(0).Text
	if !strings.Contains(sharedLog, "[签到助手] 任务结束：全部完成") || strings.Contains(sharedLog, "local-zod-test") || strings.Contains(sharedLog, "local-mguawu-test") {
		t.Fatal("shared runtime log omitted the result or exposed a Cookie")
	}
	if first.Total != 2 || first.Done != 2 || first.States[checkinZOD] != "success" || first.States[checkinMguawu] != "success" ||
		first.LastRun[checkinZOD] != today || first.LastRun[checkinMguawu] != today || zodSigned.Load() != 1 || mguawuSigned.Load() != 1 || posted.Load() != 1 {
		t.Fatalf("check-in did not complete: %+v", first)
	}
	if _, err = app.CheckinStart(r); err != nil {
		t.Fatal(err)
	}
	second := waitCheckin(t, app)
	if zodSigned.Load() != 1 || mguawuSigned.Load() != 1 || posted.Load() != 1 || second.LastRun[checkinZOD] != today {
		t.Fatal("already-completed sites sent another request")
	}
	r.Force, r.Sites = true, []string{checkinZOD}
	if _, err = app.CheckinStart(r); err != nil {
		t.Fatal(err)
	}
	third := waitCheckin(t, app)
	if third.Total != 1 || zodSigned.Load() != 2 || mguawuSigned.Load() != 1 || posted.Load() != 1 {
		t.Fatal("forced run did not run only the selected site")
	}
	onDisk, err := os.ReadFile(profile)
	if err != nil || bytes.Contains(onDisk, []byte(zodSecret)) || bytes.Contains(onDisk, []byte(mguawuSecret)) {
		t.Fatal("V3 config is unavailable or exposes a raw Cookie")
	}
	original, err := os.ReadFile(legacyFile)
	if err != nil || string(original) != legacyConfig {
		t.Fatal("V2 config was overwritten")
	}
	fresh := &App{checkin: checkinState{file: profile}}
	config, err := fresh.CheckinConfig()
	if err != nil || !config.Saved[checkinZOD] || !config.Saved[checkinMguawu] || config.LastRun[checkinZOD] != today {
		t.Fatal("saved config was not reloaded")
	}
}

func TestCheckinDoesNotForwardCookieToAnotherOrigin(t *testing.T) {
	var otherCalls atomic.Int32
	other := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		otherCalls.Add(1)
		fmt.Fprint(w, "unexpected request")
	}))
	defer other.Close()
	origin := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL, http.StatusFound)
	}))
	defer origin.Close()

	app := &App{checkin: checkinState{file: filepath.Join(t.TempDir(), "checkin.json"), client: origin.Client()}}
	settings := defaultCheckinRecord().Settings
	settings.ZOD.URL = origin.URL
	form := CheckinSaveRequest{Settings: settings, Cookies: map[string]string{checkinZOD: "session=private-fixture"}}
	if _, err := app.CheckinStart(CheckinRunRequest{Form: form, Sites: []string{checkinZOD}}); err != nil {
		t.Fatal(err)
	}
	status := waitCheckin(t, app)
	if otherCalls.Load() != 0 || status.States[checkinZOD] != "error" || status.LastRun[checkinZOD] != "" ||
		!strings.Contains(rawModJSON(status.Events), "重定向") || strings.Contains(rawModJSON(status.Events), "private-fixture") {
		t.Fatal("cross-origin handling did not stop before forwarding the session")
	}
	form.Settings.ZOD.URL, form.Cookies = other.URL, nil
	view, err := app.CheckinSave(form)
	if err != nil || view.Saved[checkinZOD] {
		t.Fatalf("Cookie carried over when changing site origin, %v", err)
	}
	form.Settings.Mguawu.Water = CheckinWaterSettings{Enabled: true, URL: other.URL}
	if _, err := app.CheckinSave(form); err == nil {
		t.Fatal("a water post URL from another origin was accepted")
	}
}
