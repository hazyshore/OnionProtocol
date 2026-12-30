package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path"
	"slices"
	"strconv"
	"strings"

	"golang.org/x/net/html/charset"
)

// Also used by the plugin catalog pointer.
type upgradeArtifact struct {
	Key   string `json:"key"`
	SHA   string `json:"sha256"`
	Bytes int64  `json:"bytes"`
}

func upgradeOfficialList(ctx context.Context, client *http.Client) ([]string, error) {
	body, err := upgradeRead(ctx, client, upgradeOfficialSources, 2<<20)
	if err != nil {
		return nil, err
	}
	var sources []string
	for _, line := range strings.Split(strings.TrimPrefix(string(body), "\ufeff"), "\n") {
		line = strings.Trim(strings.TrimSpace(line), "\"'")
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		chars := []byte(line)
		start, end := strings.Index(line, "//")+2, strings.LastIndex(line, ".")
		if start > 1 && end > start {
			for i := start; i < end; i++ {
				c := chars[i]
				if c >= 'a' && c <= 'z' {
					chars[i] = 'a' + (c-'a'+13)%26
				}
				if c >= 'A' && c <= 'Z' {
					chars[i] = 'A' + (c-'A'+13)%26
				}
			}
		}
		for _, candidate := range []string{string(chars), line} {
			if u, err := upgradeSourceURL(candidate); err == nil && u.Scheme != "file" && !slices.Contains(sources, candidate) {
				sources = append(sources, candidate)
				break
			}
		}
	}
	if len(sources) == 0 {
		return nil, errors.New("KKManager 没有返回可用更新源")
	}
	return sources, nil
}

func upgradeXML(body []byte, source string) ([]upgradeManifest, error) {
	decoder := xml.NewDecoder(bytes.NewReader(body))
	decoder.CharsetReader = charset.NewReaderLabel
	var root modXMLElement
	if err := decoder.Decode(&root); err != nil || !strings.EqualFold(root.Name.Local, "Updates") {
		return nil, errors.New("无法识别 KKManager 更新清单")
	}
	field := func(n modXMLElement, name string) string {
		for _, item := range n.Children {
			if strings.EqualFold(item.Name.Local, name) && strings.TrimSpace(item.Text) != "" {
				return strings.TrimSpace(item.Text)
			}
		}
		return upgradeXMLAttr(n, name)
	}
	version := 5
	if raw := field(root, "version"); raw != "" {
		v, err := strconv.Atoi(raw)
		if err != nil || v < 1 || v > 5 {
			return nil, errors.New("KKManager 清单版本不受支持")
		}
		version = v
	}
	var result []upgradeManifest
	for _, node := range root.Children {
		if !strings.EqualFold(node.Name.Local, "UpdateInfo") {
			continue
		}
		m := upgradeManifest{
			GUID: strings.ToLower(field(node, "guid")), Name: field(node, "name"),
			Client: field(node, "clientpath"), Server: field(node, "serverpath"), From: source, Version: version,
			Recursive: upgradeBool(field(node, "recursive")), Extra: upgradeBool(field(node, "removeextraclientfiles")),
			TorrentFile: field(node, "torrentfilename"), TorrentRoot: field(node, "torrentserverpath"),
			Versioning: strings.ToLower(field(node, "versioning")), Default: field(node, "installbydefault"), Expands: field(node, "expandsguid"),
		}
		if m.GUID == "" || m.Name == "" || m.Client == "" {
			continue
		}
		if rel, err := upgradeRelative(m.Client, true); err != nil {
			return nil, err
		} else {
			m.Client = rel
		}
		var walk func(modXMLElement)
		walk = func(n modXMLElement) {
			switch strings.ToLower(n.Name.Local) {
			case "gametype", "supportedgame":
				if game := strings.TrimSpace(n.Text); game != "" {
					m.Games = append(m.Games, game)
				}
			case "condition":
				kind, operand := strings.ToLower(field(n, "type")), field(n, "operand")
				if strings.HasSuffix(kind, "contains") && !strings.Contains(operand, "|") {
					file := upgradeFirst(field(n, "path"), field(n, "file"), field(n, "clientfilepath"))
					text := upgradeFirst(field(n, "contents"), field(n, "value"), field(n, "text"))
					if file != "" && text != "" {
						operand = file + "|" + text
					}
				}
				m.Checks = append(m.Checks, upgradeCondition{kind, operand})
			case "contenthash":
				filename := upgradeFirst(field(n, "relativefilename"), field(n, "relative_file_name"), strings.TrimSpace(n.Text))
				if filename != "" {
					m.Hashes = append(m.Hashes, upgradeHash{filename, upgradeCRC(field(n, "filehash")), upgradeCRC(field(n, "sb3uhash"))})
				}
			}
			for _, child := range n.Children {
				walk(child)
			}
		}
		walk(node)
		result = append(result, m)
	}
	return result, nil
}

