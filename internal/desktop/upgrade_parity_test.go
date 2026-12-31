package desktop

import (
	"bytes"
	"context"
	"crypto/sha1"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func upgradeBencodeFixture(value any) string {
	switch item := value.(type) {
	case string:
		return fmt.Sprintf("%d:%s", len(item), item)
	case int:
		return fmt.Sprintf("i%de", item)
	case []any:
		var text strings.Builder
		text.WriteByte('l')
		for _, field := range item {
			text.WriteString(upgradeBencodeFixture(field))
		}
		text.WriteByte('e')
		return text.String()
	case map[string]any:
		var keys []string
		for key := range item {
			keys = append(keys, key)
		}
		slices.Sort(keys)
		var text strings.Builder
		text.WriteByte('d')
		for _, key := range keys {
			text.WriteString(upgradeBencodeFixture(key))
			text.WriteString(upgradeBencodeFixture(item[key]))
		}
		text.WriteByte('e')
		return text.String()
	}
	panic("unsupported test value")
}

func upgradeTorrentFixture(files map[string]string) []byte {
	var names []string
	for name := range files {
		names = append(names, name)
	}
	slices.Sort(names)
	var body strings.Builder
	var entries []any
	for _, name := range names {
		body.WriteString(files[name])
		change := strings.Split(name, "/")
		parts := make([]any, len(change))
		for i, part := range change {
			parts[i] = part
		}
		entries = append(entries, map[string]any{"path": parts, "length": len(files[name])})
	}
	piece := sha1.Sum([]byte(body.String()))
	return []byte(upgradeBencodeFixture(map[string]any{
		"announce": "http://127.0.0.1:1/announce", "info": map[string]any{
			"name": "Fixture", "files": entries, "piece length": 16384, "pieces": string(piece[:]),
		},
	}))
}

func TestUpgradeV2TorrentMapping(t *testing.T) {
	raw := upgradeTorrentFixture(map[string]string{"mods/test.zipmod": "A", "mods/子目录/only.dat": "B"})
	files, err := upgradeParseTorrent(raw, "Fixture/mods")
	if err != nil || len(files) != 2 || files["子目录/only.dat"].DiskPath != "Fixture/mods/子目录/only.dat" || files["test.zipmod"].HostPath != "mods/test.zipmod" {
		t.Fatalf("torrent metadata = %+v %v", files, err)
	}
	if _, err = upgradeParseTorrent(upgradeTorrentFixture(map[string]string{"../escape.txt": "X"}), ""); err == nil {
		t.Fatal("torrent path escaped its root")
	}
	if _, err = upgradeParseTorrent(upgradeTorrentFixture(map[string]string{"COM1.txt": "X"}), ""); err == nil {
		t.Fatal("Windows device path was accepted")
	}
}

func TestUpgradeMonoTorrentHostSelection(t *testing.T) {
	binary := os.Getenv("ONION_TEST_MONOTORRENT")
	if binary == "" {
		t.Skip("provide a real MonoTorrent host for the loopback test")
	}
	a, _, _ := upgradeFixture(t)
	a.repository.legacy["monotorrent_path"] = []byte(rawModJSON(binary))
	target := a.upgradeGame("kk")
	batch, err := newUpgradeBatch(target)
	if err != nil {
		t.Fatal(err)
	}
	contents := map[string]string{"files/selected.dat": "selected", "files/other.dat": "other"}
	raw := upgradeTorrentFixture(contents)
	files, err := upgradeParseTorrent(raw, "files")
	if err != nil {
		t.Fatal(err)
	}
	pack := upgradeSelectedPack{id: "local.torrent", name: "Local torrent", torrent: &upgradeTorrentSpec{Descriptor: raw, Files: files},
		items: []UpgradeItem{{ID: "pick", Path: "selected.dat", Action: "new", RemoteSize: int64(len(contents["files/selected.dat"]))}}}
	sum := sha256.Sum256([]byte(pack.id))
	destination := filepath.Join(batch.Staging, fmt.Sprintf("torrent-%x", sum[:8]))
	for name, text := range contents {
		upgradeText(t, filepath.Join(destination, "Fixture", filepath.FromSlash(name)), text)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 18*time.Second)
	defer cancel()
	data, err := a.upgradeTorrentPack(ctx, a.upgradeClient(), &batch, pack, &upgradeTransfer{}, upgradePreferences{P2P: true, Seed: true})
	defer a.stopUpgradeSeeds()
	if err != nil || data["pick"] == "" || len(data) != 1 {
		t.Fatalf("host selection = %+v %v", data, err)
	}
	upgradeAssertFile(t, data["pick"], "selected")
	if !a.activeUpgradeSeed(filepath.Dir(batch.Manifest)) {
		t.Fatal("seed was not retained after transfer")
	}
	a.stopUpgradeSeedsUnder(filepath.Dir(batch.Manifest))
	if a.activeUpgradeSeed(filepath.Dir(batch.Manifest)) {
		t.Fatal("batch seed was not stopped")
	}
}

func TestUpgradeAria2ResumableCache(t *testing.T) {
	binary := os.Getenv("ONION_TEST_ARIA2")
	if binary == "" {
		t.Skip("provide a real aria2c executable for the loopback test")
	}
	a, root, _ := upgradeFixture(t)
	data := bytes.Repeat([]byte("aria fixture "), 512*1024)
	var calls, rangeCalls atomic.Int64
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.Header.Get("Range") != "" {
			rangeCalls.Add(1)
		}
		http.ServeContent(w, r, "transfer.bin", time.Time{}, bytes.NewReader(data))
	}))
	defer server.Close()
	item := UpgradeItem{Path: "transfer.bin", RemoteSize: int64(len(data)), remote: upgradeRemote{URL: server.URL + "/file", SHA: fmt.Sprintf("%x", sha256.Sum256(data))}}
	cache, err := upgradeDownloadCache(upgradeLongPath(root), item.remote.URL, item.Path, item.RemoteSize)
	if err != nil {
		t.Fatal(err)
	}
	upgradeText(t, cache, string(data[:2<<20+16384]))
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	downloaded, err := a.upgradeAriaCache(ctx, upgradeLongPath(root), binary, item.remote.URL, item, &upgradeTransfer{}, 0)
	if err != nil || !sameModPath(downloaded, cache) {
		t.Fatalf("aria2 result = %s %v", downloaded, err)
	}
	if raw, err := os.ReadFile(cache); err != nil || !bytes.Equal(raw, data) {
		t.Fatalf("aria2 cache bytes: %d %v", len(raw), err)
	}
	before := calls.Load()
	if _, err = a.upgradeAriaCache(ctx, upgradeLongPath(root), binary, item.remote.URL, item, &upgradeTransfer{}, 0); err != nil || calls.Load() != before {
		t.Fatalf("complete download was not reused: %d requests, %v", calls.Load(), err)
	}
	if rangeCalls.Load() == 0 {
		t.Fatal("partial file was not resumed with a range request")
	}
}

