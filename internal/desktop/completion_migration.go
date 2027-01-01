package desktop

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
)

// Migration declarations can live in a third zipmod (Sideloader Modpack
// Migration Info). Such a file is a rule owner, not the missing asset.
type completionMigrations struct {
	disabled bool
	typed    map[string]bool
	rules    previewCatalog
	self     map[string][]completionRepoMigration
}

type completionRepoMigration struct {
	mod   modManifest
	rules *previewCatalog
}

type completionRuleOwner struct {
	mod modManifest
	doc previewManifest
}
type completionMigrationCache struct {
	mu      sync.Mutex
	db      *sql.DB
	sources map[string]ModSource
	owners  map[string][]completionRuleOwner
}

// Existing indexes already flag files with migration_pairs. Read their
// manifests for the category and both slot IDs, which older indexes omit.
// Reuse the result across card previews until the source is updated.
func (cache *completionMigrationCache) source(ctx context.Context, db *sql.DB, source ModSource, duplicates []modManifest) ([]completionRuleOwner, error) {
	cache.mu.Lock()
	defer cache.mu.Unlock()
	if cache.db != db {
		cache.db = db
		cache.sources = map[string]ModSource{}
		cache.owners = map[string][]completionRuleOwner{}
	}
	if cache.sources[source.Key] == source && source.Updated != 0 {
		return cache.owners[source.Key], nil
	}
	// Consider the installed winner even if only an older duplicate has rules.
	var duplicateIDs []string
	for _, m := range duplicates {
		if m.Enabled && len(m.Pairs) > 0 {
			duplicateIDs = append(duplicateIDs, m.GUID)
		}
	}
	rows, err := db.QueryContext(ctx, `SELECT payload FROM zipmod_global_index WHERE source_key=? AND guid=primary_guid AND enabled=1
		AND (instr(payload,'"guidOld"')>0 OR guid IN (SELECT value FROM json_each(?))) ORDER BY guid`, source.Key, rawModJSON(duplicateIDs))
	if err != nil {
		return nil, err
	}
	var manifests []modManifest
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			rows.Close()
			return nil, err
		}
		var m modManifest
		if json.Unmarshal([]byte(raw), &m) == nil {
			manifests = append(manifests, m)
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	manifests = append(manifests, duplicates...)
	var owners []completionRuleOwner
	preferred := map[string][]modManifest{}
	if source.Game != "repository" {
		for _, m := range manifests {
			if m.Enabled && sameModPath(m.Root, source.Root) && cardModCompatible(m, source.Game) {
				preferred[m.GUID] = append(preferred[m.GUID], m)
			}
		}
	}
	for _, m := range manifests {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		if !m.Enabled || m.GUID == "" || len(m.Pairs) == 0 || !sameModPath(m.Root, source.Root) {
			continue
		}
		doc := readSideloaderManifest(m)
		if len(doc.Rules) > 0 {
			if group := preferred[m.GUID]; source.Game != "repository" && (len(group) == 0 || preferredKKMod(group).Path != m.Path) {
				m.Enabled = false // Suppress its untyped aliases, but do not activate its rules.
			}
			owners = append(owners, completionRuleOwner{m, doc})
		}
	}
	cache.sources[source.Key], cache.owners[source.Key] = source, owners
	return owners, nil
}

func (a *App) loadCompletionMigrations(ctx context.Context, db *sql.DB, sources []ModSource, c completionCatalog, keys []string) ([]string, error) {
	requested := map[string]bool{}
	for _, key := range keys {
		requested[key] = true
	}
	needed := map[string]bool{}
	for _, src := range sources {
		idx := c[src.Key]
		if idx == nil {
			continue
		}
		m := &idx.migration
		if src.Game == "kk" || src.Game == "kks" {
			root := a.repository.configuredPath(src.Game + "_root")
			if root == "" {
				root = filepath.Dir(src.Root)
			}
			m.disabled = !previewMigrationEnabled(root)
			if m.disabled {
				continue
			}
		}
		owners, err := a.completion.migrations.source(ctx, db, src, idx.migrationOwners)
		idx.migrationOwners = nil
		if err != nil {
			return nil, err
		}
		m.rules.rules = map[previewID]previewID{}
		m.typed = map[string]bool{}
		m.self = map[string][]completionRepoMigration{}
		for _, owner := range owners {
			info := owner.mod
			relevant := keys == nil
			for _, r := range owner.doc.Rules {
				from := strings.ToLower(strings.TrimSpace(r.From))
				m.typed[from] = true
				if requested[from] {
					relevant = true
					target := strings.ToLower(strings.TrimSpace(r.To))
					if target == "" {
						target = info.GUID
					}
					needed[target] = true
				}
			}
			if !relevant || !info.Enabled {
				continue
			}
			if size, err := completionStat(info.Path); err != nil || info.Size > 0 && size != info.Size {
				continue
			}
			if src.Game == "repository" {
				// An external rule file cannot redirect the game on its own. Only
				// self-contained replacements are usable without an installed rule.
				catalog := &previewCatalog{rules: map[previewID]previewID{}}
				catalog.addRules(info.GUID, owner.doc)
				seen := map[string]bool{}
				for from, to := range catalog.rules {
					if to.guid == info.GUID && !seen[from.guid] {
						m.self[from.guid] = append(m.self[from.guid], completionRepoMigration{info, catalog})
						seen[from.guid] = true
					}
				}
			} else {
				m.rules.addRules(info.GUID, owner.doc)
			}
		}
	}
	// Card focus queries only requested GUIDs and their possible destinations.
	for key := range needed {
		if !requested[key] {
			keys = append(keys, key)
		}
	}
	return keys, nil
}

