package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
)

// Modpack IDs identify inventories, not individual zipmods. A mod identity
// comes from a manifest that we have actually read.
type UpgradeIndexSummary struct {
	Files     int `json:"files"`
	Identical int `json:"identical"`
	NameSize  int `json:"nameSize"`
	Newer     int `json:"newer"`
	InPlace   int `json:"inPlace"`
	Review    int `json:"review"`
}
type upgradeIdentity struct {
	GUID, Version, SHA string
}
type indexedUpgradeMod struct {
	upgradeIdentity
	file      string
	state     upgradeFile
	protected bool
}
type upgradeLocalIndex struct {
	byID     map[string][]*indexedUpgradeMod
	byName   map[string][]*indexedUpgradeMod
	byPath   map[string]*indexedUpgradeMod
	bySize   map[int64][]*indexedUpgradeMod
	versions map[string][]*indexedUpgradeMod
	known    map[string]upgradeIdentity
	cache    string
}

var upgradeNumericVersion = regexp.MustCompile(`(?i)^v?[0-9]+(?:\.[0-9]+)*$`)
var upgradeFileVersion = regexp.MustCompile(`(?i)^(.+?)[ _.-]+v([0-9]+(?:\.[0-9]+)*)$`)

func upgradeVersionOrder(a, b string) (int, bool) {
	a, b = strings.TrimSpace(a), strings.TrimSpace(b)
	if a != "" && strings.EqualFold(a, b) {
		return 0, true
	}
	if !upgradeNumericVersion.MatchString(a) || !upgradeNumericVersion.MatchString(b) {
		return 0, false
	}
	return modVersionOrder(a, b), true
}

func upgradeModName(name string) string {
	name = strings.TrimSuffix(strings.ToLower(filepath.Base(name)), ".disabled")
	return strings.TrimSuffix(name, filepath.Ext(name))
}

func upgradeModIdentity(file string) (upgradeIdentity, error) {
	f, err := os.Open(file)
	if err != nil {
		return upgradeIdentity{}, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return upgradeIdentity{}, err
	}
	m, err := inspectMod(f, st.Size())
	if err != nil {
		return upgradeIdentity{}, err
	}
	return upgradeIdentity{GUID: m.GUID, Version: m.Version}, nil
}

func (a *App) upgradeLocalMods(ctx context.Context, target UpgradeGame, ignored map[string]bool) (*upgradeLocalIndex, error) {
	idx := &upgradeLocalIndex{
		byID: map[string][]*indexedUpgradeMod{}, byName: map[string][]*indexedUpgradeMod{},
		byPath: map[string]*indexedUpgradeMod{}, bySize: map[int64][]*indexedUpgradeMod{},
		versions: map[string][]*indexedUpgradeMod{},
	}
	idx.cache = a.upgradeCheckCache("verified-mod-identities", target.Game)
	if st, e := os.Lstat(idx.cache); e == nil && st.Mode().IsRegular() && st.Size() < 32<<20 {
		_ = readJSON(idx.cache, &idx.known)
	}
	if idx.known == nil {
		idx.known = map[string]upgradeIdentity{}
	}
	if _, err := os.Stat(target.Mods); errors.Is(err, os.ErrNotExist) {
		return idx, nil
	}
	db, err := a.repository.connection()
	if err != nil {
		return nil, err
	}
	source := target.indexSource()
	// Reconcile the global index with disk, including files moved since the
	// previous scan. Reuse unchanged manifest payloads from the shared cache.
	scan, cache, err := a.repository.scanSource(ctx, db, source, a.repository.report)
	if err != nil {
		return nil, err
	}
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if err = saveModSource(ctx, db, scan, cache); err != nil {
		return nil, err
	}
	mods := slices.Clone(scan.Duplicates)
	for guid, m := range scan.Index {
		if m.GUID == guid {
			mods = append(mods, m)
		}
	}
	for _, m := range mods {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		partition, _ := authorPartition(m.Relative, source.Key)
		if m.GUID == "" || inManagedModFolder(m.Relative) || partition != "" && !strings.EqualFold(partition, target.Game) {
			continue
		}
		file := upgradeLongPath(m.Path)
		rel, e := modRelative(target.Root, file)
		if e != nil {
			continue
		}
		clean, e := upgradeTarget(target.Root, rel, false)
		if e != nil || !sameModPath(clean, file) {
			continue
		}
		state, e := upgradeFileState(ctx, file, false)
		if e != nil || !state.Exists || state.Size != m.Size {
			continue
		}
		key := normalizedModKey(file)
		if idx.byPath[key] != nil {
			continue
		}
		base := strings.ToLower(filepath.Base(file))
		name := upgradeModName(base)
		mod := &indexedUpgradeMod{upgradeIdentity: upgradeIdentity{GUID: strings.ToLower(m.GUID), Version: m.Version}, file: file, state: state,
			protected: ignored[base] || ignored[name] || ignored[strings.ToLower(filepath.ToSlash(m.Relative))]}
		idx.byPath[key] = mod
		idx.byID[mod.GUID] = append(idx.byID[mod.GUID], mod)
		idx.byName[name] = append(idx.byName[name], mod)
		idx.bySize[m.Size] = append(idx.bySize[m.Size], mod)
		if parts := upgradeFileVersion.FindStringSubmatch(name); parts != nil {
			idx.versions[parts[1]] = append(idx.versions[parts[1]], mod)
		}
	}
	return idx, nil
}

