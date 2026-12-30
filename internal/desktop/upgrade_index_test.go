package desktop

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func indexedUpgradeZip(t *testing.T, file, guid, version string) []byte {
	t.Helper()
	writeFixtureMod(t, file, fmt.Sprintf("<manifest><guid>%s</guid><version>%s</version><author>Example</author></manifest>", guid, version), map[string][]byte{"data": []byte(guid + "-" + version)})
	raw, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

const linkXML = `<Updates><UpdateInfo Recursive="true" RemoveExtraClientFiles="true"><GUID>pack</GUID><Name>Sideloader Modpack</Name><ClientPath>mods/Pack</ClientPath><ServerPath>files</ServerPath><InstallByDefault>always</InstallByDefault></UpdateInfo></Updates>`

func TestUpgradeGlobalIdentityPreview(t *testing.T) {
	a, _, mods := upgradeFixture(t)
	source := t.TempDir()
	upgradeText(t, filepath.Join(source, "Updates.xml"), linkXML)
	for _, id := range []string{"newer", "old", "duplicate", "ignored"} {
		indexedUpgradeZip(t, filepath.Join(source, "files", id+".zipmod"), id, "2.0")
	}
	local := filepath.Join(mods, "local", "different.zi_mod")
	before := indexedUpgradeZip(t, local, "old", "1.9")
	indexedUpgradeZip(t, filepath.Join(mods, "Pack", "renamed.zipmod"), "newer", "2.10")
	indexedUpgradeZip(t, filepath.Join(mods, "local", "first.zipmod"), "duplicate", "1.0")
	indexedUpgradeZip(t, filepath.Join(mods, "local", "second.zipmod"), "duplicate", "1.0")
	indexedUpgradeZip(t, filepath.Join(mods, "local", "private.zipmod"), "ignored", "1.0")
	upgradeText(t, filepath.Join(mods, "ignorelist.txt"), "private.zipmod")
	if err := a.UpgradeSaveOptions("official", []string{upgradeFileURL(source)}); err != nil {
		t.Fatal(err)
	}
	p, err := a.UpgradeCheck("kk", true)
	if err != nil || len(p.Tasks) != 1 {
		t.Fatal(err, p.Warnings)
	}
	if p.Index.Files != 5 || p.Index.InPlace != 1 || p.Index.Newer != 1 || p.Index.Review != 2 {
		t.Fatal(p.Index)
	}
	var ids []string
	for _, it := range p.Tasks[0].Items {
		if it.Action == "extra" {
			t.Fatal("linked file flagged extra")
		}
		if it.Safe {
			ids = append(ids, it.ID)
			if !sameModPath(it.Target, upgradeLongPath(local)) || it.Action != "update" || it.RemoteVersion != "2.0" {
				t.Fatal(it)
			}
		}
	}
	if len(ids) != 1 {
		t.Fatal(ids)
	}
	b, err := a.UpgradeApply(p.ID, ids, false)
	if err != nil || b.Status != "completed" {
		t.Fatal(b, err)
	}
	m, err := upgradeModIdentity(local)
	if err != nil || m.Version != "2.0" || completionFileExists(filepath.Join(mods, "Pack", "old.zipmod")) {
		t.Fatal(m, err)
	}
	if _, err = a.UpgradeManageBatch("kk", b.ID, "restore"); err != nil {
		t.Fatal(err)
	}
	upgradeAssertFile(t, local, string(before))
}

func TestUpgradeGlobalIdentityAfterStaging(t *testing.T) {
	for _, test := range []struct{ local, status string }{{"1.0", "applied"}, {"3.0", "skipped"}, {"2.0", "skipped"}, {"beta", "skipped"}} {
		t.Run(test.local, func(t *testing.T) {
			a, _, mods := upgradeFixture(t)
			original := filepath.Join(mods, "Private", "old name.zipmod")
			before := indexedUpgradeZip(t, original, "outfit", test.local)
			raw := indexedUpgradeZip(t, filepath.Join(t.TempDir(), "server.zipmod"), "outfit", "2.0")
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch r.URL.Path {
				case "/Updates.xml":
					fmt.Fprint(w, linkXML)
				case "/files/":
					fmt.Fprintf(w, `<table><tr><td><a href="changed.zipmod">changed.zipmod</a></td><td class="indexcolsize">%d</td><td class="indexcollastmod">2026-01-02 10:00</td></tr></table>`, len(raw))
				case "/files/changed.zipmod":
					w.Write(raw)
				default:
					http.NotFound(w, r)
				}
			}))
			defer server.Close()
			if e := a.UpgradeSaveOptions("official", []string{server.URL + "/Updates.xml"}); e != nil {
				t.Fatal(e)
			}
			p, e := a.UpgradeCheck("kk", true)
			if e != nil || len(p.Tasks) != 1 || len(p.Tasks[0].Items) != 1 {
				t.Fatal(e, p)
			}
			item := p.Tasks[0].Items[0]
			if item.Action != "new" {
				t.Fatal("unverified GUID inferred")
			}
			b, e := a.UpgradeApply(p.ID, []string{item.ID}, false)
			if e != nil || b.Status != "completed" || b.Items[0].Status != test.status {
				t.Fatal(e, b)
			}
			if completionFileExists(filepath.Join(mods, "Pack", "changed.zipmod")) {
				t.Fatal("duplicate installed")
			}
			if test.status == "applied" {
				upgradeAssertFile(t, original, string(raw))
			} else {
				upgradeAssertFile(t, original, string(before))
			}
			again, e := a.UpgradeCheck("kk", false)
			if e != nil {
				t.Fatal(e)
			}
			if test.local == "3.0" && again.Index.Newer != 1 {
				t.Fatal("failed to learn verified GUID", item.RemoteTime, again.Index)
			}
			if test.local == "1.0" && again.Index.Identical != 1 {
				t.Fatal("missed installed file", item.RemoteTime, again.Index)
			}
			if _, e = a.UpgradeManageBatch("kk", b.ID, "restore"); e != nil {
				t.Fatal(e)
			}
			upgradeAssertFile(t, original, string(before))
		})
	}
}

