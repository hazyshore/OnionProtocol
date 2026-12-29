package desktop

import (
	"bufio"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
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
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// A loopback-only explicit FTPS server. Never accept credentials before AUTH
// TLS and never serve a file until PROT P has been negotiated.
type upgradeFTPSFixture struct {
	address                string
	roots                  *x509.CertPool
	logins, rest, requests atomic.Int32
	rejected               atomic.Int32
	changed                bool
}

func newUpgradeFTPSFixture(t *testing.T, changed bool) *upgradeFTPSFixture {
	t.Helper()
	cert := httptest.NewTLSServer(nil)
	config := cert.TLS.Clone()
	cert.Close()
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	f := &upgradeFTPSFixture{address: listener.Addr().String(), roots: x509.NewCertPool(), changed: changed}
	f.roots.AddCert(cert.Certificate())
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		for {
			conn, err := listener.Accept()
			if err != nil {
				return
			}
			wg.Add(1)
			go func() {
				defer wg.Done()
				defer conn.Close()
				_ = conn.SetDeadline(time.Now().Add(10 * time.Second))
				io.WriteString(conn, "220 Ready\r\n")
				if line, _ := bufio.NewReader(conn).ReadString('\n'); line != "AUTH TLS\r\n" {
					t.Errorf("expected TLS before login")
					return
				}
				io.WriteString(conn, "234 Continue\r\n")
				control := tls.Server(conn, config)
				scan := bufio.NewScanner(control)
				var data net.Listener
				defer func() {
					if data != nil {
						data.Close()
					}
				}()
				protected := false
				offset := 0
				for scan.Scan() {
					cmd, arg, _ := strings.Cut(scan.Text(), " ")
					switch cmd {
					case "USER":
						io.WriteString(control, "331 Password\r\n")
					case "PASS":
						if arg != "fixture-secret" {
							f.rejected.Add(1)
							io.WriteString(control, "530 denied\r\n")
							return
						}
						f.logins.Add(1)
						io.WriteString(control, "230 OK\r\n")
					case "FEAT":
						io.WriteString(control, "211-Features\r\n MDTM\r\n211 End\r\n")
					case "PROT":
						protected = arg == "P"
						io.WriteString(control, "200 Protected\r\n")
					case "MDTM":
						if f.changed && f.requests.Load() > 0 {
							io.WriteString(control, "213 20260202020202\r\n")
						} else {
							io.WriteString(control, "213 20260101010101\r\n")
						}
					case "EPSV":
						var e error
						data, e = net.Listen("tcp4", "127.0.0.1:0")
						if e != nil {
							t.Error(e)
							return
						}
						fmt.Fprintf(control, "229 (|||%d|)\r\n", data.Addr().(*net.TCPAddr).Port)
					case "REST":
						if arg != "2" {
							t.Error("wrong offset", arg)
							return
						}
						f.rest.Add(1)
						offset = 2
						io.WriteString(control, "350 OK\r\n")
					case "RETR":
						if !protected || !strings.HasPrefix(arg, "mods/[KK] Hair") {
							t.Error("unexpected path or unprotected data channel")
							return
						}
						io.WriteString(control, "150 Data\r\n")
						data.(*net.TCPListener).SetDeadline(time.Now().Add(3 * time.Second))
						raw, e := data.Accept()
						data.Close()
						data = nil
						if e != nil {
							t.Error(e)
							return
						}
						raw.SetDeadline(time.Now().Add(3 * time.Second))
						stream := tls.Server(raw, config)
						first := f.requests.Add(1) == 1
						contents := "data"[offset:]
						if first {
							contents = "da"
							if changed {
								contents = "xx"
							}
						}
						offset = 0
						_, e = io.WriteString(stream, contents)
						stream.Close()
						if e != nil {
							t.Error(e)
							return
						}
						if first {
							io.WriteString(control, "426 interrupted\r\n")
							return
						}
						io.WriteString(control, "226 Complete\r\n")
					default:
						io.WriteString(control, "200 OK\r\n")
					}
				}
			}()
		}
	}()
	t.Cleanup(func() { listener.Close(); wg.Wait() })
	return f
}