func upgradeXMLAttr(n modXMLElement, name string) string {
	for _, attr := range n.Attrs {
		if strings.EqualFold(attr.Name.Local, name) {
			return strings.TrimSpace(attr.Value)
		}
	}
	return ""
}

func upgradeFirst(values ...string) string {
	for _, value := range values {
		if value != "" {
			return value
		}
	}
	return ""
}

func upgradeBool(raw string) bool {
	return slices.Contains([]string{"true", "1", "yes", "on"}, strings.ToLower(raw))
}

func upgradeCRC(raw string) uint32 {
	if n, err := strconv.ParseInt(raw, 10, 64); err == nil {
		return uint32(n)
	}
	n, _ := strconv.ParseUint(strings.TrimPrefix(strings.ToLower(raw), "0x"), 16, 32)
	return uint32(n)
}

func (a *App) upgradeReadManifest(ctx context.Context, client *http.Client, u *url.URL, name string) ([]byte, error) {
	if u.Scheme == "mega" || upgradeMegaPublic(u) {
		base, err := upgradeMegaRemoteRoot(u, "")
		if err != nil {
			return nil, err
		}
		return a.upgradeMegaRead(ctx, u, path.Join(base, name), 8<<20)
	}
	switch u.Scheme {
	case "file":
		if stat, err := os.Stat(upgradeLocalPath(u)); err == nil && stat.Mode().IsRegular() {
			if source := upgradeLocalPath(u); upgradeIsSeven(source) {
				files, err := a.upgradeSevenFiles(ctx, source, "", false)
				if err != nil {
					return nil, err
				}
				for _, file := range files {
					if strings.EqualFold(file.Path, name) {
						in, err := a.upgradeOpen(ctx, client, file.URL)
						if err != nil {
							return nil, err
						}
						defer in.Close()
						return upgradeReadLimited(in, 8<<20)
					}
				}
				return nil, os.ErrNotExist
			}
			return upgradeRead(ctx, client, upgradeArchiveURL(upgradeLocalPath(u), name), 8<<20)
		}
	case "csb":
		_, prefix, err := upgradeS3Parts(u)
		if err != nil {
			return nil, err
		}
		return upgradeRead(ctx, client, upgradeS3Object(u, path.Join(prefix, name)), 8<<20)
	}
	return upgradeRead(ctx, client, upgradeJoin(u, name), 8<<20)
}

func (a *App) upgradeDiscoverOfficial(ctx context.Context, client *http.Client, sources []string, force bool) ([]upgradeManifest, []string, error) {
	var manifests []upgradeManifest
	var warnings []string
	for i, address := range sources {
		if err := ctx.Err(); err != nil {
			return nil, warnings, err
		}
		u, err := upgradeSourceURL(address)
		if err != nil {
			warnings = append(warnings, err.Error())
			continue
		}
		a.repository.report("正在读取 KKManager 更新清单", i, len(sources), u.Hostname())
		if strings.HasSuffix(strings.ToLower(u.Path), ".xml") && u.Scheme != "csb" {
			base := *u
			base.Path, base.RawPath = path.Dir(base.Path), ""
			packs, err := a.upgradeCachedXML(u.Scheme, u.String(), base.String(), force, func() ([]byte, error) { return upgradeRead(ctx, client, u.String(), 8<<20) })
			manifests = append(manifests, packs...)
			if err != nil {
				warnings = append(warnings, err.Error())
			}
			continue
		}
		for _, name := range []string{"Updates.xml", "Updates1.xml", "Updates2.xml"} {
			if ctx.Err() != nil {
				break
			}
			packs, err := a.upgradeCachedXML(u.Scheme, address+"\x00"+name, address, force, func() ([]byte, error) { return a.upgradeReadManifest(ctx, client, u, name) })
			manifests = append(manifests, packs...)
			if err != nil && !errors.Is(err, os.ErrNotExist) {
				warnings = append(warnings, u.Hostname()+" "+name+" · "+err.Error())
				if errors.Is(err, errUpgradeFTPLogin) {
					break
				}
			}
		}
	}
	if len(manifests) == 0 {
		if len(warnings) > 0 {
			return nil, warnings, fmt.Errorf("无法读取更新清单 · %s", warnings[0])
		}
		return nil, warnings, errors.New("更新源没有提供 KKManager 清单")
	}
	return manifests, warnings, nil
}