func TestUpgradeSB3UComparisonAndStaging(t *testing.T) {
	a, root, _ := upgradeFixture(t)
	file := filepath.Join(root, "sample.unity3d")
	upgradeText(t, file, "content")
	const sb3u = uint32(951002)
	a.upgrade.sb3uTest = func(ctx context.Context, file string) uint32 {
		if raw, err := os.ReadFile(file); err == nil && string(raw) == "content" {
			return sb3u
		}
		return 12
	}
	ctx := context.Background()
	local, err := upgradeFileState(ctx, file, false)
	if err != nil {
		t.Fatal(err)
	}
	remote := upgradeRemote{Size: 999, SB3U: sb3u, contentCRC: 31}
	if same, method, err := upgradeCompare(ctx, local, file, remote, "contents", a.upgradeContentHash); err != nil || !same || method != "SB3U" {
		t.Fatalf("SB3U comparison: %v %s %v", same, method, err)
	}
	item := UpgradeItem{Path: "sample.unity3d", RemoteSize: 7, remote: upgradeRemote{SB3U: sb3u}}
	dest := filepath.Join(root, "bad.unity3d")
	_, _, err = a.upgradeCopyVerified(ctx, dest, item, &upgradeTransfer{}, func() (io.ReadCloser, error) { return io.NopCloser(strings.NewReader("invalid")), nil })
	if err == nil || !strings.Contains(err.Error(), "SB3U") {
		t.Fatalf("SB3U mismatch was accepted: %v", err)
	}
	if _, err = os.Stat(dest); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("invalid stage became visible")
	}
}

func TestUpgradeMegaV2SourcesAndListing(t *testing.T) {
	account, err := upgradeSourceURL("mega://Alice%40example.test/releases")
	if err != nil || account.Host != "Alice@example.test" || upgradeSourceDisplay("mega://Alice@example.test/releases") != "mega://Alice%40example.test/releases" {
		t.Fatalf("legacy MEGA source = %+v %v", account, err)
	}
	if upgradeMegaCredentialTarget("ALICE@example.test") != upgradeMegaCredentialTarget("alice@example.test") {
		t.Fatal("credential key is case sensitive")
	}
	public, err := upgradeSourceURL("https://mega.nz/folder/abc#PublicKey")
	if err != nil || !upgradeMegaPublic(public) || public.Fragment != "PublicKey" {
		t.Fatal("MEGA folder link lost its fragment")
	}
	raw := []byte("---- 1 123 2020-01-02T12:30:22 /releases/pack/file.zipmod\n/releases/pack/sub/other.zipmod\n/releases/pack2/ignored.zipmod\n")
	files := upgradeParseMegaFiles(raw, account, "/releases/pack", false)
	if len(files) != 1 || files[0].Size != 123 || files[0].Path != "file.zipmod" || files[0].Modified <= 0 {
		t.Fatalf("MEGA listing = %+v", files)
	}
}

