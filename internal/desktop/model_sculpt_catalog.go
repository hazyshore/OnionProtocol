package desktop

import (
	"archive/zip"
	"context"
	"encoding/xml"
	"errors"
	"io"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

type SculptAsset struct {
	GUID   string `json:"guid"`
	Name   string `json:"name"`
	Type   int    `json:"type"`
	ID     int    `json:"id"`
	Parent string `json:"parent"`
}

func (a *App) sculptMods(game string) (*previewCatalog, error) {
	root := a.repository.configuredPath(game + "_mods")
	if root == "" {
		root = filepath.Join(a.repository.configuredPath(game+"_root"), "mods")
	}
	return a.previewMods(context.Background(), game, root)
}

// Search only the edition's enabled package index. Do not open every
// archive on page load or accept a file path from the view.
func (a *App) ModelSculptSearch(id, query string) ([]SculptAsset, error) {
	m := &a.model
	m.Lock()
	active, game := m.id, m.unityInfo.Game
	m.Unlock()
	query = strings.ToLower(strings.TrimSpace(query))
	if id == "" || id != active || query == "" || len(query) > 256 {
		return nil, errSculpt
	}
	index, err := a.sculptMods(game)
	if err != nil {
		return nil, err
	}
	var keys []string
	for k, v := range index.entries {
		if k == v.GUID && v.Enabled && strings.Contains(strings.ToLower(v.File+" "+v.GUID), query) {
			keys = append(keys, k)
		}
	}
	if len(keys) > 60 {
		return nil, errors.New("匹配超过 60 个包，请输入更完整的包名或 GUID")
	}
	sort.Strings(keys)
	var list []SculptAsset
	for _, k := range keys {
		list = append(list, sculptAssets(index.entries[k])...)
		if len(list) > 3000 {
			return nil, errors.New("饰品过多，请缩小查询范围")
		}
	}
	return list, nil
}

func sculptAssets(mod ModRow) []SculptAsset {
	f, err := modOpenIndexed(mod)
	if err != nil {
		return nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return nil
	}
	z, err := zip.NewReader(f, info.Size())
	if err != nil {
		return nil
	}
	var doc struct {
		GUID string `xml:"guid"`
	}
	var list []SculptAsset
	budget := int64(12 << 20)
	for _, entry := range z.File {
		name := strings.ToLower(filepath.ToSlash(entry.Name))
		if name != "manifest.xml" && !(strings.HasPrefix(name, "abdata/list/characustom/") && strings.HasSuffix(name, ".csv")) {
			continue
		}
		if entry.UncompressedSize64 > uint64(budget) {
			return nil
		}
		in, e := entry.Open()
		if e != nil {
			continue
		}
		data, e := io.ReadAll(io.LimitReader(in, budget+1))
		in.Close()
		budget -= int64(len(data))
		if budget < 0 {
			return nil
		}
		if e != nil {
			continue
		}
		if name == "manifest.xml" {
			if xml.Unmarshal(data, &doc) != nil {
				return nil
			}
			continue
		}
		first := strings.TrimLeft(string(data[:min(32, len(data))]), "\ufeff \t\"")
		if len(first) < 3 {
			continue
		}
		kind, e := strconv.Atoi(first[:3])
		if e != nil || kind < 121 || kind > 130 {
			continue
		}
		modelSelectRow(data, kind, -1, func(row map[string]string) bool {
			id, err := strconv.Atoi(row["ID"])
			if err == nil && id >= 0 && id < 100000000 && row["MainData"] != "" && row["MainData"] != "p_dummy" && row["MainAB"] != "" && len(row["Name"]) < 512 && len(row["Parent"]) <= 128 {
				list = append(list, SculptAsset{"", firstNonemptySculptName(row), kind, id, row["Parent"]})
			}
			return len(list) >= 3001
		})
		if len(list) > 3000 {
			return nil
		}
	}
	guid := strings.TrimSpace(doc.GUID)
	if guid == "" || !strings.EqualFold(guid, mod.GUID) {
		return nil
	}
	for i := range list {
		list[i].GUID = guid
	}
	return list
}

func firstNonemptySculptName(row map[string]string) string {
	if row["Name"] != "" {
		return row["Name"]
	}
	return row["MainData"]
}

func (a *App) validateSculptMods(game string, d ModelSculptDraft) error {
	if len(d.Slots) > previewSlotLimit {
		return errSculpt
	}
	var index *previewCatalog
	checked := map[string][]SculptAsset{}
	for _, s := range d.Slots {
		if s.GUID == "" {
			continue
		}
		if s.Source != -1 || len(s.GUID) > 256 {
			return errSculpt
		}
		if index == nil {
			var err error
			index, err = a.sculptMods(game)
			if err != nil {
				return err
			}
		}
		if _, ok := checked[s.GUID]; !ok {
			mod, found := index.entries[strings.ToLower(s.GUID)]
			if !found || !mod.Enabled {
				return errors.New("所选饰品 Mod 已停用或移除")
			}
			checked[s.GUID] = sculptAssets(mod)
		}
		valid := false
		for _, v := range checked[s.GUID] {
			if v.GUID == s.GUID && v.Type == s.Type && v.ID == s.ID {
				valid = true
				break
			}
		}
		if !valid {
			return errors.New("所选饰品不在当前游戏的 Mod 列表中")
		}
	}
	return nil
}
