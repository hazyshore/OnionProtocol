package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const cleanupFixtureXML = "<manifest schema-ver=\"1\"><guid>test.cleanup</guid></manifest>"

func TestShareCleanupMixedDownload(t *testing.T) {
	source, output := t.TempDir(), t.TempDir()
	folder := filepath.Join(source, "EROS")
	storageTestWrite(t, filepath.Join(folder, "manifest.xml"), cleanupFixtureXML)
	storageTestWrite(t, filepath.Join(folder, "abdata", "list", "item.unity3d"), "bundle")
	storageTestWrite(t, filepath.Join(folder, "chara", "placeholder"), "note")
	storageTestWrite(t, filepath.Join(folder, "Scene Data", "clip.mp4"), "video")
	storageTestWrite(t, filepath.Join(folder, "downloads.rar"), "archive")
	indexTestWriter(t, filepath.Join(folder, "chara"))("girl.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x81\xa3sex\x01"))))
	indexTestWriter(t, filepath.Join(folder, "Scene Data"))("studio.png", "\x051.0.0\x00\x00\x00\x00")
	storageTestWrite(t, filepath.Join(folder, "bundle", "manifest.xml"), cleanupFixtureXML)
	storageTestWrite(t, filepath.Join(folder, "bundle", "abdata", "a.unity3d"), "real mod")
	app := storageTestApp(t.TempDir())
	options := ShareOrganizeOptions{Mode: "cleanup", Source: source, Output: output, Grouping: "preserve", Recursive: true, Move: true, Normalize: true, SplitScene: true, Strict: true, SkipArchives: true}
	preview, err := app.SharePreviewOrganization(options)
	if err != nil || preview.Cards != 2 || preview.Mods != 1 || preview.Ignored != 1 || preview.Review != 1 {
		t.Fatalf("mixed preview %+v: %v", preview, err)
	}
	for _, e := range preview.Entries {
		if e.Source == folder && (e.Status != "review" || e.Target != "" || e.pack || e.move) {
			t.Fatalf("unsafe folder %+v", e)
		}
		if e.Status == "pending" && !strings.HasPrefix(e.Target, filepath.Join(output, "EROS")+string(os.PathSeparator)) {
			t.Fatalf("lost author %s", e.Target)
		}
	}
	r, err := app.ShareApplyPlan(preview.ID)
	if err != nil || r.Errors != 0 || r.Review != 1 || r.Moved != 5 || r.Packed != 1 {
		t.Fatalf("apply=%+v, %v", r, err)
	}
	for _, p := range []string{filepath.Join(folder, "manifest.xml"), filepath.Join(folder, "abdata", "list", "item.unity3d"), filepath.Join(folder, "downloads.rar"), filepath.Join(output, "EROS", "KK", "角色卡", "女性", "girl.png"), filepath.Join(output, "EROS", "场景卡", "静态", "studio.png"), filepath.Join(output, "EROS", "Mod", "bundle.zipmod")} {
		if _, err := os.Stat(p); err != nil {
			t.Error(err)
		}
	}
	for _, entry := range r.Entries {
		if entry.Kind == "mod_dir" && entry.Source == folder && entry.Status != "review" {
			t.Fatal("mixed folder was packed")
		}
		if filepath.Base(entry.Source) == "clip.mp4" && (entry.Status != "moved" || filepath.Ext(entry.Target) != ".mp4") {
			t.Fatal("lost video")
		}
	}
	restored, err := app.ShareRestoreCleanup(r.Manifest)
	if err != nil || restored.Ready != 0 {
		t.Fatalf("restore unexpectedly scheduled the mixed folder: %+v %v", restored, err)
	}
}

