package desktop

import (
	"context"
	"errors"
	"io"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type PluginRequirement struct {
	GUID   string   `json:"guid"`
	Kind   string   `json:"kind"`
	Status string   `json:"status"`
	Cards  []string `json:"cards"`
}
type PluginRequirements struct {
	Rows     []PluginRequirement `json:"rows"`
	Warnings []string            `json:"warnings"`
}

type pluginDependencyCacheKey struct {
	path           string
	size, modified int64
}
type pluginCardDependencyRecord struct{ explicit, inferred map[string]bool }

func pluginObservedGUID(value string) string {
	value = strings.Trim(strings.ToLower(value), "\x00\r\n\t .,;:'\"{}()<>/\\")
	if len(value) > 2 && value[0] == '[' && value[len(value)-1] == ']' {
		if inner := strings.TrimSpace(value[1 : len(value)-1]); inner != "" && !strings.ContainsAny(inner, "[]") {
			value = inner
		}
	}
	for _, ending := range []string{".slot", ".localslot", ".categoryno", ".property", ".modid"} {
		if strings.Count(value, ".") >= 2 && strings.HasSuffix(value, ending) {
			return strings.TrimSuffix(value, ending)
		}
	}
	return value
}

func collectPluginListGUIDs(value any, found map[string]bool, depth int) {
	if depth > cardMPMaxDepth {
		return
	}
	switch data := value.(type) {
	case string:
		for _, id := range modGUIDPattern.FindAllString(data, -1) {
			addModGUID(found, id, false)
		}
	case []byte:
		if decoded, err := mpDecode(data); err == nil {
			collectPluginListGUIDs(decoded, found, depth+1)
		}
		collectPluginListGUIDs(string(data), found, depth+1)
	case []any:
		for _, item := range data {
			collectPluginListGUIDs(item, found, depth+1)
		}
	case map[string]any:
		if guid, ok := modMapValue(data, "modid", "mod_id", "guid", "modguid", "modguidid"); ok {
			addModGUID(found, modGUIDText(guid), false)
		}
		excluded := map[string]bool{}
		if info, ok := modMapValue(data, "info"); ok {
			if items, ok := info.([]any); ok {
				collectPluginListGUIDs(items, excluded, depth+1)
			}
		}
		for key, item := range data {
			if isModResolverKey(key) {
				collectModPluginData(item, excluded, depth+1)
			}
		}
		all := found
		if len(excluded) > 0 {
			all = map[string]bool{}
		}
		for key, item := range data {
			if !isModResolverKey(key) {
				collectPluginListGUIDs(item, all, depth+1)
			}
		}
		for guid := range excluded {
			delete(all, guid)
		}
		if len(excluded) > 0 {
			maps.Copy(found, all)
		}
	}
}

func pluginKKExForDependencies(block *io.SectionReader) (any, error) {
	reader := completionMPReader{block: block}
	kind, count, err := reader.header()
	if err != nil || kind != 'm' {
		return nil, errCompletionKKEx
	}
	out := map[string]any{}
	for range count {
		key, err := reader.key(1)
		if err != nil {
			return nil, err
		}
		start := reader.offset
		if err = reader.walk(1, nil); err != nil {
			return nil, err
		}
		if key == "" {
			continue
		}
		out[key] = nil
		if strings.Contains(strings.ToLower(key), "pluginlist") && reader.offset-start <= 8<<20 {
			if raw, err := readModCardRange(block, start, reader.offset-start); err == nil {
				out[key], _ = mpDecode(raw)
			}
		}
	}
	return out, nil
}
func pluginCardDependencies(ctx context.Context, file shareInputFile, meta *cardMetadata) (map[string]bool, map[string]bool, error) {
	f, err := file.open()
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	payload := io.NewSectionReader(f, meta.PNGBytes, file.info.Size()-meta.PNGBytes)
	explicit, inferred := map[string]bool{}, map[string]bool{}
	add := func(value any) {
		top, _ := value.(map[string]any)
		for k, v := range top {
			key := pluginObservedGUID(k)
			if strings.Contains(key, "pluginlist") {
				collectPluginListGUIDs(v, explicit, 0)
			} else if !strings.Contains(key, "universalautoresolver") && modGUIDPattern.FindString(key) == key && key != "" {
				inferred[key] = true
			}
		}
	}
	switch meta.Kind {
	case "character":
		data, _, e := readModCharacterBlockWith(payload, 0, false, "KKEx", pluginKKExForDependencies)
		if ctx.Err() != nil {
			return nil, nil, ctx.Err()
		}
		if e != nil {
			return explicit, inferred, nil
		}
		add(data)
	case "coordinate":
		err = scanModCard(ctx, payload, func(chunk []byte, length int, offset int64) error {
			return visitModCoordinateKKEx(payload, chunk, length, offset, add)
		})
	case "scene":
		err = visitModScenePartsWith(ctx, payload, func(*io.SectionReader) error { return nil }, add, func(block *io.SectionReader, start int64, embedded bool) (any, int64, error) {
			return readModCharacterBlockWith(block, start, embedded, "KKEx", func(block *io.SectionReader) (any, error) {
				value, _ := pluginKKExForDependencies(block)
				return value, nil
			})
		})
	}
	for key := range explicit {
		delete(inferred, key)
	}
	return explicit, inferred, err
}

func (a *App) PluginCheckCards(game string, paths []string) (_ PluginRequirements, logErr error) {
	ctx, done, err := a.repository.beginJob("插件管理器", "检查卡片插件依赖", &logErr)
	if err != nil {
		return PluginRequirements{}, err
	}
	defer done()
	inv := a.PluginInventory(game)
	out := PluginRequirements{Rows: []PluginRequirement{}, Warnings: []string{}}
	if len(paths) == 0 {
		return out, errors.New("队列为空")
	}
	all := map[string]PluginRequirement{}
	installed := map[string]bool{}
	for _, p := range inv.Records {
		for _, guid := range pluginGUIDs(p) {
			installed[strings.ToLower(guid)] = true
		}
	}
	seen := map[string]bool{}
	for i, raw := range paths {
		if ctx.Err() != nil {
			return out, modErr("检查插件依赖", ctx.Err())
		}
		if seen[normalizedModKey(raw)] {
			continue
		}
		seen[normalizedModKey(raw)] = true
		a.repository.report("正在检查卡片插件依赖", i, len(paths), filepath.Base(raw))
		file, err := shareSingleFile(raw)
		if err != nil {
			out.Warnings = append(out.Warnings, filepath.Base(raw)+" · "+err.Error())
			continue
		}
		meta, err := shareCardMeta(file)
		if err != nil || meta == nil {
			out.Warnings = append(out.Warnings, filepath.Base(raw)+" · 无法识别卡片")
			continue
		}
		cacheKey := pluginDependencyCacheKey{normalizedModKey(file.path()), file.info.Size(), file.info.ModTime().UnixNano()}
		a.plugins.mu.Lock()
		cached, found := a.plugins.cardCache[cacheKey]
		a.plugins.mu.Unlock()
		var explicit, inferred map[string]bool
		if found {
			explicit, inferred = cached.explicit, cached.inferred
		} else {
			explicit, inferred, err = pluginCardDependencies(ctx, file, meta)
			if err == nil {
				a.plugins.mu.Lock()
				if a.plugins.cardCache == nil || len(a.plugins.cardCache) >= 4096 {
					a.plugins.cardCache = map[pluginDependencyCacheKey]pluginCardDependencyRecord{}
				}
				a.plugins.cardCache[cacheKey] = pluginCardDependencyRecord{explicit, inferred}
				a.plugins.mu.Unlock()
			}
		}
		if err != nil {
			out.Warnings = append(out.Warnings, filepath.Base(raw)+" · "+err.Error())
			continue
		}
		add := func(values map[string]bool, kind string) {
			for guid := range values {
				key := guid + "\x00" + kind
				row := all[key]
				row.GUID, row.Kind, row.Status = guid, kind, "unscanned"
				if inv.Scanned {
					if installed[guid] {
						row.Status = "installed"
					} else {
						row.Status = "missing"
					}
				}
				row.Cards = append(row.Cards, file.path())
				all[key] = row
			}
		}
		add(explicit, "explicit")
		add(inferred, "inferred")
	}
	for _, key := range slices.Sorted(maps.Keys(all)) {
		out.Rows = append(out.Rows, all[key])
	}
	return out, nil
}

func (a *App) PluginExportMissing(game string, paths []string) (int, error) {
	checked, err := a.PluginCheckCards(game, paths)
	if err != nil {
		return 0, err
	}
	var guids []string
	for _, row := range checked.Rows {
		if row.Kind == "explicit" && row.Status == "missing" {
			guids = append(guids, row.GUID)
		}
	}
	if len(guids) == 0 {
		return 0, errors.New("没有已确认且缺失的插件 GUID")
	}
	<-a.ready
	target, err := a.saveFileDialog(runtime.SaveDialogOptions{Title: "导出缺失 GUID", DefaultFilename: "missing_plugins.txt", Filters: []runtime.FileFilter{{DisplayName: "文本", Pattern: "*.txt"}}})
	if err != nil || target == "" {
		return 0, err
	}
	err = writeCompletionExport(target, func(f *os.File) error { _, err := f.WriteString(strings.Join(guids, "\n") + "\n"); return err })
	return len(guids), err
}

func (a *App) PluginRevealCard(file string) error {
	input, err := shareSingleFile(file)
	if err != nil {
		return err
	}
	meta, err := shareCardMeta(input)
	if err != nil || meta == nil {
		return errors.New("无法打开卡片位置")
	}
	return a.ShareOpenFolder(filepath.Dir(input.path()))
}
