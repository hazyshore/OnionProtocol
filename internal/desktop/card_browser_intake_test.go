package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func intakeFixture(t *testing.T) (*App, string, string) {
	t.Helper()
	r, _, _, root := modFixture(t)
	a := &App{library: newLibrary(t.TempDir()), repository: r}
	a.archive.tool = testSevenZipPath()
	if a.archive.tool == "" {
		t.Skip("7-Zip unavailable")
	}
	input := filepath.Join(root, "角色与附件")
	if err := os.Mkdir(input, 0700); err != nil {
		t.Fatal(err)
	}
	completionTestCard(t, filepath.Join(input, "character.png"), []completionRequirement{{GUID: "com.hair"}}, nil)
	completionFixtureMod(t, filepath.Join(input, "hair.zipmod"), "com.hair")
	completionFixtureMod(t, filepath.Join(input, "other.zipmod"), "com.notused")
	write := indexTestWriter(t, input)
	write("ordinary.png", "")
	write("male.png", string(browserCharacterWithParameter("【KoiKatuCharaSun】", []byte("\x81\xa3sex\x00"))))
	if err := os.WriteFile(filepath.Join(input, "ignore.dll"), []byte("not for extraction"), 0600); err != nil {
		t.Fatal(err)
	}
	return a, root, input
}
func intakePack(t *testing.T, a *App, root, extension string) string {
	t.Helper()
	archive := filepath.Join(root, "收录测试."+extension)
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	if extension == "rar" {
		winrar, _ := filepath.Abs("../../third_party/winrar/WinRAR.exe")
		if _, err := os.Stat(winrar); err != nil {
			t.Skip("WinRAR unavailable")
		}
		cmd := upgradeHiddenCommand(ctx, winrar, "a", "-inul", "-ibck", "-y", "-r", archive, "角色与附件")
		cmd.Dir = root
		if err := cmd.Run(); err != nil {
			t.Fatal(err)
		}
	} else {
		if _, err := runArchiveTool(ctx, a.archive.tool, root, "a", "-y", archive, "角色与附件"); err != nil {
			t.Fatal(err)
		}
	}
	return archive
}
func TestCardBrowserIntakeArchives(t *testing.T) {
	for _, ext := range []string{"zip", "7z", "rar"} {
		t.Run(ext, func(t *testing.T) {
			a, root, input := intakeFixture(t)
			path := intakePack(t, a, root, ext)
			p, err := a.PreviewCardIntake([]string{path}, "")
			if err != nil || len(p.Cards) != 2 || len(p.Mods) != 2 || p.Ignored != 1 {
				t.Fatalf("preview %+v: %v", p, err)
			}
			temp := a.intake.job.archives.dir
			if _, err := os.Stat(filepath.Join(filepath.Dir(p.Cards[0].input.path()), "ignore.dll")); !os.IsNotExist(err) {
				t.Fatal("extracted unrelated file")
			}
			ids := []string{}
			for _, card := range p.Cards {
				if card.File == "character.png" && (len(card.Mods) != 1 || p.Mods[card.Mods[0]].GUID != "com.hair") {
					t.Fatalf("wrong match: %+v", card)
				}
				if card.File == "male.png" && card.Category != filepath.Join("KKS", "角色卡", "男性") {
					t.Fatal(card.Category)
				}
				ids = append(ids, card.ID)
				recorder := httptest.NewRecorder()
				a.intake.ServeHTTP(recorder, httptest.NewRequest("GET", "/card-intake/"+p.ID+"/"+card.ID, nil))
				if recorder.Code != 200 || !bytes.HasPrefix(recorder.Body.Bytes(), []byte("\x89PNG")) {
					t.Fatal("missing preview")
				}
			}
			target := t.TempDir()
			result, err := a.ApplyCardIntake(p.ID, ids, target, "category", true)
			if err != nil || result.Cards != 2 || result.Mods != 1 || len(result.Warnings) != 0 {
				t.Fatalf("apply %+v: %v", result, err)
			}
			for _, card := range p.Cards {
				got, err := os.ReadFile(filepath.Join(target, card.Category, card.File))
				original, _ := os.ReadFile(filepath.Join(input, card.File))
				if err != nil || !bytes.Equal(got, original) {
					t.Fatal("changed card", err)
				}
			}
			if _, err := os.Stat(filepath.Join(target, "KK", "mods", "Fixture", "hair.zipmod")); err != nil {
				t.Fatal(err)
			}
			if _, err := os.Stat(temp); !os.IsNotExist(err) {
				t.Fatal("temporary files remain")
			}
			if _, err := os.Stat(path); err != nil {
				t.Fatal(err)
			}
			if _, err := a.ApplyCardIntake(p.ID, ids, target, "category", true); err == nil {
				t.Fatal("plan replay")
			}
			a.library.open(upgradeLongPath(target), false)
			waitForScan(t, a.library)
			found := a.CardBrowserList("character.png", "character", "name", "", true)
			if found.Total != 1 {
				t.Fatalf("missing library card: %+v", found.Cards)
			}
			info, err := a.CardBrowserFocus(found.Cards[0].ID, 1)
			if err != nil {
				t.Fatal(err)
			}
			plan, err := a.PreviewCardModImport(info.ImportID, nil, true)
			if err != nil || len(plan.Groups) != 1 || plan.Groups[0].GUID != "com.hair" {
				t.Fatal("nearby handoff", plan, err)
			}
		})
	}
}

