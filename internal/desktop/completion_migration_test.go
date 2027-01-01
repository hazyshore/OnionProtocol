package desktop

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func migrationFixture(t *testing.T, dir, name, guid, rules string) {
	t.Helper()
	writeFixtureMod(t, filepath.Join(dir, name), `<manifest schema-ver="1"><guid>`+guid+`</guid><migrationInfo>`+rules+`</migrationInfo></manifest>`, map[string][]byte{})
}

func TestCompletionMigrationCardFocusAndImport(t *testing.T) {
	a, id, _, store, game := cardImportFixture(t, "old.package")
	migrationFixture(t, game, "rules.zipmod", "pack.rules", `<info migrationType="MigrateAll" guidOld="old.package" guidNew="new.package"/>`)
	completionFixtureMod(t, filepath.Join(store, "replacement.zipmod"), "new.package")
	if _, err := a.repository.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	focus, err := a.CardBrowserFocus(id, 1)
	if err != nil || len(focus.Mods) != 1 || focus.Mods[0].State != "repository" || focus.Mods[0].ResolvedGUID != "new.package" {
		t.Fatalf("repository: %+v %v", focus, err)
	}
	plan, err := a.PreviewCardModImport(focus.ImportID, nil, false)
	if err != nil || len(plan.Groups) != 1 || plan.Groups[0].GUID != "old.package" || len(plan.Groups[0].Options) != 1 {
		t.Fatalf("preview: %+v %v", plan, err)
	}
	result, err := a.ApplyCardModImport(plan.ID, []string{plan.Groups[0].Options[0].ID})
	if err != nil || result.Count != 1 {
		t.Fatalf("import: %+v %v", result, err)
	}
	focus, err = a.CardBrowserFocus(id, 2)
	if err != nil || len(focus.Mods) != 1 || focus.Mods[0].State != "installed" || focus.Mods[0].GUID != "old.package" || focus.Mods[0].ResolvedGUID != "new.package" {
		t.Fatalf("installed: %+v %v", focus, err)
	}
}

