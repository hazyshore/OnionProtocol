package desktop

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// Portable profiles contain only settings, never executable paths, DLL IDs,
// experimental update preferences or content filtering settings.
type GameProfile struct {
	Game    string          `json:"game"`
	Name    string          `json:"name"`
	Display GameDisplay     `json:"display"`
	Options map[string]bool `json:"options"`
}

func (p GameProfile) valid() bool {
	if (p.Game != "kk" && p.Game != "kks") || !p.Display.valid() || strings.TrimSpace(p.Name) == "" || len([]rune(p.Name)) > 64 {
		return false
	}
	for id := range p.Options {
		if !slices.Contains([]string{"console", "rim", "autosave", "post"}, id) {
			return false
		}
	}
	return true
}

func (a *App) ExportGameProfile(p GameProfile) (bool, error) {
	if !p.valid() {
		return false, errGameChanged
	}
	p.Display.Revision = ""
	<-a.ready
	path, err := a.saveFileDialog(runtime.SaveDialogOptions{
		Title: "导出启动方案", DefaultFilename: "OnionProtocol-" + p.Game + ".json",
		Filters: []runtime.FileFilter{{DisplayName: "JSON", Pattern: "*.json"}},
	})
	if err != nil || path == "" {
		return false, err
	}
	if filepath.Ext(path) == "" {
		path += ".json"
	}
	if !strings.EqualFold(filepath.Ext(path), ".json") {
		return false, errors.New("请选择 JSON 文件")
	}
	path, err = sharePath(path)
	if err != nil {
		return false, err
	}
	err = writeCompletionExport(path, func(f *os.File) error {
		enc := json.NewEncoder(f)
		enc.SetIndent("", "  ")
		return enc.Encode(p)
	})
	return err == nil, err
}

type profileEdit struct {
	file      string
	old, next []byte
}

// Validate the display and all selected options before the first write. Keep
// a single repository job and a single plugin batch, even for mixed toggles.
func (a *App) ApplyGameProfile(expected string, p GameProfile, revisions map[string]string, confirm bool) (err error) {
	if !p.valid() {
		return errGameChanged
	}
	ctx, end, err := a.repository.beginJob("游戏启动台", "应用启动方案", &err)
	if err != nil {
		return err
	}
	defer end()
	root, err := a.checkedGameRoot(p.Game, expected)
	if err != nil {
		return err
	}
	if err = gameWritable(root); err != nil {
		return err
	}
	doc, raw, prior, err := readGameDisplay(root)
	if err != nil {
		return err
	}
	if prior.Revision != p.Display.Revision {
		return errGameChanged
	}
	var edits []profileEdit
	if prior != p.Display {
		data, e := doc.render(p.Display)
		if e != nil {
			return e
		}
		edits = append(edits, profileEdit{"UserData/setup.xml", raw, data})
	}
	inv := a.PluginInventory(p.Game)
	options, _ := gameOptions(inv)
	changes := map[string]bool{}
	for id, on := range p.Options {
		current, ok := options[id]
		if !ok || current.Revision != revisions[id] {
			return errGameChanged
		}
		if current.Enabled == on {
			continue
		}
		if id == "console" {
			cfg, e := readLauncherConfig(inv, id)
			if e != nil || cfg.option.Revision != current.Revision {
				return errGameChanged
			}
			rel, e := modRelative(root, cfg.path)
			if e != nil {
				return e
			}
			edits = append(edits, profileEdit{rel, cfg.raw, cfg.render(on)})
			continue
		}
		if !on && current.Depends && !confirm {
			return errors.New("所选 DLL 仍被其他插件使用，请确认后继续")
		}
		for _, key := range current.ids {
			changes[key] = on
		}
	}
	var ids []string
	for _, record := range inv.Records {
		if on, ok := changes[record.ID]; ok && record.Enabled != on {
			if !on && record.Protection.locked() {
				return protectedPluginError(record)
			}
			ids = append(ids, record.ID)
		}
	}
	if len(ids) > 0 {
		a.stopPluginStartupScans()
		if err = a.repository.gamesClosed(); err != nil {
			return err
		}
	}
	applied := 0
	defer func() {
		if err != nil {
			for i := applied - 1; i >= 0; i-- {
				edit := edits[i]
				err = errors.Join(err, replaceGameConfig(root, edit.file, edit.next, edit.old))
			}
		}
	}()
	for _, edit := range edits {
		if err = replaceGameConfig(root, edit.file, edit.old, edit.next); err != nil {
			return err
		}
		applied++
	}
	if len(ids) > 0 {
		result, e := a.changePlugins(ctx, inv, "profile", ids, false, confirm)
		if e != nil {
			return e
		}
		if result.Batch.Status != "completed" {
			return errors.New(strings.Join(result.Batch.Errors, "\n"))
		}
	}
	return nil
}