func completionRedirect(rules *previewCatalog, req completionRequirement) (completionRequirement, bool) {
	category := previewCategory(strings.TrimSpace(req.Category))
	slot, err := strconv.Atoi(strings.TrimSpace(req.Slot))
	if err != nil || slot < 0 || category < 1 {
		category, slot = -1, -1
	}
	guid, next := rules.migrate(req.GUID, category, slot)
	if guid == "" || guid == req.GUID {
		return req, false
	}
	for _, ref := range req.OtherSlots {
		target, _ := rules.migrate(req.GUID, ref.Category, ref.Slot)
		if target != guid {
			return req, false
		}
	}
	req.GUID = guid
	if next != slot {
		req.Slot = strconv.Itoa(next)
	}
	return req, true
}

type completionLookup struct {
	installed, repository []completionIndexedMod
	resolved              completionRequirement
}

func (m completionIndexedMod) supportsMigration(game string) bool {
	if !m.Enabled {
		return false
	}
	meta := modManifest{Game: m.Game, Root: m.Root, Path: m.Path}
	if cardModCompatible(meta, game) {
		return true
	}
	// The index column stores only the first <game> in a multi-game package.
	meta.Games = readSideloaderManifest(meta).Games
	return cardModCompatible(meta, game)
}

func (c completionCatalog) lookup(req completionRequirement, game string) completionLookup {
	source := game + "_mods"
	var rules completionMigrations
	if idx := c[source]; idx != nil {
		rules = idx.migration
	}
	hit := completionLookup{resolved: req}
	keys := shareGUIDCandidates(req.GUID)
	if rules.typed[req.GUID] {
		keys = []string{req.GUID}
	}
	hit.installed = c.candidates(keys, !rules.disabled, source)
	if slices.ContainsFunc(hit.installed, func(m completionIndexedMod) bool { return m.Enabled }) {
		return hit
	}
	repos := []string{"mod_repository", "mod_repository_2"}
	if rules.typed[req.GUID] {
		if replacement, ok := completionRedirect(&rules.rules, req); ok {
			exact := []string{replacement.GUID}
			targets := c.candidates(exact, false, source)
			invalid := func(m completionIndexedMod) bool { return !m.supportsMigration(game) }
			targets = slices.DeleteFunc(targets, invalid)
			if len(targets) > 0 {
				hit.installed = targets
				hit.resolved = replacement
				return hit
			}
			if targets = slices.DeleteFunc(c.candidates(exact, false, repos...), invalid); len(targets) > 0 {
				hit.repository = targets
				hit.resolved = replacement
				return hit
			}
		}
	}
	hit.repository = c.candidates(keys, !rules.disabled, repos...)
	if !rules.disabled {
		for _, source := range repos {
			idx := c[source]
			if idx == nil || !idx.migration.typed[req.GUID] {
				continue
			}
			// The shared alias index may only have one winner for a split package.
			for _, owner := range idx.migration.self[req.GUID] {
				mapped, ok := completionRedirect(owner.rules, req)
				if !ok || mapped.GUID != owner.mod.GUID || !cardModCompatible(owner.mod, game) {
					continue
				}
				for _, candidate := range c.candidates([]string{mapped.GUID}, false, source) {
					if sameModPath(candidate.Path, owner.mod.Path) {
						if len(hit.repository) == 0 {
							hit.resolved = mapped
						}
						hit.repository = append(hit.repository, candidate)
					}
				}
			}
		}
	}
	return hit
}

func (c completionCatalog) hasMigration(guid, gameSource string, repos []string) bool {
	if idx := c[gameSource]; idx != nil && idx.migration.typed[guid] {
		return true
	}
	for _, source := range repos {
		if idx := c[source]; idx != nil && idx.migration.typed[guid] {
			return true
		}
	}
	return false
}

func completionMigrationNote(req completionRequirement, target string) string {
	return fmt.Sprintf("GUID 迁移：%s → %s", req.GUID, target)
}
