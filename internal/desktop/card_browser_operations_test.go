package desktop

import (
	"bytes"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestCardBrowserSharesV2ResourceData(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_V2_BROWSER")
	if fixture == "" {
		t.Skip("V2 Browser comparison is not configured")
	}
	var expected struct {
		Profile, Keep, Digest string
		Roots                 []string
	}
	if err := readJSON(fixture, &expected); err != nil {
		t.Fatal(err)
	}
	l := newLibrary(filepath.Join(expected.Profile, "CardBrowser"))
	l.configureScan("", 2)
	l.restore("")
	waitForScan(t, l)
	if roots := l.status().Roots; len(roots) != len(expected.Roots) {
		t.Fatalf("V2 roots not restored: %v", roots)
	}
	app := &App{library: l, repository: newModRepository(expected.Profile, filepath.Join(expected.Profile, "cache"), nil)}
	if got := l.browse("小样本", "tag:复用标签", "name", 1); got.Total != 1 || !slices.Equal(got.Cards[0].Tags, []string{"复用标签"}) {
		t.Fatalf("V2 metadata or shared tag did not load: %+v", got)
	}
	if state, err := app.CardBrowserTags(); err != nil || len(state.Groups) != 1 || state.Groups[0].Name != "样本分组" || state.Tagged != 1 {
		t.Fatalf("V2 group or tag count: %+v %v", state, err)
	}
	groups, err := app.FindCardBrowserDuplicates(CardBrowserQuery{Filter: "all"})
	if err != nil || len(groups) != 1 || groups[0].SHA256 != expected.Digest {
		t.Fatalf("duplicate matching differs: %+v %v", groups, err)
	}
	winner := groups[0].Keep
	if !slices.ContainsFunc(groups[0].Cards, func(card Card) bool {
		return card.ID == winner && cardBrowserPathKey(cardBrowserFullPath(card)) == expected.Keep
	}) {
		t.Fatal("V3 and V2 selected different originals")
	}
}

func TestCardBrowserGameFolders(t *testing.T) {
	app, root, _, _ := newBrowserTransferTestApp(t)
	base := filepath.Dir(root)
	game := filepath.Join(base, "KK")
	female := filepath.Join(game, "UserData", "chara", "female")
	custom := filepath.Join(base, "自定义角色卡")
	for _, dir := range []string{female, custom} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			t.Fatal(err)
		}
		indexTestWriter(t, dir)("角色.png", "KoiKatuChara")
	}
	if err := app.repository.setConfiguredPaths(map[string]string{
		"kk_root": game, "kks_female": custom, "kk_scene": root, "kk_coordinate": root,
	}); err != nil {
		t.Fatal(err)
	}
	sources := app.CardBrowserGameFolders()
	if len(sources) != 4 || sources[0].Key != "kk_female" || sources[0].Path != female || !sources[0].Available ||
		sources[1].Key != "kk_male" || sources[1].Available || sources[1].Path == "" ||
		sources[2].Key != "kks_female" || sources[2].Path != custom || !sources[2].Available ||
		sources[3].Key != "kks_male" || sources[3].Available || sources[3].Path != "" {
		t.Fatalf("unexpected character directories: %+v", sources)
	}
	if err := app.library.addBrowserRoots([]string{female, custom, female}); err != nil {
		t.Fatal(err)
	}
	waitForScan(t, app.library)
	if got := app.library.status().Roots; !slices.Equal(got, []string{root, female, custom}) {
		t.Fatalf("unexpected roots: %v", got)
	}
	if got := app.library.browse("", "all", "name", 1); got.Total != 2 {
		t.Fatalf("expected two game cards, got %d", got.Total)
	}
}