func TestUpgradeSevenZipCustomSource(t *testing.T) {
	a, _, mods := upgradeFixture(t)
	binary := a.upgradeHelper("7zip")
	if binary == "" {
		t.Skip("7-Zip runtime is optional")
	}
	input := t.TempDir()
	body := `<Updates><UpdateInfo Recursive="true"><GUID>seven.pack</GUID><Name>Seven Pack</Name><ClientPath>mods/Seven</ClientPath><ServerPath>files</ServerPath><InstallByDefault>always</InstallByDefault></UpdateInfo></Updates>`
	upgradeText(t, filepath.Join(input, "Updates.xml"), body)
	upgradeText(t, filepath.Join(input, "files", "资料.txt"), "from 7z")
	archive := filepath.Join(t.TempDir(), "source.7z")
	cmd := upgradeHiddenCommand(context.Background(), binary, "a", "-t7z", "-y", "--", archive, "Updates.xml", "files")
	cmd.Dir = input
	if err := cmd.Run(); err != nil {
		t.Fatal(err)
	}
	if err := a.UpgradeSaveOptions("official", []string{upgradeFileURL(archive)}); err != nil {
		t.Fatal(err)
	}
	plan, err := a.UpgradeCheck("kk", true)
	if err != nil || len(plan.Tasks) != 1 || len(plan.Tasks[0].Items) != 1 {
		t.Fatalf("7z plan=%+v %v", plan, err)
	}
	item := plan.Tasks[0].Items[0]
	batch, err := a.UpgradeApply(plan.ID, []string{item.ID}, false)
	if err != nil || batch.Status != "completed" {
		t.Fatalf("7z apply=%+v %v", batch, err)
	}
	upgradeAssertFile(t, filepath.Join(mods, "Seven", "资料.txt"), "from 7z")
}

func TestUpgradeRetriesOnlyIncompletePacks(t *testing.T) {
	a, _, _ := upgradeFixture(t)
	target := a.upgradeGame("kk")
	done := UpgradeItem{ID: "a", Path: "a.zipmod", Safe: true, Action: "new"}
	pending := UpgradeItem{ID: "b", Path: "b.zipmod", Safe: true, Action: "new"}
	plan := &UpgradePlan{ID: "original", Root: target.Root, Game: "kk", Tasks: []UpgradeTask{
		{ID: "done", Items: []UpgradeItem{done}}, {ID: "pending", Items: []UpgradeItem{pending}},
	}}
	a.rememberUpgradeRetry(plan, []upgradeSelectedPack{{id: "done", items: []UpgradeItem{done}}, {id: "pending", items: []UpgradeItem{pending}}},
		UpgradeBatch{Status: "partial", Items: []UpgradeBatchItem{{selectionID: done.ID, GUID: "done", Status: "applied", Journal: "committed"}, {selectionID: pending.ID, GUID: "pending", Status: "failed", Journal: "rolled_back"}}})
	retry, err := a.UpgradeRetryPlan("kk")
	if err != nil || retry.ID == "original" || len(retry.Tasks) != 1 || retry.Tasks[0].Items[0].ID != "b" || !retry.Tasks[0].Items[0].Selected {
		t.Fatalf("retry plan=%+v %v", retry, err)
	}
}

func TestUpgradeMegaShellAdapter(t *testing.T) {
	binary := os.Getenv("ONION_TEST_MEGA_SHELL")
	if binary == "" {
		t.Skip("provide the isolated MEGAcmd protocol fixture")
	}
	a, _, mods := upgradeFixture(t)
	a.repository.legacy["megacmd_path"] = []byte(rawModJSON(binary))
	source := "https://mega.nz/folder/fixture#PublicKey"
	if err := a.UpgradeSaveOptions("official", []string{source}); err != nil {
		t.Fatal(err)
	}
	plan, err := a.UpgradeCheck("kk", true)
	if err != nil || len(plan.Tasks) != 1 || len(plan.Tasks[0].Items) != 1 {
		t.Fatalf("MEGA plan=%+v %v", plan, err)
	}
	batch, err := a.UpgradeApply(plan.ID, []string{plan.Tasks[0].Items[0].ID}, false)
	if err != nil || batch.Status != "completed" {
		t.Fatalf("MEGA apply=%+v %v", batch, err)
	}
	upgradeAssertFile(t, filepath.Join(mods, "Mega", "file.dat"), "mega fixture")
}