func TestCompletionStandaloneMigration(t *testing.T) {
	r, game, repo, cards := modFixture(t)
	app := &App{repository: r, library: newLibrary(t.TempDir())}
	migrationFixture(t, game, "rules.zipmod", "pack.rules", `
 <info migrationType="MigrateAll" guidOld="Old.Full" guidNew="new.full"/>
 <info category="ao_head" idOld="0042" idNew="54" guidOld="old.part" guidNew="new.part"/>
 <info migrationType="MigrateAll" guidOld="old.absent" guidNew="new.absent"/>
 <info migrationType="MigrateAll" guidOld="old.store" guidNew="new.store"/>
 <info migrationType="MigrateAll" guidOld="old.off" guidNew="new.off"/>
 <info migrationType="MigrateAll" guidOld="old.conflict" guidNew="new.part"/>
 <info migrationType="MigrateAll" guidOld="old.conflict" guidNew="new.full"/>
 <info migrationType="StripAll" guidOld="old.strip"/>`)
	completionFixtureMod(t, filepath.Join(game, "full.zipmod"), "new.full")
	completionFixtureMod(t, filepath.Join(game, "part.zipmod"), "new.part")
	completionFixtureMod(t, filepath.Join(game, "off.zi_"), "new.off")
	completionFixtureMod(t, filepath.Join(repo, "new.zipmod"), "new.store")
	migrationFixture(t, game, "inactive.zi_", "inactive.rules", `<info migrationType="MigrateAll" guidOld="old.disabled" guidNew="new.full"/>`)
	path := filepath.Join(cards, "sample.png")
	reqs := []completionRequirement{{GUID: "old.full"}, {GUID: "old.part", Category: "122", Slot: "42"}, {GUID: "old.absent"}, {GUID: "old.store"}, {GUID: "old.off"}, {GUID: "old.conflict"}, {GUID: "old.strip"}, {GUID: "old.disabled"}}
	completionTestCard(t, path, reqs, nil)
	if _, err := r.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	check := func() CompletionReport {
		t.Helper()
		out, err := app.CompletionCheck([]CompletionCard{{Path: path, Game: "kk"}})
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	report := check()
	rows := completionFixtureRows(report)
	for _, guid := range []string{"old.full", "old.part"} {
		item := rows[guid]
		if item.Local != "installed" || item.ResolvedGUID != "new"+guid[3:] || item.cloudCheckable() || !strings.Contains(item.Diagnostic, "→") || filepath.Base(item.ModPath) == "rules.zipmod" {
			t.Fatalf("%s: %+v", guid, item)
		}
	}
	for _, guid := range []string{"old.absent", "old.off", "old.strip", "old.conflict", "old.disabled"} {
		if rows[guid].Local != "not_found" {
			t.Fatalf("false positive for %s: %+v", guid, rows[guid])
		}
	}
	store := rows["old.store"]
	if store.Local != "available" || store.ResolvedGUID != "new.store" || !store.copyable() {
		t.Fatalf("store: %+v", store)
	}
	copied, err := app.CompletionCopy(report.ID, []string{store.ID}, true)
	if err != nil || copied.Count != 1 || len(copied.Warnings) != 0 {
		t.Fatalf("copy: %d %v %v", copied.Count, copied.Warnings, err)
	}
	if row := completionFixtureRows(check())["old.store"]; row.Local != "installed" || row.ResolvedGUID != "new.store" {
		t.Fatalf("after copy: %+v", row)
	}
	keys, err := app.completionCatalogFor(t.Context(), false, []string{"old.full"})
	if err != nil || len(keys.lookup(reqs[0], "kk").installed) != 1 {
		t.Fatalf("card focus did not see target: %v", err)
	}
	if err := os.Remove(filepath.Join(game, "full.zipmod")); err != nil {
		t.Fatal(err)
	}
	if item := completionFixtureRows(check())["old.full"]; item.Local != "not_found" {
		t.Fatalf("missing replacement: %+v", item)
	}
}

func TestCompletionMigrationScopes(t *testing.T) {
	r, game, repo, cards := modFixture(t)
	app := &App{repository: r}
	migrationFixture(t, game, "new.zipmod", "new.package", `
 <info guidOld="old.slots" category="ao_head" idOld="42" idNew="54"/>
 <info guidOld="old.slots" category="ao_head" idOld="43" idNew="55"/>
 <info migrationType="MigrateAll" guidOld="old.all"/>`)
	migrationFixture(t, repo, "store.zipmod", "new.store", `<info guidOld="old.store" category="ao_head" idOld="42" idNew="54"/>`)
	slot := func(category, number string) completionRequirement {
		return completionRequirement{GUID: "old.slots", Category: category, Slot: number}
	}
	var queue []CompletionCard
	for name, reqs := range map[string][]completionRequirement{
		"one": {slot("122", "42")}, "two": {slot("122", "42"), slot("122", "43")},
		"partial": {slot("122", "42"), slot("122", "99")}, "other": {slot("121", "42")}, "unknown": {{GUID: "old.slots"}},
		"all": {{GUID: "old.all"}}, "repo": {{GUID: "old.store", Category: "122", Slot: "42"}}, "invalid": {{GUID: "old.store", Category: "122", Slot: "99"}},
	} {
		path := filepath.Join(cards, name+".png")
		completionTestCard(t, path, reqs, nil)
		queue = append(queue, CompletionCard{Path: path, Game: "kk"})
	}
	if _, err := r.build(t.Context()); err != nil {
		t.Fatal(err)
	}
	for pass := range 3 {
		if pass == 2 {
			cfg := filepath.Join(filepath.Dir(game), "BepInEx", "config")
			if err := os.MkdirAll(cfg, 0700); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(cfg, "com.bepis.bepinex.sideloader.cfg"), []byte("Migration enabled = false"), 0600); err != nil {
				t.Fatal(err)
			}
		}
		report, err := app.CompletionCheck(queue)
		if err != nil || len(report.Rows) != len(queue) {
			t.Fatalf("pass %d: %v %d", pass, err, len(report.Rows))
		}
		for _, row := range report.Rows {
			want := "not_found"
			if pass != 2 {
				switch row.Card {
				case "one.png", "two.png", "all.png":
					want = "installed"
				case "repo.png":
					want = "available"
				}
			}
			if row.Local != want {
				t.Fatalf("pass %d want %s: %+v", pass, want, row)
			}
		}
	}
}
