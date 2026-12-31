package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

type releaseTransport func(*http.Request) (*http.Response, error)

func (f releaseTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func releaseExample(version, data string) githubRelease {
	return githubRelease{Tag: "v" + version, Prerelease: strings.Contains(version, "-"), Name: "V" + version, Body: "- first\n- second", Assets: []githubAsset{{
		Name: setupName(version), Size: int64(len(data)), State: "uploaded", URL: setupURL(version), Digest: fmt.Sprintf("sha256:%x", sha256.Sum256([]byte(data))),
	}}}
}
func TestReleaseChannels(t *testing.T) {
	stable := releaseExample("3.0.0", "aaa")
	preview := releaseExample("3.1.0-pre.10", "bbb")
	draft := releaseExample("3.2.0", "ccc")
	draft.Draft = true
	bad := releaseExample("3.4.0-pre.5", "def")
	bad.Prerelease = false
	releases := []githubRelease{draft, bad, preview, releaseExample("3.1.0-pre.9", "abc"), stable, releaseExample("2.3.0", "xyz")}
	for _, tc := range []struct{ channel, current, want, status string }{
		{"stable", "3.0.0-dev", "3.0.0", "available"},
		{"stable", "3.0.0-pre.4", "3.0.0", "available"},
		{"stable", "3.0.0-pre.3", "3.0.0", "available"},
		{"preview", "3.0.0", "3.1.0-pre.10", "available"},
		{"stable", "3.1.0-pre.10", "3.0.0", "up_to_date"},
		{"preview", "3.1.0-pre.10", "3.1.0-pre.10", "up_to_date"},
	} {
		s := selectRelease(releases, aboutUpdateConfig{Channel: tc.channel}, AboutUpdate{GitHub: true, Current: tc.current})
		if s.Status != tc.status || s.Version != tc.want || s.CanInstall != (s.Status == "available") {
			t.Fatal(s)
		}
	}
	for _, channel := range []string{"preview", "stable"} {
		s := selectRelease([]githubRelease{releaseExample("3.0.0-pre.4", "old"), stable, releaseExample("3.1.0-dev", "dev")},
			aboutUpdateConfig{Channel: channel}, AboutUpdate{Current: "3.0.0-pre.4", GitHub: true})
		if s.Version != "3.0.0" || s.Status != "available" || !validUpdateAsset(s) {
			t.Fatal(channel, s)
		}
	}
	state := AboutUpdate{Current: "3.0.0-pre.3", GitHub: true}
	if s := selectRelease([]githubRelease{preview, releases[5]}, aboutUpdateConfig{Channel: "stable"}, state); s.Status != "empty" || s.CanInstall {
		t.Fatal(s)
	}
	for _, edit := range []func(*githubAsset){
		func(a *githubAsset) { a.URL = "https://example.org/wrong.exe" },
		func(a *githubAsset) { a.Digest = "sha256:12" },
		func(a *githubAsset) { a.Name = "not-setup.exe" },
		func(a *githubAsset) { a.Size = maxSetupBytes + 1 },
	} {
		r := releaseExample("3.0.0", "xyz")
		edit(&r.Assets[0])
		s := selectRelease([]githubRelease{r}, aboutUpdateConfig{Channel: "stable"}, state)
		if s.CanInstall || !s.CanDownload || s.asset != "" {
			t.Fatal(s)
		}
	}
}

func TestReleaseDevUpdate(t *testing.T) {
	old := aboutBuildVersion
	aboutBuildVersion = "3.0.0-dev"
	defer func() { aboutBuildVersion = old }()
	app := &App{about: aboutState{file: filepath.Join(t.TempDir(), "update-check.json")}}
	release := releaseExample("3.0.0-pre.4", "fixture")
	feed, _ := json.Marshal([]githubRelease{release})
	downloads := 0
	app.about.client = &http.Client{Transport: releaseTransport(func(req *http.Request) (*http.Response, error) {
		var body string
		switch req.URL.String() {
		case releaseFeed + "&page=1":
			body = string(feed)
		case release.Assets[0].URL:
			downloads++
			body = "fixture"
		default:
			t.Fatalf("unexpected URL %s", req.URL)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body)), ContentLength: int64(len(body))}, nil
	})}
	app.about.manualOnly = true
	if _, err := app.AboutSetUpdates("preview", "exit"); err != nil {
		t.Fatal(err)
	}
	if s := app.checkAboutUpdate(true); s.CanInstall || downloads != 0 || s.Status != "available" {
		t.Fatal("temporary executable scheduled an update", s)
	}
	app.about.manualOnly = false
	if err := os.Remove(app.about.file); err != nil {
		t.Fatal(err)
	}
	s := app.checkAboutUpdate(true)
	if s.Mode != "download" || s.Channel != "preview" || s.Status != "ready" || downloads != 1 || app.about.restart {
		t.Fatal("dev did not download and wait for confirmation", s)
	}
	if err := app.finishAboutUpdate(); err != nil {
		t.Fatal("unconfirmed download attempted installation", err)
	}
	if err := app.AboutInstallUpdate(s.Version); err != nil || !app.about.restart {
		t.Fatal("verified update could not be scheduled", err)
	}
}

