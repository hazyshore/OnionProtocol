package desktop

import (
	"bufio"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func upgradeDownloadItem(mods, base, name string) UpgradeItem {
	return UpgradeItem{ID: name, Path: name, Target: filepath.Join(mods, name), Action: "new", Safe: true, Selected: true,
		RemoteSize: 4, RemoteTime: 1700000000, remote: upgradeRemote{URL: base + "/" + name, SHA: fmt.Sprintf("%x", sha256.Sum256([]byte("data")))}}
}

func TestUpgradeContinuesAndReusesOnlyVerifiedFiles(t *testing.T) {
	app, _, _ := upgradeFixture(t)
	target := app.upgradeGame("kk")
	root, mods := target.Root, filepath.Join(target.Root, "mods")
	revision := upgradeFixtureZip(t)
	var ready atomic.Bool
	var saved, changed, missing, next atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/missing", "/missing2":
			missing.Add(1)
			if !ready.Load() {
				http.NotFound(w, r)
				return
			}
		case "/saved":
			saved.Add(1)
		case "/changed.zipmod":
			changed.Add(1)
			w.Write(revision)
			return
		case "/next":
			next.Add(1)
		default:
			t.Errorf("unexpected request %s", r.URL.Path)
		}
		io.WriteString(w, "data")
	}))
	defer server.Close()
	// One worker guarantees both successes follow the first failure.
	plan := UpgradePlan{ID: "initial", catalogSHA: strings.Repeat("a", 64), Game: "kk", Root: root, prefs: upgradePreferences{DirectWorkers: 1, RetentionDays: 7},
		Tasks: []UpgradeTask{{ID: "first", Name: "First", Status: "ready"}, {ID: "second", Name: "Second", Status: "ready"}}}
	for _, name := range []string{"missing", "saved", "missing2", "changed.zipmod"} {
		plan.Tasks[0].Items = append(plan.Tasks[0].Items, upgradeDownloadItem(mods, server.URL, name))
	}
	plan.Tasks[0].Items[3].remote.SHA = ""
	plan.Tasks[0].Items[3].RemoteSize = int64(len(revision))
	plan.Tasks[1].Items = []UpgradeItem{upgradeDownloadItem(mods, server.URL, "next")}
	app.upgrade.plan = &plan
	batch, err := app.UpgradeApply(plan.ID, []string{"missing", "saved", "missing2", "changed.zipmod", "next"}, false)
	if err != nil || batch.Status != "partial" || len(batch.Errors) != 2 || missing.Load() != 2 ||
		saved.Load() != 1 || changed.Load() != 1 || next.Load() != 1 {
		t.Fatalf("unexpected batch: %+v %v", batch, err)
	}
	upgradeAssertFile(t, filepath.Join(mods, "next"), "data")
	upgradeAssertFile(t, batch.Items[3].Target, string(revision))
	for _, item := range batch.Items[:3] {
		if _, e := os.Stat(item.Target); !errors.Is(e, os.ErrNotExist) {
			t.Fatal("partial installation", item.Path, e)
		}
	}
	if _, err := app.UpgradeManageBatch("kk", batch.ID, "resume"); err == nil {
		t.Fatal("partial pack became committable")
	}
	retry, err := app.UpgradeRetryPlan("kk")
	if err != nil || len(retry.Tasks) != 1 || len(retry.Tasks[0].Items) != 3 {
		t.Fatal(retry, err)
	}
	items := retry.Tasks[0].Items
	if items[0].Cached || !items[1].Cached || items[2].Cached {
		t.Fatal(items)
	}
	// Simulate a pre-upgrade batch that cached the whole pack.
	old := batch
	old.Items = append([]UpgradeBatchItem(nil), batch.Items...)
	old.Items[3].Status, old.Items[3].Journal = "cached", "rolled_back"
	if err := os.Rename(old.Items[3].Target, old.Items[3].Staged); err != nil {
		t.Fatal(err)
	}
	if err := saveUpgradeBatch(&old); err != nil {
		t.Fatal(err)
	}
	// A fresh check can also pick up the previous download, but must not
	// trust just a matching size or an outdated remote SHA.
	fresh := UpgradePlan{Tasks: []UpgradeTask{{ID: "first", Items: []UpgradeItem{
		upgradeDownloadItem(mods, server.URL, "saved"), upgradeDownloadItem(mods, server.URL, "changed.zipmod"),
	}}}}
	fresh.Tasks[0].Items[1].remote.SHA = ""
	fresh.Tasks[0].Items[1].RemoteSize = int64(len(revision))
	fresh.findCached(context.Background(), app.upgradeGame("kk"))
	if !fresh.Tasks[0].Items[0].Cached || fresh.Tasks[0].Items[1].Cached {
		t.Fatal(fresh)
	}
	fresh.catalogSHA = plan.catalogSHA
	fresh.findCached(context.Background(), target)
	if !fresh.Tasks[0].Items[1].Cached {
		t.Fatal("identical catalog should reuse size-only ZipMod after a node switch")
	}
	upgradeText(t, batch.Items[3].Staged, strings.Repeat("x", len(revision)))
	// Corruption of a same-size legacy cache must force a new download.
	retry.Tasks[0].Items = append(retry.Tasks[0].Items, fresh.Tasks[0].Items[1])
	app.upgrade.plan = &retry
	cachedFile, err := os.Open(batch.Items[1].Staged)
	if err != nil {
		t.Fatal(err)
	}
	cachedInfo, err := cachedFile.Stat()
	cachedFile.Close()
	if err != nil {
		t.Fatal(err)
	}
	ready.Store(true)
	done, err := app.UpgradeApply(retry.ID, []string{"missing", "saved", "missing2", "changed.zipmod"}, false)
	if err != nil || done.Status != "completed" || saved.Load() != 1 || changed.Load() != 2 || missing.Load() != 4 || next.Load() != 1 {
		t.Fatalf("wrong retry requests saved=%d changed=%d missing=%d next=%d: %+v %v", saved.Load(), changed.Load(), missing.Load(), next.Load(), done, err)
	}
	for _, entry := range done.Items {
		if entry.Path == "changed.zipmod" {
			upgradeAssertFile(t, entry.Target, string(revision))
		} else {
			upgradeAssertFile(t, entry.Target, "data")
		}
	}
	if _, err := os.Stat(batch.Items[1].Staged); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("cache was copied instead of moved", err)
	}
	stat, err := os.Stat(filepath.Join(mods, "saved"))
	if err != nil || !os.SameFile(cachedInfo, stat) || stat.ModTime().Unix() != 1700000000 {
		t.Fatal("staged modification time lost", err)
	}
}

