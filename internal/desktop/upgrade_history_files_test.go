package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func upgradeHistoryFixture(t *testing.T) (*App, UpgradeBatch) {
	t.Helper()
	a, _, _ := upgradeFixture(t)
	source := t.TempDir()
	root := a.upgradeGame("kk").Root
	upgradeText(t, filepath.Join(source, "Updates.xml"), `<Updates><UpdateInfo RemoveExtraClientFiles="true"><Name>Batch</Name><GUID>pack.guid</GUID><ClientPath>mods/Demo</ClientPath><ServerPath>files</ServerPath></UpdateInfo></Updates>`)
	for _, name := range []string{"new", "existing", "other"} {
		writeFixtureMod(t, filepath.Join(source, "files", name+".zipmod"), "<manifest><guid>real."+name+"</guid><author>作者甲</author></manifest>", map[string][]byte{})
	}
	upgradeText(t, filepath.Join(root, "mods", "Demo", "existing.zipmod"), "old")
	upgradeText(t, filepath.Join(root, "mods", "Demo", "extra.zipmod"), "previous")
	upgradeText(t, filepath.Join(source, "files", "readme.txt"), "notes")
	if err := a.UpgradeSaveOptions("official", []string{upgradeFileURL(source)}); err != nil {
		t.Fatal(err)
	}
	p, err := a.UpgradeCheck("kk", false)
	if err != nil || len(p.Tasks) != 1 {
		t.Fatal(err, p)
	}
	ids := []string{}
	for _, it := range p.Tasks[0].Items {
		ids = append(ids, it.ID)
	}
	b, err := a.UpgradeApply(p.ID, ids, true)
	if err != nil || b.Status != "completed" || len(b.Items) != 5 {
		t.Fatal(err, b.Status, b.Errors)
	}
	return a, b
}

func historyFileRows(t *testing.T, a *App, b UpgradeBatch) map[string]UpgradeHistoryFile {
	t.Helper()
	rows, err := a.UpgradeHistoryFiles("kk", b.ID)
	if err != nil {
		t.Fatal(err)
	}
	out := map[string]UpgradeHistoryFile{}
	for _, row := range rows {
		out[filepath.Base(row.Path)] = row
	}
	return out
}

func TestUpgradeHistoryMetadataRecycleAndSingleRestore(t *testing.T) {
	a, b := upgradeHistoryFixture(t)
	for i := range b.Items {
		if b.Items[i].Action == "extra" || !strings.HasSuffix(b.Items[i].Path, ".zipmod") {
			continue
		}
		if b.Items[i].ModAuthor != "作者甲" || b.Items[i].ModGUID == "pack.guid" || b.Items[i].ModGUID == "" {
			t.Fatal(b.Items[i])
		}
		b.Items[i].ModGUID, b.Items[i].ModAuthor = "", ""
	}
	if err := saveUpgradeBatch(&b); err != nil {
		t.Fatal(err)
	}
	rows := historyFileRows(t, a, b)
	added, update, extra := rows["new.zipmod"], rows["existing.zipmod"], rows["extra.zipmod"]
	if added.Author != "作者甲" || added.GUID != "real.new" || !added.Recycle || added.Restore || !update.Restore || !update.Recycle || !extra.Restore || extra.Recycle || rows["readme.txt"].Recycle {
		t.Fatal(rows)
	}
	// Route to a temporary directory instead of the user's recycle bin.
	bin := t.TempDir()
	a.repository.recycleFile = func(file string) error { return os.Rename(file, filepath.Join(bin, filepath.Base(file))) }
	result, err := a.UpgradeManageFiles("kk", b.ID, "recycle", []string{added.ID, update.ID})
	if err != nil || result.Count != 2 || len(result.Issues) > 0 {
		t.Fatal(result, err)
	}
	for _, row := range []UpgradeHistoryFile{added, update} {
		if completionFileExists(row.Path) || !completionFileExists(filepath.Join(bin, filepath.Base(row.Path))) {
			t.Fatal(row)
		}
	}
	rows = historyFileRows(t, a, b)
	if rows["new.zipmod"].Recycle || rows["existing.zipmod"].Status != "recycled" || !rows["existing.zipmod"].Restore {
		t.Fatal(rows)
	}
	if _, err = a.UpgradeManageFiles("kk", b.ID, "recycle", []string{added.ID}); err == nil {
		t.Fatal("accepted stale selection")
	}
	for _, row := range []UpgradeHistoryFile{rows["existing.zipmod"], extra} {
		result, err = a.UpgradeManageFiles("kk", b.ID, "restore", []string{row.ID})
		if err != nil || result.Count != 1 || len(result.Issues) != 0 {
			t.Fatal(result, err)
		}
	}
	upgradeAssertFile(t, update.Path, "old")
	upgradeAssertFile(t, extra.Path, "previous")
	if !completionFileExists(rows["other.zipmod"].Path) {
		t.Fatal("unselected file changed")
	}
	upgradeText(t, added.Path, "replacement")
	restored, err := a.UpgradeManageBatch("kk", b.ID, "restore")
	if err != nil || restored.Status != "restored" {
		t.Fatal(err, restored.Status)
	}
	upgradeAssertFile(t, added.Path, "replacement")
}

