//go:build unityprobe

package desktop

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Resolve only the known shader provider. The player separately checks
// the content digest and shader name before using anything from the zip.
func PreviewShaderPackage(edition, root string) string {
	edition = strings.ToLower(edition)
	if edition != "kk" && edition != "kks" {
		return ""
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return ""
	}
	base := filepath.Join(cache, "OnionProtocol")
	repo := newModRepository(filepath.Join(base, "V3"), filepath.Join(base, "cache"), legacyModConfig(base))
	return repo.previewShaderPackage(edition, root)
}

// ExportPreviewFixtures uses the exact same reader and settings as ModelOpen.
// Nothing is exposed via Wails in release builds. Asset IDs are data, never paths.
func ExportPreviewFixtures(paths, dirs []string, outfit int) error {
	if len(paths) != len(dirs) || len(paths) == 0 {
		return fmt.Errorf("missing card or output")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	base := filepath.Join(cache, "OnionProtocol")
	app := &App{repository: newModRepository(filepath.Join(base, "V3"), filepath.Join(base, "cache"), legacyModConfig(base))}
	defer app.ModelStop()
	for i, path := range paths {
		if err := app.exportPreviewFixture(path, outfit, dirs[i], ""); err != nil {
			return err
		}
	}
	return nil
}

func (app *App) exportPreviewFixture(path string, outfit int, dir string, edition string) error {
	if err := os.Mkdir(dir, 0700); err != nil {
		return err
	}
	start := time.Now()
	info, err := app.ModelOpen(path, outfit)
	if err != nil {
		return err
	}
	parse := time.Since(start).Milliseconds()
	return app.exportUnityData(info.ID, dir, edition, parse, start, nil)
}
