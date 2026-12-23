package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/csv"
	"fmt"
	"io"
	"maps"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/japanese"
)

// The card's resolver records disambiguate slots shared by several zipmods.
// Use the active game selection before trying external repositories.
// Paths come from the application's index, never from an embedded card record.
func (a *App) modelResolveMods(ctx context.Context, card *editorCard, character modelFields, hairTargets map[int]string, unresolved previewModReport) []string {
	ext := card.block("KKEx")
	if ext == nil || ext.data == nil {
		return nil
	}
	var records []*editorMP
	for _, plugin := range ext.data.pairs {
		if !isModResolverKey(plugin.key.text()) {
			continue
		}
		_, data := editorPluginData(plugin.value)
		if info := data.at("info"); info != nil {
			records = info.items
		}
	}
	rules := previewReplacementRules(card, character)
	if len(records) == 0 && len(rules) == 0 {
		return nil
	}
	outfit := character["coordinate"].(int)
	prefix := "outfit" + strconv.Itoa(outfit) + "."
	key := card.game + "_mods"
	root := a.repository.configuredPath(key)
	if root == "" {
		root = filepath.Join(a.repository.configuredPath(card.game+"_root"), "mods")
	}
	var notes []string
	var installed *previewCatalog
	if root != "" {
		var err error
		installed, err = a.previewMods(ctx, card.game, root)
		if err != nil && ctx.Err() == nil {
			notes = append(notes, "实时 Mod 列表不可用，沿用已建索引")
		}
	}
	lookup := func(guid string) (ModRow, bool) {
		if installed != nil {
			row, ok := installed.entries[guid]
			return row, ok
		}
		id := base64.RawURLEncoding.EncodeToString([]byte(key + "\x00" + guid))
		row, err := a.repository.find(ctx, id)
		return row, err == nil && row.Enabled && sameModPath(root, row.Root)
	}
	var faceReferences []modelFields
	external := a.externalPreviewLookup(ctx, card.game)
	texture := func(guid string, category, slot int, ref modelFields) (ModRow, bool) {
		mod, found := lookup(guid)
		if found && modelZipPiece(mod, category, slot, ref) {
			return mod, true
		}
		if external(guid, category, slot, ref) {
			notes = append(notes, fmt.Sprintf("外部仓库贴图 · %s · %d", guid, slot))
			return ModRow{}, true
		}
		return ModRow{}, false
	}
	// Defer split bundles until we know every selected package in this
	// coordinate. The CSV owner and the UnityFS provider can be different.
	providers := map[string]ModRow{}
	var pending []modelBundleRequest
	register := func(mod ModRow) {
		if mod.Enabled && sameModPath(mod.Root, root) {
			providers[mod.Path] = mod
		}
	}
	pieces := character["pieces"].([]modelFields)
	for _, record := range records {
		if ctx.Err() != nil {
			break
		}
		if raw := record.binary(); len(raw) > 0 && len(raw) < 65536 {
			record, _ = decodeEditorMP(raw)
		}
		category, _ := record.at("CategoryNo").integer()
		faceTexture := category >= 400 && category <= 429
		if !faceTexture && category != 430 && (category < 100 || category > 212) {
			continue
		}
		prop := record.at("Property").text()
		if character["externalCoordinate"] == true && !strings.HasPrefix(prop, "outfit") {
			prop = prefix + prop
		}
		accessory := strings.HasPrefix(prop, prefix+"accessory")
		if (category >= 105 && !faceTexture || strings.HasPrefix(prop, "outfit")) && !strings.HasPrefix(prop, prefix) {
			continue
		}
		guid := strings.ToLower(strings.TrimSpace(record.at("ModID").text()))
		if guid == "" {
			continue
		}
		slot, ok := record.at("Slot").integer()
		if !ok {
			continue
		}
		local, localOK := record.at("LocalSlot").integer()
		original, savedGUID := slot, guid
		guid, slot = installed.migrate(guid, category, slot)
		if category == 430 {
			slotNo, channel, ok := previewPatternSlot(strings.TrimPrefix(prop, prefix))
			if !ok {
				continue
			}
			// A saved number can be reused by a different mod on the next fabric.
			// Never make per-coordinate references global catalog entries.
			var ref modelFields
			for _, p := range pieces {
				sub := p["role"] == "clothesPart"
				if !sub && (p["role"] != "clothes" || p["index"] != slotNo) || sub && slotNo != 0 {
					continue
				}
				layers, _ := p["fields"].(modelFields)["colorInfo"].([]any)
				if len(layers) <= channel {
					continue
				}
				layer, _ := layers[channel].(map[string]any)
				saved, valid := mpEditorValue(layer["pattern"]).integer()
				if !valid || saved != original && (!localOK || saved != local) {
					continue
				}
				if ref == nil {
					ref = modelFields{"guid": guid, "slot": slot, "categoryNo": 430}
					if guid != "" {
						if _, found := texture(guid, 430, slot, ref); !found {
							notes = append(notes, fmt.Sprintf("衣装图案未定位 · %s · %d", guid, slot))
							ref["missingZipmod"] = true
						}
					}
				}
				refs, _ := p["patternReferences"].(modelFields)
				if refs == nil {
					refs = modelFields{}
					p["patternReferences"] = refs
				}
				refs[strconv.Itoa(channel)] = ref
			}
			continue
		}
		if faceTexture && guid == "" {
			continue
		}
		if faceTexture {
			if !strings.HasPrefix(prop, "ChaFileFace.") && !strings.HasPrefix(prop, "ChaFileMakeup.") {
				continue
			}
			ref := modelFields{"property": prop, "categoryNo": category, "guid": guid, "slot": original}
			if mod, found := texture(guid, category, slot, ref); found {
				register(mod)
				faceReferences = append(faceReferences, ref)
			} else {
				notes = append(notes, fmt.Sprintf("面部资源列表未匹配 · %s · %s · %d", guid, prop, slot))
				unresolved.add(guid, "面部贴图")
			}
			continue
		}
		for _, piece := range pieces {
			if piece["categoryNo"] != category || piece["slot"] != original && (!localOK || piece["slot"] != local) {
				continue
			}
			index := piece["index"].(int)
			if (piece["role"] == "accessory") != accessory || accessory && !strings.HasPrefix(prop, prefix+"accessory"+strconv.Itoa(index)+".") {
				continue
			}
			if !accessory && category == 112 && (index == 7) != strings.HasSuffix(prop, "Inner") {
				continue
			}
			if guid == "" {
				piece["slot"] = original
				continue
			}
			piece["slot"] = slot
			piece["guid"] = guid
			mod, found := lookup(guid)
			var request modelBundleRequest
			if found {
				register(mod)
			}
			if !found || !modelZipLookup(mod, category, slot, piece, nil, &request) {
				if request.row != nil {
					pending = append(pending, request)
					break
				}
				piece["missingZipmod"] = true
				piece["warning"] = "未找到 Mod · " + guid
				notes = append(notes, "缺失或未索引 · "+guid)
			} else if expected := hairTargets[index]; accessory && category == 122 && expected != "" && piece["asset"] != expected {
				if a.modelAlignHair(ctx, card.game, savedGUID, mod, original, expected, piece) {
					notes = append(notes, fmt.Sprintf("发饰槽 %d · 已核对跨版本编号 %d → %v（仅预览）", index, slot, piece["slot"]))
				}
			}
			break
		}
	}
	notes = append(notes, resolvePreviewBundles(ctx, providers, pending, installed, a.repository.configuredPath(card.game+"_root"))...)
	for i, p := range pieces {
		if p["role"] != "accessory" {
			continue
		}
		index := p["index"].(int)
		rule, ok := rules[index]
		if !ok {
			continue
		}
		rule.guid, rule.id = installed.migrate(rule.guid, rule.category, rule.id)
		target := replacementAccessory(p, rule)
		if rule.guid != "" {
			mod, found := lookup(rule.guid)
			if !found || !modelZipPiece(mod, rule.category, rule.id, target) {
				// Only a known placeholder may fall through to the isolated
				// repository reader. Keep an existing accessory on a miss.
				if p["guid"] != "whateverthefuckholder" {
					notes = append(notes, fmt.Sprintf("KK_WTFix 饰品 %d 未找到 %s，保留原饰品", index+1, rule.guid))
					unresolved.add(rule.guid, fmt.Sprintf("饰品 %d（保留原饰品）", index+1))
					continue
				}
				target["missingZipmod"], target["warning"] = true, "未找到 Mod · "+rule.guid
				notes = append(notes, "缺失或未索引 · "+rule.guid)
			}
		}
		pieces[i] = target
		if guid, ok := p["guid"].(string); ok && p["missingZipmod"] == true {
			for j, s := range notes {
				if s == "缺失或未索引 · "+guid {
					notes = append(notes[:j], notes[j+1:]...)
					break
				}
			}
		}
		notes = append(notes, fmt.Sprintf("KK_WTFix 饰品 %d · 分类 %d · 编号 %d", index+1, rule.category, rule.id))
	}
	visible := pieces[:0]
	for _, piece := range pieces {
		if piece["asset"] != "p_dummy" {
			visible = append(visible, piece)
		}
	}
	character["pieces"] = visible
	if len(faceReferences) > 0 {
		character["faceReferences"] = faceReferences
	}
	return notes
}

