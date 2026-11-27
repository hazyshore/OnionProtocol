package desktop

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"
)

type PluginEnvironmentMatch struct {
	GUID     string   `json:"guid"`
	Path     string   `json:"path"`
	Versions []string `json:"versions"`
	Enabled  bool     `json:"enabled"`
}
type PluginEnvironmentHealthItem struct {
	Name         string                   `json:"name"`
	Importance   string                   `json:"importance"`
	Status       string                   `json:"status"`
	Duplicate    []PluginEnvironmentMatch `json:"duplicate"`
	MissingGUIDs []string                 `json:"missingGUIDs"`
	Versions     []string                 `json:"versions"`
	MissingFiles []string                 `json:"missingFiles"`
	DamagedFiles []string                 `json:"damagedFiles"`
}
type PluginEnvironmentHealth struct {
	ID              string                        `json:"id"`
	Version         string                        `json:"version"`
	Items           []PluginEnvironmentHealthItem `json:"items"`
	OptionalPresent int                           `json:"optionalPresent"`
	OptionalTotal   int                           `json:"optionalTotal"`
}

func evaluatePluginEnvironment(ctx context.Context, inv PluginInventory, profile PluginEnvironmentProfile) (PluginEnvironmentHealth, error) {
	report := PluginEnvironmentHealth{ID: profile.ID, Version: profile.Version, Items: []PluginEnvironmentHealthItem{}, OptionalTotal: len(profile.Optional)}
	if !inv.Scanned || inv.Game != profile.Game {
		return report, errors.New("请先扫描当前游戏的本地插件")
	}
	byGUID := pluginProviders(inv.Records)
	check := func(expect PluginEnvironmentFile) string {
		if strings.HasSuffix(strings.ToLower(expect.Path), ".cfg") {
			return "damaged"
		}
		rel, err := pluginSignedRelative(expect.Path)
		if err != nil {
			return "damaged"
		}
		file, err := upgradeTarget(inv.BepInEx, rel, false)
		if err != nil {
			return "damaged"
		}
		state, err := upgradeFileState(ctx, file, true)
		switch {
		case err != nil:
			return "damaged"
		case !state.Exists:
			return "missing"
		case state.Size != expect.Size || !strings.EqualFold(expect.SHA, state.SHA):
			return "damaged"
		default:
			return "healthy"
		}
	}
	for _, part := range profile.Components {
		if err := ctx.Err(); err != nil {
			return report, err
		}
		item := PluginEnvironmentHealthItem{Name: upgradeFirst(part.Name, part.ID, "未命名插件"), Importance: part.Importance}
		for _, guid := range part.GUIDs {
			matches := byGUID[strings.ToLower(guid)]
			if len(matches) == 0 {
				item.MissingGUIDs = append(item.MissingGUIDs, guid)
				continue
			}
			files := map[int]bool{}
			for _, m := range matches {
				files[m.record] = true
			}
			if len(files) > 1 {
				for _, m := range matches {
					if !files[m.record] {
						continue
					}
					delete(files, m.record)
					record := inv.Records[m.record]
					entry := PluginEnvironmentMatch{GUID: guid, Path: record.Relative, Enabled: record.Enabled}
					for _, d := range record.Declarations {
						if strings.EqualFold(d.GUID, guid) {
							pluginAddText(&entry.Versions, d.Version)
						}
					}
					item.Duplicate = append(item.Duplicate, entry)
				}
			}
			var wanted string
			for key, v := range part.Versions {
				if strings.EqualFold(key, guid) {
					wanted = v
					break
				}
			}
			current := matches[len(matches)-1].version
			order, known := pluginVersionOrder(current, wanted)
			if current != "" && wanted != "" && (!known || order != 0) {
				item.Versions = append(item.Versions, fmt.Sprintf("%s：%s ≠ %s", guid, current, wanted))
			}
		}
		for _, file := range part.Files {
			switch check(file) {
			case "missing":
				item.MissingFiles = append(item.MissingFiles, file.Path)
			case "damaged":
				item.DamagedFiles = append(item.DamagedFiles, file.Path)
			}
		}
		switch {
		case len(item.Duplicate) > 0:
			item.Status = "duplicate_guid"
		case len(item.MissingGUIDs) > 0 && len(item.MissingGUIDs) == len(part.GUIDs):
			item.Status = "missing"
		case len(item.MissingGUIDs) > 0:
			item.Status = "partial"
		case len(item.Versions) > 0:
			item.Status = "version_mismatch"
		case len(item.MissingFiles) > 0:
			item.Status = "files_missing"
		case len(item.DamagedFiles) > 0:
			item.Status = "damaged"
		default:
			item.Status = "healthy"
		}
		report.Items = append(report.Items, item)
	}
	for _, file := range profile.Optional {
		if check(file) == "healthy" {
			report.OptionalPresent++
		}
	}
	return report, ctx.Err()
}

func (a *App) PluginEnvironment(game string) (_ PluginEnvironmentHealth, logErr error) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	task := a.logs.start("插件管理器", "检查推荐插件环境 "+strings.ToUpper(game))
	defer task.finish(ctx, &logErr)
	a.plugins.mu.Lock()
	catalog := a.plugins.catalog
	a.plugins.mu.Unlock()
	inv := a.PluginInventory(game)
	if !inv.Scanned || catalog == nil {
		return PluginEnvironmentHealth{}, errors.New("请先扫描本地插件并刷新云端索引")
	}
	i := slices.IndexFunc(catalog.Profiles, func(profile PluginEnvironmentProfile) bool { return profile.Game == game })
	if i < 0 {
		return PluginEnvironmentHealth{}, errors.New("当前索引未提供推荐环境")
	}
	return evaluatePluginEnvironment(ctx, inv, catalog.Profiles[i])
}
