package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

//go:embed share_baseline.json
var shareBuiltInBaseline []byte

type SharePackageOptions struct {
	Layout          string `json:"layout"`
	Installed       bool   `json:"installed"`
	Repository      bool   `json:"repository"`
	ExcludeBaseline bool   `json:"excludeBaseline"`
	ExcludeHF       *bool  `json:"excludeHF,omitempty"`
	Baseline        string `json:"baseline"`
	Owner           string `json:"owner"`
}

type shareCardInfo struct {
	Name        string `json:"file_name"`
	ArchivePath string `json:"archive_path"`
	Folder      string `json:"folder,omitempty"`
	Game        string `json:"game"`
	Gender      string `json:"gender,omitempty"`
	Kind        string `json:"file_type"`
}

type shareInfo struct {
	Schema  string          `json:"schema"`
	Created string          `json:"created_at"`
	Layout  string          `json:"layout"`
	Cards   []shareCardInfo `json:"cards"`
}

type shareCatalogMod struct {
	Source string
	ModRow
	Game string
}

type shareCatalog struct {
	guid     map[string][]shareCatalogMod
	warnings []string
}

func (a *App) shareCatalog() (shareCatalog, error) {
	return a.shareCatalogFor(context.Background(), nil)
}

func (a *App) shareCatalogFor(ctx context.Context, fallback *SharePackageOptions) (shareCatalog, error) {
	result := shareCatalog{guid: map[string][]shareCatalogMod{}}
	db, err := a.repository.connection()
	if err != nil {
		return result, err
	}
	sources, err := a.repository.sources(ctx, db)
	if err != nil {
		return result, err
	}
	roots := map[string]string{}
	for _, s := range sources {
		roots[s.Key] = s.Root
	}
	rows, err := db.QueryContext(ctx, `SELECT source_key,guid,primary_guid,name,author,version,file_name,path,relative_path,source_root,game,enabled FROM zipmod_global_index ORDER BY source_key`)
	if err != nil {
		return result, err
	}
	defer rows.Close()
	for rows.Next() {
		var mod shareCatalogMod
		if err = rows.Scan(&mod.Source, &mod.GUID, &mod.Primary, &mod.Name, &mod.Author, &mod.Version, &mod.File, &mod.Path, &mod.Relative, &mod.Root, &mod.Game, &mod.Enabled); err != nil {
			return result, err
		}
		if roots[mod.Source] == "" || !sameModPath(roots[mod.Source], mod.Root) {
			continue
		}
		key := strings.ToLower(mod.GUID)
		result.guid[key] = append(result.guid[key], mod)
	}
	if err = rows.Err(); err != nil {
		return result, err
	}
	rows.Close()
	if fallback == nil {
		return result, nil
	}
	indexed := map[string]string{}
	known, err := db.QueryContext(ctx, "SELECT source_key,source_root FROM zipmod_global_sources")
	if err != nil {
		return result, err
	}
	for known.Next() {
		var key, path string
		if err = known.Scan(&key, &path); err != nil {
			known.Close()
			return result, err
		}
		indexed[key] = path
	}
	err = known.Err()
	known.Close()
	if err != nil {
		return result, err
	}
	for _, source := range sources {
		game := source.Key == "kk_mods" || source.Key == "kks_mods"
		if source.Root == "" || sameModPath(indexed[source.Key], source.Root) || game && !fallback.Installed || !game && !fallback.Repository {
			continue
		}
		scan, _, err := a.repository.scanSource(ctx, db, source, a.share.report)
		if err != nil {
			if ctx.Err() != nil {
				return result, ctx.Err()
			}
			result.warnings = append(result.warnings, source.Label+" · "+err.Error())
			continue
		}
		for guid, mod := range scan.Index {
			row := ModRow{GUID: guid, Primary: mod.GUID, Name: mod.Name, Version: mod.Version, Author: mod.Author, File: mod.File, Relative: mod.Relative, Path: mod.Path, Root: mod.Root, Enabled: mod.Enabled}
			result.guid[guid] = append(result.guid[guid], shareCatalogMod{Source: source.Key, ModRow: row, Game: mod.Game})
		}
	}
	return result, nil
}