func previewPatternSlot(prop string) (int, int, bool) {
	for i, s := range []string{"Top", "Bot", "Bra", "Shorts", "Gloves", "Pants", "Socks", "ShoesInner", "ShoesOuter"} {
		if tail, ok := strings.CutPrefix(prop, "ChaFileClothes.Clothes"+s+"Pattern"); ok && len(tail) == 1 && tail[0] >= '0' && tail[0] <= '3' {
			return i, int(tail[0] - '0'), true
		}
	}
	return 0, 0, false
}

type accessoryReplacement struct {
	guid         string
	category, id int
}

func previewReplacementRules(card *editorCard, character modelFields) map[int]accessoryReplacement {
	if card.game != "kk" && card.game != "kks" {
		return nil
	}
	fields := previewPlugin(card, "madevil.kk.wtf")
	if fields == nil {
		fields = previewPlugin(card, "madevil.kk.WhateverTheFuck")
	}
	blob := fields.at("WhateverTheFuckRules")
	if blob == nil || len(blob.binary()) > 8<<20 {
		return nil
	}
	list := editorUnwrap(blob)
	if list == nil || len(list.items) > 8192 {
		return nil
	}
	out := map[int]accessoryReplacement{}
	for _, row := range list.items {
		coord, ok := row.at("Coordinate").integer()
		if character["externalCoordinate"] != true && (!ok || coord != character["coordinate"]) {
			continue
		}
		idx, ok := row.at("Slot").integer()
		if !ok || idx < 0 || idx >= previewSlotLimit {
			continue
		}
		cat, ok := row.at("SrcCategoryNo").integer()
		if !ok || !previewAccessoryType(cat) {
			continue
		}
		id, ok := row.at("SrcItemID").integer()
		if !ok || id < 0 || id > 1<<31-1 {
			continue
		}
		guid := strings.ToLower(strings.TrimSpace(row.at("SrcGUID").text()))
		if len(guid) > 512 || strings.ContainsRune(guid, 0) {
			continue
		}
		out[idx] = accessoryReplacement{guid, cat, id}
	}
	return out
}