func TestUpgradeFallbackAndTemporaryFailures(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	batch, err := newUpgradeBatch(app.upgradeGame("kk"))
	if err != nil {
		t.Fatal(err)
	}
	var official, mirror, retries atomic.Int32
	main := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/retry":
			if retries.Add(1) == 2 {
				io.WriteString(w, "data")
				return
			}
		case "/secret":
			w.WriteHeader(403)
			return
		default:
			official.Add(1)
		}
		w.WriteHeader(503)
	}))
	defer main.Close()
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mirror.Add(1)
		io.WriteString(w, "data")
	}))
	defer other.Close()
	tr := &upgradeTransfer{}
	run := func(name, alt string) error {
		item := upgradeDownloadItem(mods, main.URL, name)
		item.remote.URL += "?key=private-value"
		item.remote.fallback = alt
		_, _, err := app.upgradeStageFile(context.Background(), main.Client(), &batch, filepath.Join(batch.Staging, name), item, tr, "", 0, "")
		return err
	}
	for _, name := range []string{"first", "second"} {
		if err := run(name, other.URL+"/"+name); err != nil {
			t.Fatal(err)
		}
	}
	if official.Load() != 1 || mirror.Load() != 2 {
		t.Fatal("bad node not deprioritized", official.Load(), mirror.Load())
	}
	if err := run("retry", ""); err != nil || retries.Load() != 2 {
		t.Fatal("no transient retry", err)
	}
	if err := run("secret", ""); err == nil || strings.Contains(err.Error(), "private-value") || !strings.Contains(err.Error(), "403") {
		t.Fatal(err)
	}
}

