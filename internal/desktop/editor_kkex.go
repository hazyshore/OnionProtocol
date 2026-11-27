package desktop

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

type editorKKExPlugin struct {
	Name         string   `json:"name"`
	Version      any      `json:"version"`
	Keys         []string `json:"keys"`
	KeyCount     int      `json:"key_count"`
	RawSize      int      `json:"raw_size"`
	RawSizeHuman string   `json:"raw_size_human"`
	Parsed       bool     `json:"parsed"`
	Error        string   `json:"error"`
	PreviewLines []string `json:"preview_lines"`
}
type editorKKExReport struct {
	Version      string             `json:"version"`
	RawSize      int                `json:"raw_size"`
	RawSizeHuman string             `json:"raw_size_human"`
	PluginCount  int                `json:"plugin_count"`
	Plugins      []editorKKExPlugin `json:"plugins"`
	Textures     []map[string]any   `json:"textures"`
	KSOXTextures []map[string]any   `json:"ksox_textures"`
	Embedded     []map[string]any   `json:"embedded_images"`
	UAR          []map[string]any   `json:"uar_entries"`
	Migration    []map[string]any   `json:"migration_mods"`
	Madevil      []map[string]any   `json:"madevil_resolution"`
	PluginList   []map[string]any   `json:"plugin_list_tool"`
	Warnings     []string           `json:"warnings"`
}

func editorHumanSize(n int) string {
	switch {
	case n >= 1<<20:
		return fmt.Sprintf("%.2f MB", float64(n)/(1<<20))
	case n >= 1<<10:
		return fmt.Sprintf("%.1f KB", float64(n)/(1<<10))
	default:
		return strconv.Itoa(n) + " B"
	}
}

func editorKKExValue(value *editorMP, depth int) any {
	if value == nil {
		return nil
	}
	if depth > 24 {
		return map[string]any{"__truncated__": "max_depth"}
	}
	switch value.kind {
	case 'm':
		return editorKKExMap(value, depth)
	case 'a':
		result := make([]any, 0, len(value.items))
		for _, item := range value.items {
			result = append(result, editorKKExValue(item, depth+1))
		}
		return result
	}
	if raw := value.binary(); raw != nil {
		return map[string]any{"__type__": "bytes", "length": len(raw), "base64": base64.StdEncoding.EncodeToString(raw[:min(256, len(raw))])}
	}
	return editorSnapshot(value, 0)
}

func editorKKExMap(value *editorMP, depth int) map[string]any {
	out := map[string]any{}
	if value != nil {
		for _, pair := range value.pairs {
			out[editorPythonText(pair.key)] = editorKKExValue(pair.value, depth+1)
		}
	}
	return out
}

func editorPluginRepr(value *editorMP) string {
	if value == nil {
		return "None"
	}
	switch value.kind {
	case 'm':
		return fmt.Sprintf("<dict %d keys>", len(value.pairs))
	case 'a':
		return fmt.Sprintf("<list %d items>", len(value.items))
	}
	if raw := value.binary(); raw != nil {
		return fmt.Sprintf("<bytes %d bytes>", len(raw))
	}
	if text, ok := value.value.(string); ok {
		replacer := strings.NewReplacer("\\", "\\\\", "'", "\\'", "\n", "\\n", "\r", "\\r", "\t", "\\t")
		return "'" + replacer.Replace(text) + "'"
	}
	return editorPythonText(value)
}

