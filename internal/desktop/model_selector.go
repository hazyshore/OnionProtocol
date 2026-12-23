package desktop

import (
	"archive/zip"
	"bufio"
	"context"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"

	"golang.org/x/net/html/charset"
)

const modelSelectorGUID = "com.deathweasel.bepinex.uncensorselector"

// These describe the card and the installed game. Keep them separate from
// the actual mesh reported by the offline reader.
type ModelSelectorInfo struct {
	Plugin    string `json:"plugin"`
	Version   string `json:"version,omitempty"`
	Source    string `json:"source"`
	Selection string `json:"selection"`
	Match     string `json:"match"`
	Package   string `json:"package,omitempty"`
}

func selectorPlugin(inv PluginInventory) string {
	if !inv.Scanned {
		return "插件管理器未扫描"
	}
	status := "未检测到插件"
	for _, p := range inv.Records {
		for _, id := range append(pluginGUIDs(p), p.GUID) {
			if !strings.EqualFold(id, modelSelectorGUID) {
				continue
			}
			if !p.Enabled {
				status = "已禁用"
				continue
			}
			return strings.TrimSpace("已启用 " + upgradeFirst(p.Version, p.FileVersion))
		}
	}
	return status
}

func selectorDefault(inv PluginInventory, sex string) string {
	if !inv.Ready {
		return ""
	}
	file, err := os.OpenInRoot(inv.BepInEx, filepath.Join("config", modelSelectorGUID+".cfg"))
	if err != nil {
		return ""
	}
	defer file.Close()
	scanner := bufio.NewScanner(io.LimitReader(file, 1<<20))
	config := false
	for scanner.Scan() {
		line := strings.TrimSpace(strings.TrimPrefix(scanner.Text(), "\ufeff"))
		if strings.HasPrefix(line, "[") {
			config = strings.EqualFold(line, "[Config]")
			continue
		}
		name, value, ok := strings.Cut(line, "=")
		if config && ok && strings.EqualFold(strings.TrimSpace(name), "Default "+sex+" Body") {
			return strings.TrimSpace(value)
		}
	}
	return ""
}

func selectorChoice(card *editorCard, inv PluginInventory, sex string) *ModelSelectorInfo {
	out := &ModelSelectorInfo{Plugin: selectorPlugin(inv)}
	if ex := card.block("KKEx"); ex != nil {
		if ex.data == nil {
			out.Source = "卡内记录"
			out.Match = "KKEx 无法解析，不能确认模型选择"
			return out
		}
		for _, plugin := range ex.data.pairs {
			if !strings.EqualFold(plugin.key.key(), modelSelectorGUID) {
				continue
			}
			version, fields := editorPluginData(plugin.value)
			out.Version = editorVersion(version)
			fields = editorUnwrap(fields)
			out.Source = "卡内记录"
			if fields == nil || fields.kind != 'm' {
				out.Match = "无法解析插件记录"
				return out
			}
			_, guid := fields.find("BodyGUID", "BodyGuid", "bodyGUID")
			if guid == nil && out.Version != "2" {
				out.Match = "未识别的插件记录"
				return out
			}
			out.Selection = strings.TrimSpace(guid.text())
			if out.Selection != "" {
				if strings.EqualFold(out.Selection, "Default.Body.Female") || strings.EqualFold(out.Selection, "Default.Body.Male") {
					out.Match = "卡内标记为默认模型"
				}
				return out
			}
			break
		}
	}
	if out.Source == "" && (!inv.Ready || inv.Scanned && out.Plugin == "未检测到插件") {
		return nil
	}
	out.Selection = selectorDefault(inv, sex)
	if out.Selection == "" && out.Source == "" {
		return nil
	}
	out.Source = "游戏默认"
	switch strings.ToLower(out.Selection) {
	case "":
		out.Match = "未读取到默认选择"
	case "random":
		out.Match = "随机选择，无法确定游戏运行时结果"
	case "default":
		out.Match = "游戏基础模型"
	}
	return out
}

// A selector's BodyGUID belongs to a nested manifest record and can differ
// from the package GUID, even when one archive contains several options.
type selectorManifest struct {
	Bodies []struct {
		GUID string `xml:"guid"`
		Name string `xml:"displayName"`
		Sex  string `xml:"sex"`
		File string `xml:"oo_base>file"`
	} `xml:"KK_UncensorSelector>body"`
}