func TestUpgradeFTPSResumeAndReuse(t *testing.T) {
	for _, changed := range []bool{false, true} {
		t.Run(fmt.Sprintf("changed=%v", changed), func(t *testing.T) {
			app, _, mods := upgradeFixture(t)
			server := newUpgradeFTPSFixture(t, changed)
			tr := &upgradeTransfer{}
			defer tr.closeFTP()
			tr.ftpSession(server.address).roots = server.roots
			ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
			defer cancel()
			batch, err := newUpgradeBatch(app.upgradeGame("kk"))
			if err != nil {
				t.Fatal(err)
			}
			run := func(name string) error {
				item := upgradeDownloadItem(mods, "ftp://fixture:fixture-secret@"+server.address+"/mods", name)
				item.remote.SHA = ""
				_, _, err := app.upgradeStageFile(ctx, http.DefaultClient, &batch, filepath.Join(batch.Staging, name), item, tr, "should-not-run", 0, "")
				return err
			}
			if err := run("[KK] Hair 0"); err != nil {
				t.Fatal(err)
			}
			done := make(chan error, 3)
			for _, name := range []string{"[KK] Hair 1", "[KK] Hair 2", "[KK] Hair 3"} {
				go func() { done <- run(name) }()
			}
			for range 3 {
				if err := <-done; err != nil {
					t.Error(err)
				}
			}
			for i := range 4 {
				upgradeAssertFile(t, filepath.Join(batch.Staging, fmt.Sprintf("[KK] Hair %d", i)), "data")
			}
			wantRest := int32(1)
			if changed {
				wantRest = 0
			}
			if server.logins.Load() != 2 || server.rest.Load() != wantRest || server.requests.Load() != 5 {
				t.Fatalf("logins=%d resumes=%d downloads=%d", server.logins.Load(), server.rest.Load(), server.requests.Load())
			}
		})
	}
}

func TestUpgradePublicFTPRequiresExactOfficialSource(t *testing.T) {
	const official = "ftp://fixture:public@eus2.betterrepack.com:2121/"
	ctx := upgradeKKManagerFTP([]string{official, "ftp://fixture:public@example.invalid:2121/"}).bind(context.Background())
	for _, tc := range []struct {
		raw     string
		allowed bool
	}{
		{official + "mods/one.zipmod", true},
		{"ftp://fixture:private@eus2.betterrepack.com:2121/mods/one.zipmod", false},
		{"ftp://fixture:public@eus2.betterrepack.com:21/", false},
		{"ftp://fixture:public@example.invalid:2121/", false},
		{"ftp://fixture:public@betterrepack.com:2121/", false},
		{"ftp://fixture:public@eus2.betterrepack.com.example.invalid:2121/", false},
	} {
		u, err := url.Parse(tc.raw)
		if err != nil || upgradeIsPublicFTP(ctx, u) != tc.allowed || upgradeIsPublicFTP(context.Background(), u) {
			t.Fatal("incorrect public FTP scope")
		}
	}
}

func TestUpgradeAuthTLSRejectedBeforeLogin(t *testing.T) {
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	done := make(chan struct{})
	go func() {
		defer close(done)
		conn, e := listener.Accept()
		if e != nil {
			return
		}
		defer conn.Close()
		conn.SetDeadline(time.Now().Add(3 * time.Second))
		io.WriteString(conn, "220 Ready\r\n")
		scan := bufio.NewScanner(conn)
		if !scan.Scan() || scan.Text() != "AUTH TLS" {
			t.Error("expected AUTH TLS")
			return
		}
		io.WriteString(conn, "530 Please login with USER and PASS.\r\n")
		for scan.Scan() {
			if scan.Text() != "QUIT" {
				t.Error("unexpected command after TLS refusal")
				return
			}
		}
	}()
	u, _ := url.Parse("ftp://fixture:private@" + listener.Addr().String() + "/file")
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	s := &upgradeFTPSession{ctx: ctx}
	err = s.connect(u)
	s.drop()
	<-done
	if err == nil || !strings.Contains(err.Error(), errUpgradeFTPAuthTLS.Error()) || strings.Contains(err.Error(), "private") {
		t.Fatal(err)
	}
}

