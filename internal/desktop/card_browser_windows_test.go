package desktop

import (
	"bytes"
	"context"
	"encoding/json"
	"net"
	"net/http/httptest"
	"net/rpc"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCardWindowSharedCatalog(t *testing.T) {
	app, root, target, key := newBrowserTransferTestApp(t)
	app.ready = make(chan struct{})
	close(app.ready)
	indexTestWriter(t, root)("test.png", "KoiKatuCharaSun")
	app.library.refresh()
	waitForScan(t, app.library)
	before := app.library.status()
	catalog := app.library.current
	peer := &browserPeer{owner: app, pid: 100, initial: "{}", ready: make(chan struct{}), done: make(chan struct{})}
	server := rpc.NewServer()
	if err := server.RegisterName("Browser", peer); err != nil {
		t.Fatal(err)
	}
	a, b := net.Pipe()
	go server.ServeConn(a)
	window := CardWindow{client: rpc.NewClient(b)}
	defer window.client.Close()
	if raw, err := window.Initial(); raw != "{}" || err != nil {
		t.Fatalf("initial: %q %v", raw, err)
	}
	if err := window.Ready(); err != nil {
		t.Fatal(err)
	}
	call := func(method string, out any, args ...any) {
		t.Helper()
		payload, err := json.Marshal(args)
		if err != nil {
			t.Fatal(err)
		}
		value, err := window.Call(method, string(payload))
		if err != nil {
			t.Fatal(method, err)
		}
		if out != nil {
			if err := json.Unmarshal(value, out); err != nil {
				t.Fatal(err)
			}
		}
	}
	var list BrowsePage
	call("CardBrowserList", &list, "", "all", "name", "", false)
	if len(list.Cards) != 1 || list.Revision != before.Revision || app.library.current != catalog || app.library.status().Running {
		t.Fatal("a child must read the live catalog without a second scan")
	}
	id := list.Cards[0].ID
	var nodes []CardNetworkNode
	call("CardBrowserNetwork", &nodes, []string{id})
	if len(nodes) != 1 || nodes[0].ID != id || nodes[0].Mods == nil {
		t.Fatalf("network relay: %+v", nodes)
	}
	var img BrowserWindowMedia
	if err := window.client.Call("Browser.Media", "/media/tile/"+id, &img); err != nil || img.Code != 200 || !bytes.HasPrefix(img.Data, []byte("\x89PNG")) {
		t.Fatalf("image relay: %v %d", err, img.Code)
	}
	if err := window.client.Call("Browser.Media", "/model/data", &img); err == nil {
		t.Fatal("unrelated route exposed")
	}
	if _, err := window.Call("SettingsRead", "[]"); err == nil {
		t.Fatal("unexpected API access")
	}
	if _, err := window.Call("CardBrowserList", "[]"); err == nil {
		t.Fatal("invalid arguments accepted")
	}
	call("SetCardBrowserTag", nil, []string{id}, "收藏", true)
	if app.library.status().Revision == before.Revision || app.CardBrowserList("", "tag:收藏", "name", "", true).Total != 1 {
		t.Fatal("favorite changed only in one window")
	}
	var plan CardBrowserOperationView
	source := filepath.Join(root, "test.png")
	var targets []string
	call("CardBrowserTagTargets", &targets, []string{source, source})
	if len(targets) != 1 || targets[0] != id {
		t.Fatal("cross-window tag targets did not resolve")
	}
	if ids, err := app.CardBrowserTagTargets([]string{source, filepath.Join(target, "unindexed.png")}); err == nil || len(ids) != 0 {
		t.Fatal("unindexed drop resolved partially")
	}
	call("PreviewCardBrowserDrop", &plan, []string{source}, key, false)
	if len(plan.Items) != 1 || plan.Items[0].Skip != "" || plan.Action != "copy" {
		t.Fatalf("bad transfer: %+v", plan)
	}
	if _, err := os.Stat(filepath.Join(target, "test.png")); !os.IsNotExist(err) {
		t.Fatal("drop changed files before confirmation")
	}
	var result CardBrowserOperationResult
	call("ExecuteCardBrowserOperation", &result, plan.ID)
	waitForScan(t, app.library)
	if result.Count != 1 || app.CardBrowserList("", "all", "name", key, false).Total != 1 {
		t.Fatal("main view did not see copied card")
	}
}

func TestCardWindowFocusIsolation(t *testing.T) {
	a, cancelA := context.WithCancel(t.Context())
	b, cancelB := context.WithCancel(t.Context())
	defer cancelA()
	defer cancelB()
	l := &library{focusWindows: map[int]*browserFocusJob{0: {1, cancelA}, 92: {1, cancelB}}}
	l.cancelBrowserFocus(92, 1)
	if a.Err() != nil || b.Err() == nil || len(l.focusWindows) != 1 {
		t.Fatal("closing one preview canceled another window")
	}
}

func TestCardWindowMinimalScripts(t *testing.T) {
	html := browserWindowHTML()
	for _, name := range []string{"app.js", "bridge.js", "shortcuts.js", "card-tabs.js", "card-tags.js", "card-interaction.js", "card-focus.js", "card-network.js", "card-ratings.js", "mod-comparison.js", "card-mod-comparison.js", "card-mod-import.js", "card-intake.js"} {
		if !strings.Contains(html, "src=\""+name+"\"") {
			t.Fatal("missing", name)
		}
	}
	for _, name := range []string{"model.js", "launcher.js", "archive.js", "share.js", "settings-native.js"} {
		if strings.Contains(html, "src=\""+name+"\"") {
			t.Fatal("unnecessary module", name)
		}
	}
}

func TestCardWindowModComparison(t *testing.T) {
	r, game, _, _ := modFixture(t)
	app := &App{repository: r}
	writeFixtureMod(t, filepath.Join(game, "test.zipmod"), "<manifest><guid>com.test.window</guid></manifest>", map[string][]byte{"abdata/test.unity3d": []byte("data")})
	files := []ModDuplicateFile{{Source: "kk_mods", Path: filepath.Join(game, "test.zipmod")}}
	main, err := app.ModRepositoryFingerprints(files)
	if err != nil || len(main[0].Bundles) != 1 {
		t.Fatalf("main: %+v %v", main, err)
	}
	defer app.ModRepositoryFinishDeepComparison()
	peer := &browserPeer{owner: app}
	defer peer.setDeepSession(nil)
	server := rpc.NewServer()
	if err := server.RegisterName("Browser", peer); err != nil {
		t.Fatal(err)
	}
	a, b := net.Pipe()
	go server.ServeConn(a)
	window := CardWindow{client: rpc.NewClient(b)}
	defer window.client.Close()
	raw, err := window.Call("ModRepositoryFingerprints", rawModJSON([]any{files}))
	var child []ModFingerprint
	if err != nil || json.Unmarshal(raw, &child) != nil || len(child) != 1 || len(child[0].Bundles) != 1 {
		t.Fatalf("child: %s %v", raw, err)
	}
	part := httptest.NewRecorder()
	window.media(part, httptest.NewRequest("GET", child[0].Bundles[0].URL+"?chunk=0", nil))
	if part.Code != 200 || part.Body.String() != "data" {
		t.Fatalf("missing child bundle: %d %s", part.Code, part.Body.String())
	}
	if _, err := window.Call("ModRepositoryFinishDeepComparison", "[]"); err != nil || peer.deep.Load() != nil {
		t.Fatalf("child cleanup: %v", err)
	}
	part = httptest.NewRecorder()
	r.deepBundle(part, httptest.NewRequest("GET", main[0].Bundles[0].URL+"?chunk=0", nil))
	if part.Code != 200 || part.Body.String() != "data" {
		t.Fatal("child closed the main comparison")
	}
}
