package desktop

import (
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"

	"golang.org/x/net/html/charset"
)

type upgradeArtifact struct {
	Key   string `json:"key"`
	SHA   string `json:"sha256"`
	Bytes int64  `json:"bytes"`
}
type upgradePointer struct {
	Schema    int                        `json:"schema"`
	Kind      string                     `json:"kind"`
	Artifacts map[string]upgradeArtifact `json:"artifacts"`
}
type upgradeCatalog struct {
	Schema    int               `json:"schema"`
	Kind      string            `json:"kind"`
	Game      string            `json:"game"`
	Complete  bool              `json:"complete"`
	Cancelled bool              `json:"cancelled"`
	Packs     []upgradeManifest `json:"packs"`
}
type upgradeCachedCatalog struct {
	Artifact upgradeArtifact `json:"artifact"`
	Body     []byte          `json:"body"`
	Origin   string          `json:"origin"`
}

func upgradeDecodeCatalog(game string, artifact upgradeArtifact, raw []byte) ([]upgradeManifest, error) {
	digest := sha256.Sum256(raw)
	if !strings.EqualFold(hex.EncodeToString(digest[:]), artifact.SHA) ||
		(artifact.Bytes > 0 && int64(len(raw)) != artifact.Bytes) {
		return nil, errors.New("镜像清单大小或 SHA-256 校验失败")
	}
	in, err := gzip.NewReader(bytes.NewReader(raw))
	if err != nil {
		return nil, errors.New("无法解压更新清单")
	}
	payload, err := upgradeReadLimited(in, 64<<20)
	in.Close()
	if err != nil {
		return nil, err
	}
	var data upgradeCatalog
	err = json.Unmarshal(bytes.TrimPrefix(payload, []byte{0xef, 0xbb, 0xbf}), &data)
	if err != nil || (data.Schema != 1 && data.Schema != 2) || data.Kind != "kkmanager_mod_update_index" ||
		!strings.EqualFold(data.Game, game) || !data.Complete || data.Cancelled || data.Packs == nil {
		return nil, errors.New("镜像更新清单不完整或游戏类型不符")
	}
	for i, pack := range data.Packs {
		if pack.Status != "complete" || pack.Error != "" || pack.Files == nil || pack.Version < 0 || pack.Version > 5 {
			return nil, errors.New("镜像清单包含不完整的 Modpack")
		}
		data.Packs[i].catalogSHA = strings.ToLower(artifact.SHA)
	}
	return data.Packs, nil
}

func (a *App) upgradeMirror(ctx context.Context, client *http.Client, game, raw string, force bool) (packs []upgradeManifest, err error) {
	u, err := upgradeSourceURL(raw)
	if err != nil || u.User != nil || (u.Scheme != "https" && u.Scheme != "http") {
		return nil, errors.New("镜像清单地址无效")
	}
	cache := filepath.Join(a.repository.profile, "upgrade-catalog-"+game+".json")
	var validated []upgradeManifest
	origin := fmt.Sprintf("%x", sha256.Sum256([]byte(u.String())))
	if stat, cacheErr := os.Stat(cache); cacheErr == nil && stat.Size() < 150<<20 {
		var saved upgradeCachedCatalog
		if cacheErr = readJSON(cache, &saved); cacheErr == nil && saved.Origin == origin {
			validated, _ = upgradeDecodeCatalog(game, saved.Artifact, saved.Body)
			if validated != nil && !force && time.Since(stat.ModTime()) < 30*time.Minute {
				return validated, nil
			}
		}
	}
	defer func() {
		if err != nil && validated != nil && ctx.Err() == nil {
			a.repository.report("正在使用已校验的缓存清单", 1, 1, "")
			packs, err = validated, nil
		}
	}()
	a.repository.report("正在读取镜像更新清单", 0, 0, "")
	data, err := upgradeRead(ctx, client, u.String(), 2<<20)
	if err != nil {
		return nil, err
	}
	var pointer upgradePointer
	if err = json.Unmarshal(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf}), &pointer); err != nil ||
		(pointer.Schema != 1 && pointer.Schema != 2) || pointer.Kind != "onionprotocol_mod_update_index_pointer" {
		return nil, errors.New("镜像清单索引格式无效")
	}
	artifact := pointer.Artifacts[game+"_json_gz"]
	key, err := upgradeRelative(artifact.Key, false)
	if _, shaErr := hex.DecodeString(artifact.SHA); err != nil || shaErr != nil || len(artifact.SHA) != 64 ||
		strings.ContainsAny(key, "?#%") || artifact.Bytes < 0 || artifact.Bytes > upgradeMaxData {
		return nil, errors.New("镜像清单文件地址无效")
	}
	u.Path, u.RawPath, u.RawQuery = "/"+key, "", ""
	data, err = upgradeRead(ctx, client, u.String(), upgradeMaxData)
	if err != nil {
		return nil, err
	}
	packs, err = upgradeDecodeCatalog(game, artifact, data)
	if err != nil {
		return nil, err
	}
	if temp, err := stageJSON(cache, upgradeCachedCatalog{artifact, data, origin}); err == nil {
		defer os.Remove(temp)
		_ = os.Rename(temp, cache)
	}
	return packs, nil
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