// Keep the saved transforms, colours and parent. Bundle and item metadata
// must come from the replacement list, never from the old holder.
func replacementAccessory(old modelFields, r accessoryReplacement) modelFields {
	fields, _ := old["fields"].(modelFields)
	saved := maps.Clone(fields)
	if saved == nil {
		saved = modelFields{}
	}
	saved["id"], saved["type"] = r.id, r.category
	part := modelFields{"role": "accessory", "index": old["index"], "categoryNo": r.category, "slot": r.id,
		"native": saved, "fields": saved}
	if r.guid != "" {
		part["guid"] = r.guid
	}
	if previewClothesAccessory(r.category) {
		part["clothesToAccessory"] = true
	}
	if r.category >= 101 && r.category <= 104 {
		part["hairToAccessory"] = true
	}
	return part
}

// Some KK backports renumber the original KKS list. Require both independent
// pieces of evidence (card material and alternate game's GUID+slot) and load
// only the active game's bundle. Never rename a material by fuzzy matching.
func (a *App) modelAlignHair(ctx context.Context, game, guid string, installed ModRow, slot int, expected string, piece modelFields) bool {
	other := "kks"
	if game == "kks" {
		other = "kk"
	}
	key := other + "_mods"
	root := a.repository.configuredPath(key)
	if root == "" {
		root = filepath.Join(a.repository.configuredPath(other+"_root"), "mods")
	}
	alternate, err := a.repository.find(ctx, base64.RawURLEncoding.EncodeToString([]byte(key+"\x00"+guid)))
	if err != nil || !sameModPath(root, alternate.Root) {
		return false
	}
	ref := modelFields{}
	if !modelZipPiece(alternate, 122, slot, ref) || ref["asset"] != expected {
		return false
	}
	row, ok := piece["runtimeTextures"].(map[string]string)
	if !ok || !strings.HasPrefix(row["MainData"], "p_acs_head_hair_") {
		return false
	}
	return modelZipSelect(installed, 122, slot, piece, func(candidate map[string]string) bool {
		return candidate["MainData"] == expected && candidate["MainAB"] == row["MainAB"] && candidate["Parent"] == row["Parent"]
	})
}