// Bind learned identities to the file revision, not just its name or GUID.
// Only a digest of the remote reference is persisted, never a URL or account.
func upgradeIdentityKey(plan *UpgradePlan, task string, item UpgradeItem) string {
	if !item.hasRemoteChecksum() && (item.RemoteTime <= 0 || item.RemoteSize < 0) {
		return ""
	}
	ref := ""
	if plan.Source != "官方清单" {
		ref = upgradeSourceRef(item.remote.URL)
	}
	return fmt.Sprintf("%x", sha256.Sum256([]byte(rawModJSON([]any{plan.Game, task, item.Path, ref, item.RemoteSize, item.RemoteTime, item.remote.SHA, item.remote.crc()}))))
}

func (idx *upgradeLocalIndex) identity(ctx context.Context, item UpgradeItem) upgradeIdentity {
	if u, err := url.Parse(item.remote.URL); err == nil && u.Scheme == "file" {
		if info, e := upgradeModIdentity(upgradeLocalPath(u)); e == nil {
			if len(idx.byID[info.GUID]) > 0 && len(idx.bySize[item.RemoteSize]) > 0 {
				if st, err := upgradeFileState(ctx, upgradeLocalPath(u), true); err == nil {
					info.SHA = st.SHA
				}
			}
			return info
		}
	}
	if prior := idx.known[item.identityKey]; prior.GUID != "" && len(prior.SHA) == 64 {
		return prior
	}
	return upgradeIdentity{}
}

func (idx *upgradeLocalIndex) sameContent(ctx context.Context, local *indexedUpgradeMod, item UpgradeItem, remote upgradeIdentity) bool {
	if local.state.Size != item.RemoteSize {
		return false
	}
	if digest := upgradeFirst(item.remote.SHA, remote.SHA); digest != "" {
		if local.SHA == "" {
			s, e := upgradeFileState(ctx, local.file, true)
			if e != nil {
				return false
			}
			local.SHA = s.SHA
		}
		return strings.EqualFold(digest, local.SHA)
	}
	if item.remote.crc() != 0 {
		r := item.remote
		r.CRC = r.crc()
		same, _, err := upgradeCompare(ctx, local.state, local.file, r, "", nil)
		return err == nil && same
	}
	return false
}