func TestReleaseDownload(t *testing.T) {
	old := aboutBuildVersion
	aboutBuildVersion = "3.0.0-pre.3"
	defer func() { aboutBuildVersion = old }()
	app := &App{about: aboutState{file: filepath.Join(t.TempDir(), "update-check.json")}}
	r := releaseExample("3.0.0-pre.4", "fixture")
	feed, _ := json.Marshal([]githubRelease{r})
	count := 0
	payload := "corrupt"
	app.about.client = &http.Client{Transport: releaseTransport(func(req *http.Request) (*http.Response, error) {
		body := string(feed)
		switch req.URL.Host {
		case "api.github.com":
			if !strings.HasPrefix(req.URL.String(), releaseFeed) {
				t.Fatal(req.URL)
			}
		case "github.com":
			if req.URL.String() != r.Assets[0].URL {
				t.Fatal(req.URL)
			}
			count++
			body = payload
		default:
			t.Fatal(req.URL)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body)), ContentLength: int64(len(body)), Header: make(http.Header)}, nil
	})}
	if s := app.AboutUpdateStatus(); s.Channel != "preview" || s.Mode != "download" || !s.GitHub {
		t.Fatal(s)
	}
	failed := app.checkAboutUpdate(true)
	if failed.Status != "available" || !strings.Contains(failed.Error, "SHA-256") || failed.installer != "" {
		t.Fatal(failed)
	}
	if _, e := app.AboutDownloadUpdate("3.2.0"); e == nil {
		t.Fatal("stale action")
	}
	payload = "fixture"
	ready, e := app.AboutDownloadUpdate(failed.Version)
	if e != nil || ready.Status != "ready" || ready.Bytes != 7 || count != 2 {
		t.Fatal(ready, e)
	}
	if again := app.checkAboutUpdate(true); again.Status != "ready" || count != 2 {
		t.Fatal("cache not reused", again)
	}
	if e = os.WriteFile(ready.installer, []byte("changed"), 0600); e != nil {
		t.Fatal(e)
	}
	if app.AboutInstallUpdate(ready.Version) == nil {
		t.Fatal("modified file accepted")
	}
	if _, e = app.AboutSkipUpdate(ready.Version); e != nil {
		t.Fatal(e)
	}
	if s := app.checkAboutUpdate(true); s.Status != "ignored" || count != 2 {
		t.Fatal(s)
	}
	if _, e = app.AboutSetUpdates("stable", "manual"); e != nil {
		t.Fatal(e)
	}
	if s := app.checkAboutUpdate(true); s.Status != "current" || s.Mode != "manual" || s.Channel != "stable" {
		t.Fatal(s)
	}
	if s := app.AboutCheckUpdate(); s.Status != "empty" {
		t.Fatal(s)
	}
	if _, e = app.AboutSetUpdates("preview", "exit"); e != nil {
		t.Fatal(e)
	}
	if s := app.checkAboutUpdate(true); s.Status != "ready" || s.Mode != "exit" || count != 3 {
		t.Fatal(s)
	}
	if _, e = app.AboutSetUpdates("beta", "exit"); e == nil {
		t.Fatal("invalid channel")
	}
	if e = app.AboutInstallUpdate(ready.Version); e != nil {
		t.Fatal(e)
	}
	if _, e = app.AboutSetUpdates("stable", "exit"); e == nil {
		t.Fatal("changed pending restart")
	}
}
func TestReleasePackageSafety(t *testing.T) {
	d := t.TempDir()
	app := &App{about: aboutState{file: filepath.Join(d, "update-check.json")}}
	dir := filepath.Join(app.updateRoot(), "install-1234")
	os.MkdirAll(dir, 0700)
	os.WriteFile(filepath.Join(dir, setupName("3.0.0")), []byte("ok"), 0600)
	os.WriteFile(filepath.Join(app.updateRoot(), "keep.txt"), []byte("keep"), 0600)
	app.cleanUpdateCache()
	if _, e := os.Stat(dir); !os.IsNotExist(e) {
		t.Fatal(e)
	}
	if _, e := os.Stat(filepath.Join(app.updateRoot(), "keep.txt")); e != nil {
		t.Fatal(e)
	}
	if args := setupArgs(d, true); !slices.Contains(args, "/OPPORTABLE=1") || !slices.Contains(args, "/OPRESTART=1") || !slices.Contains(args, "/DIR="+d) {
		t.Fatal(args)
	}
	for _, n := range []string{"unins000.exe", "unins000.dat"} {
		os.WriteFile(filepath.Join(d, n), []byte("x"), 0600)
	}
	if args := setupArgs(d, false); slices.Contains(args, "/OPPORTABLE=1") || slices.Contains(args, "/OPRESTART=1") {
		t.Fatal(args)
	}
	state := selectRelease([]githubRelease{releaseExample("3.0.0", "x")}, aboutUpdateConfig{Channel: "stable"}, AboutUpdate{GitHub: true, Current: "3.0.0-pre.3"})
	app.about.client = &http.Client{Transport: releaseTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.Host != "github.com" {
			t.Fatal("redirect followed")
		}
		return &http.Response{StatusCode: 302, Header: http.Header{"Location": []string{"https://example.invalid/"}}, Body: http.NoBody}, nil
	})}
	if _, err := app.downloadSetup(context.Background(), state, func(int64) {}); err == nil {
		t.Fatal("unexpected redirect")
	}
}
func TestReleaseCancelAndSwitch(t *testing.T) {
	app := &App{about: aboutState{file: filepath.Join(t.TempDir(), "update-check.json")}}
	state := selectRelease([]githubRelease{releaseExample("3.0.0-pre.4", "fixture")}, aboutUpdateConfig{Channel: "preview"}, AboutUpdate{Current: "3.0.0-pre.3", Channel: "preview", GitHub: true})
	app.about.update = state
	started := make(chan struct{})
	app.about.client = &http.Client{Transport: releaseTransport(func(r *http.Request) (*http.Response, error) {
		close(started)
		<-r.Context().Done()
		return nil, r.Context().Err()
	})}
	done := make(chan AboutUpdate, 1)
	go func() { s, _ := app.AboutDownloadUpdate(state.Version); done <- s }()
	select {
	case <-started:
	case <-time.After(3 * time.Second):
		t.Fatal("download not started")
	}
	if _, err := app.AboutSetUpdates("stable", "manual"); err == nil {
		t.Fatal("channel changed during transfer")
	}
	app.AboutCancelDownload()
	select {
	case s := <-done:
		if s.Status != "available" || s.Error != "" || s.installer != "" {
			t.Fatal(s)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("cancel timeout")
	}
	if s, err := app.AboutSetUpdates("stable", "manual"); err != nil || s.CanInstall || s.Version != "" {
		t.Fatal(err, s)
	}
}

func TestReleaseLiveMetadata(t *testing.T) {
	if os.Getenv("ONION_RELEASE_QA") != "1" {
		t.Skip("offline")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()
	app := &App{}
	for _, channel := range []string{"stable", "preview"} {
		s := app.fetchGitHubUpdate(ctx, aboutUpdateConfig{Channel: channel}, AboutUpdate{GitHub: true, Current: "3.0.0-dev", Channel: channel})
		t.Log(channel, s.Status, s.Version, s.Total, s.SHA256)
		if s.Status == "error" || channel == "preview" && !s.CanInstall {
			t.Fatal(s.Error)
		}
		if channel == "preview" && os.Getenv("ONION_RELEASE_DOWNLOAD_QA") == "1" {
			app.about.file = filepath.Join(t.TempDir(), "update-check.json")
			path, err := app.downloadSetup(ctx, s, func(int64) {})
			if err != nil {
				t.Fatal(err)
			}
			f, err := verifiedSetup(path, s)
			if err != nil {
				t.Fatal(err)
			}
			f.Close()
			t.Log("Downloaded and reverified installer without executing it")
		}
	}
}