func modelZipPiece(mod ModRow, category, slot int, piece modelFields) bool {
	return modelZipSelect(mod, category, slot, piece, nil)
}

func modelZipSelect(mod ModRow, category, slot int, piece modelFields, match func(map[string]string) bool) bool {
	return modelZipLookup(mod, category, slot, piece, match, nil)
}

type modelBundleRequest struct {
	owner    ModRow
	modified int64
	piece    modelFields
	row      map[string]string
	slot     int
}

func previewBundleKey(name string) string {
	key := strings.ToLower(strings.ReplaceAll(name, "\\", "/"))
	if !strings.HasPrefix(key, "abdata/") || !strings.HasSuffix(key, ".unity3d") || path.Clean(key) != key || strings.ContainsAny(key, ":\x00") {
		return ""
	}
	return key
}

// Explicit dependencies win. Then check stock and, only for unresolved
// rows, require a unique exact path in the active game catalog.
func resolvePreviewBundles(ctx context.Context, providers map[string]ModRow, pending []modelBundleRequest, catalog *previewCatalog, gameRoot string) []string {
	if len(pending) == 0 {
		return nil
	}
	type source struct {
		mod            ModRow
		bundle         string
		size, modified int64
	}
	wanted := map[string][]source{}
	for _, req := range pending {
		if key := previewBundleKey("abdata/" + req.row["MainAB"]); key != "" {
			wanted[key] = nil
		}
	}
	visit := func(mod ModRow) {
		if !mod.Enabled {
			return
		}
		f, err := modOpenIndexed(mod)
		if err != nil {
			return
		}
		if st, err := f.Stat(); err == nil && st.Mode().IsRegular() {
			if z, err := zip.NewReader(f, st.Size()); err == nil {
				for _, entry := range z.File {
					key := previewBundleKey(entry.Name)
					if matches, ok := wanted[key]; ok && len(matches) < 2 && entry.Mode().IsRegular() {
						wanted[key] = append(matches, source{mod, entry.Name, st.Size(), st.ModTime().UnixNano()})
					}
				}
			}
		}
		f.Close()
	}
	for _, mod := range providers {
		if ctx.Err() != nil {
			return nil
		}
		visit(mod)
	}
	// The archive can supply a modified list, masks and thumbnails while
	// MainAB is a stock bundle. Assets.bundle reads that stock file in place.
	stock := map[string]bool{}
	explicit := wanted
	wanted = map[string][]source{}
	for key, matches := range explicit {
		if len(matches) != 0 {
			continue
		}
		if gameRoot != "" && strings.HasPrefix(key, "abdata/chara/") {
			if f, err := os.OpenInRoot(gameRoot, filepath.FromSlash(key)); err == nil {
				st, e := f.Stat()
				f.Close()
				if e == nil && st.Mode().IsRegular() {
					stock[key] = true
					continue
				}
			}
		}
		wanted[key] = nil
	}
	if len(wanted) > 0 && catalog != nil {
		for guid, mod := range catalog.entries {
			if ctx.Err() != nil {
				return nil
			}
			if guid != mod.GUID {
				continue
			}
			if _, ok := providers[mod.Path]; !ok {
				visit(mod)
			}
		}
	}
	for key, matches := range wanted {
		explicit[key] = matches
	}
	var notes []string
	for _, req := range pending {
		p, row := req.piece, req.row
		key := previewBundleKey("abdata/" + row["MainAB"])
		matches := explicit[key]
		if stock[key] {
			p["slot"], p["asset"], p["bundle"] = req.slot, row["MainData"], key
			p["path"], p["size"], p["modified"] = req.owner.Path, req.owner.Size, req.modified
			p["bundleReference"], p["runtimeTextures"] = row["MainAB"], row
			notes = append(notes, fmt.Sprintf("内置模型 · %v · %s", p["guid"], row["MainAB"]))
			continue
		}
		if len(matches) == 1 {
			s := matches[0]
			p["slot"], p["asset"], p["bundle"] = req.slot, row["MainData"], s.bundle
			p["path"], p["size"], p["modified"] = s.mod.Path, s.size, s.modified
			p["bundleReference"], p["runtimeTextures"] = row["MainAB"], row
			notes = append(notes, fmt.Sprintf("跨包模型 · %v → %s · %s", p["guid"], s.mod.GUID, row["MainAB"]))
		} else {
			reason := "未找到模型资源包"
			if len(matches) > 1 {
				reason = "模型资源包重名"
			}
			note := fmt.Sprintf("%s · %v · %s", reason, p["guid"], row["MainAB"])
			p["missingZipmod"], p["warning"] = true, note
			notes = append(notes, note)
		}
	}
	return notes
}