func shareGUIDCandidates(guid string) []string {
	value := strings.ToLower(strings.TrimSpace(guid))
	trimmed := strings.TrimSpace(strings.TrimLeft(value, "!&"))
	candidates := []string{value}
	// Short IDs are valid in structured resolver records. The legacy
	// one-character repair would also match an unrelated short mod.
	if shortModID(value) {
		if trimmed != value && trimmed != "" {
			candidates = append(candidates, trimmed)
		}
		return candidates
	}
	if trimmed != value {
		candidates = append(candidates, trimmed)
		if chars := []rune(trimmed); len(chars) > 1 {
			candidates = append(candidates, strings.TrimSpace(string(chars[1:])))
		}
	}
	if chars := []rune(value); len(chars) > 1 {
		candidates = append(candidates, strings.TrimSpace(string(chars[1:])))
	}
	return candidates
}

func shareMatchesGUID(set map[string]bool, guid string) bool {
	for _, candidate := range shareGUIDCandidates(guid) {
		if candidate != "" && set[candidate] {
			return true
		}
	}
	return false
}

func (c shareCatalog) resolve(guid, game string, options SharePackageOptions) (shareCatalogMod, bool) {
	for _, want := range []string{game + "_mods", "mod_repository", "mod_repository_2"} {
		if (want == game+"_mods" && !options.Installed) || (want != game+"_mods" && !options.Repository) {
			continue
		}
		for _, candidate := range shareGUIDCandidates(guid) {
			for _, mod := range c.guid[candidate] {
				if mod.Source != want {
					continue
				}
				if _, err := modRelative(mod.Root, mod.Path); err != nil {
					continue
				}
				return mod, true
			}
		}
	}
	return shareCatalogMod{}, false
}

func shareGUIDBaseline(path string) (map[string]bool, error) {
	data, err := shareReadJSON(path, 32<<20)
	if err != nil {
		return nil, err
	}
	out := map[string]bool{}
	add := func(value string) {
		if key := strings.ToLower(strings.TrimSpace(value)); key != "" {
			out[key] = true
		}
	}
	var raw []json.RawMessage
	var document struct {
		GUIDs   []json.RawMessage `json:"guids"`
		Aliases []json.RawMessage `json:"aliases"`
	}
	if err := json.Unmarshal(data, &raw); err != nil {
		if err = json.Unmarshal(data, &document); err != nil {
			return nil, err
		}
		raw = append(document.GUIDs, document.Aliases...)
	}
	for _, value := range raw {
		var text string
		if json.Unmarshal(value, &text) == nil {
			add(text)
			continue
		}
		var item struct {
			GUID      string   `json:"guid"`
			Old       string   `json:"old_guid"`
			OldCamel  string   `json:"guidOld"`
			OldSnake  string   `json:"guid_old"`
			Migration []string `json:"migration_guids"`
		}
		if json.Unmarshal(value, &item) == nil {
			add(item.GUID)
			add(item.Old)
			add(item.OldCamel)
			add(item.OldSnake)
			for _, alias := range item.Migration {
				add(alias)
			}
		}
	}
	if len(out) == 0 {
		return nil, errors.New("G 大整合 JSON 没有可用 GUID")
	}
	return out, nil
}

type shareBaselineFilters struct {
	gPack map[string]bool
	hf    map[string]bool
}

func shareBaselines(options SharePackageOptions) (shareBaselineFilters, error) {
	var filters shareBaselineFilters
	useBuiltInG := options.ExcludeBaseline && options.Baseline == ""
	// Older callers used one switch for both built-in sets. A custom JSON
	// previously replaced the combined set in its entirety.
	useHF := useBuiltInG
	if options.ExcludeHF != nil {
		useHF = *options.ExcludeHF
	}
	if useBuiltInG || useHF {
		var builtIn struct {
			GPack []string `json:"gPack"`
			HF    []string `json:"hfPack"`
		}
		if err := json.Unmarshal(shareBuiltInBaseline, &builtIn); err != nil {
			return filters, fmt.Errorf("读取内置整合包基准：%w", err)
		}
		if useBuiltInG {
			filters.gPack = shareBaselineSet(builtIn.GPack)
		}
		if useHF {
			filters.hf = shareBaselineSet(builtIn.HF)
		}
	}
	if options.ExcludeBaseline && !useBuiltInG {
		var err error
		filters.gPack, err = shareGUIDBaseline(options.Baseline)
		return filters, err
	}
	return filters, nil
}

