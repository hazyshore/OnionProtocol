package desktop

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestAuthorSideloaderCategories(t *testing.T) {
	r, mods, repo, _ := modFixture(t)
	a := &App{repository: r}
	rules := ModRules{Sideloader: true, Compatibility: true}
	old := filepath.Join(mods, oldAuthorRoot)
	cases := []struct{ category, entry, folder string }{
		{"Characters", "abdata/chara/custom.unity3d", "Sideloader Modpack/Author"},
		{"Studio", "abdata/studio/items.unity3d", "Sideloader Modpack - Studio/Author"},
		{"Maps", "abdata/map/shop.unity3d", "Sideloader Modpack - Maps/Author"},
		{"Animations", "abdata/anim/pose.unity3d", "Sideloader Modpack - Animations/Author"},
		{"Shaders", "abdata/shaders/cloth.unity3d", "Sideloader Modpack - KK_MaterialEditor"},
	}
	for _, c := range cases {
		writeFixtureMod(t, filepath.Join(old, c.category, "Author", c.category+".zipmod"), "<manifest><guid>demo."+c.category+"</guid><author>Author</author></manifest>", map[string][]byte{c.entry: []byte(c.category)})
	}
	untouched := filepath.Join(mods, "unselected.zipmod")
	writeAuthorFolderMod(t, untouched, "untouched")
	plan, err := a.ModRepositoryPlanFolder(old, rules)
	if err != nil || plan.Counts["movable"] != len(cases) || !sameModPath(plan.OutputRoot, mods) {
		t.Fatal(err, plan)
	}
	result, err := a.ModRepositoryApply(plan.ID, nil)
	if err != nil || result.Count != len(cases) || len(result.Warnings) > 0 {
		t.Fatal(err, result)
	}
	for _, c := range cases {
		if !completionFileExists(filepath.Join(mods, c.folder, c.category+".zipmod")) {
			t.Fatal("missing", c)
		}
	}
	if !completionFileExists(untouched) {
		t.Fatal("unselected file moved")
	}
	for _, partition := range []string{"KK", "KKS"} {
		writeFixtureMod(t, filepath.Join(repo, partition, "incoming", "Stage.zipmod"), "<manifest><guid>"+partition+".stage</guid><author>Builder</author></manifest>", map[string][]byte{"abdata/map/stage.unity3d": []byte("map")})
	}
	if _, err = r.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	plan, err = r.makeAuthorPlan(context.Background(), rules)
	if err != nil || plan.Counts["movable"] != 3 || plan.Counts["protected"] != len(cases) {
		t.Fatal(err, plan.Counts)
	}
	if _, err = a.ModRepositoryApply(plan.ID, nil); err != nil {
		t.Fatal(err)
	}
	for _, rel := range []string{"KK/Sideloader Modpack - Maps/Builder/Stage.zipmod", "KKS/Sideloader Modpack - KKS_Maps/Builder/Stage.zipmod"} {
		if !completionFileExists(filepath.Join(repo, rel)) {
			t.Fatal("wrong partition", rel)
		}
	}
}

func TestAuthorOfficialLayoutAndConflict(t *testing.T) {
	r, mods, _, _ := modFixture(t)
	a := &App{repository: r}
	const src = "ftp://public:fixture@eus2.betterrepack.com:2121"
	raw, _ := json.Marshal([]string{src})
	protected, err := windowsUserData(raw, true, "test sources")
	if err != nil {
		t.Fatal(err)
	}
	if err = replaceJSON(filepath.Join(r.profile, "upgrade-official-sources.json"), protected); err != nil {
		t.Fatal(err)
	}
	writeUpgradeCheckCache(r.upgradeCheckCache("xml", src+"\x00Updates.xml"), []byte(`<Updates><UpdateInfo Recursive="true"><GUID>test</GUID><Name>Pack</Name><ClientPath>mods/Sideloader Modpack - Exclusive KK</ClientPath><ServerPath>KK/mods/ServerFolder</ServerPath><SupportedGames><GameType>Koikatsu</GameType></SupportedGames></UpdateInfo></Updates>`))
	in := filepath.Join(mods, "incoming")
	file := filepath.Join(in, "Hair.zipmod")
	writeAuthorFolderMod(t, file, "hair")
	data, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	listing := fmt.Sprintf(".:\ndrwxr-xr-x 1 u g 0 Jan 01 2026 mods\n./mods:\ndrwxr-xr-x 1 u g 0 Jan 01 2026 ServerFolder\n./mods/ServerFolder:\ndrwxr-xr-x 1 u g 0 Jan 01 2026 Alias\n./mods/ServerFolder/Alias:\n-rw-r--r-- 1 u g %d Jan 01 2026 Hair.zipmod\n", len(data))
	cache := r.upgradeCheckCache("ftp-tree", src+"/KK/")
	writeUpgradeCheckCache(cache, []byte(listing))
	dst := filepath.Join(mods, "Sideloader Modpack - Exclusive KK", "Alias", "Hair.zipmod")
	plan, err := a.ModRepositoryPlanFolder(in, ModRules{Sideloader: true})
	if err != nil || len(plan.Items) != 1 || !sameModPath(plan.Items[0].Destination, dst) {
		t.Fatal(err, plan)
	}
	upgradeText(t, dst, "do not overwrite")
	result, err := a.ModRepositoryApply(plan.ID, nil)
	if err != nil || result.Count != 0 || len(result.Warnings) != 1 {
		t.Fatal(err, result)
	}
	upgradeAssertFile(t, dst, "do not overwrite")
	upgradeAssertFile(t, file, string(data))
	if err = os.Remove(dst); err != nil {
		t.Fatal(err)
	}
	plan, err = a.ModRepositoryPlanFolder(in, ModRules{Sideloader: true})
	if err != nil {
		t.Fatal(err)
	}
	result, err = a.ModRepositoryApply(plan.ID, nil)
	if err != nil || result.Count != 1 {
		t.Fatal(err, result)
	}
	upgradeAssertFile(t, dst, string(data))
	paths := r.authorPackPaths(context.Background())
	if _, ok := paths[authorPackKey{"kks", "hair.zipmod", int64(len(data))}]; ok {
		t.Fatal("KK only match offered for KKS")
	}
	paths[authorPackKey{"kk", "hair.zipmod", int64(len(data))}] = ""
	dest, why := paths.destination(modManifest{Path: file}, ModSource{Root: mods, Game: "kk"}, "Characters", int64(len(data)))
	if dest != "" || !strings.Contains(why, "多个") {
		t.Fatal("ambiguous", dest, why)
	}
}
