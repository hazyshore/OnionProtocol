package desktop

import (
	"archive/zip"
	"bufio"
	"bytes"
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func upgradeFixtureZip(t *testing.T) []byte {
	t.Helper()
	var buf bytes.Buffer
	z := zip.NewWriter(&buf)
	for _, entry := range []struct{ name, body string }{{"manifest.xml", "<manifest><guid>fixture.valid</guid></manifest>"}, {"data.dat", "valid data"}} {
		w, e := z.CreateHeader(&zip.FileHeader{Name: entry.name, Method: zip.Store})
		if e != nil {
			t.Fatal(e)
		}
		if _, e = io.WriteString(w, entry.body); e != nil {
			t.Fatal(e)
		}
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func TestUpgradeZipModIntegrityAndFallback(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	good := upgradeFixtureZip(t)
	damaged := bytes.Replace(good, []byte("valid data"), []byte("other data"), 1)
	badManifest := filepath.Join(t.TempDir(), "bad.zipmod")
	writeFixtureMod(t, badManifest, "<manifest><name>Empty</name></manifest>", map[string][]byte{})
	missing, e := os.ReadFile(badManifest)
	if e != nil {
		t.Fatal(e)
	}
	for _, body := range [][]byte{[]byte("fake"), damaged, missing} {
		file := filepath.Join(t.TempDir(), "staged")
		_, _, err := app.upgradeCopyVerified(context.Background(), file, UpgradeItem{Path: "X.ZIPMOD.disabled", RemoteSize: int64(len(body))}, &upgradeTransfer{}, func() (io.ReadCloser, error) { return io.NopCloser(bytes.NewReader(body)), nil })
		if err == nil || completionFileExists(file) {
			t.Fatal("invalid zipmod accepted")
		}
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/damaged" {
			w.Write(damaged)
			return
		}
		w.Write(good)
	}))
	defer server.Close()
	b, e := newUpgradeBatch(app.upgradeGame("kk"))
	if e != nil {
		t.Fatal(e)
	}
	it := upgradeDownloadItem(mods, server.URL, "hair.zipmod")
	it.RemoteSize = int64(len(good))
	it.remote = upgradeRemote{URL: server.URL + "/damaged", fallback: server.URL + "/good"}
	dest := filepath.Join(b.Staging, it.Path)
	if _, _, e = app.upgradeStageFile(context.Background(), server.Client(), &b, dest, it, &upgradeTransfer{}, "", 0, ""); e != nil {
		t.Fatal(e)
	}
	upgradeAssertFile(t, dest, string(good))
}