func TestCardBrowserIntakeSelection(t *testing.T) {
	a, root, input := intakeFixture(t)
	archive := intakePack(t, a, root, "zip")
	target := t.TempDir()
	p, err := a.PreviewCardIntake([]string{archive}, "")
	if err != nil || len(p.Cards) != 2 {
		t.Fatal(p, err)
	}
	temp := a.intake.job.archives.dir
	a.CancelCardIntake()
	if _, err := os.Stat(temp); !os.IsNotExist(err) {
		t.Fatal("cancel retained workspace")
	}
	for i := 0; i < 2; i++ {
		p, err = a.PreviewCardIntake([]string{input}, "")
		if err != nil || len(p.Cards) != 2 {
			t.Fatal(p, err)
		}
		var id string
		for _, c := range p.Cards {
			if c.File == "male.png" {
				id = c.ID
			}
		}
		result, err := a.ApplyCardIntake(p.ID, []string{id}, target, "package", true)
		if err != nil || result.Cards != 1-i || result.Mods != 0 || result.Skipped != i {
			t.Fatal(result, err)
		}
	}
	if _, err := os.Stat(filepath.Join(target, "角色与附件", "卡片", "male.png")); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(target, "角色与附件", "卡片", "character.png")); !os.IsNotExist(err) {
		t.Fatal("unselected card copied")
	}
	write := indexTestWriter(t, target)
	write("character.png", "KoiKatuClothes")
	before, _ := os.ReadFile(filepath.Join(target, "character.png"))
	p, err = a.PreviewCardIntake([]string{filepath.Join(input, "character.png")}, "")
	if err != nil || len(p.Cards) != 1 {
		t.Fatal(err)
	}
	r, err := a.ApplyCardIntake(p.ID, []string{p.Cards[0].ID}, target, "flat", false)
	after, _ := os.ReadFile(filepath.Join(target, "character.png"))
	if err != nil || r.Cards != 1 || !bytes.Equal(before, after) {
		t.Fatal("clobbered same-name file", r, err)
	}
}

func TestCardBrowserIntakeUnsafe(t *testing.T) {
	a, root, _ := intakeFixture(t)
	path := filepath.Join(root, "unsafe.zip")
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(f)
	w, _ := z.Create("../outside.png")
	w.Write([]byte("unexpected"))
	z.Close()
	f.Close()
	p, err := a.PreviewCardIntake([]string{path}, "")
	if err != nil || len(p.Cards) != 0 || len(p.Warnings) == 0 {
		t.Fatalf("unsafe: %+v %v", p, err)
	}
	a.CancelCardIntake()
	if _, err := os.Stat(filepath.Join(root, "outside.png")); !os.IsNotExist(err) {
		t.Fatal("unsafe extraction")
	}
}

func TestCardBrowserIntakePasswordAndBatch(t *testing.T) {
	a, root, _ := intakeFixture(t)
	locked := filepath.Join(root, "密码.7z")
	if _, err := runArchiveTool(t.Context(), a.archive.tool, root, "a", "-y", "-mhe=on", "-psample", locked, "角色与附件"); err != nil {
		t.Fatal(err)
	}
	plain := intakePack(t, a, root, "zip")
	p, err := a.PreviewCardIntake([]string{locked, plain}, "")
	if err != nil || len(p.Cards) != 2 || len(p.Warnings) != 1 || strings.Contains(p.Warnings[0], "sample") {
		t.Fatalf("partial preview: %+v %v", p, err)
	}
	previous := a.intake.job.archives.dir
	p, err = a.PreviewCardIntake([]string{locked, plain}, "sample")
	if err != nil || len(p.Cards) != 4 || len(p.Mods) != 4 || len(p.Warnings) != 0 {
		t.Fatal(p, err)
	}
	if _, err := os.Stat(previous); !os.IsNotExist(err) {
		t.Fatal("previous extraction remains")
	}
	var ids []string
	for _, card := range p.Cards {
		if card.File == "character.png" {
			if len(card.Mods) != 1 || p.Mods[card.Mods[0]].input.root != card.input.root {
				t.Fatal("picked another package's Mod", card.Mods)
			}
			ids = append(ids, card.ID)
		}
	}
	if _, err := a.ApplyCardIntake(p.ID, ids, a.repository.configuredPath("kk_mods"), "flat", true); err == nil {
		t.Fatal("wrote to game Mods")
	}
	out, err := a.ApplyCardIntake(p.ID, ids, t.TempDir(), "package", true)
	if err != nil || out.Cards != 2 || out.Mods != 2 {
		t.Fatal(out, err)
	}
}

func TestCardBrowserModArchiveDrop(t *testing.T) {
	a, root, input := intakeFixture(t)
	path := intakePack(t, a, root, "7z")
	a.library.open(upgradeLongPath(input), false)
	waitForScan(t, a.library)
	found := a.CardBrowserList("character.png", "character", "name", "", true)
	info, err := a.CardBrowserFocus(found.Cards[0].ID, 1)
	if err != nil {
		t.Fatal(err)
	}
	p, err := a.PreviewCardModImport(info.ImportID, []string{path}, false)
	if err != nil || len(p.Groups) != 1 || p.Unrelated != 1 {
		t.Fatal(p, err)
	}
	o := p.Groups[0].Options[0]
	if !strings.Contains(o.Path, ".7z › ") {
		t.Fatal("missing original source", o.Path)
	}
	tmp := a.cardModImports.plan.archives.dir
	r, err := a.ApplyCardModImport(p.ID, []string{o.ID})
	if err != nil || r.Count != 1 {
		t.Fatal(r, err)
	}
	if _, err := os.Stat(tmp); !os.IsNotExist(err) {
		t.Fatal("temporary directory remains")
	}
}