func (c *editorCard) kkexReport(textures []EditorTexture) editorKKExReport {
	report := editorKKExReport{RawSizeHuman: "0 B", Plugins: []editorKKExPlugin{}, Textures: []map[string]any{}, KSOXTextures: []map[string]any{}, Embedded: []map[string]any{},
		UAR: []map[string]any{}, Migration: []map[string]any{}, Madevil: []map[string]any{}, PluginList: []map[string]any{}, Warnings: []string{}}
	for _, tex := range textures {
		if tex.Group == "embedded" {
			index, _ := strconv.Atoi(strings.TrimPrefix(tex.ID, "embedded:"))
			report.Embedded = append(report.Embedded, map[string]any{"source": tex.Source, "index": index - 1, "format": tex.Format, "width": tex.Width, "height": tex.Height, "size": tex.Bytes, "offset": tex.offset})
			continue
		}
		risks := tex.Risks
		if risks == nil {
			risks = []string{}
		}
		item := map[string]any{"tex_id": tex.TexID, "format": tex.Format, "width": tex.Width, "height": tex.Height,
			"size": tex.Bytes, "size_human": editorHumanSize(tex.Bytes), "usage_count": tex.Usage, "risk_plugins": risks, "replaceable": tex.Replaceable}
		if tex.Group == "material" {
			report.Textures = append(report.Textures, item)
		} else {
			slots := tex.UsageSlots
			if slots == nil {
				slots = []string{}
			}
			item["texture_key"], item["version"], item["usage_slots"] = tex.Name, tex.Version, slots
			report.KSOXTextures = append(report.KSOXTextures, item)
		}
	}
	kkex := c.block("KKEx")
	if kkex == nil {
		report.Warnings = append(report.Warnings, "当前角色卡没有 KKEx 数据。")
		return report
	}
	report.Version, report.RawSize, report.RawSizeHuman = kkex.version, len(kkex.raw), editorHumanSize(len(kkex.raw))
	if kkex.data == nil || kkex.data.kind != 'm' {
		report.Warnings = append(report.Warnings, "KKEx 根数据无法解析。")
		return report
	}
	for _, plugin := range c.plugins() {
		version, data := editorPluginData(kkex.data.at(plugin.Name))
		row := editorKKExPlugin{Name: plugin.Name, Version: editorKKExValue(version, 0), RawSize: plugin.Bytes, RawSizeHuman: editorHumanSize(plugin.Bytes),
			Parsed: true, Keys: []string{}, PreviewLines: []string{}}
		if data != nil {
			for _, field := range data.pairs {
				row.Keys = append(row.Keys, editorPythonText(field.key))
			}
			for _, field := range data.pairs[:min(16, len(data.pairs))] {
				row.PreviewLines = append(row.PreviewLines, editorPythonText(field.key)+" = "+editorPluginRepr(field.value))
			}
			if extra := len(data.pairs) - 16; extra > 0 {
				row.PreviewLines = append(row.PreviewLines, fmt.Sprintf("... %d more fields", extra))
			}
		}
		row.KeyCount = len(row.Keys)
		report.Plugins = append(report.Plugins, row)
	}
	report.PluginCount = len(report.Plugins)
	_, uar := editorPluginData(kkex.data.at("com.bepis.sideloader.universalautoresolver"))
	if items := uar.at("info"); items != nil {
		for index, raw := range items.items {
			if item := editorUnwrap(raw); item != nil && item.kind == 'm' {
				row := editorKKExMap(item, 0)
				row["index"] = index
				report.UAR = append(report.UAR, row)
			}
		}
	}
	_, migration := editorPluginData(kkex.data.at("MigrationHelper"))
	if values := editorUnwrap(migration.at("Info")); values != nil {
		for _, pair := range values.pairs {
			report.Migration = append(report.Migration, map[string]any{"mod": editorPythonText(pair.key), "version": editorKKExValue(pair.value, 0)})
		}
	}
	_, madevil := editorPluginData(kkex.data.at("madevil.kk.ca"))
	if values := editorUnwrap(madevil.at("ResolutionInfoExtdata")); values != nil {
		for _, pair := range values.pairs {
			if pair.value != nil && pair.value.kind == 'm' {
				row := editorKKExMap(pair.value, 0)
				row["index"] = editorKKExValue(pair.key, 0)
				report.Madevil = append(report.Madevil, row)
			}
		}
	}
	_, pluginList := editorPluginData(kkex.data.at("PluginListTool"))
	if items := pluginList.at("PluginList"); items != nil {
		for _, row := range items.items {
			if row.kind == 'm' {
				report.PluginList = append(report.PluginList, editorKKExMap(row, 0))
			}
		}
	}
	if _, material := editorPluginData(kkex.data.at(editorMaterialID)); material != nil {
		if d := editorUnwrap(material.at("TextureDictionary")); d == nil || d.kind != 'm' {
			report.Warnings = append(report.Warnings, "MaterialEditor 贴图字典无法解析。")
		}
	}
	return report
}

func (r editorKKExReport) summary() string {
	lines := []string{fmt.Sprintf("KKEx 版本 %s · 插件 %d 个 · MaterialEditor 贴图 %d 张", r.Version, r.PluginCount, len(r.Textures)),
		fmt.Sprintf("Mod 引用 · UAR %d · MigrationHelper %d · madevil %d · PluginListTool %d", len(r.UAR), len(r.Migration), len(r.Madevil), len(r.PluginList))}
	return strings.Join(append(lines, r.Warnings...), "\n")
}
func (r editorKKExReport) pluginText(name string) (string, error) {
	for _, plugin := range r.Plugins {
		if plugin.Name != name {
			continue
		}
		lines := []string{plugin.Name, fmt.Sprintf("版本 · %v", plugin.Version), fmt.Sprintf("大小 · %d 字节", plugin.RawSize), fmt.Sprintf("字段 · %d", plugin.KeyCount)}
		for _, key := range plugin.Keys {
			lines = append(lines, "- "+key)
		}
		lines = append(append(lines, ""), plugin.PreviewLines...)
		return strings.Join(lines, "\n"), nil
	}
	return "", fmt.Errorf("找不到插件 %s", name)
}
func (c *editorCard) kkexJSON() ([]byte, error) {
	return json.MarshalIndent(c.kkexReport(c.textures()), "", "  ")
}