func upgradeMirrorRemote(file upgradeRemote, source upgradeManifest, refs map[string]string) (upgradeRemote, error) {
	u, err := url.Parse(file.URL)
	if err != nil {
		return file, errors.New("镜像清单包含无效文件地址")
	}
	auth := refs[upgradeFirst(source.Reference, upgradeSourceRef(source.From))]
	switch u.Scheme {
	case "mega-object":
		query := u.Query()
		auth = upgradeFirst(refs[query.Get("source_ref")], auth)
		parsed, err := upgradeSourceURL(auth)
		if err != nil || (parsed.Scheme != "mega" && !upgradeMegaPublic(parsed)) || query.Get("path") == "" {
			return file, errors.New("MEGA 文件缺少对应更新来源")
		}
		file.URL = upgradeMegaObject(parsed, query.Get("path"))
	case "csb-object":
		query := u.Query()
		auth = upgradeFirst(refs[query.Get("source_ref")], auth)
		parsed, err := upgradeSourceURL(auth)
		if err != nil || parsed.Scheme != "csb" || parsed.User == nil || query.Get("key") == "" {
			return file, errors.New("对象存储文件缺少对应 KKManager 来源配置")
		}
		file.URL = upgradeS3Object(parsed, query.Get("key"))
	case "http", "https", "ftp":
		if u.Hostname() == "" || u.User != nil {
			return file, errors.New("镜像清单包含无效文件地址")
		}
		if parsed, err := upgradeSourceURL(auth); err == nil && parsed.Scheme == u.Scheme && strings.EqualFold(parsed.Host, u.Host) {
			u.User = parsed.User
			file.URL = u.String()
		}
	default:
		return file, errors.New("镜像清单文件传输方式不可用")
	}
	return file, nil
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
	plan := UpgradePlan{ID: shareID(), Game: target.Game, Root: target.Root, Source: "官方清单", Tasks: []UpgradeTask{}, Warnings: []string{}, prefs: prefs}
	client := a.upgradeClient()
	defer client.CloseIdleConnections()
	explicit := len(prefs.Sources) > 0
	var manifests []upgradeManifest
	var err error
	mirrorURL := ""
	if !explicit {
		mirrorURL = upgradeFirst(modConfigString(a.repository.legacy, "mod_update_mirror_index_url"), upgradeDefaultMirror)
		manifests, err = a.upgradeMirror(ctx, client, target.Game, mirrorURL, force)
		if err == nil {
			plan.Source = "镜像清单"
			if len(manifests) > 0 {
				plan.catalogSHA = manifests[0].catalogSHA
			}
		} else if ctx.Err() == nil {
			mirrorURL = ""
			plan.Warnings = append(plan.Warnings, "镜像清单不可用 · "+err.Error())
		}
	}
	sources := prefs.Sources
	loadOfficial := func() error {
		if len(sources) != 0 {
			return nil
		}
		var err error
		sources, err = upgradeOfficialList(ctx, client)
		return err
	}
	if plan.Source != "镜像清单" {
		if err := loadOfficial(); err != nil {
			return plan, err
		}
		var warnings []string
		manifests, warnings, err = a.upgradeDiscoverOfficial(ctx, client, sources, force)
		plan.Warnings = append(plan.Warnings, warnings...)
		if err != nil {
			return plan, err
		}
		if explicit {
			plan.Source = "自定义清单"
		}
	}
	if err := ctx.Err(); err != nil {
		return plan, err
	}
	refs := map[string]string{}
	if plan.Source == "镜像清单" && slices.ContainsFunc(manifests, func(m upgradeManifest) bool {
		return slices.ContainsFunc(m.Files, func(f upgradeRemote) bool {
			return strings.HasPrefix(f.URL, "csb-object:") || strings.HasPrefix(f.URL, "ftp:") || strings.HasPrefix(f.URL, "mega-object:")
		})
	}) {
		if err := loadOfficial(); err != nil {
			plan.Warnings = append(plan.Warnings, "部分镜像文件的官方来源不可用")
		}
	}
	for _, source := range sources {
		refs[upgradeSourceRef(source)] = source
	}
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
		for _, pack := range packs {
			applies, err := upgradeApplies(pack, target)
			if err != nil {
				plan.Warnings = append(plan.Warnings, pack.Name+" · "+err.Error())
			}
			if !applies {
				continue
			}
			a.repository.report("正在比较 Modpack", i, len(order), pack.Name)
			task = UpgradeTask{ID: key, Name: pack.Name, Path: pack.Client, Source: plan.Source, Status: "error", Items: []UpgradeItem{}}
			if torrentEnabled {
				original := pack
				if auth := refs[upgradeFirst(pack.Reference, upgradeSourceRef(pack.From))]; auth != "" {
					original.From = auth
				}
				pack.torrent = upgradeTorrentFromManifest(original, mirrorURL)
			}
			usesFTP := strings.HasPrefix(pack.From, "ftp:") || slices.ContainsFunc(pack.Files, func(f upgradeRemote) bool { return strings.HasPrefix(f.URL, "ftp:") })
			if !tryBetterRepack && (prefs.Node == "betterrepack" || (prefs.Node == "auto" && usesFTP)) {
				tryBetterRepack = true
				mirrorFiles, err = a.upgradeBetterRepack(ctx, client, force)
				if err != nil {
					plan.Warnings = append(plan.Warnings, "BetterRepack 下载节点不可用 · "+err.Error())
				}
			}
			if plan.Source != "镜像清单" {
				pack.Files, err = a.upgradeCachedListing(ctx, client, pack, force)
				if err != nil && len(mirrorFiles) > 0 {
					if matches := upgradeBetterMatches(pack, mirrorFiles); len(matches) > 0 {
						for _, file := range matches {
							pack.Files = append(pack.Files, file)
						}
						err = nil
					}
				}
			} else {
				err = nil
				for j, file := range pack.Files {
					pack.Files[j], err = upgradeMirrorRemote(file, pack, refs)
					if err != nil {
						break
					}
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
					if prefs.Node == "betterrepack" {
						file.URL, file.fallback = mirror.URL, file.URL
					} else {
						file.fallback = mirror.URL
					}
				}
			}
			built, err := upgradeBuildTask(ctx, target, pack, plan.Source, ignored, a.upgradeContentHash)
			if err == nil {
				task = built
				break
			}
			task.Error = err.Error()
		}
		if task.ID != "" {
			plan.Tasks = append(plan.Tasks, task)
		}
	}
	plan.Warnings = append(plan.Warnings, upgradeExpand(plan.Tasks)...)
	return plan, nil
}