func shareBaselineSet(guids []string) map[string]bool {
	set := make(map[string]bool, len(guids))
	for _, guid := range guids {
		set[guid] = true
	}
	return set
}

func (filters shareBaselineFilters) matches(guid string, mod shareCatalogMod) (gPack, hf bool) {
	if len(filters.gPack) == 0 && len(filters.hf) == 0 {
		return false, false
	}
	primary := strings.ToLower(mod.Primary)
	return shareMatchesGUID(filters.gPack, guid) || filters.gPack[primary],
		shareMatchesGUID(filters.hf, guid) || filters.hf[primary]
}

func shareGender(name string) string {
	name = strings.ToLower(name)
	if !strings.Contains(name, "female") && (strings.Contains(name, "koikatu_m") || strings.Contains(name, "chara_m") || strings.Contains(name, "male")) {
		return "male"
	}
	return "female"
}

func shareGame(meta *cardMetadata, path string) string {
	if meta.Game == "kk" || meta.Game == "kks" {
		return meta.Game
	}
	return shareGameHint(path)
}

func shareGameHint(path string) string {
	for _, part := range strings.FieldsFunc(strings.ToLower(path), func(r rune) bool { return r == '/' || r == '\\' }) {
		switch part {
		case "kks", "sunshine", "ks", "kksmod", "kksmods":
			return "kks"
		case "kk", "koikatu", "koikatsu", "kkmod", "kkmods":
			return "kk"
		}
	}
	return ""
}

func shareUniqueArc(used map[string]bool, path string) string {
	path = filepath.ToSlash(path)
	ext := filepath.Ext(path)
	base := strings.TrimSuffix(path, ext)
	for i := 1; used[strings.ToLower(path)]; i++ {
		path = fmt.Sprintf("%s_%d%s", base, i, ext)
	}
	used[strings.ToLower(path)] = true
	return path
}