func TestUpgradeFTPDiagnostics(t *testing.T) {
	for code, text := range map[int]string{3: "地址", 6: "解析", 7: "连接失败", 28: "超时", 56: "中断", 67: "登录", 99: "curl 99"} {
		if err := upgradeFTPError(code); !strings.Contains(err.Error(), text) {
			t.Fatal(code, err)
		}
	}
	if !errors.Is(upgradeFTPError(78), os.ErrNotExist) {
		t.Fatal("missing file must be detectable")
	}
	if strings.Contains(downloadNode("ftp://name:secret@example.invalid/a?key=secret"), "secret") {
		t.Fatal("credentials exposed")
	}
}

func TestUpgradeFTPBrackets(t *testing.T) {
	if _, err := os.Stat(filepath.Join(os.Getenv("SystemRoot"), "System32", "curl.exe")); err != nil {
		t.Skip("Windows curl unavailable")
	}
	t.Setenv("NO_PROXY", "*")
	control, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer control.Close()
	data, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer data.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
	defer cancel()
	port := data.Addr().(*net.TCPAddr).Port
	requested := make(chan string, 1)
	go func() {
		c, e := control.Accept()
		if e != nil {
			return
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(5 * time.Second))
		io.WriteString(c, "220 Fixture\r\n")
		scan := bufio.NewScanner(c)
		for scan.Scan() {
			command, arg, _ := strings.Cut(scan.Text(), " ")
			switch command {
			case "USER":
				io.WriteString(c, "230 Logged in\r\n")
			case "PWD":
				io.WriteString(c, "257 \"/\"\r\n")
			case "EPSV":
				fmt.Fprintf(c, "229 Entering Extended Passive Mode (|||%d|)\r\n", port)
			case "PASV":
				fmt.Fprintf(c, "227 Entering Passive Mode (127,0,0,1,%d,%d)\r\n", port/256, port%256)
			case "SIZE":
				io.WriteString(c, "213 4\r\n")
			case "RETR":
				requested <- arg
				io.WriteString(c, "550 File unavailable\r\n")
			case "QUIT":
				io.WriteString(c, "221 Bye\r\n")
				return
			default:
				io.WriteString(c, "200 OK\r\n")
			}
		}
	}()
	u, err := url.Parse("ftp://" + control.Addr().String() + "/[Author][KK]Hair%20Fix.zipmod")
	if err != nil {
		t.Fatal(err)
	}
	in, err := upgradeFTP(ctx, u)
	if err != nil {
		t.Fatal(err)
	}
	defer in.Close()
	if _, err = io.ReadAll(in); !errors.Is(err, os.ErrNotExist) {
		t.Fatal(err)
	}
	select {
	case name := <-requested:
		if name != "[Author][KK]Hair Fix.zipmod" {
			t.Fatal(name)
		}
	default:
		t.Fatal("curl did not request the literal filename")
	}
}

func TestUpgradeCancelStopsRetry(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	batch, err := newUpgradeBatch(app.upgradeGame("kk"))
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		cancel()
		w.WriteHeader(http.StatusBadGateway)
	}))
	defer server.Close()
	item := upgradeDownloadItem(mods, server.URL, "stop")
	item.remote.fallback = server.URL + "/fallback"
	_, _, err = app.upgradeStageFile(ctx, server.Client(), &batch, filepath.Join(batch.Staging, item.Path), item, &upgradeTransfer{}, "", 0, "")
	if !errors.Is(err, context.Canceled) || calls.Load() != 1 {
		t.Fatal(err, calls.Load())
	}
}

func TestUpgradeNetworkReadTimeout(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		w.(http.Flusher).Flush()
		<-r.Context().Done()
	}))
	defer server.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	resp, err := upgradeHTTP(ctx, server.Client(), http.MethodGet, server.URL)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	in := upgradeNetworkStream{resp.Body, cancel, 50 * time.Millisecond}
	var transient transientDownload
	if _, err = in.Read(make([]byte, 1)); !errors.As(err, &transient) || ctx.Err() != context.Canceled {
		t.Fatal(err, ctx.Err())
	}
}
