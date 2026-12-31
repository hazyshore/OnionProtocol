package desktop

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestShareScanLargeCharacter(t *testing.T) {
	const texture = 120 << 20
	head, tail := sceneResolverFixture(texture)
	file := &sparseScene{prefix: head, suffix: tail, length: int64(len(head) + texture + len(tail))}
	guids, err := organizationGUIDs(t.Context(), io.NewSectionReader(file, 0, file.length), "character")
	if err != nil || !guids["com.fixture.embedded"] || file.read > 2<<20 {
		t.Fatalf("oversized character: %v, %v, read %d bytes", guids, err, file.read)
	}
}

func TestShareScanCacheOptionsAndChanges(t *testing.T) {
	a := storageTestApp(t.TempDir())
	source, output := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, source)
	write("a.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x81\xa3sex\x00"))))
	write("b.png", "\x051.0.0\x00\x00\x00\x00<vMdAnimEnabled='True'/>")
	options := ShareOrganizeOptions{Mode: "cleanup", Source: source, Output: output}
	preview := func() SharePlanView {
		t.Helper()
		p, err := a.SharePreviewOrganization(options)
		if err != nil || p.Cards != 2 {
			t.Fatalf("preview: %+v, %v", p, err)
		}
		return p
	}
	first := preview()
	key := filepath.Join(source, "a.png")
	original := a.share.cards[key]
	if original.meta == nil || original.gender != "male" || strings.Contains(first.Entries[1].Target, "动态姿势") {
		t.Fatal("initial classification")
	}
	options.SplitScene = true
	options.Output = t.TempDir()
	second := preview()
	if a.share.cards[key].meta != original.meta || !strings.HasPrefix(second.Entries[0].Target, options.Output) || !strings.Contains(second.Entries[1].Target, "动态姿势") {
		t.Fatalf("cache reused stale grouping: %+v", second.Entries)
	}
	write("a.png", string(browserCharacterWithParameter("【KoiKatuChara】", []byte("\x81\xa3sex\x01"))))
	changed := original.modified.Add(time.Minute)
	if err := os.Chtimes(key, changed, changed); err != nil {
		t.Fatal(err)
	}
	options.SplitScene = false
	third := preview()
	if !strings.Contains(third.Entries[0].Target, "女性") || strings.Contains(third.Entries[1].Target, "动态姿势") {
		t.Fatal(third.Entries)
	}
	options.Mode = "repository"
	options.Package.Layout = "centralized"
	fourth := preview()
	if fourth.Entries[0].Reason != "female" || !strings.Contains(fourth.Entries[1].Target, "动态姿势") {
		t.Fatal(fourth.Entries)
	}
}

func TestShareOrganizationPagesAndCommit(t *testing.T) {
	a := storageTestApp(t.TempDir())
	source, output := t.TempDir(), t.TempDir()
	write := indexTestWriter(t, source)
	for i := 0; i < organizationPageSize+1; i++ {
		write(fmt.Sprintf("card-%04d.png", i), "KoiKatuClothes")
	}
	options := ShareOrganizeOptions{Mode: "repository", Source: source, Output: output, Package: SharePackageOptions{Layout: "centralized"}}
	plan, err := a.SharePreviewOrganization(options)
	if err != nil || plan.Total != organizationPageSize+1 || plan.Ready != plan.Total || len(plan.Entries) != organizationPageSize {
		t.Fatalf("preview: %d/%d %v", len(plan.Entries), plan.Total, err)
	}
	last := func(status string) {
		t.Helper()
		rows, e := a.ShareOrganizationPage(plan.ID, organizationPageSize)
		if e != nil || len(rows) != 1 || rows[0].Status != status || rows[0].Name != fmt.Sprintf("card-%04d.png", organizationPageSize) {
			t.Fatalf("last page: %+v, %v", rows, e)
		}
	}
	last("pending")
	for _, offset := range []int{-1, plan.Total} {
		if _, err := a.ShareOrganizationPage(plan.ID, offset); err == nil {
			t.Fatal("accepted invalid offset")
		}
	}
	result, err := a.ShareApplyPlan(plan.ID)
	if err != nil || result.Copied != plan.Total || len(result.Entries) != organizationPageSize {
		t.Fatalf("apply: %d %v", result.Copied, err)
	}
	last("copied")
	if _, err := a.ShareApplyPlan(plan.ID); err == nil {
		t.Fatal("replayed completed plan")
	}
	if _, err := a.SharePreviewOrganization(options); err != nil {
		t.Fatal(err)
	}
	if _, err := a.ShareOrganizationPage(plan.ID, 0); err == nil {
		t.Fatal("expired page remained available")
	}
}

func TestShareScanCancelAndOrder(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	scan := &organizationScan{ctx: ctx, workers: 4, state: &shareState{}}
	files := make([]shareInputFile, 120)
	for i := range files {
		files[i].rel = fmt.Sprint(i)
	}
	done := 0
	err := scanOrganizationFiles(scan, files, func(f shareInputFile) string { return f.rel }, func(f shareInputFile, result string) {
		if result != fmt.Sprint(done) || f.rel != result {
			t.Fatalf("unexpected result: %s at %d", result, done)
		}
		done++
		if done == 7 {
			cancel()
		}
	})
	if !errors.Is(err, context.Canceled) || done != 7 {
		t.Fatalf("cancellation: %d, %v", done, err)
	}
}