func TestModEmptyFoldersProtectedAndChanged(t *testing.T) {
	a, _, mods := upgradeFixture(t)
	for _, name := range []string{"nested/leaf", "keep", "preserve/inside", "arrived", "replaced", "Sideloader Modpack/dir", "ForCharactersLoading", "_UnusedArchive/history", "OnionProtocol_Backups/dir", "old/.hidden", "zero", "legacy/OnionProtocol Modpack/Characters/Author"} {
		if e := os.MkdirAll(filepath.Join(mods, name), 0700); e != nil {
			t.Fatal(e)
		}
	}
	upgradeText(t, filepath.Join(mods, "zero", "marker"), "")
	rules := ModRules{Protected: []ModRule{{Source: "kk_mods", Path: "preserve"}}}
	p, e := a.ModRepositoryPreviewEmptyFolders(mods, rules)
	if e != nil {
		t.Fatal(e)
	}
	var ids []int
	for i, dir := range p.Folders {
		if sameModPath(dir, mods) || strings.Contains(dir, "Sideloader") || strings.Contains(dir, "preserve") {
			t.Fatal(dir)
		}
		if filepath.Base(dir) != "keep" {
			ids = append(ids, i)
		}
	}
	if len(ids) != 8 {
		t.Fatal(p.Folders)
	}
	upgradeText(t, filepath.Join(mods, "arrived", "new.txt"), "keep")
	if e = os.Rename(filepath.Join(mods, "replaced"), filepath.Join(mods, "old-replaced")); e != nil {
		t.Fatal(e)
	}
	if e = os.Mkdir(filepath.Join(mods, "replaced"), 0700); e != nil {
		t.Fatal(e)
	}
	result, e := a.ModRepositoryRemoveEmptyFolders(p.ID, ids)
	if e != nil || result.Count != 6 || len(result.Warnings) != 2 {
		t.Fatal(e, result)
	}
	for _, dir := range []string{"nested", "legacy"} {
		if _, e = os.Stat(filepath.Join(mods, dir)); !os.IsNotExist(e) {
			t.Fatal(dir, e)
		}
	}
	for _, dir := range []string{"arrived/new.txt", "keep", "replaced", "zero/marker", "preserve/inside", "Sideloader Modpack/dir", "ForCharactersLoading", "_UnusedArchive/history", "OnionProtocol_Backups/dir", "old/.hidden"} {
		if _, e = os.Stat(filepath.Join(mods, dir)); e != nil {
			t.Fatal(dir, e)
		}
	}
	if _, e = a.ModRepositoryRemoveEmptyFolders(p.ID, ids); e == nil {
		t.Fatal("reused preview")
	}
}

func TestUpgradeIndexMovedSameSize(t *testing.T) {
	a, _, mods := upgradeFixture(t)
	file := filepath.Join(mods, "Folder", "example.zipmod")
	raw := indexedUpgradeZip(t, file, "test", "1.0")
	target := a.upgradeSelectedGame("kk")
	p := UpgradePlan{Game: "kk", Source: "官方清单", Tasks: []UpgradeTask{{ID: "test", Items: []UpgradeItem{{ID: "x", Path: "example.zipmod", Target: filepath.Join(target.Mods, "Pack", "example.zipmod"), Method: "size", Safe: true, Action: "new", RemoteSize: int64(len(raw))}}}}}
	if err := a.linkUpgradeIndex(context.Background(), target, &p, nil); err != nil || p.Index.NameSize != 1 || len(p.Tasks[0].Items) != 1 || p.Tasks[0].Items[0].Selected || !p.Tasks[0].Items[0].Review {
		t.Fatal(err, p.Index, p.Tasks)
	}
}
