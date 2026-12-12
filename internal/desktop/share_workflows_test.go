package desktop

import (
	"archive/zip"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSharePackageAndImportRoundTrip(t *testing.T) {
	repo, game, _, cards := modFixture(t)
	app := &App{repository: repo}
	card := filepath.Join(cards, "衣装.png")
	indexTestWriter(t, cards)("衣装.png", "【KoiKatuClothes】ModID\x01com.test.share\x04Slot")
	writeFixtureMod(t, filepath.Join(game, "Share.zipmod"),
		"<manifest><guid>com.test.share</guid><name>Share</name><version>1.2</version></manifest>", map[string][]byte{"abdata/test.unity3d": []byte("test")})
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	for _, layout := range []string{"grouped", "centralized"} {
		output := filepath.Join(root, layout+".zip")
		result, err := app.ShareBuildPackage([]string{card, card}, output, SharePackageOptions{Layout: layout, Installed: true, ExcludeBaseline: true})
		if err != nil || result.Cards != 1 || result.Mods != 1 {
			t.Fatalf("package = %+v, %v", result, err)
		}
		z, err := zip.OpenReader(output)
		if err != nil {
			t.Fatal(err)
		}
		infoFile, err := z.Open("onion_share_info.json")
		if err != nil {
			t.Fatal(err)
		}
		var info shareInfo
		err = json.NewDecoder(infoFile).Decode(&info)
		infoFile.Close()
		z.Close()
		if err != nil || info.Schema != "onion.share_info.v1" || info.Layout != layout || len(info.Cards) != 1 {
			t.Fatalf("info = %+v, %v", info, err)
		}
		target := filepath.Join(root, "导入_"+layout)
		plan, err := app.SharePreviewImport(ShareImportOptions{Source: output, Target: target, Cards: true, Mods: true})
		if err != nil || plan.Ready != 2 || plan.Cards != 1 || plan.Mods != 1 {
			t.Fatalf("preview = %+v, %v", plan, err)
		}
		if _, err = os.Stat(target); !os.IsNotExist(err) {
			t.Fatal("preview created output")
		}
		for _, entry := range plan.Entries {
			if entry.TargetExists {
				t.Fatalf("new target reported as existing: %s", entry.Target)
			}
		}
		applied, err := app.ShareApplyPlan(plan.ID)
		if err != nil || applied.Copied != 2 || applied.Mods != 1 || applied.Cards != 1 {
			t.Fatalf("apply = %+v, %v", applied, err)
		}
		if _, err = os.Stat(filepath.Join(target, filepath.FromSlash(info.Cards[0].ArchivePath))); err != nil {
			t.Fatal(err)
		}
		repeat, err := app.SharePreviewImport(ShareImportOptions{Source: output, Target: target, Cards: true, Mods: true})
		if err != nil {
			t.Fatal(err)
		}
		if len(repeat.Entries) != 2 || !repeat.Entries[0].TargetExists || !repeat.Entries[1].TargetExists {
			t.Fatalf("repeat preview did not identify both existing files: %+v", repeat.Entries)
		}
		applied, err = app.ShareApplyPlan(repeat.ID)
		if err != nil || applied.Skipped != 2 || applied.Copied != 0 {
			t.Fatalf("repeat = %+v, %v", applied, err)
		}
	}
	configured := filepath.Join(root, "Game Coord")
	if err := os.Mkdir(configured, 0o700); err != nil {
		t.Fatal(err)
	}
	repo.legacy["kk_coordinate"] = json.RawMessage(rawModJSON(configured))
	gamePlan, err := app.SharePreviewImport(ShareImportOptions{Source: filepath.Join(root, "grouped.zip"), GameMode: true, Cards: true})
	if err != nil || gamePlan.Ready != 1 {
		t.Fatalf("game plan = %+v, %v", gamePlan, err)
	}
	gameResult, err := app.ShareApplyPlan(gamePlan.ID)
	if err != nil || gameResult.Cards != 1 {
		t.Fatalf("game import = %+v, %v", gameResult, err)
	}
	if _, err = os.Stat(filepath.Join(configured, "衣装.png")); err != nil {
		t.Fatal(err)
	}
}

func TestShareImportRejectsOutsideAndDuplicateZIPPaths(t *testing.T) {
	root := t.TempDir()
	for i, names := range [][]string{{"../escape.png"}, {"folder/../escape.png"}, {"D:/escape.png"}, {"Cards/a.png", "cards/A.PNG"}} {
		path := filepath.Join(root, string(rune('a'+i))+".zip")
		err := shareZip(path, func(w *zip.Writer) error {
			for _, name := range names {
				if err := shareZipFile(w, name, strings.NewReader("not a PNG")); err != nil {
					return err
				}
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
		if _, tmp, err := openShareImportRoot(context.Background(), path); err == nil || tmp != "" {
			t.Fatalf("accepted unsafe archive %v, %s", names, tmp)
		}
	}
}

func TestShareOrganizationAndCleanupManifest(t *testing.T) {
	root := t.TempDir()
	source := filepath.Join(root, "Downloads")
	if err := os.Mkdir(source, 0o700); err != nil {
		t.Fatal(err)
	}
	indexTestWriter(t, source)("角色.png", "【KoiKatuChara】")
	if err := os.WriteFile(filepath.Join(source, "unknown.rar"), []byte("data"), 0o600); err != nil {
		t.Fatal(err)
	}
	writeFixtureMod(t, filepath.Join(source, "legacy.zip"), "<manifest><guid>com.test.cleanup</guid><name>Cleanup</name></manifest>", map[string][]byte{"abdata/example.unity3d": []byte("data")})
	app := &App{}
	plan, err := app.SharePreviewOrganization(ShareOrganizeOptions{Mode: "cleanup", Source: source, Normalize: true, SkipArchives: true, Strict: true})
	if err != nil || plan.Ready != 2 || plan.Cards != 1 || plan.Mods != 1 {
		t.Fatalf("plan = %+v, %v", plan, err)
	}
	if _, err = os.Stat(plan.Output); !os.IsNotExist(err) {
		t.Fatal("cleanup preview created output")
	}
	result, err := app.ShareApplyPlan(plan.ID)
	if err != nil || result.Copied != 1 || result.Normalized != 1 || result.Ignored != 1 || result.Manifest == "" || result.Report == "" {
		t.Fatalf("cleanup = %+v, %v", result, err)
	}
	mod, err := shareSingleFile(filepath.Join(result.Output, "Mod", "legacy.zipmod"))
	if err != nil {
		t.Fatal(err)
	}
	if parsed, err := shareInspectMod(mod); err != nil || parsed.GUID != "com.test.cleanup" {
		t.Fatalf("normalization=%+v,%v", parsed, err)
	}
	for _, file := range []string{"角色.png", "legacy.zip", "unknown.rar"} {
		if _, err = os.Stat(filepath.Join(source, file)); err != nil {
			t.Fatal(err)
		}
	}
	resume, err := app.ShareRestoreCleanup(result.Manifest)
	if err != nil || resume.Ready != 0 {
		t.Fatalf("expected completed manifest: %+v, %v", resume, err)
	}
	if _, err := os.Stat(filepath.Join(result.Output, shareCleanupManifestName)); !os.IsNotExist(err) {
		t.Fatal("cleanup records were written alongside the organized resources")
	}
	if plan, err := app.ShareRestoreCleanup(result.Output); err != nil || plan.Ready != 0 {
		t.Fatalf("resolve internal manifest from output: %+v, %v", plan, err)
	}
	if err = os.Remove(filepath.Join(result.Output, "KK", "角色卡", "角色.png")); err != nil {
		t.Fatal(err)
	}
	resume, err = app.ShareRestoreCleanup(result.Manifest)
	if err != nil || resume.Ready != 1 {
		t.Fatalf("expected resumed file: %+v, %v", resume, err)
	}
	if copied, err := app.ShareApplyPlan(resume.ID); err != nil || copied.Copied != 1 {
		t.Fatalf("resume = %+v, %v", copied, err)
	}
	output := filepath.Join(root, "Repo")
	group, err := app.SharePreviewOrganization(ShareOrganizeOptions{Mode: "repository", Source: source, Output: output, Move: true, Recursive: true, Package: SharePackageOptions{Layout: "centralized"}})
	if err != nil || group.Ready != 1 {
		t.Fatalf("repository = %+v, %v", group, err)
	}
	moved, err := app.ShareApplyPlan(group.ID)
	if err != nil || moved.Moved != 1 || moved.Cards != 1 {
		t.Fatalf("repository apply = %+v, %v", moved, err)
	}
	if _, err = os.Stat(filepath.Join(source, "角色.png")); !os.IsNotExist(err) {
		t.Fatal("source was not moved")
	}
	if _, err = os.Stat(filepath.Join(output, "onion_share_info.json")); err != nil {
		t.Fatal(err)
	}
}

func TestShareLedgerExportReconcileAndMissingFiles(t *testing.T) {
	repo, mods, _, _ := modFixture(t)
	app := &App{repository: repo}
	writeFixtureMod(t, filepath.Join(mods, "Available.zipmod"), "<manifest><guid>com.test.available</guid><name>Available</name></manifest>", map[string][]byte{"abdata/example.unity3d": []byte("data")})
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	external := emptyShareLedger()
	owner := ShareLedgerOwner{HolderID: "hld_peer", LibraryID: "lib_peer", Name: "朋友", Library: "仓库"}
	owner.Key = shareLedgerOwnerKey(owner.HolderID, owner.LibraryID)
	external.owners[owner.Key] = owner
	external.rows["com.test.remote"] = &ShareLedgerRow{GUID: "com.test.remote", Name: "Remote", ownerKeys: map[string]bool{owner.Key: true}, aliases: map[string]bool{"com.test.remote.old": true}}
	path := filepath.Join(root, "peer.opledger")
	if err := writeShareLedger(path, external); err != nil {
		t.Fatal(err)
	}
	view, err := app.ShareLoadLedgers([]string{path})
	if err != nil || view.Total != 1 || len(view.Owners) != 1 {
		t.Fatalf("load = %+v,%v", view, err)
	}
	difference, err := app.ShareAnalyzeLedger("本机")
	if err != nil || difference.Missing != 1 || difference.Have != 1 {
		t.Fatalf("analysis = %+v,%v", difference, err)
	}
	merge := filepath.Join(root, "merged.opledger")
	if result, err := app.ShareExportLedger(merge, "本机"); err != nil || result.Mods != 1 {
		t.Fatalf("export = %+v, %v", result, err)
	}
	merged, err := readShareLedgers([]string{merge})
	if err != nil || len(merged.rows) != 2 || len(merged.owners) != 2 {
		t.Fatalf("merged = %+v, %v", merged, err)
	}
	report := filepath.Join(root, "report.txt")
	if _, err = app.ShareExportLedgerReport(report, "本机"); err != nil {
		t.Fatal(err)
	}
	bundle := filepath.Join(root, "bundle.zip")
	if result, err := app.ShareExportMissing(bundle, "本机", ShareMissingOptions{Owners: []string{owner.Key}, Mode: "bundle"}); err != nil || result.Mods != 1 {
		t.Fatalf("bundle = %+v,%v", result, err)
	}
	z, err := zip.OpenReader(bundle)
	if err != nil {
		t.Fatal(err)
	}
	defer z.Close()
	f, err := z.Open("mods/Available.zipmod")
	if err != nil {
		t.Fatal(err)
	}
	_, err = io.Copy(io.Discard, f)
	f.Close()
	if err != nil {
		t.Fatal(err)
	}
	manifest := filepath.Join(root, "missing.json")
	if _, err = app.ShareExportMissing(manifest, "本机", ShareMissingOptions{Owners: []string{owner.Key}, Mode: "manifest"}); err != nil {
		t.Fatal(err)
	}
	records, _, err := loadModMissingList(manifest)
	if err != nil || len(records) != 1 || records[0].GUID != "com.test.available" {
		t.Fatalf("missing list = %+v, %v", records, err)
	}
	if res, err := app.ShareExportMissing(root, "本机", ShareMissingOptions{Owners: []string{owner.Key}, Mode: "person"}); err != nil || res.Mods != 1 {
		t.Fatalf("by person = %+v,%v", res, err)
	}
}

func TestShareV2FileInteroperability(t *testing.T) {
	root := os.Getenv("ONION_TEST_SHARE_INTEROP")
	if root == "" {
		t.Skip("set ONION_TEST_SHARE_INTEROP to a directory with V2 fixtures")
	}
	repo, game, _, _ := modFixture(t)
	repo.profile = filepath.Join(root, "v3-app", "V3")
	app := &App{repository: repo}
	writeFixtureMod(t, filepath.Join(game, "interop.zipmod"), "<manifest><guid>com.test.v3</guid><name>V3</name></manifest>", map[string][]byte{"abdata/test.unity3d": []byte("test")})
	if _, err := repo.build(context.Background()); err != nil {
		t.Fatal(err)
	}
	plan, err := app.SharePreviewImport(ShareImportOptions{Source: filepath.Join(root, "v2-share.zip"), Target: filepath.Join(root, "from-v2"), Cards: true, Mods: true})
	if err != nil || plan.Cards != 1 || plan.Ready != 1 {
		t.Fatalf("V2 package: %+v, %v", plan, err)
	}
	if result, err := app.ShareApplyPlan(plan.ID); err != nil || result.Cards != 1 {
		t.Fatalf("V2 import: %+v, %v", result, err)
	}
	card := filepath.Join(root, "source", "衣装.png")
	if _, err := app.ShareBuildPackage([]string{card}, filepath.Join(root, "v3-share.zip"), SharePackageOptions{Layout: "centralized"}); err != nil {
		t.Fatal(err)
	}
	if view, err := app.ShareLoadLedgers([]string{filepath.Join(root, "v2.opledger")}); err != nil || view.Total != 1 {
		t.Fatalf("V2 ledger: %+v, %v", view, err)
	}
	if _, err := app.ShareExportLedger(filepath.Join(root, "v3.opledger"), "V3 用户"); err != nil {
		t.Fatal(err)
	}
	plan, err = app.ShareRestoreCleanup(filepath.Join(root, "v2-cleanup.json"))
	if err != nil || plan.Ready != 1 {
		t.Fatalf("V2 cleanup: %+v, %v", plan, err)
	}
	if result, err := app.ShareApplyPlan(plan.ID); err != nil || result.Copied != 1 {
		t.Fatalf("V2 cleanup apply: %+v, %v", result, err)
	} else if err := os.WriteFile(filepath.Join(root, "v3-cleanup-manifest-path.txt"), []byte(result.Manifest), 0o600); err != nil {
		t.Fatal(err)
	}
}