func TestShareCleanupArchiveBoundaries(t *testing.T) {
	root := t.TempDir()
	for _, tc := range []struct {
		file, xml string
		extra     map[string][]byte
		want      string
	}{
		{"valid.zip", cleanupFixtureXML, map[string][]byte{"abdata/a.unity3d": []byte("ok")}, "pending"},
		{"native.zipmod", cleanupFixtureXML, map[string][]byte{"abdata/lists/item.csv": []byte("a"), "preview.png": []byte("thumb")}, "pending"},
		{"mixed.zip", cleanupFixtureXML, map[string][]byte{"abdata/a.unity3d": []byte("ok"), "Scene Data/movie.mp4": []byte("not a mod")}, "review"},
		{"plugin.zip", "<plugin><guid>test.plugin</guid></plugin>", map[string][]byte{"abdata/a.csv": []byte("a")}, "review"},
		{"migration.zip", "<manifest><migration guid=\"old\"/></manifest>", map[string][]byte{"abdata/a.csv": []byte("a")}, "review"},
		{"nested.zip", cleanupFixtureXML, map[string][]byte{"abdata/a.csv": []byte("a"), "other.zipmod": []byte("nested")}, "review"},
		{"empty.zip", cleanupFixtureXML, map[string][]byte{"abdata/a.csv": nil}, "review"},
	} {
		t.Run(tc.file, func(t *testing.T) {
			dir := t.TempDir()
			path := filepath.Join(dir, tc.file)
			writeFixtureMod(t, path, tc.xml, tc.extra)
			a := storageTestApp(root)
			v, err := a.SharePreviewOrganization(ShareOrganizeOptions{Mode: "cleanup", Source: dir, Output: t.TempDir(), Recursive: true, Normalize: true, Move: true, Grouping: "preserve", SkipArchives: true})
			if err != nil || len(v.Entries) != 1 || v.Entries[0].Status != tc.want || (v.Ready == 1) != (tc.want == "pending") {
				t.Fatalf("plan: %+v %v", v, err)
			}
			if v.Ready == 0 {
				if _, err := a.ShareApplyPlan(v.ID); err == nil {
					t.Fatal("review-only plan applied")
				}
				if _, err := os.Stat(path); err != nil {
					t.Fatal(err)
				}
			}
		})
	}
	for _, name := range []string{"bundle/manifest.xml", "notmanifest.xml", "plugin.xml"} {
		dir := t.TempDir()
		file := filepath.Join(dir, "ordinary.zip")
		if err := shareZip(file, func(z *zip.Writer) error {
			if err := shareZipFile(z, name, strings.NewReader(cleanupFixtureXML)); err != nil {
				return err
			}
			if err := shareZipFile(z, "bundle/abdata/a.csv", strings.NewReader("a")); err != nil {
				return err
			}
			return shareZipFile(z, "public/other.png", strings.NewReader("image"))
		}); err != nil {
			t.Fatal(err)
		}
		a := storageTestApp(root)
		p, err := a.SharePreviewOrganization(ShareOrganizeOptions{Mode: "cleanup", Source: dir, Output: t.TempDir(), Normalize: true, Move: true, SkipArchives: true})
		if err != nil || p.Ready != 0 || p.Mods != 0 {
			t.Fatalf("%s claimed as mod %+v %v", name, p, err)
		}
	}
}

func TestShareCleanupV2ArchiveFiltering(t *testing.T) {
	source := filepath.Join(t.TempDir(), "KK Backup", "Downloads")
	storageTestWrite(t, filepath.Join(source, "ordinary.7z"), "archive")
	storageTestWrite(t, filepath.Join(source, "KKS cards.7z"), "archive")
	for name, member := range map[string]string{
		"ordinary.zip": "readme.txt",
		"bundle.zip":   "mods/item.ZIPMOD",
		"恋活.zip":       "notes.txt",
	} {
		if err := shareZip(filepath.Join(source, name), func(z *zip.Writer) error {
			return shareZipFile(z, member, strings.NewReader("archive member"))
		}); err != nil {
			t.Fatal(err)
		}
	}
	app := storageTestApp(t.TempDir())
	view, err := app.SharePreviewOrganization(ShareOrganizeOptions{
		Mode: "cleanup", Source: source, Output: t.TempDir(), Recursive: true,
		Move: true, Strict: true, Normalize: true, SkipArchives: true,
	})
	if err != nil || view.Ready != 3 || view.Ignored != 2 || view.Mods != 0 {
		t.Fatalf("archive plan: %+v, %v", view, err)
	}
	result, err := app.ShareApplyPlan(view.ID)
	if err != nil || result.Moved != 3 || result.Normalized != 0 || result.Errors != 0 {
		t.Fatalf("archive result: %+v, %v", result, err)
	}
	for _, name := range []string{"ordinary.zip", "ordinary.7z"} {
		if _, err := os.Stat(filepath.Join(source, name)); err != nil {
			t.Fatal(err)
		}
	}
	for _, name := range []string{"bundle.zip", "KKS cards.7z", "恋活.zip"} {
		if _, err := os.Stat(filepath.Join(view.Output, "其他文件", "压缩包", name)); err != nil {
			t.Fatal(err)
		}
	}
}