func modelZipLookup(mod ModRow, category, slot int, piece modelFields, match func(map[string]string) bool, pending *modelBundleRequest) bool {
	f, err := modOpenIndexed(mod)
	if err != nil {
		return false
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return false
	}
	archive, err := zip.NewReader(f, info.Size())
	if err != nil {
		return false
	}
	paths := map[string]string{}
	for _, entry := range archive.File {
		paths[strings.ToLower(filepath.ToSlash(entry.Name))] = entry.Name
	}
	for _, entry := range archive.File {
		name := strings.ToLower(filepath.ToSlash(entry.Name))
		if !strings.HasPrefix(name, "abdata/list/characustom/") || !strings.HasSuffix(name, ".csv") {
			continue
		}
		file, err := entry.Open()
		if err != nil {
			continue
		}
		raw, err := io.ReadAll(io.LimitReader(file, 8<<20))
		file.Close()
		if err != nil || len(raw) >= 8<<20 {
			continue
		}
		row := modelSelectRow(raw, category, slot, match)
		if row != nil && category >= 400 {
			piece["path"], piece["size"], piece["modified"] = mod.Path, info.Size(), info.ModTime().UnixNano()
			piece["reference"] = row
			piece["runtimeTextures"] = row
			return true
		}
		if row["MainData"] == "p_dummy" {
			piece["asset"] = "p_dummy"
			return true
		}
		bundle := paths["abdata/"+strings.ToLower(filepath.ToSlash(row["MainAB"]))]
		if bundle == "" || row["MainData"] == "" {
			if pending != nil && pending.row == nil && row["MainData"] != "" && previewBundleKey("abdata/"+row["MainAB"]) != "" {
				*pending = modelBundleRequest{owner: mod, modified: info.ModTime().UnixNano(), piece: piece, row: row, slot: slot}
			}
			continue
		}
		if match != nil {
			actual, err := strconv.Atoi(row["ID"])
			if err != nil || actual < 0 {
				continue
			}
			slot = actual
		}
		piece["slot"], piece["asset"], piece["bundle"] = slot, row["MainData"], bundle
		piece["path"], piece["size"], piece["modified"] = mod.Path, info.Size(), info.ModTime().UnixNano()
		piece["bundleReference"], piece["runtimeTextures"] = row["MainAB"], row
		return true
	}
	return false
}

func modelListRow(raw []byte, category, slot int) map[string]string {
	return modelSelectRow(raw, category, slot, nil)
}

func modelSelectRow(raw []byte, category, slot int, match func(map[string]string) bool) map[string]string {
	if !utf8.Valid(raw) {
		raw, _ = japanese.ShiftJIS.NewDecoder().Bytes(raw)
	}
	reader := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})))
	reader.FieldsPerRecord = -1
	reader.LazyQuotes = true
	line, err := reader.Read()
	if err != nil || len(line) == 0 || strings.TrimSpace(line[0]) != strconv.Itoa(category) {
		return nil
	}
	var keys []string
	for {
		line, err = reader.Read()
		if err != nil {
			return nil
		}
		if len(line) == 0 {
			continue
		}
		if strings.EqualFold(strings.TrimSpace(line[0]), "ID") {
			keys = line
			continue
		}
		n, parseErr := strconv.Atoi(strings.TrimSpace(line[0]))
		if len(keys) == 0 || parseErr != nil || (match == nil && n != slot) {
			continue
		}
		row := map[string]string{}
		for i, k := range keys[:min(len(keys), len(line))] {
			row[strings.TrimSpace(k)] = strings.TrimSpace(line[i])
		}
		if match == nil || match(row) {
			return row
		}
	}
}