func TestUpgradeFTPSRejectsUntrustedServerAndCancelsQueue(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	f := newUpgradeFTPSFixture(t, false)
	tr := &upgradeTransfer{}
	defer tr.closeFTP()
	u, _ := url.Parse("ftp://fixture:fixture-secret@" + f.address + "/mods/file")
	item := upgradeDownloadItem(mods, "", "file")
	_, _, err := app.upgradeFTPFile(context.Background(), u, item.Target, item, tr, 0, filepath.Dir(mods))
	if err == nil || !strings.Contains(err.Error(), "证书") || strings.Contains(err.Error(), "fixture-secret") || f.logins.Load() != 0 {
		t.Fatal(err)
	}
	s := tr.ftpSession(f.address)
	s.gate <- struct{}{}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, _, err = app.upgradeFTPFile(ctx, u, item.Target, item, tr, 0, filepath.Dir(mods))
	<-s.gate
	if !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

type upgradeSourceTransport func(*http.Request) (*http.Response, error)

func (f upgradeSourceTransport) RoundTrip(req *http.Request) (*http.Response, error) { return f(req) }

func TestUpgradeEncryptedOfficialFallback(t *testing.T) {
	app, _, _ := upgradeFixture(t)
	ctx := context.Background()
	offline := false
	client := &http.Client{Transport: upgradeSourceTransport(func(req *http.Request) (*http.Response, error) {
		if req.URL.String() != upgradeOfficialSources {
			t.Fatal("unexpected URL")
		}
		if offline {
			return nil, errors.New("offline")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("ftp://hfre:frperg@rknzcyr.invalid/"))}, nil
	})}
	values, warning, err := app.upgradeOfficialSources(ctx, client)
	if err != nil || warning != "" || len(values) != 1 || !strings.Contains(values[0], "user:secret") {
		t.Fatal("fixture source could not be stored", warning, err)
	}
	file := filepath.Join(app.repository.profile, "upgrade-official-sources.json")
	var sealed []byte
	if readJSON(file, &sealed) != nil || strings.Contains(string(sealed), "secret") {
		t.Fatal("sources were not protected")
	}
	offline = true
	cached, warning, err := app.upgradeOfficialSources(ctx, client)
	if err != nil || warning == "" || len(cached) != 1 || cached[0] != values[0] {
		t.Fatal("cache fallback failed", warning, err)
	}
	if err := os.WriteFile(file, []byte("invalid"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, _, err = app.upgradeOfficialSources(ctx, client); err == nil {
		t.Fatal("invalid cache accepted")
	}
}

func TestUpgradeOfflineNeverFallsBackToLegacyIndex(t *testing.T) {
	app, _, _ := upgradeFixture(t)
	app.repository.legacy["mod_update_mirror_index_url"] = json.RawMessage(`"https://obsolete.invalid/latest.json"`)
	app.upgrade.http = &http.Client{Transport: upgradeSourceTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() != upgradeOfficialSources {
			t.Errorf("unexpected source: %s", r.URL.Host)
		}
		return nil, errors.New("offline")
	})}
	if _, err := app.UpgradeCheck("kk", false); err == nil {
		t.Fatal("missing source was ignored")
	}
}

func TestUpgradeOfficialTree(t *testing.T) {
	base, _ := url.Parse("ftp://user:test@example.invalid/KK/")
	const listing = ".:\r\ndrwxr-xr-x 1 u g 0 Jan 01 2026 mods\r\n\r\n./mods:\r\n-rw-r--r-- 1 u g 4 Jan 01 2026 [A] Hair #1.zipmod\r\n"
	files, err := upgradeParseOfficialTree(context.Background(), base, []byte(listing))
	if err != nil || len(files) != 1 || files[0].Path != "mods/[A] Hair #1.zipmod" || files[0].Size != 4 || !strings.Contains(files[0].URL, "%231.zipmod") {
		t.Fatal("unexpected FTP tree", err)
	}
	for _, bad := range []string{strings.Split(listing, "./mods:")[0], strings.Replace(listing, "./mods:", "./../mods:", 1), strings.TrimSpace(listing), listing + "./unknown:\r\n"} {
		if _, err := upgradeParseOfficialTree(context.Background(), base, []byte(bad)); err == nil {
			t.Fatal("accepted incomplete directory tree")
		}
	}
}

