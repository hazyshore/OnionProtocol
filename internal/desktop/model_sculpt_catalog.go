package desktop

import (
	"archive/zip"
	"context"
	"encoding/base64"
	"encoding/xml"
	"errors"
	"io"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"
)

type SculptAsset struct {
	Preview string `json:"preview,omitempty"`
	Texture string `json:"texture,omitempty"`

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
	return a.searchSculptAssets(id, query, "accessory")
}
func (a *App) ModelGarmentSearch(id, query string) ([]SculptAsset, error) {
	return a.searchSculptAssets(id, query, "garment")
}

type ModelAssetPage struct {
	Items []SculptAsset `json:"items"`
	Next  int           `json:"next"`
	Total int           `json:"total"`
}

func (a *App) searchSculptAssets(id, query, group string) ([]SculptAsset, error) {
	if strings.TrimSpace(query) == "" {
		return nil, errSculpt
	}
	page, err := a.ModelBrowseParts(id, query, group, 0)
	if err == nil && page.Next > 0 {
		return nil, errors.New("匹配的包过多，请输入更完整的包名或 GUID")
	}
	return page.Items, err
}

// Keep even a blank library query bounded. Rank likely packages first,
// then inspect the actual list categories, never infer a match from a name.
func (a *App) ModelBrowseParts(id, query, group string, offset int) (ModelAssetPage, error) {
	var page ModelAssetPage
	hints := map[string][]string{
		"hair":      {"hair", "发型", "髪"},
		"garment":   {"cloth", "outfit", "costume", "dress", "shoes", "服装", "衣装"},
		"clothing":  {"cloth", "outfit", "costume", "dress", "服装", "衣装"},
		"shoes":     {"shoe", "heel", "stiletto", "boots", "鞋", "靴"},
		"accessory": {"accessor", "acc_", "acs", "饰品", "配件"},
	}[group]
	if len(hints) == 0 || offset < 0 {
		return page, errSculpt
	}
	m := &a.model
	m.Lock()
	active, game := m.id, m.unityInfo.Game
	m.Unlock()
	query = strings.ToLower(strings.TrimSpace(query))
	if id == "" || id != active || len(query) > 256 {
		return page, errSculpt
	}
	index, err := a.sculptMods(game)
	if err != nil {
		return page, err
	}
	if index == nil {
		return page, nil
	}
	var keys, other []string
	for k, v := range index.entries {
		name := strings.ToLower(v.File + " " + v.GUID)
		if k == v.GUID && v.Enabled && strings.Contains(name, query) {
			if slices.ContainsFunc(hints, func(h string) bool { return strings.Contains(name, h) }) {
				keys = append(keys, k)
			} else {
				other = append(other, k)
			}
		}
	}
	sort.Strings(keys)
	sort.Strings(other)
	keys = append(keys, other...)
	page.Total = len(keys)
	if offset >= len(keys) {
		return page, nil
	}
	limit := min(len(keys), offset+60)
	for pos := offset; pos < limit; pos++ {
		k := keys[pos]
		rows := catalogAssets(index.entries[k], group)
		preview := base64.RawURLEncoding.EncodeToString([]byte(game + "_mods\x00" + k))
		for i := range rows {
			rows[i].Preview = preview
		}
		page.Items = append(page.Items, rows...)
		if (pos+1 == limit || len(page.Items) >= 256) && pos+1 < len(keys) {
			page.Next = pos + 1
			break
		}
	}
	return page, nil
}

func catalogAssets(mod ModRow, group string) []SculptAsset {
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
		data = decodeModList(data)
		first := strings.TrimLeft(string(data[:min(32, len(data))]), "\ufeff \t\"")
		if len(first) < 3 {
			continue
		}
		kind, e := strconv.Atoi(first[:3])
		if e != nil || !catalogCategory(group, kind) {
			continue
		}
		modelSelectRow(data, kind, -1, func(row map[string]string) bool {
			id, err := strconv.Atoi(row["ID"])
			if err == nil && id <= 2147483647 && (id > 0 || group == "accessory" && id == 0) && row["MainData"] != "" && row["MainData"] != "p_dummy" && row["MainAB"] != "" && len(row["Name"]) < 512 && len(row["Parent"]) <= 128 {
				list = append(list, SculptAsset{Name: firstNonemptySculptName(row), Type: kind, ID: id, Parent: row["Parent"], Texture: row["ThumbTex"]})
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

func catalogCategory(group string, kind int) bool {
	switch group {
	case "accessory":
		return kind >= 121 && kind <= 130
	case "hair":
		return kind >= 101 && kind <= 104
	case "garment":
		return kind >= 105 && kind <= 112
	case "clothing":
		return kind >= 105 && kind < 112
	case "shoes":
		return kind == 112
	}
	return false
}

func firstNonemptySculptName(row map[string]string) string {
	if row["Name"] != "" {
		return row["Name"]
	}
	return row["MainData"]
}

func (a *App) validateSculptMods(game string, d ModelSculptDraft) error {
	if len(d.Slots) > previewSlotLimit || len(d.Garments) > 9 || len(d.Hair) > 4 {
		return errSculpt
	}
	var index *previewCatalog
	type key struct {
		guid  string
		group string
	}
	checked := map[key][]SculptAsset{}
	validate := func(guid string, kind, id int, group string) error {
		if len(guid) > 256 {
			return errSculpt
		}
		if index == nil {
			var err error
			index, err = a.sculptMods(game)
			if err != nil {
				return err
			}
		}
		k := key{guid, group}
		if _, ok := checked[k]; !ok {
			mod, found := index.entries[strings.ToLower(guid)]
			if !found || !mod.Enabled {
				return errors.New("所选部件的 Mod 已停用或移除")
			}
			checked[k] = catalogAssets(mod, group)
		}
		if !slices.ContainsFunc(checked[k], func(x SculptAsset) bool { return x.GUID == guid && x.Type == kind && x.ID == id }) {
			return errors.New("所选部件不在当前游戏对应部位的 Mod 列表中")
		}
		return nil
	}
	for _, s := range d.Hair {
		if s.GUID != "" {
			if s.Index < 0 || s.Index >= 4 || s.Import != nil {
				return errSculpt
			}
			if err := validate(s.GUID, 101+s.Index, s.ID, "hair"); err != nil {
				return err
			}
		}
	}
	for _, s := range d.Garments {
		if s.GUID == "" {
			continue
		}
		if s.Index < 0 || s.Index > 8 || s.ID <= 0 || s.Path != "" {
			return errGarment
		}
		if err := validate(s.GUID, 105+min(s.Index, 7), s.ID, "garment"); err != nil {
			return err
		}
	}
	for _, s := range d.Slots {
		if s.GUID == "" {
			continue
		}
		if s.Source != -1 {
			return errSculpt
		}
		if err := validate(s.GUID, s.Type, s.ID, "accessory"); err != nil {
			return err
		}
	}
	return nil
}
