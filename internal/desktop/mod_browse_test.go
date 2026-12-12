package desktop

import (
	"context"
	"fmt"
	"testing"
)

func TestModBrowseFiltersAndPaginatesSharedIndex(t *testing.T) {
	repo, _, _, _ := modFixture(t)
	ctx := context.Background()
	db, err := repo.connection()
	if err != nil {
		t.Fatal(err)
	}
	const insert = `INSERT INTO zipmod_global_index
		(source_key,guid,primary_guid,name,version,author,enabled,path,file_name,migration_guids,payload,updated_at)
		VALUES (?,?,?,?,?,?,?,?,?,?,'{}',1)`
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	for i := 0; i < modBrowsePageSize+5; i++ {
		guid := fmt.Sprintf("fixture.%03d", i)
		if _, err := tx.Exec(insert, "kk_mods", guid, guid, "Sample", fmt.Sprintf("1.%d", i+1), "Maker",
			1, fmt.Sprintf("C:/mods/%d.zipmod", i), guid+".zipmod", "[]"); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := tx.Exec(insert, "mod_repository", "fixture.000", "fixture.000", "Late entry",
		"1.10", "Artist_100%", 0, "C:/stash/late.zipmod", "coastal.zipmod.disabled", `["legacy.name"]`); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(`INSERT INTO zipmod_global_compatibility(source_key, payload, updated_at) VALUES (?, ?, 1), (?, ?, 1)`,
		"kk_mods", rawModJSON(ModCompatibility{Issues: []ModIssue{
			{GUID: "fixture.000", Path: `C:\MODS\0.zipmod`, Severity: "warning"},
			{GUID: "fixture.001", Severity: "critical"},
			{GUID: "fixture.002", Severity: "info"},
		}}), "mod_repository", "{invalid legacy payload"); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}

	browse := func(query ModBrowseQuery) ModBrowsePage {
		t.Helper()
		page, err := repo.browsePage(ctx, query)
		if err != nil {
			t.Fatal(err)
		}
		return page
	}
	first := browse(ModBrowseQuery{Sort: "version", Descending: true})
	if first.Indexed != modBrowsePageSize+6 || len(first.Sources) != 2 || len(first.Rows) != modBrowsePageSize {
		t.Fatalf("first page: count %d, sources %v, rows %d", first.Indexed, first.Sources, len(first.Rows))
	}
	if first.Rows[0].Version != fmt.Sprintf("1.%d", modBrowsePageSize+5) {
		t.Fatalf("first version = %q", first.Rows[0].Version)
	}
	last := browse(ModBrowseQuery{Source: "kk_mods", Page: 99})
	if last.Page != 1 || last.Total != modBrowsePageSize+5 || len(last.Rows) != 5 || last.Rows[0].GUID != fmt.Sprintf("fixture.%03d", modBrowsePageSize) {
		t.Fatalf("last page: %+v", last)
	}
	if last.Rows[0].Source != "kk_mods（游戏目录）" {
		t.Fatalf("game directory label = %q", last.Rows[0].Source)
	}
	for _, term := range []string{"late entry", "legacy.name", "Artist_100%", "coastal.zipmod"} {
		page := browse(ModBrowseQuery{Status: "disabled", Search: term})
		if page.Total != 1 || page.Rows[0].GUID != "fixture.000" || page.Rows[0].Enabled {
			t.Fatalf("search %q: %+v", term, page)
		}
	}
	if page := browse(ModBrowseQuery{Search: "%_"}); page.Total != 0 {
		t.Fatalf("literal wildcard search: %+v", page)
	}
	issues := browse(ModBrowseQuery{Status: "issue"})
	if issues.Total != 2 || issues.Rows[0].Issue != "warning" || issues.Rows[1].Issue != "critical" {
		t.Fatalf("issue filter: %+v", issues)
	}
	if page := browse(ModBrowseQuery{Status: "issue", Source: "mod_repository"}); page.Total != 0 {
		t.Fatalf("issue from another source leaked into filter: %+v", page)
	}
}
