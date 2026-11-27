package desktop

import (
	"slices"
	"strings"
)

type PluginCloudChoice struct {
	ID        string `json:"id"`
	Action    string `json:"action"`
	Installed bool   `json:"installed"`
}

type PluginCloudSelection struct {
	Version  string              `json:"version"`
	Versions []PluginCloudChoice `json:"versions"`
}

func pluginReleaseAction(installed, target string) string {
	if installed == "" {
		return "install"
	}
	order, known := pluginVersionOrder(target, installed)
	if !known {
		return "switch"
	}
	switch order {
	case 1:
		return "upgrade"
	case -1:
		return "downgrade"
	default:
		return "reinstall"
	}
}

func pluginCloudSelection(pkg PluginCloudPackage, game, version, installedID string) PluginCloudSelection {
	selection := PluginCloudSelection{Version: version, Versions: []PluginCloudChoice{}}
	releases := slices.Clone(pkg.Releases)
	slices.SortStableFunc(releases, func(left, right PluginCloudRelease) int {
		if order, known := pluginVersionOrder(left.Version, right.Version); known {
			return -order
		}
		return strings.Compare(right.Published, left.Published)
	})
	for _, release := range releases {
		if release.Status == "withdrawn" || !slices.Contains(release.Games, game) {
			continue
		}
		installed := installedID != "" && installedID == release.ID || installedID == "" && version != "" && version == release.Version
		if release.Status == "hidden" && !installed {
			continue
		}
		selection.Versions = append(selection.Versions, PluginCloudChoice{release.ID, pluginReleaseAction(version, release.Version), installed})
	}
	return selection
}

func (a *App) PluginCloudChoices(game string) map[string]PluginCloudSelection {
	selections := map[string]PluginCloudSelection{}
	a.plugins.mu.Lock()
	catalog := a.plugins.catalog
	a.plugins.mu.Unlock()
	if catalog == nil {
		return selections
	}
	inv := a.PluginInventory(game)
	versions := map[string]string{}
	for _, record := range inv.Records {
		for _, guid := range pluginGUIDs(record) {
			key := strings.ToLower(guid)
			if _, exists := versions[key]; !exists {
				versions[key] = record.Version
			}
		}
	}
	for _, pkg := range catalog.Packages {
		version, installedID := versions[strings.ToLower(pkg.GUID)], ""
		if inv.Ready {
			if receipt, err := readPluginReceipt(inv.root, pkg.ID); err == nil && receipt != nil {
				version, installedID = receipt.Version, receipt.Release
			}
		}
		selections[pkg.ID] = pluginCloudSelection(pkg, game, version, installedID)
	}
	return selections
}