func selectorPackage(row ModRow, manifest, choice, sex string, byName bool) (string, error) {
	file, err := modOpenIndexed(row)
	if err != nil {
		return "", err
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil {
		return "", err
	}
	if !stat.Mode().IsRegular() || stat.Size() != row.Size {
		return "", errors.New("索引文件已变化")
	}
	archive, err := zip.NewReader(file, stat.Size())
	if err != nil {
		return "", err
	}
	if manifest == "" {
		manifest = "manifest.xml"
	}
	for _, entry := range archive.File {
		if !strings.EqualFold(entry.Name, manifest) {
			continue
		}
		if entry.UncompressedSize64 > 2<<20 {
			return "", errors.New("清单过大")
		}
		data, err := entry.Open()
		if err != nil {
			return "", err
		}
		defer data.Close()
		var doc selectorManifest
		decoder := xml.NewDecoder(io.LimitReader(data, 2<<20))
		decoder.CharsetReader = charset.NewReaderLabel
		if err := decoder.Decode(&doc); err != nil {
			return "", err
		}
		for _, body := range doc.Bodies {
			if !strings.EqualFold(choice, strings.TrimSpace(body.GUID)) &&
				!(byName && strings.EqualFold(sex, strings.TrimSpace(body.Sex)) && strings.EqualFold(choice, strings.TrimSpace(body.Name))) {
				continue
			}
			if !row.Enabled {
				return "匹配的资源包已禁用", nil
			}
			if strings.TrimSpace(body.File) == "" {
				return "已匹配清单，未声明独立资源", nil
			}
			bundle := "abdata/" + strings.TrimPrefix(strings.ReplaceAll(strings.TrimSpace(body.File), `\`, "/"), "abdata/")
			for _, asset := range archive.File {
				if strings.EqualFold(strings.ReplaceAll(asset.Name, `\`, "/"), bundle) && asset.UncompressedSize64 > 0 {
					return "已匹配资源包，独立预览仍使用基础模型", nil
				}
			}
			return "已匹配清单，包内缺少声明的资源", nil
		}
		return "", nil
	}
	return "", errors.New("缺少清单")
}

func (a *App) modelSelector(ctx context.Context, card *editorCard, inv PluginInventory, sexID int) *ModelSelectorInfo {
	sex := "Male"
	if sexID == 1 {
		sex = "Female"
	}
	out := selectorChoice(card, inv, sex)
	if out == nil || out.Match != "" {
		return out
	}
	if len(out.Selection) > 256 || strings.ContainsAny(out.Selection, "\x00\n\r") {
		out.Selection = ""
		out.Match = "模型标识无效"
		return out
	}
	byName := out.Source == "游戏默认"
	choice := out.Selection
	if byName {
		prefix := "[" + sex + "] "
		if strings.HasPrefix(choice, prefix) {
			choice = strings.TrimSpace(choice[len(prefix):])
		}
	}
	key := card.game + "_mods"
	root := a.repository.configuredPath(key)
	if root == "" {
		root = filepath.Join(a.repository.configuredPath(card.game+"_root"), "mods")
	}
	out.Match = "当前游戏的 Mod 索引不可用"
	db, err := a.repository.connection()
	if err != nil {
		return out
	}
	// Existing v2 indexes predate the manifest marker. Include their common
	// package names as candidates, but require a real XML match in all cases.
	rows, err := db.QueryContext(ctx, `SELECT path,file_name,file_size,enabled,manifest_path
 FROM zipmod_global_index WHERE source_key=? AND source_root=? COLLATE NOCASE AND guid=primary_guid
 AND (guid LIKE '%uncensor%' OR relative_path LIKE '%uncensor%' OR name LIKE '%uncensor%' OR payload LIKE '%"selector_body"%')
 ORDER BY enabled DESC,relative_path`, key, root)
	if err != nil {
		return out
	}
	defer rows.Close()
	matches, bad, count := 0, 0, 0
	for rows.Next() {
		var row ModRow
		var manifest string
		row.Root = root
		if err = rows.Scan(&row.Path, &row.File, &row.Size, &row.Enabled, &manifest); err != nil {
			return out
		}
		count++
		result, e := selectorPackage(row, manifest, choice, sex, byName)
		if e != nil {
			bad++
			continue
		}
		if result == "" {
			continue
		}
		if matches > 0 && !row.Enabled {
			continue
		}
		matches++
		if matches == 1 {
			out.Match = result
			out.Package = row.File
		}
	}
	if rows.Err() != nil {
		out.Package = ""
		out.Match = "未完成 Mod 索引检查"
		return out
	}
	switch {
	case matches > 1:
		out.Match = fmt.Sprintf("匹配到 %d 个同名资源，未自动选用", matches)
		out.Package = ""
	case matches == 0 && count == 0:
		out.Match = "Mod 索引中没有当前游戏的候选包"
	case matches == 0 && bad > 0:
		out.Match = "部分资源包不可读，未确认匹配"
	case matches == 0:
		out.Match = "当前游戏的 Mod 索引未匹配此选择"
	}
	return out
}
