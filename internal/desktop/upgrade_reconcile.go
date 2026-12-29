package desktop

import (
	"fmt"
	"slices"
	"strings"
)

// Some KKManager servers reuse the base pack's GUID for the KK/KKS
// exclusive pack. Resolve only exact name + client + server path matches
// backed by a second official manifest with an unambiguous GUID.
func upgradeResolveOfficialGUIDs(packs []upgradeManifest) {
	type identity struct{ name, client, server string }
	key := func(p upgradeManifest) identity {
		return identity{strings.ToLower(p.Name), strings.ToLower(p.Client), strings.ToLower(strings.ReplaceAll(p.Server, "\\", "/"))}
	}
	clients := map[string]string{}
	ambiguous := map[string]bool{}
	for _, p := range packs {
		id := strings.ToLower(p.GUID)
		if prior, ok := clients[id]; ok && !sameModPath(prior, p.Client) {
			ambiguous[id] = true
		}
		clients[id] = p.Client
	}
	aliases := map[identity]string{}
	for _, p := range packs {
		id := strings.ToLower(p.GUID)
		if !ambiguous[id] && id != "" {
			k := key(p)
			if prev, ok := aliases[k]; ok && prev != id {
				aliases[k] = ""
			} else {
				aliases[k] = id
			}
		}
	}
	for i, p := range packs {
		if id := aliases[key(p)]; ambiguous[strings.ToLower(p.GUID)] && id != "" {
			packs[i].GUID = id
		}
	}
}

func (f upgradeRemote) crc() uint32 {
	if f.contentCRC != 0 {
		return f.contentCRC
	}
	return f.CRC
}
func (f upgradeRemote) compatible(b upgradeRemote, byDate bool) bool {
	if f.Size < 0 || f.Size != b.Size {
		return false
	}
	if f.SHA != "" && b.SHA != "" && !strings.EqualFold(f.SHA, b.SHA) ||
		f.crc() != 0 && b.crc() != 0 && f.crc() != b.crc() ||
		f.SB3U != 0 && b.SB3U != 0 && f.SB3U != b.SB3U {
		return false
	}
	return !byDate || f.Modified == b.Modified || f.SHA != "" && strings.EqualFold(f.SHA, b.SHA) || f.crc() != 0 && f.crc() == b.crc()
}

func (f *upgradeRemote) addAddress(raw string) {
	if raw == "" || raw == f.URL || raw == f.fallback || slices.Contains(f.alternatives, raw) {
		return
	}
	switch {
	case f.URL == "":
		f.URL = raw
	case f.fallback == "":
		f.fallback = raw
	default:
		f.alternatives = append(f.alternatives, raw)
	}
}

// Resolve complete inventories before comparing with disk. Diff-only lists
// omit unchanged files, which must still veto a proposed "extra" action.
func upgradeReconcile(packs []upgradeManifest, incomplete bool) (upgradeManifest, []string, error) {
	out := packs[0]
	out.Files = nil
	out.Hashes = nil
	out.Extra = out.Extra && !incomplete
	var warnings []string
	variants := map[string][]upgradeRemote{}
	var order []string
	accepted := 0
	for _, pack := range packs {
		if !sameModPath(out.Client, pack.Client) {
			out.Extra = false
			if len(warnings) == 0 {
				warnings = append(warnings, out.Name+" · 同一 GUID 的目标目录不同，已跳过冲突来源并停用清单外清理")
			}
			continue
		}
		accepted++
		out.Extra = out.Extra && pack.Extra
		if out.torrent == nil {
			out.torrent = pack.torrent
		}
		hashes := map[string]upgradeHash{}
		for _, h := range pack.Hashes {
			hashes[strings.ToLower(strings.ReplaceAll(h.Path, "\\", "/"))] = h
		}
		seen := map[string]bool{}
		for _, file := range pack.Files {
			flat, err := upgradeRelative(file.Path, false)
			if err != nil {
				return out, warnings, err
			}
			key := strings.ToLower(flat)
			if seen[key] {
				return out, warnings, fmt.Errorf("清单重复列出文件 %s", flat)
			}
			seen[key] = true
			h := hashes[key]
			file.contentCRC = h.CRC
			if file.SB3U == 0 {
				file.SB3U = h.SB3U
			}
			if len(variants[key]) == 0 {
				order = append(order, key)
			}
			variants[key] = append(variants[key], file)
		}
	}
	var unique, conflicts, blocked int
	for _, key := range order {
		files := variants[key]
		if len(files) < accepted {
			unique++
		}
		chosen := files[0]
		for _, f := range files[1:] {
			if f.Modified > chosen.Modified {
				chosen = f
			}
		}
		conflict := false
		for _, f := range files {
			if len(files) > 1 && !chosen.compatible(f, out.Versioning == "date") {
				conflict = true
				if chosen.Modified <= 0 || f.Modified <= 0 || f.Modified == chosen.Modified {
					chosen.disputed = true
				}
				continue
			}
			if chosen.SHA == "" {
				chosen.SHA = f.SHA
			}
			if chosen.crc() == 0 {
				chosen.contentCRC = f.crc()
			}
			if chosen.SB3U == 0 {
				chosen.SB3U = f.SB3U
			}
			for _, raw := range f.addresses() {
				chosen.addAddress(raw)
			}
		}
		if conflict {
			conflicts++
			// Neither a size-only accelerator nor a torrent for an older revision
			// may substitute for a disputed version of this file.
			chosen.fallback = ""
			chosen.alternatives = nil
			chosen.noTorrent = true
			if chosen.original != "" {
				chosen.URL = chosen.original
			}
			if chosen.disputed {
				blocked++
			}
		}
		if chosen.contentCRC != 0 {
			out.Hashes = append(out.Hashes, upgradeHash{Path: key, CRC: chosen.contentCRC})
		}
		out.Files = append(out.Files, chosen)
	}
	if unique > 0 {
		warnings = append(warnings, fmt.Sprintf("%s · %d 个文件只在部分来源中列出，已保留这些文件", out.Name, unique))
	}
	if conflicts > 0 {
		warnings = append(warnings, fmt.Sprintf("%s · %d 个文件版本冲突，%d 个可确定新版本，%d 个无法判断已跳过", out.Name, conflicts, conflicts-blocked, blocked))
	}
	return out, warnings, nil
}