func (a *App) ShareBuildPackage(paths []string, output string, options SharePackageOptions) (_ ShareResult, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ctx, done := a.share.begin("生成分享包", &logErr)
	defer done()
	if len(paths) == 0 {
		return ShareResult{}, errors.New("请先加入卡片")
	}
	output, err := sharePath(output)
	if err != nil {
		return ShareResult{}, err
	}
	if !strings.EqualFold(filepath.Ext(output), ".zip") {
		output += ".zip"
	}
	result := ShareResult{Output: output, Missing: []string{}, Warnings: []string{}}
	catalog := shareCatalog{}
	if options.Installed || options.Repository {
		catalog, err = a.shareCatalogFor(ctx, &options)
		if err != nil {
			return result, err
		}
		if len(catalog.guid) == 0 {
			result.Warnings = append(result.Warnings, "全局 Mod 索引为空。请先在 Mod 仓库建立索引以补齐依赖。")
		}
		result.Warnings = append(result.Warnings, catalog.warnings...)
	}
	baseline, err := shareBaselines(options)
	if err != nil {
		return result, err
	}
	excludedOwner, err := a.shareOwnerGUIDs(options.Owner)
	if err != nil {
		return result, err
	}
	layout := options.Layout
	if layout != "centralized" {
		layout = "grouped"
	}
	info := shareInfo{Schema: "onion.share_info.v1", Created: time.Now().Format(time.RFC3339), Layout: layout}
	used, cardPaths, missed := map[string]bool{}, map[string]bool{}, map[string]bool{}
	err = shareZip(output, func(writer *zip.Writer) error {
		baseExcluded, gPackMatches, hfMatches, reconcileExcluded := map[string]bool{}, map[string]bool{}, map[string]bool{}, map[string]bool{}
		centralMods := map[string]bool{}
		for index, raw := range paths {
			a.share.report("正在生成分享包", index, len(paths), filepath.Base(raw))
			if err := ctx.Err(); err != nil {
				return err
			}
			card, err := shareSingleFile(raw)
			if err != nil {
				return err
			}
			key := normalizedModKey(card.path())
			if cardPaths[key] {
				continue
			}
			cardPaths[key] = true
			meta, err := shareCardMeta(card)
			if err != nil {
				return err
			}
			if meta == nil {
				return fmt.Errorf("无法识别卡片：%s", card.path())
			}
			game := shareGame(meta, card.path())
			if game == "" {
				game = "kk"
			}
			name := filepath.Base(card.rel)
			folder := shareUniqueArc(used, shareSafeName(strings.TrimSuffix(name, filepath.Ext(name))))
			cardDir, modDir := folder+"/card", folder+"/mods"
			written := map[string]bool{}
			if layout == "centralized" {
				cardDir, modDir = "cards", "mods"
				written = centralMods
			}
			arc := shareUniqueArc(used, cardDir+"/"+name)
			f, err := card.open()
			if err != nil {
				return err
			}
			err = shareZipFile(writer, arc, shareReader{ctx, f})
			f.Close()
			if err != nil {
				return err
			}
			record := shareCardInfo{Name: name, ArchivePath: arc, Folder: folder, Game: game, Kind: meta.Kind}
			if meta.Kind == "character" {
				record.Gender = shareGenderFromCard(card, meta)
			}
			info.Cards = append(info.Cards, record)
			result.Cards++
			if !options.Installed && !options.Repository {
				continue
			}
			guids, err := shareCardGUIDs(ctx, card, meta)
			if err != nil {
				if ctx.Err() != nil {
					return ctx.Err()
				}
				result.Warnings = append(result.Warnings, fmt.Sprintf("%s 的依赖无法解析：%v", name, err))
				continue
			}
			for _, guid := range shareKeys(guids) {
				mod, found := catalog.resolve(guid, game, options)
				if gPack, hf := baseline.matches(guid, mod); gPack || hf {
					baseExcluded[guid] = true
					if gPack {
						gPackMatches[guid] = true
					}
					if hf {
						hfMatches[guid] = true
					}
					continue
				}
				if excludedOwner[guid] || found && excludedOwner[strings.ToLower(mod.Primary)] {
					reconcileExcluded[guid] = true
					continue
				}
				if !found {
					missed[guid] = true
					continue
				}
				modKey := normalizedModKey(mod.Path)
				if written[modKey] {
					continue
				}
				f, err := modOpenIndexed(mod.ModRow)
				if err != nil {
					missed[guid] = true
					continue
				}
				arc := shareUniqueArc(used, modDir+"/"+filepath.Base(mod.Path))
				err = shareZipFile(writer, arc, shareReader{ctx, f})
				f.Close()
				if err != nil {
					return err
				}
				written[modKey] = true
				result.Mods++
			}
		}
		if result.Cards == 0 {
			return errors.New("没有可打包的卡片")
		}
		result.Missing = shareKeys(missed)
		if err := ctx.Err(); err != nil {
			return err
		}
		data, err := shareJSON(info)
		if err != nil {
			return err
		}
		if err = shareZipFile(writer, "onion_share_info.json", bytes.NewReader(data)); err != nil {
			return err
		}
		summary := fmt.Sprintf("OnionProtocol 分享包\n卡片 %d 张\nMod %d 个\n整合包基准排除 %d 个（去重）\nG 大整合命中 %d 个\nHF 整合包命中 %d 个\n账本排除 %d 个\n缺失 %d 个\n%s\n%s",
			result.Cards, result.Mods, len(baseExcluded), len(gPackMatches), len(hfMatches), len(reconcileExcluded), len(missed), strings.Join(result.Missing, "\n"), strings.Join(result.Warnings, "\n"))
		return shareZipFile(writer, "README.txt", strings.NewReader(summary))
	})
	if errors.Is(err, context.Canceled) {
		return result, errors.New("已取消生成分享包")
	}
	return result, err
}

func shareKeys(m map[string]bool) []string {
	keys := make([]string, 0, len(m))
	for key := range m {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	return keys
}