func (a *App) upgradeDirectArchive(ctx context.Context, source *url.URL, server string, recursive bool) ([]upgradeRemote, error) {
	prefix, err := upgradeRemotePrefix(server)
	if err != nil {
		return nil, err
	}
	file := upgradeLocalPath(source)
	if stat, err := os.Stat(file); err == nil && stat.IsDir() {
		return upgradeLocalFiles(file, prefix, recursive)
	}
	if upgradeIsSeven(file) {
		return a.upgradeSevenFiles(ctx, file, prefix, recursive)
	}
	z, err := zip.OpenReader(file)
	if err != nil {
		return nil, errors.New("无法读取本地 ZIP 更新源")
	}
	defer z.Close()
	files := []upgradeRemote{}
	for _, member := range z.File {
		if !member.Mode().IsRegular() || member.UncompressedSize64 > 16<<30 {
			continue
		}
		name, err := upgradeRelative(member.Name, false)
		if err != nil {
			return nil, err
		}
		relative, found := upgradeUnderPrefix(name, prefix)
		if !found || relative == "" || (!recursive && strings.Contains(relative, "/")) {
			continue
		}
		files = append(files, upgradeRemote{Path: relative, URL: upgradeArchiveURL(file, member.Name), Size: int64(member.UncompressedSize64), Modified: float64(member.Modified.Unix()), CRC: member.CRC32})
	}
	return files, nil
}