func TestUpgradeHistoryRefusesChangedAndForeignFiles(t *testing.T) {
	a, b := upgradeHistoryFixture(t)
	rows := historyFileRows(t, a, b)
	update := rows["existing.zipmod"]
	a.repository.recycleFile = func(file string) error { t.Fatal("unexpected recycle", file); return nil }
	for _, keys := range [][]string{{update.ID, update.ID}, {update.ID, "unknown"}, {rows["readme.txt"].ID}, {rows["extra.zipmod"].ID}} {
		if _, err := a.UpgradeManageFiles("kk", b.ID, "recycle", keys); err == nil {
			t.Fatal("invalid action accepted")
		}
	}
	if _, err := a.UpgradeManageFiles("kks", b.ID, "restore", []string{update.ID}); err == nil {
		t.Fatal("wrong game accepted")
	}
	if _, err := a.UpgradeManageFiles("kk", b.ID, "restore", []string{rows["new.zipmod"].ID}); err == nil {
		t.Fatal("new file has no backup")
	}
	a.repository.checkGames = func() error { return context.Canceled }
	if _, err := a.UpgradeManageFiles("kk", b.ID, "restore", []string{update.ID}); err == nil {
		t.Fatal("running game ignored")
	}
	a.repository.checkGames = func() error { return nil }
	replacement := strings.Repeat("x", int(update.Size))
	upgradeText(t, update.Path, replacement)
	for _, action := range []string{"recycle", "restore"} {
		result, err := a.UpgradeManageFiles("kk", b.ID, action, []string{update.ID})
		if err != nil || result.Count != 0 || len(result.Issues) != 1 {
			t.Fatal(err, result)
		}
		upgradeAssertFile(t, update.Path, replacement)
	}
	if err := a.UpgradeRevealHistoryFile("kk", b.ID, "untrusted"); err == nil {
		t.Fatal("invalid reveal")
	}
	if err := a.UpgradeRevealHistoryFile("kk", b.ID, rows["extra.zipmod"].ID); err == nil {
		t.Fatal("missing reveal")
	}
}

func TestUpgradeHistoryRestoreInPlace(t *testing.T) {
	a, b := upgradeHistoryFixture(t)
	rows := historyFileRows(t, a, b)
	update := rows["existing.zipmod"]
	result, err := a.UpgradeManageFiles("kk", b.ID, "restore", []string{update.ID})
	if err != nil || result.Count != 1 || len(result.Issues) != 0 {
		t.Fatal(err, result)
	}
	upgradeAssertFile(t, update.Path, "old")
	current := historyFileRows(t, a, b)
	if current["existing.zipmod"].Status != "restored" || !current["new.zipmod"].Recycle || !current["extra.zipmod"].Restore {
		t.Fatal(current)
	}
}