func TestShareCleanupRechecksDirectoryBeforePacking(t *testing.T) {
	source, output := t.TempDir(), t.TempDir()
	folder := filepath.Join(source, "mixed")
	storageTestWrite(t, filepath.Join(folder, "manifest.xml"), cleanupFixtureXML)
	storageTestWrite(t, filepath.Join(folder, "abdata", "a.unity3d"), "bundle")
	a := storageTestApp(t.TempDir())
	p, err := a.SharePreviewOrganization(ShareOrganizeOptions{Mode: "cleanup", Source: source, Output: output, Normalize: true, Move: true, Recursive: true})
	if err != nil || p.Ready != 1 {
		t.Fatal(p, err)
	}
	storageTestWrite(t, filepath.Join(folder, "Scene Data", "movie.mp4"), "new")
	result, err := a.ShareApplyPlan(p.ID)
	if err != nil || result.Errors != 1 || result.Packed != 0 || result.Moved != 0 {
		t.Fatal(result, err)
	}
	if _, err := os.Stat(filepath.Join(output, "Mod", "mixed.zipmod")); !os.IsNotExist(err) {
		t.Fatal("unexpected mixed ZIPMOD")
	}
	for _, path := range []string{"Scene Data/movie.mp4", "manifest.xml", "abdata/a.unity3d"} {
		if _, err := os.Stat(filepath.Join(folder, path)); err != nil {
			t.Fatal(err)
		}
	}
	resume, err := a.ShareRestoreCleanup(result.Manifest)
	if err != nil || resume.Ready != 0 || len(resume.Entries) != 1 || resume.Entries[0].Status != "review" {
		t.Fatal(resume, err)
	}
}

func TestShareTransferProgress(t *testing.T) {
	a := &App{}
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	const size = int64(14 << 30)
	plan := &sharePlan{SharePlanView: SharePlanView{Entries: []ShareEntry{{Status: "pending", Bytes: size, Source: "bundle"}, {Status: "review", Bytes: size}}}}
	ctx, meter := a.share.trackPlan(ctx, plan)
	meter.next(&plan.Entries[0], 1, 1)
	reader := shareStream(ctx, bytes.NewReader(make([]byte, 8192)), "pack", "abdata/a.unity3d", size)
	if _, err := io.CopyN(io.Discard, reader, 4096); err != nil {
		t.Fatal(err)
	}
	meter.start = time.Now().Add(-time.Second)
	got := a.ShareProgress()
	v := got.Transfer
	if got.Current != 1 || got.File != "bundle" || v == nil || v.Total != size || v.Read != 4096 || v.Processed != 4096 || v.Rate <= 0 || v.Stage != "pack" || v.Member != "abdata/a.unity3d" {
		t.Fatalf("midstream=%+v %+v", got, v)
	}
	if _, err := io.Copy(io.Discard, shareStream(ctx, strings.NewReader("verify"), "target", "a", 6)); err != nil {
		t.Fatal(err)
	}
	if next := a.ShareProgress().Transfer; next.Processed != 4096 || next.Read != 6 || next.Stage != "target" {
		t.Fatal(next)
	}
	cancel()
	if _, err := reader.Read(make([]byte, 4)); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}