func TestUpgradeReconcileConflictingInventories(t *testing.T) {
	app, _, mods := upgradeFixture(t)
	first := upgradeManifest{GUID: "test", Name: "test", Client: "mods", Extra: true, Default: "always", Files: []upgradeRemote{
		{Path: "old", Size: 3, Modified: 1, URL: "a"}, {Path: "ambiguous", Size: 5, CRC: 4, URL: "b"}, {Path: "shared", Size: 4, URL: "c"},
	}}
	second := first
	second.Files = []upgradeRemote{{Path: "old", Size: 4, Modified: 2, URL: "new"}, {Path: "ambiguous", Size: 5, CRC: 5, URL: "bad"}, {Path: "shared", Size: 4, URL: "alternate"}, {Path: "other", Size: 4, URL: "d"}}
	for _, sources := range [][]upgradeManifest{{first, second}, {second, first}} {
		result, w, err := upgradeReconcile(sources, false)
		if err != nil || len(w) == 0 {
			t.Fatal(err, w)
		}
		byName := map[string]upgradeRemote{}
		for _, file := range result.Files {
			byName[file.Path] = file
		}
		if len(byName) != 4 || byName["old"].URL != "new" || !byName["ambiguous"].disputed || len(byName["shared"].addresses()) != 2 {
			t.Fatal(byName)
		}
	}
	upgradeText(t, filepath.Join(mods, "other"), "data")
	pack, _, _ := upgradeReconcile([]upgradeManifest{first, second}, false)
	task, err := upgradeBuildTask(context.Background(), app.upgradeGame("kk"), pack, "test", nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, item := range task.Items {
		if item.Path == "other" || item.Path == "ambiguous" && (item.Safe || item.Selected) {
			t.Fatal("unsafe conflict", item)
		}
	}
}

func TestUpgradeDiskPreflight(t *testing.T) {
	n, unknown := upgradeSpaceEstimate([]upgradeSelectedPack{{items: []UpgradeItem{
		{Action: "new", RemoteSize: 100}, {Action: "update", RemoteSize: 150, LocalSize: 99}, {Action: "extra", LocalSize: 500}, {Action: "new", RemoteSize: -1},
	}}}, upgradePreferences{}, false)
	if n < 849 || unknown != 1 || upgradeRequireSpace(n-1, n) == nil || upgradeRequireSpace(n, n) != nil {
		t.Fatal(n, unknown)
	}
}

func TestUpgradeResumePersistedFTPBytes(t *testing.T) {
	if root := os.Getenv("ONION_TEST_PREFIX_CHILD_ROOT"); root != "" {
		it := upgradeDownloadItem(filepath.Join(root, "mods"), os.Getenv("ONION_TEST_PREFIX_CHILD_BASE"), "[KK] Hair")
		p, e := upgradeOpenPartial(context.Background(), root, it, it.remote.URL, time.Time{})
		if e != nil {
			t.Fatal(e)
		}
		if _, e = p.Write([]byte("da")); e != nil {
			t.Fatal(e)
		}
		p.finish(true)
		return
	}
	for _, corrupt := range []bool{false, true} {
		a, _, _ := upgradeFixture(t)
		target := a.upgradeGame("kk")
		server := newUpgradeFTPSFixture(t, false)
		server.requests.Store(1)
		it := upgradeDownloadItem(filepath.Join(target.Root, "mods"), "ftp://fixture:fixture-secret@"+server.address+"/mods", "[KK] Hair")
		ctx, cancel := context.WithTimeout(context.Background(), 7*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestUpgradeResumePersistedFTPBytes$")
		cmd.Env = append(os.Environ(), "ONION_TEST_PREFIX_CHILD_ROOT="+target.Root, "ONION_TEST_PREFIX_CHILD_BASE=ftp://fixture:fixture-secret@"+server.address+"/mods")
		if output, err := cmd.CombinedOutput(); err != nil {
			t.Fatal(err, string(output))
		}
		key := upgradePartialName(it, it.remote.URL)
		partial := filepath.Join(target.Root, upgradeHistoryDir, ".downloads", key[:2], key+".ftppart")
		if got := upgradeResumeCandidate(target.Root, it, []string{"ftp://example.invalid/file", it.remote.URL}); got != 1 {
			t.Fatal("lost prefix from earlier process", got)
		}
		if corrupt {
			upgradeText(t, partial, "xx")
		}
		tr := &upgradeTransfer{}
		defer tr.closeFTP()
		tr.ftpSession(server.address).roots = server.roots
		batch, e := newUpgradeBatch(target)
		if e != nil {
			t.Fatal(e)
		}
		dest := filepath.Join(batch.Staging, it.Path)
		if _, _, e = a.upgradeStageFile(ctx, http.DefaultClient, &batch, dest, it, tr, "", 0, ""); e != nil {
			t.Fatal(e)
		}
		upgradeAssertFile(t, dest, "data")
		if (server.rest.Load() == 1) == corrupt || completionFileExists(partial) {
			t.Fatal("wrong prefix reuse", server.rest.Load())
		}
	}
}

func TestUpgradeOfficialGUIDCollision(t *testing.T) {
	packs := []upgradeManifest{
		{GUID: "base", Name: "Base", Client: "mods/base", Server: "KK/base"},
		{GUID: "base", Name: "Exclusive", Client: "mods/extra", Server: "KK/extra"},
		{GUID: "special", Name: "Exclusive", Client: "mods/extra", Server: "KK/extra"},
	}
	upgradeResolveOfficialGUIDs(packs)
	if packs[0].GUID != "base" || packs[1].GUID != "special" || packs[2].GUID != "special" {
		t.Fatal("incorrect alias", packs)
	}
}

func TestUpgradeFTPDirectoryFallback(t *testing.T) {
	t.Setenv("NO_PROXY", "*")
	a, _, _ := upgradeFixture(t)
	ln, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	var recursive, direct atomic.Int32
	done := make(chan struct{})
	go func() {
		defer close(done)
		for {
			conn, err := ln.Accept()
			if err != nil {
				return
			}
			func() {
				defer conn.Close()
				conn.SetDeadline(time.Now().Add(4 * time.Second))
				io.WriteString(conn, "220 Fixture\r\n")
				var passive net.Listener
				cwd := ""
				scan := bufio.NewScanner(conn)
				for scan.Scan() {
					command, arg, _ := strings.Cut(scan.Text(), " ")
					switch command {
					case "USER":
						io.WriteString(conn, "230 OK\r\n")
					case "PWD":
						io.WriteString(conn, "257 \"/\"\r\n")
					case "CWD":
						cwd = arg
						io.WriteString(conn, "250 OK\r\n")
					case "EPSV":
						passive, err = net.Listen("tcp4", "127.0.0.1:0")
						if err != nil {
							t.Error(err)
							return
						}
						defer passive.Close()
						fmt.Fprintf(conn, "229 (|||%d|)\r\n", passive.Addr().(*net.TCPAddr).Port)
					case "LIST":
						if arg == "-R" {
							recursive.Add(1)
							io.WriteString(conn, "500 unsupported\r\n")
							continue
						}
						if passive == nil {
							t.Error("no passive connection")
							return
						}
						direct.Add(1)
						io.WriteString(conn, "150 Listing\r\n")
						passive.(*net.TCPListener).SetDeadline(time.Now().Add(2 * time.Second))
						data, err := passive.Accept()
						if err != nil {
							t.Error(err)
							return
						}
						if cwd == "more" {
							io.WriteString(data, "-rw-r--r-- 1 u g 4 Jan 01 2026 item.zipmod\r\n")
						} else {
							io.WriteString(data, "drwxr-xr-x 1 u g 0 Jan 01 2026 more\r\n")
						}
						data.Close()
						io.WriteString(conn, "226 OK\r\n")
					case "QUIT":
						io.WriteString(conn, "221 Bye\r\n")
						return
					default:
						io.WriteString(conn, "200 OK\r\n")
					}
				}
			}()
		}
	}()
	defer func() { ln.Close(); <-done }()
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	u, _ := url.Parse("ftp://" + ln.Addr().String() + "/")
	packs := []upgradeManifest{{Name: "Demo", GUID: "demo", From: u.String(), Server: "KK/files", Recursive: true, Extra: true}}
	warnings := a.upgradeListOfficialPacks(ctx, http.DefaultClient, a.upgradeGame("kk"), u, packs, true)
	p := packs[0]
	if recursive.Load() != 1 || direct.Load() != 2 || p.listErr != nil || p.Extra || len(p.Files) != 1 || p.Files[0].Path != "more/item.zipmod" {
		t.Fatal(recursive.Load(), direct.Load(), warnings, p.listErr, p.Files)
	}
}

func TestUpgradeParallelNodeReservations(t *testing.T) {
	tr := &upgradeTransfer{}
	peers := []string{"ftp://a.invalid/x", "ftp://b.invalid/x", "ftp://c.invalid/x"}
	seen := map[string]bool{}
	for range 3 {
		node := tr.reserveNode(append([]string{}, peers...))
		seen[node] = true
	}
	if len(seen) != 3 {
		t.Fatal("idle sources unused", seen)
	}
	for node := range seen {
		tr.recordNode("task", node, nil)
	}
	if !strings.Contains(tr.reserveNode(peers), "a.invalid") {
		t.Fatal(peers)
	}
}
