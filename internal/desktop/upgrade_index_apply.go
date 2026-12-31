package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// The check is a preview. Only verified archive manifests can authorize
// replacing an existing mod at a different path.
type upgradeLinkSession struct {
	index     *upgradeLocalIndex
	reserved  map[string]bool
	installed map[string]bool
	changed   bool
}

func newUpgradeLinkSession(idx *upgradeLocalIndex, groups []upgradeSelectedPack) *upgradeLinkSession {
	if idx == nil {
		return nil
	}
	s := &upgradeLinkSession{index: idx, reserved: map[string]bool{}, installed: map[string]bool{}}
	for _, g := range groups {
		for _, it := range g.items {
			if it.Action != "extra" {
				s.reserved[normalizedModKey(it.Target)] = true
			}
		}
	}
	return s
}
func (s *upgradeLinkSession) flush() {
	if s != nil && s.changed {
		writeUpgradeCheckCache(s.index.cache, s.index.known)
	}
}

func skipIndexedFile(entry *UpgradeBatchItem, reason string) {
	entry.Status, entry.Journal, entry.Error = "skipped", "skipped", reason
	if entry.Staged != "" {
		_ = os.Remove(entry.Staged)
	}
}

func (s *upgradeLinkSession) checkPack(ctx context.Context, b *UpgradeBatch, pack upgradeSelectedPack, start int) error {
	entries := b.Items[start:]
	seen := map[string]int{}
	extra := map[string]*UpgradeBatchItem{}
	identities := make([]upgradeIdentity, len(entries))
	for i := range entries {
		if err := ctx.Err(); err != nil {
			return err
		}
		e := &entries[i]
		if e.Status != "staged" {
			continue
		}
		if e.Action == "extra" {
			extra[normalizedModKey(e.Target)] = e
			continue
		}
		if !upgradeIsZipMod(e.Path) {
			continue
		}
		m, err := upgradeModIdentity(e.Staged)
		if err != nil {
			return fmt.Errorf("%s · 无法核对暂存 Mod 的 GUID：%w", e.Path, err)
		}
		m.SHA = e.NewSHA
		e.ModGUID = m.GUID
		// The commit step still fills author metadata for history.
		identities[i] = m
		preview := pack.items[i]
		if key := preview.identityKey; key != "" {
			s.index.known[key] = m
			s.changed = true
		}
		if preview.ModGUID != "" && (preview.ModGUID != m.GUID || preview.RemoteVersion != m.Version) {
			skipIndexedFile(e, "下载内容与预览的 GUID 或版本不符，请重新检查")
			continue
		}
		if s.installed[m.GUID] {
			skipIndexedFile(e, "本批次已有同 GUID 的文件")
			continue
		}
		if old, ok := seen[m.GUID]; ok {
			cmp, known := upgradeVersionOrder(identities[old].Version, m.Version)
			switch {
			case entries[old].NewSHA == e.NewSHA || known && cmp > 0:
				skipIndexedFile(e, "清单中已有相同或更新的版本")
				continue
			case known && cmp < 0:
				skipIndexedFile(&entries[old], "清单中已有更新版本")
			default:
				skipIndexedFile(&entries[old], "同 GUID 的多个下载文件版本冲突")
				skipIndexedFile(e, "同 GUID 的多个下载文件版本冲突")
				continue
			}
		}
		seen[m.GUID] = i
	}
	for i, m := range identities {
		e := &entries[i]
		if m.GUID == "" || e.Status == "skipped" {
			continue
		}
		matches := s.index.byID[m.GUID]
		for _, local := range matches {
			if old := extra[normalizedModKey(local.file)]; old != nil {
				skipIndexedFile(old, "属于本次升级的同 GUID 文件，保留原位置")
			}
		}
		if len(matches) > 1 {
			skipIndexedFile(e, "目标目录有多个同 GUID 文件，请先核对重复项")
			continue
		}
		var local *indexedUpgradeMod
		if len(matches) == 1 {
			local = matches[0]
		}
		if e.Action == "update" {
			// Existing, unreadable archives may still be repaired by an exact-path update.
			current, err := upgradeModIdentity(e.Target)
			if err == nil && current.GUID != m.GUID {
				skipIndexedFile(e, "原文件 GUID 不同，保留当前文件")
				continue
			}
			if local != nil && !sameModPath(local.file, e.Target) {
				skipIndexedFile(e, "目标路径与索引中的 GUID 不一致")
				continue
			}
			if err == nil && local == nil {
				local = &indexedUpgradeMod{file: e.Target, upgradeIdentity: current}
			}
		}
		if local == nil {
			continue
		}
		if local.protected {
			skipIndexedFile(e, "命中忽略列表，保留当前文件")
			continue
		}
		rel, err := modRelative(b.Root, local.file)
		if err != nil {
			return err
		}
		file, err := upgradeTarget(b.Root, rel, false)
		if err != nil {
			return err
		}
		state, err := upgradeFileState(ctx, file, true)
		if err != nil {
			return err
		}
		if !state.Exists || local.state.Exists && (local.state.Size != state.Size || local.state.MTime != state.MTime) {
			return fmt.Errorf("%s · 全局索引中的文件已变化，请重新检查", e.Path)
		}
		actual, err := upgradeModIdentity(file)
		if err != nil || actual.GUID != m.GUID {
			return fmt.Errorf("%s · 本地 GUID 已变化，请重新检查", e.Path)
		}
		cmp, comparable := upgradeVersionOrder(actual.Version, m.Version)
		switch {
		case state.SHA == e.NewSHA:
			skipIndexedFile(e, "全局索引中已有相同文件")
		case !comparable:
			skipIndexedFile(e, "同 GUID，无法判断版本新旧，保留本地文件")
		case cmp > 0:
			skipIndexedFile(e, "本地版本更新，已阻止降级")
		case cmp == 0:
			skipIndexedFile(e, "同 GUID 同版本，保留本地文件")
		case e.Action == "new":
			if s.reserved[normalizedModKey(file)] {
				skipIndexedFile(e, "原位置与本批次其他更新冲突")
				continue
			}
			if free, err := upgradeAvailableSpace(b.Root); err != nil {
				return err
			} else if err := upgradeRequireSpace(free, uint64(state.Size)); err != nil {
				return err
			}
			e.Action, e.BackupKind, e.Method = "update", "update", "GUID + 版本"
			e.OldSHA, e.OldSize = state.SHA, state.Size
			e.Target, e.GameRel = file, filepath.ToSlash(rel)
			e.Backup = filepath.Join(filepath.Dir(b.Manifest), "backup", rel)
			s.reserved[normalizedModKey(file)] = true
		}
	}
	for i := range entries {
		if entries[i].Status == "staged" {
			entries[i].Journal = "verified"
		}
	}
	return saveUpgradeBatch(b)
}

func (s *upgradeLinkSession) committed(entries []UpgradeBatchItem) {
	for _, entry := range entries {
		if entry.Status == "applied" && entry.ModGUID != "" {
			s.installed[strings.ToLower(entry.ModGUID)] = true
		}
	}
}