func (a *App) linkUpgradeIndex(ctx context.Context, target UpgradeGame, plan *UpgradePlan, ignored map[string]bool) error {
	if target.SourceKey == "" || target.Mods == "" {
		return nil
	}
	idx, err := a.upgradeLocalMods(ctx, target, ignored)
	if err != nil {
		return fmt.Errorf("核对全局 Mod 索引失败：%w", err)
	}
	plan.local = idx
	plan.Index.Files = len(idx.byPath)
	protected := map[string]bool{}
	claimed := map[string]*UpgradeItem{}
	for k := range plan.Tasks {
		task := &plan.Tasks[k]
		for i := range task.Items {
			item := &task.Items[i]
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if item.Action == "extra" || !item.Safe || !upgradeIsZipMod(item.Path) {
				continue
			}
			item.identityKey = upgradeIdentityKey(plan, task.ID, *item)
			remote := idx.identity(ctx, *item)
			item.ModGUID, item.RemoteVersion = remote.GUID, remote.Version
			direct := idx.byPath[normalizedModKey(item.Target)]
			name := upgradeModName(item.Path)
			var matches []*indexedUpgradeMod
			if remote.GUID != "" {
				matches = idx.byID[remote.GUID]
			} else if direct != nil {
				matches = []*indexedUpgradeMod{direct}
			} else if item.hasRemoteChecksum() {
				for _, m := range idx.bySize[item.RemoteSize] {
					if idx.sameContent(ctx, m, *item, remote) {
						matches = append(matches, m)
					}
				}
			}
			if len(matches) == 0 && remote.GUID == "" && direct == nil && item.Action == "new" {
				matches = idx.byName[name]
			}
			for _, m := range matches {
				protected[normalizedModKey(m.file)] = true
			}
			if direct != nil && remote.GUID != "" && direct.GUID != remote.GUID {
				item.Safe, item.Selected, item.Reason = false, false, "目标位置已有不同 GUID 的 Mod，保留原文件"
				plan.Index.Review++
				continue
			}
			if len(matches) > 1 {
				item.Safe, item.Selected, item.Reason = false, false, "全局索引命中多个文件，请先核对重复项"
				plan.Index.Review++
				continue
			}
			if len(matches) == 0 {
				// A versioned filename is only a hint. Never redirect or replace
				// a local file solely on the basis of a similar title.
				if parts := upgradeFileVersion.FindStringSubmatch(name); parts != nil && remote.GUID == "" {
					for _, local := range idx.versions[parts[1]] {
						protected[normalizedModKey(local.file)] = true
						if cmp, ok := upgradeVersionOrder(local.Version, parts[2]); ok && cmp >= 0 {
							item.Selected, item.Review = false, true
							item.Method, item.Reason = "版本待核对", "文件名提示本地已有相同或更新版本，勾选后核对实际 GUID · "+local.file
							item.LocalVersion = local.Version
							plan.Index.Review++
							break
						}
					}
				}
				continue
			}
			local := matches[0]
			item.LocalVersion = local.Version
			key := normalizedModKey(local.file)
			same := idx.sameContent(ctx, local, *item, remote)
			if same {
				item.Action = "matched"
				plan.Index.Identical++
				continue
			}
			if remote.GUID == "" && !item.hasRemoteChecksum() && item.Action == "new" && local.state.Size == item.RemoteSize && item.Method == "size" {
				// Match the official size policy without claiming a verified
				// identity. Keep a manual verification path for same-size edits.
				item.Selected, item.Review = false, true
				item.Method, item.Reason = "同名同大小", "其他目录已有同名同大小文件，默认跳过。可手动勾选以核对实际 GUID 和版本 · "+local.file
				plan.Index.NameSize++
				continue
			}
			if remote.GUID != "" {
				cmp, ok := upgradeVersionOrder(local.Version, remote.Version)
				if ok && cmp > 0 {
					item.Action = "matched"
					plan.Index.Newer++
					continue
				}
				if !ok || cmp == 0 {
					item.Safe, item.Selected, item.Reason = false, false, "GUID 相同，版本相同或无法判断新旧，保留本地文件 · "+local.file
					plan.Index.Review++
					continue
				}
			}
			if item.Action != "new" {
				continue
			}
			if local.protected || len(idx.byID[local.GUID]) > 1 {
				item.Safe, item.Selected, item.Reason = false, false, "命中受保护或重复的本地 Mod"
				plan.Index.Review++
				continue
			}
			if remote.GUID == "" {
				item.Selected, item.Review = false, true
				item.Reason = "其他目录存在同名文件，勾选后核对实际 GUID · " + local.file
				item.Method = "同名待核对"
				plan.Index.Review++
				continue
			}
			if prev := claimed[key]; prev != nil {
				prev.Safe, prev.Selected, prev.Reason = false, false, "多个清单文件对应同一本地 Mod"
				item.Safe, item.Selected, item.Reason = false, false, prev.Reason
				plan.Index.Review++
				continue
			}
			snapshot, e := upgradeFileState(ctx, local.file, true)
			if e != nil {
				return e
			}
			item.Action, item.Target, item.snapshot = "update", local.file, snapshot
			item.LocalSize, item.LocalTime = snapshot.Size, snapshot.MTime/1e9
			item.Method, item.Reason = "GUID + 版本", "全局索引匹配，将在原位置更新"
			claimed[key] = item
			plan.Index.InPlace++
		}
	}
	for k := range plan.Tasks {
		task := &plan.Tasks[k]
		task.Items = slices.DeleteFunc(task.Items, func(it UpgradeItem) bool {
			return it.Action == "matched" || it.Action == "extra" && protected[normalizedModKey(it.Target)]
		})
	}
	return ctx.Err()
}