func TestUpgradeAlternateSources(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if r.URL.Path != "/third/file" {
			http.NotFound(w, r)
			return
		}
		io.WriteString(w, "data")
	}))
	defer server.Close()
	item0 := upgradeDownloadItem(mods, server.URL+"/first", "file")
	file := item0.remote
	file.Path, file.Size = item0.Path, item0.RemoteSize
	var sources []upgradeManifest
	for _, prefix := range []string{"first", "second", "third", "third"} {
		f := file
		f.URL = server.URL + "/" + prefix + "/file"
		sources = append(sources, upgradeManifest{GUID: "demo", Name: "demo", Client: "mods", Files: []upgradeRemote{f}})
	}
	pack, _, err := upgradeReconcile(sources, false)
	if err != nil {
		t.Fatal(err)
	}
	primary, err := upgradeBuildTask(context.Background(), app.upgradeGame("kk"), pack, "test", nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	item := primary.Items[0]
	data, _ := json.Marshal(primary)
	if len(item.remote.alternatives) != 1 || strings.Contains(string(data), server.URL) {
		t.Fatal("wrong or exposed fallback list")
	}
	batch, err := newUpgradeBatch(app.upgradeGame("kk"))
	if err != nil {
		t.Fatal(err)
	}
	staged := filepath.Join(batch.Staging, "file")
	if _, _, err = app.upgradeStageFile(context.Background(), server.Client(), &batch, staged, item, &upgradeTransfer{}, "", 0, ""); err != nil || hits.Load() != 3 {
		t.Fatal(err, hits.Load())
	}
	upgradeAssertFile(t, staged, "data")
}

func TestUpgradeDeniedServerUsesOfficialAlternateOnce(t *testing.T) {
	app, _, _ := upgradeFixture(t)
	target := app.upgradeGame("kk")
	target.Mods = filepath.Join(target.Root, "mods")
	f := newUpgradeFTPSFixture(t, false)
	var manifests, listings atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/Updates.xml":
			manifests.Add(1)
			io.WriteString(w, `<Updates><UpdateInfo><GUID>Demo</GUID><Name>Mirror</Name><ClientPath>mods</ClientPath><ServerPath>files</ServerPath></UpdateInfo></Updates>`)
		case "/files/":
			listings.Add(1)
			io.WriteString(w, `<table><tr><td><a href="first">first</a></td><td class="indexcolsize">4</td></tr><tr><td><a href="second">second</a></td><td class="indexcolsize">4</td></tr></table>`)
		case "/files/first", "/files/second":
			io.WriteString(w, "data")
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	base := "ftp://fixture:rejected@" + f.address
	group := upgradeSelectedPack{id: "demo", items: []UpgradeItem{upgradeDownloadItem(target.Mods, base, "first"), upgradeDownloadItem(target.Mods, base, "second")}}
	tr := &upgradeTransfer{}
	defer tr.closeFTP()
	tr.ftpSession(f.address).roots = f.roots
	ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
	defer cancel()
	plan, err := app.upgradeCheck(ctx, target, upgradePreferences{Node: "official", Sources: []string{server.URL + "/Updates.xml"}}, false)
	if err != nil || len(plan.Tasks) != 1 {
		t.Fatal("alternate XML", err)
	}
	for i := range group.items {
		for _, alt := range plan.Tasks[0].Items {
			if alt.Path == group.items[i].Path {
				group.items[i].remote.addAddress(alt.remote.URL)
			}
		}
	}
	batch, err := newUpgradeBatch(target)
	if err != nil {
		t.Fatal(err)
	}
	if err = app.upgradeRunPack(ctx, server.Client(), &batch, group, tr, 0, 1, upgradePreferences{DirectWorkers: 2}); err != nil {
		t.Fatal(err, batch.Errors)
	}
	for _, it := range group.items {
		upgradeAssertFile(t, it.Target, "data")
	}
	if f.rejected.Load() != 1 || manifests.Load() != 1 || listings.Load() != 1 {
		t.Fatal("repeated discovery or login", f.rejected.Load(), manifests.Load(), listings.Load())
	}
}
