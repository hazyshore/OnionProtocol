package desktop

import (
	"context"
	"net/url"
	"path"
	"path/filepath"
	"strings"
)

const sideloaderRoot = "Sideloader Modpack"
const oldAuthorRoot = "OnionProtocol Modpack"

func authorPackDir(name string) bool {
	lower := strings.ToLower(name)
	return lower == "sideloader modpack" || strings.HasPrefix(lower, "sideloader modpack - ")
}

func insideAuthorPack(name string) bool {
	for _, part := range strings.Split(filepath.ToSlash(name), "/") {
		if authorPackDir(part) {
			return true
		}
	}
	return false
}

func authorGame(s ModSource, partition string, m modManifest) string {
	if s.Game == "kk" || s.Game == "kks" {
		return s.Game
	}
	if partition != "" {
		return strings.ToLower(partition)
	}
	var game string
	for _, value := range append([]string{m.Game}, m.Games...) {
		var g string
		switch strings.ToLower(strings.TrimSpace(value)) {
		case "kk", "koikatsu", "koikatsusteam":
			g = "kk"
		case "kks", "koikatsusunshine":
			g = "kks"
		default:
			continue
		}
		if game != "" && game != g {
			return ""
		}
		game = g
	}
	return game
}

func authorPack(category, game string) string {
	switch category {
	case "Characters":
		return sideloaderRoot
	case "Studio", "Animations":
		return sideloaderRoot + " - " + category
	case "Maps":
		if game == "kks" {
			return sideloaderRoot + " - KKS_Maps"
		}
		return sideloaderRoot + " - Maps"
	case "Shaders":
		return sideloaderRoot + " - KK_MaterialEditor"
	}
	return ""
}

type authorPackKey struct {
	game, name string
	size       int64
}
type authorPackPaths map[authorPackKey]string

// Use the existing official update cache offline. Never guess paths from a
// filename alone, and never treat an ambiguous catalog hit as authoritative.
func (r *modRepository) authorPackPaths(ctx context.Context) authorPackPaths {
	out := authorPackPaths{}
	sources := cachedOfficialSources(filepath.Join(r.profile, "upgrade-official-sources.json"))
	public := upgradeKKManagerFTP(sources)
	for _, address := range sources {
		u, err := upgradeSourceURL(address)
		if err != nil || public[strings.ToLower(u.Host)] == "" || ctx.Err() != nil {
			continue
		}
		base := *u
		base.Path = strings.TrimRight(base.Path, "/") + "/KK/"
		base.RawPath = ""
		var raw []byte
		if !readFreshUpgradeCache(r.upgradeCheckCache("ftp-tree", base.String()), 48<<20, &raw) {
			continue
		}
		files, err := upgradeParseOfficialTree(ctx, &url.URL{Path: base.Path}, raw)
		if err != nil {
			continue
		}
		byDir := map[string][]upgradeRemote{}
		for _, f := range files {
			if !strings.EqualFold(path.Ext(f.Path), ".zipmod") {
				continue
			}
			dir, _, _ := strings.Cut(f.Path, "/")
			if !strings.EqualFold(dir, "mods") {
				continue
			}
			name, _, _ := strings.Cut(f.Path[len(dir)+1:], "/")
			byDir[strings.ToLower(name)] = append(byDir[strings.ToLower(name)], f)
		}
		for _, name := range []string{"Updates.xml", "Updates1.xml", "Updates2.xml"} {
			var xml []byte
			if !readFreshUpgradeCache(r.upgradeCheckCache("xml", address+"\x00"+name), 12<<20, &xml) || len(xml) == 0 {
				continue
			}
			packs, e := upgradeXML(xml, address)
			if e != nil {
				continue
			}
			for _, p := range packs {
				client, ok := upgradeUnderPrefix(p.Client, "mods")
				if !ok || !authorPackDir(client) || strings.Contains(client, "/") || len(p.Checks) > 0 {
					continue
				}
				server, e := upgradeRemotePrefix(p.Server)
				if e != nil {
					continue
				}
				dir, ok := upgradeUnderPrefix(server, "KK/mods")
				if !ok || dir == "" {
					continue
				}
				for _, game := range []string{"kk", "kks"} {
					if applies, _ := upgradeApplies(p, UpgradeGame{Game: game}); !applies {
						continue
					}
					for _, f := range byDir[strings.ToLower(dir)] {
						rel, ok := upgradeUnderPrefix(f.Path, "mods/"+dir)
						if !ok || rel == "" || !p.Recursive && strings.Contains(rel, "/") {
							continue
						}
						clean, e := upgradeRelative(rel, false)
						if e != nil || clean != rel {
							continue
						}
						key := authorPackKey{game, strings.ToLower(path.Base(rel)), f.Size}
						dest := filepath.Join(client, filepath.FromSlash(rel))
						if existing, found := out[key]; found && !sameModPath(existing, dest) {
							dest = ""
						}
						out[key] = dest
					}
				}
			}
		}
	}
	return out
}

func (paths authorPackPaths) destination(m modManifest, s ModSource, category string, size int64) (string, string) {
	partition, _ := authorPartition(m.Relative, s.Key)
	game := authorGame(s, partition, m)
	file := filepath.Base(m.Path)
	if !strings.EqualFold(filepath.Ext(file), ".zipmod") {
		file = strings.TrimSuffix(file, filepath.Ext(file)) + ".zipmod"
	}
	key := authorPackKey{game, strings.ToLower(file), size}
	rel, matched := paths[key]
	if game == "" {
		kk, foundKK := paths[authorPackKey{"kk", key.name, size}]
		kks, foundKKS := paths[authorPackKey{"kks", key.name, size}]
		if foundKK && foundKKS && sameModPath(kk, kks) {
			rel, matched = kk, true
		}
	}
	if matched {
		if rel == "" {
			return "", "官方清单中有多个同名同大小文件，保留原位"
		}
		return filepath.Join(s.Root, partition, rel), "已匹配官方清单的文件名和大小"
	}
	pack := authorPack(category, game)
	if pack == "" {
		return "", "无法确定 Sideloader 分类"
	}
	// KKManager lists MaterialEditor shaders directly under the pack root.
	if category == "Shaders" {
		return filepath.Join(s.Root, partition, pack, file), ""
	}
	return filepath.Join(s.Root, partition, pack, cleanModName(m.Author, "Unknown", 80), file), ""
}