func (a *App) upgradeCheck(ctx context.Context, target UpgradeGame, prefs upgradePreferences, force bool) (UpgradePlan, error) {
	plan := UpgradePlan{ID: shareID(), Game: target.Game, Root: target.Root, SourceKey: target.SourceKey, Mods: target.Mods, Source: "官方清单", Tasks: []UpgradeTask{}, Warnings: []string{}, prefs: prefs}
	client := a.upgradeClient()
	defer client.CloseIdleConnections()
	var manifests []upgradeManifest
	var err error
	var warnings []string
	if len(prefs.Sources) > 0 {
		plan.Source = "自定义清单"
		manifests, warnings, err = a.upgradeDiscoverOfficial(ctx, client, prefs.Sources, force)
	} else {
		sources, warning, sourceErr := a.upgradeOfficialSources(ctx, client)
		if sourceErr != nil {
			return plan, sourceErr
		}
		if warning != "" {
			plan.Warnings = append(plan.Warnings, warning)
		}
		plan.publicFTP = upgradeKKManagerFTP(sources)
		ctx = plan.publicFTP.bind(ctx)
		manifests, warnings, err = a.upgradeOfficialPacks(ctx, client, target, sources, force)
	}
	plan.Warnings = append(plan.Warnings, warnings...)
	if err != nil {
		return plan, err
	}
	if err = ctx.Err(); err != nil {
		return plan, err
	}
	if len(prefs.Sources) == 0 {
		upgradeResolveOfficialGUIDs(manifests)
	}
	fingerprint := sha256.New()
	groups := map[string][]upgradeManifest{}
	var order []string
	for _, pack := range manifests {
		key := strings.ToLower(pack.GUID)
		if _, ok := groups[key]; !ok {
			order = append(order, key)
		}
		groups[key] = append(groups[key], pack)
	}
	ignored := upgradeIgnored(target)
	var mirrorFiles []upgradeRemote
	tryBetterRepack := false
	torrentEnabled := prefs.P2P && a.upgradeHelper("monotorrent") != ""
	for i, key := range order {
		if err := ctx.Err(); err != nil {
			return plan, err
		}
		packs := groups[key]
		var task UpgradeTask
		var candidates []upgradeManifest
		incomplete := false
		for _, pack := range packs {
			applies, err := upgradeApplies(pack, target)
			if err != nil {
				plan.Warnings = append(plan.Warnings, pack.Name+" · "+err.Error())
			}
			if !applies {
				continue
			}
			a.repository.report("正在比较 Modpack", i, len(order), pack.Name)
			if task.ID == "" {
				task = UpgradeTask{ID: key, Name: pack.Name, Path: pack.Client, Source: plan.Source, Status: "error", Items: []UpgradeItem{}}
			}
			if torrentEnabled {
				pack.torrent = upgradeTorrentFromManifest(pack, len(prefs.Sources) == 0)
			}
			usesFTP := strings.HasPrefix(pack.From, "ftp:") || slices.ContainsFunc(pack.Files, func(f upgradeRemote) bool { return strings.HasPrefix(f.URL, "ftp:") })
			if !tryBetterRepack && (prefs.Node == "betterrepack" || (prefs.Node == "auto" && usesFTP)) {
				tryBetterRepack = true
				mirrorFiles, err = a.upgradeBetterRepack(ctx, client, force)
				if err != nil {
					plan.Warnings = append(plan.Warnings, "BetterRepack 备用下载索引不可用 · "+err.Error())
				}
			}
			err = pack.listErr
			if pack.Files == nil && err == nil {
				pack.Files, err = a.upgradeCachedListing(ctx, client, pack, force)
			}
			if err != nil {
				incomplete = true
			}
			if err != nil && len(mirrorFiles) > 0 {
				if matches := upgradeBetterMatches(pack, mirrorFiles); len(matches) > 0 {
					pack.Files = nil
					for _, file := range matches {
						pack.Files = append(pack.Files, file)
					}
					slices.SortFunc(pack.Files, func(x, y upgradeRemote) int { return strings.Compare(x.Path, y.Path) })
					pack.Extra = false // A partial fallback listing cannot identify obsolete files.
					err = nil
				}
			}
			if pack.torrent != nil && (err != nil || len(pack.Files) == 0) {
				if descriptor, files, torrentErr := a.upgradeReadTorrent(ctx, client, pack.torrent); torrentErr == nil {
					pack.torrent.Descriptor, pack.torrent.Files = descriptor, files
					pack.Files = nil
					for _, file := range files {
						pack.Files = append(pack.Files, upgradeRemote{Path: file.Relative, Size: file.Size})
					}
					slices.SortFunc(pack.Files, func(x, y upgradeRemote) int { return strings.Compare(x.Path, y.Path) })
					err = nil
				}
			}
			if err == nil && len(pack.Files) == 0 && pack.Extra {
				err = errors.New("远端文件列表为空，无法安全判定清单外文件")
			}
			if err != nil {
				task.Error = err.Error()
				continue
			}
			if len(mirrorFiles) > 0 && prefs.Node != "official" {
				matches := upgradeBetterMatches(pack, mirrorFiles)
				for j := range pack.Files {
					file := &pack.Files[j]
					mirror, ok := matches[strings.ToLower(strings.ReplaceAll(file.Path, "\\", "/"))]
					if !ok || (file.Size >= 0 && file.Size != mirror.Size) || mirror.URL == file.URL {
						continue
					}
					file.original = file.URL
					if prefs.Node == "betterrepack" {
						file.URL, file.fallback = mirror.URL, file.URL
					} else {
						file.fallback = mirror.URL
					}
				}
			}
			candidates = append(candidates, pack)
		}
		if len(candidates) > 0 {
			pack, notes, e := upgradeReconcile(candidates, incomplete)
			plan.Warnings = append(plan.Warnings, notes...)
			if e == nil {
				var built UpgradeTask
				built, e = upgradeBuildTask(ctx, target, pack, plan.Source, ignored, a.upgradeContentHash)
				if e == nil {
					task = built
					if len(prefs.Sources) == 0 {
						pack.From = upgradeSourceRef(pack.From)
						for j := range pack.Files {
							pack.Files[j].URL = ""
						}
						_ = json.NewEncoder(fingerprint).Encode(pack)
					}
				}
			}
			if e != nil {
				task.Error = e.Error()
			}
		}
		if task.ID != "" {
			plan.Tasks = append(plan.Tasks, task)
		}
	}
	if len(prefs.Sources) == 0 {
		plan.catalogSHA = fmt.Sprintf("%x", fingerprint.Sum(nil))
	}
	plan.Warnings = append(plan.Warnings, upgradeExpand(plan.Tasks)...)
	if err := a.linkUpgradeIndex(ctx, target, &plan, ignored); err != nil {
		return plan, err
	}
	return plan, nil
}