func TestCardBrowserMultipleRootsTagsImportAndRename(t *testing.T) {
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	first, second := filepath.Join(base, "一号库"), filepath.Join(base, "二号库")
	for _, dir := range []string{first, second} {
		if err := os.Mkdir(dir, 0o700); err != nil {
			t.Fatal(err)
		}
		indexTestWriter(t, dir)("Koikatu_F_first.png", "KoiKatuChara")
	}
	profile := filepath.Join(base, "profile")
	l := newLibrary(filepath.Join(profile, "CardBrowser"))
	repo := newModRepository(profile, filepath.Join(profile, "cache"), nil)
	app := &App{library: l, repository: repo}
	if err := l.addBrowserRoots([]string{first, second}); err != nil {
		t.Fatal(err)
	}
	waitForScan(t, l)
	if roots := l.status().Roots; !slices.Equal(roots, []string{first, second}) {
		t.Fatalf("roots %v", roots)
	}
	all := l.browse("", "all", "name", 1)
	if all.Total != 2 || all.Cards[0].ID == all.Cards[1].ID {
		t.Fatalf("distinct roots: %+v", all)
	}
	entry := l.browseFolder("", "all", "name", 1, second+"|.", false).Cards[0]
	if entry.Root != second {
		t.Fatalf("folder filter crossed root: %+v", entry)
	}
	if err := app.SetCardBrowserTag([]string{entry.ID}, "收藏", true); err != nil {
		t.Fatal(err)
	}
	if tagged := l.browse("", "tag:收藏", "name", 1); tagged.Total != 1 || !slices.Equal(tagged.Cards[0].Tags, []string{"收藏"}) {
		t.Fatalf("tag result: %+v", tagged)
	}
	if err := app.SetCardBrowserTagGroup("", BrowserTagGroup{Name: "角色", Tags: []string{"收藏"}}); err != nil {
		t.Fatal(err)
	}
	if err := app.SetCardBrowserFavoriteTag("收藏", true); err != nil {
		t.Fatal(err)
	}
	if settings, err := app.CardBrowserTags(); err != nil || settings.Tagged != 1 || len(settings.Groups) != 1 || !slices.Equal(settings.Favorites, []string{"收藏"}) {
		t.Fatalf("tag settings %+v %v", settings, err)
	}
	if err := app.CreateCardBrowserFolder(second+"|.", "手选"); err != nil {
		t.Fatal(err)
	}
	waitForScan(t, l)
	if !slices.ContainsFunc(l.browse("", "all", "name", 1).Folders, func(folder BrowserFolder) bool {
		return folder.Root == second && folder.Path == "手选" && folder.Count == 0
	}) {
		t.Fatal("a new, empty folder did not appear in the browser tree")
	}
	plan, err := app.PreviewCardBrowserOperation(CardBrowserOperationRequest{Action: "rename", IDs: []string{entry.ID}, Names: map[string]string{entry.ID: "改名"}})
	if err != nil || len(plan.Items) != 1 || plan.Items[0].Skip != "" {
		t.Fatalf("rename preview: %+v, %v", plan, err)
	}
	if _, err := os.Stat(filepath.Join(second, "改名.png")); !os.IsNotExist(err) {
		t.Fatalf("preview wrote a file: %v", err)
	}
	renamed, err := app.ExecuteCardBrowserOperation(plan.ID)
	if err != nil || renamed.Count != 1 || !renamed.Undoable {
		t.Fatalf("rename: %+v,%v", renamed, err)
	}
	waitForScan(t, l)
	entry = l.browseFolder("改名", "all", "name", 1, second+"|.", false).Cards[0]
	if entry.Name != "改名" || !slices.Equal(entry.Tags, []string{"收藏"}) {
		t.Fatalf("renamed card lost its tag: %+v", entry)
	}
	gameFolder := filepath.Join(base, "游戏", "UserData", "chara", "female")
	if err := repo.setConfiguredPath("kk_female", gameFolder); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		plan, err = app.PreviewCardBrowserOperation(CardBrowserOperationRequest{Action: "import", IDs: []string{entry.ID}, Game: "kk"})
		if err != nil {
			t.Fatal(err)
		}
		done, err := app.ExecuteCardBrowserOperation(plan.ID)
		if err != nil || done.Count != 1-i || done.Skipped != i {
			t.Fatalf("import iteration %d: %+v, %v", i, done, err)
		}
	}
	if data, err := os.ReadFile(filepath.Join(gameFolder, "改名.png")); err != nil || len(data) == 0 {
		t.Fatal("game import did not publish the card", err)
	}
	if restored, err := app.UndoCardBrowserOperation(renamed.ID); err != nil || restored.Count != 1 {
		t.Fatalf("undo rename: %+v,%v", restored, err)
	}
	waitForScan(t, l)
	if restored := l.browseFolder("Koikatu_F", "tag:收藏", "name", 1, second+"|.", false); restored.Total != 1 {
		t.Fatalf("undo did not restore path and tag: %+v", restored)
	}
	if err := app.RemoveCardBrowserRoot(first); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(first, "Koikatu_F_first.png")); err != nil {
		t.Fatal("removing a browser root changed its files", err)
	}
	restarted := newLibrary(filepath.Join(profile, "CardBrowser"))
	restarted.restore("")
	waitForScan(t, restarted)
	if roots := restarted.status().Roots; !slices.Equal(roots, []string{second}) {
		t.Fatalf("persisted roots %v", roots)
	}
}

func TestCardBrowserDuplicateRemovalRechecksTheKeptOriginal(t *testing.T) {
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	root := filepath.Join(base, "cards")
	if err := os.Mkdir(root, 0o700); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, root)("Koikatu_F_keep.png", "KoiKatuChara")
	keep := filepath.Join(root, "Koikatu_F_keep.png")
	data, err := os.ReadFile(keep)
	if err != nil {
		t.Fatal(err)
	}
	copyPath := filepath.Join(root, "x5Yhg43.png")
	if err := os.WriteFile(copyPath, data, 0o600); err != nil {
		t.Fatal(err)
	}
	l := newLibrary(filepath.Join(base, "profile"))
	l.open(root, true)
	waitForScan(t, l)
	var recycled []string
	app := &App{library: l, repository: newModRepository(filepath.Join(base, "profile"), filepath.Join(base, "cache"), nil),
		cardBrowserOps: cardBrowserOperationState{recycle: func(path string) error { recycled = append(recycled, path); return nil }}}
	groups, err := app.FindCardBrowserDuplicates(CardBrowserQuery{Filter: "all"})
	if err != nil || len(groups) != 1 || groups[0].Keep != browserDuplicateWinner(groups[0].Cards).ID {
		t.Fatalf("find: %+v %v", groups, err)
	}
	winner := groups[0].Keep
	if !slices.ContainsFunc(groups[0].Cards, func(card Card) bool { return card.ID == winner && cardBrowserFullPath(card) == keep }) {
		t.Fatal("did not keep preferred Koikatu_F file")
	}
	plan, err := app.PreviewCardBrowserDuplicateRemoval()
	if err != nil || len(plan.Items) != 1 || plan.Items[0].Source != copyPath {
		t.Fatalf("delete preview: %+v %v", plan, err)
	}
	stat, err := os.Stat(keep)
	if err != nil {
		t.Fatal(err)
	}
	modified := bytes.Clone(data)
	modified[len(modified)-1] ^= 1
	if err := os.WriteFile(keep, modified, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(keep, stat.ModTime(), stat.ModTime()); err != nil {
		t.Fatal(err)
	}
	if done, err := app.ExecuteCardBrowserOperation(plan.ID); err != nil || done.Count != 0 || len(done.Issues) != 1 || len(recycled) != 0 {
		t.Fatalf("recycled a duplicate after its original changed: %+v %v %v", done, err, recycled)
	}
}
