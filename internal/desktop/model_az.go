package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
)

// Use the same enabled mod selection as the rest of the preview. Some joint
// KK/KKS libraries keep edition-tagged packages together in the KK modpack.
// Unity accepts only the specific bundle digest for the requested edition.
func (a *App) azPackages(ctx context.Context, game, root string) []string {
	if !sameModPath(root, a.repository.configuredPath(game+"_root")) {
		return nil
	}
	mods := a.repository.configuredPath(game + "_mods")
	if mods == "" {
		mods = filepath.Join(root, "mods")
	}
	var result []string
	seen := map[string]bool{}
	add := func(path string) {
		if !seen[path] && strings.EqualFold(filepath.Ext(path), ".zipmod") {
			result = append(result, path)
			seen[path] = true
		}
	}
	if catalog, err := a.previewMods(ctx, game, mods); err == nil && catalog != nil {
		for key, mod := range catalog.entries {
			if mod.Enabled && mod.GUID == key && strings.HasPrefix(strings.ToLower(key), "az.shader.") {
				add(mod.Path)
			}
		}
	}
	if game == "kks" {
		other := a.repository.configuredPath("kk_mods")
		if kk := a.repository.configuredPath("kk_root"); other == "" && kk != "" {
			other = filepath.Join(kk, "mods")
		}
		if other != "" && !sameModPath(other, mods) {
			for _, folder := range []string{other, filepath.Join(other, "Sideloader Modpack - KK_MaterialEditor")} {
				entries, _ := os.ReadDir(folder)
				for _, e := range entries {
					if e.Type().IsRegular() && strings.HasPrefix(strings.ToLower(e.Name()), "[acezen][kks] az.shader.") {
						add(filepath.Join(folder, e.Name()))
					}
				}
			}
		}
	}
	return result
}
