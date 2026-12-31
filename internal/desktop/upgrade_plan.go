package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
	"time"
	"unicode"
)

const upgradeHistoryDir = "OnionProtocol_Backups/ModUpdates"

type UpgradePlan struct {
	ID         string              `json:"id"`
	Game       string              `json:"game"`
	Root       string              `json:"root"`
	SourceKey  string              `json:"sourceKey"`
	Mods       string              `json:"mods"`
	Source     string              `json:"source"`
	Tasks      []UpgradeTask       `json:"tasks"`
	Warnings   []string            `json:"warnings"`
	Index      UpgradeIndexSummary `json:"index"`
	local      *upgradeLocalIndex
	retry      bool
	prefs      upgradePreferences
	catalogSHA string
	publicFTP  upgradePublicFTP
}

type UpgradeTask struct {
	ID      string        `json:"id"`
	Name    string        `json:"name"`
	Path    string        `json:"path"`
	Source  string        `json:"source"`
	Status  string        `json:"status"`
	Error   string        `json:"error,omitempty"`
	Items   []UpgradeItem `json:"items"`
	expands string
	torrent *upgradeTorrentSpec
}

type UpgradeItem struct {
	ID            string `json:"id"`
	Path          string `json:"path"`
	Target        string `json:"target"`
	Action        string `json:"action"`
	Safe          bool   `json:"safe"`
	Selected      bool   `json:"selected"`
	LocalSize     int64  `json:"localSize"`
	RemoteSize    int64  `json:"remoteSize"`
	LocalTime     int64  `json:"localTime"`
	RemoteTime    int64  `json:"remoteTime"`
	Method        string `json:"method"`
	Reason        string `json:"reason"`
	Cached        bool   `json:"cached,omitempty"`
	LocalVersion  string `json:"localVersion,omitempty"`
	RemoteVersion string `json:"remoteVersion,omitempty"`
	ModGUID       string `json:"modGuid,omitempty"`
	Review        bool   `json:"review,omitempty"`
	identityKey   string
	cacheBatch    string
	cacheSHA      string
	remote        upgradeRemote
	snapshot      upgradeFile
}

type upgradeCondition struct {
	Kind    string `json:"kind"`
	Operand string `json:"operand"`
}
type upgradeHash struct {
	Path string `json:"relative_path"`
	CRC  uint32 `json:"file_hash"`
	SB3U uint32 `json:"sb3u_hash"`
}
type upgradeManifest struct {
	GUID        string             `json:"guid"`
	Name        string             `json:"name"`
	Client      string             `json:"client_path"`
	Server      string             `json:"server_path"`
	Recursive   bool               `json:"recursive"`
	Extra       bool               `json:"remove_extra_client_files"`
	Versioning  string             `json:"versioning"`
	Default     string             `json:"install_by_default"`
	Expands     string             `json:"expands_guid"`
	Games       []string           `json:"supported_games"`
	Checks      []upgradeCondition `json:"conditions"`
	Hashes      []upgradeHash      `json:"content_hashes"`
	Version     int                `json:"manifest_version"`
	From        string             `json:"source_url"`
	Files       []upgradeRemote    `json:"files"`
	TorrentFile string             `json:"torrent_file_name"`
	TorrentRoot string             `json:"torrent_server_path"`
	listErr     error
	torrent     *upgradeTorrentSpec
}
type upgradeRemote struct {
	Path                string  `json:"relative_path"`
	URL                 string  `json:"remote_url"`
	Size                int64   `json:"size"`
	Modified            float64 `json:"modified_at"`
	CRC                 uint32  `json:"crc32"`
	SHA                 string  `json:"sha256"`
	SB3U                uint32  `json:"sb3u_hash"`
	original            string
	disputed, noTorrent bool
	fallback            string
	alternatives        []string
	contentCRC          uint32
}
type upgradeFile struct {
	Exists bool
	Size   int64
	MTime  int64
	SHA    string
}

func upgradeRelative(value string, allowEmpty bool) (string, error) {
	value = strings.ReplaceAll(strings.TrimSpace(value), "\\", "/")
	if strings.HasPrefix(value, "/") {
		return "", errors.New("清单包含绝对路径")
	}
	var parts []string
	for _, part := range strings.Split(value, "/") {
		if part == "" || part == "." {
			continue
		}
		if part == ".." || strings.ContainsAny(part, `<>:"|?*`) || strings.ContainsFunc(part, unicode.IsControl) ||
			strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") || windowsModReserved.MatchString(part) {
			return "", errors.New("清单包含不安全的文件路径")
		}
		parts = append(parts, part)
	}
	if len(parts) == 0 && !allowEmpty {
		return "", errors.New("清单文件路径为空")
	}
	return strings.Join(parts, "/"), nil
}

func upgradeTarget(root, relative string, allowHistory bool) (string, error) {
	rel, err := upgradeRelative(relative, true)
	if err != nil {
		return "", err
	}
	if !allowHistory && strings.EqualFold(strings.SplitN(rel, "/", 2)[0], "OnionProtocol_Backups") {
		return "", errors.New("更新文件不能写入备份目录")
	}
	current := root
	if rel == "" {
		return current, nil
	}
	parts := strings.Split(rel, "/")
	for i, part := range parts {
		current = filepath.Join(current, part)
		stat, err := os.Lstat(current)
		if errors.Is(err, os.ErrNotExist) {
			return filepath.Join(current, filepath.FromSlash(strings.Join(parts[i+1:], "/"))), nil
		}
		if err != nil {
			return "", err
		}
		if stat.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || (i < len(parts)-1 && !stat.IsDir()) {
			return "", errors.New("更新路径经过链接或非目录文件")
		}
	}
	return current, nil
}

func upgradeFileState(ctx context.Context, file string, hash bool) (upgradeFile, error) {
	stat, err := os.Lstat(file)
	if errors.Is(err, os.ErrNotExist) {
		return upgradeFile{}, nil
	}
	if err != nil {
		return upgradeFile{}, err
	}
	if !stat.Mode().IsRegular() {
		return upgradeFile{}, errors.New("更新目标不是普通文件")
	}
	out := upgradeFile{Exists: true, Size: stat.Size(), MTime: stat.ModTime().UnixNano()}
	if hash {
		digest := sha256.New()
		if err := upgradeHashFile(ctx, file, digest); err != nil {
			return upgradeFile{}, err
		}
		out.SHA = hex.EncodeToString(digest.Sum(nil))
	}
	return out, nil
}

func upgradeHashFile(ctx context.Context, file string, dest io.Writer) error {
	f, err := os.Open(file)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = io.Copy(dest, shareReader{ctx, f})
	return err
}

func upgradeApplies(m upgradeManifest, target UpgradeGame) (bool, error) {
	if target.SourceKey != "" {
		client, err := upgradeRelative(m.Client, true)
		if err != nil {
			return false, err
		}
		if _, ok := upgradeUnderPrefix(client, "mods"); !ok {
			return false, nil
		}
	}
	possible := []string{"kk", "koikatsu", "koikatsusteam", "emotioncreators", "unknown"}
	if target.Game == "kks" {
		possible = []string{"kks", "koikatsusunshine", "unknown"}
	}
	if len(m.Games) > 0 && !slices.ContainsFunc(m.Games, func(game string) bool { return slices.Contains(possible, strings.ToLower(game)) }) {
		return false, nil
	}
	for _, c := range m.Checks {
		kind := strings.ToLower(c.Kind)
		relative, text, hasText := strings.Cut(c.Operand, "|")
		if !strings.HasSuffix(kind, "exists") && !strings.HasSuffix(kind, "contains") {
			continue
		}
		base := target.Root
		if target.Separate {
			base = target.InstallRoot
			if base == "" {
				return false, nil
			}
		}
		file, err := upgradeTarget(base, relative, false)
		if err != nil {
			return false, err
		}
		info, err := os.Stat(file)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return false, err
		}
		switch {
		case strings.HasSuffix(kind, "notexists"):
			if err == nil {
				return false, nil
			}
		case strings.HasSuffix(kind, "exists"):
			if err != nil {
				return false, nil
			}
		case strings.HasSuffix(kind, "contains"):
			if err != nil || !hasText || !info.Mode().IsRegular() || info.Size() > 4<<20 {
				return false, nil
			}
			data, err := os.ReadFile(file)
			if err != nil || !strings.Contains(string(data), strings.TrimSpace(text)) {
				return false, err
			}
		}
	}
	return true, nil
}

func upgradeIgnored(target UpgradeGame) map[string]bool {
	result := map[string]bool{}
	for _, dir := range []string{target.Root, target.Mods} {
		if dir == "" {
			continue
		}
		file := filepath.Join(dir, "ignorelist.txt")
		data, err := os.ReadFile(file)
		if err != nil || len(data) > 4<<20 {
			continue
		}
		for _, line := range strings.Split(strings.TrimPrefix(string(data), "\ufeff"), "\n") {
			line = strings.ToLower(strings.ReplaceAll(strings.TrimSpace(line), "\\", "/"))
			if line != "" && !strings.HasPrefix(line, "#") {
				result[line] = true
			}
		}
	}
	return result
}

func upgradeBuildTask(ctx context.Context, target UpgradeGame, pack upgradeManifest, label string, ignored map[string]bool, sb3u func(context.Context, string) uint32) (UpgradeTask, error) {
	task := UpgradeTask{ID: strings.ToLower(pack.GUID), Name: pack.Name, Path: pack.Client, Source: label, Status: "ready", Items: []UpgradeItem{}, expands: strings.ToLower(pack.Expands), torrent: pack.torrent}
	if task.ID == "" || task.Name == "" {
		return task, errors.New("清单缺少 Modpack 名称或 GUID")
	}
	client, err := upgradeRelative(pack.Client, true)
	if err != nil {
		return task, err
	}
	if target.SourceKey != "" {
		sub, ok := upgradeUnderPrefix(client, "mods")
		if !ok {
			return task, errors.New("升级目标超出 Mods 目录")
		}
		if target.Separate {
			client = sub
			task.Path = client
		}
		if target.repositoryDestination() || sub == "" {
			pack.Extra = false
		}
	}
	targetRoot, err := upgradeTarget(target.Root, client, false)
	if err != nil {
		return task, err
	}
	if pack.Extra && client == "" {
		// A pack that covers the entire game cannot safely classify every other
		// game file as extra.
		pack.Extra = false
	}
	rootInfo, _ := os.Stat(targetRoot)
	defaultMode := strings.ToLower(pack.Default)
	selectByDefault := slices.Contains([]string{"always", "true", "1"}, defaultMode) ||
		rootInfo != nil && slices.Contains([]string{"ifexists", "ifinstalled", "if-installed", "installed"}, defaultMode)
	hashes := map[string]upgradeHash{}
	for _, hash := range pack.Hashes {
		hashes[strings.ToLower(strings.ReplaceAll(hash.Path, "\\", "/"))] = hash
	}
	remotePaths := map[string]bool{}
	for _, remote := range pack.Files {
		if err := ctx.Err(); err != nil {
			return task, err
		}
		flat, err := upgradeRelative(remote.Path, false)
		if err != nil {
			return task, err
		}
		key := strings.ToLower(flat)
		if remotePaths[key] {
			return task, fmt.Errorf("清单重复列出文件 %s", flat)
		}
		remotePaths[key] = true
		relative := path.Join(client, flat)
		file, err := upgradeTarget(target.Root, relative, false)
		if err != nil {
			return task, err
		}
		snapshot, err := upgradeFileState(ctx, file, false)
		if err != nil {
			return task, err
		}
		if slices.Contains([]string{".zipmod", ".dll", ".exe"}, strings.ToLower(filepath.Ext(file))) {
			remotePaths[key+".disabled"] = true
			if !snapshot.Exists {
				disabled, err := upgradeTarget(target.Root, relative+".disabled", false)
				if err != nil {
					return task, err
				}
				snapshot, err = upgradeFileState(ctx, disabled, false)
				if err != nil {
					return task, err
				}
				if snapshot.Exists {
					file = disabled
				}
			}
		}
		hash := hashes[key]
		remote.contentCRC = hash.CRC
		if remote.SB3U == 0 {
			remote.SB3U = hash.SB3U
		}
		if remote.SHA != "" {
			raw, err := hex.DecodeString(remote.SHA)
			if err != nil || len(raw) != sha256.Size {
				return task, errors.New("清单的 SHA-256 无效")
			}
			remote.SHA = strings.ToLower(remote.SHA)
		}
		if remote.Size < 0 && remote.SHA == "" && remote.CRC == 0 && remote.contentCRC == 0 && !strings.HasPrefix(remote.URL, "mega-object:") {
			return task, fmt.Errorf("清单缺少 %s 的大小和校验值", flat)
		}
		same, method, err := upgradeCompare(ctx, snapshot, file, remote, pack.Versioning, sb3u)
		if err != nil {
			return task, err
		}
		if same && !remote.disputed {
			continue
		}
		item := UpgradeItem{ID: shareID(), Path: flat, Target: file, Action: "new", Safe: true, Selected: selectByDefault, RemoteSize: remote.Size, RemoteTime: int64(remote.Modified), Method: method, Reason: "本地缺少文件", remote: remote, snapshot: snapshot}
		if snapshot.Exists {
			item.Action, item.Reason = "update", "远端文件不同"
			item.LocalSize, item.LocalTime = snapshot.Size, snapshot.MTime/int64(time.Second)
			item.snapshot, err = upgradeFileState(ctx, file, true)
			if err != nil {
				return task, err
			}
		}
		if remote.disputed {
			item.Safe, item.Selected, item.Reason = false, false, "多个来源的版本冲突，无法确认最新文件"
		}
		if base := path.Base(key); ignored[key] || ignored[base] || ignored[strings.TrimSuffix(base, path.Ext(base))] {
			item.Safe, item.Selected, item.Reason = false, false, "ignorelist.txt"
		}
		task.Items = append(task.Items, item)
	}
	if pack.Extra && rootInfo != nil && rootInfo.IsDir() {
		err = filepath.WalkDir(targetRoot, func(file string, entry fs.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if err := ctx.Err(); err != nil {
				return err
			}
			if entry.IsDir() || !entry.Type().IsRegular() {
				return nil
			}
			rel, err := filepath.Rel(targetRoot, file)
			if err != nil {
				return err
			}
			flat := filepath.ToSlash(rel)
			if remotePaths[strings.ToLower(flat)] {
				return nil
			}
			if _, err := upgradeTarget(target.Root, path.Join(client, flat), false); err != nil {
				return nil
			}
			state, err := upgradeFileState(ctx, file, true)
			if err != nil {
				return err
			}
			base := strings.ToLower(path.Base(flat))
			safe := !ignored[strings.ToLower(flat)] && !ignored[base] && !ignored[strings.TrimSuffix(base, path.Ext(base))]
			task.Items = append(task.Items, UpgradeItem{ID: shareID(), Path: flat, Target: file, Action: "extra", Safe: safe, LocalSize: state.Size, LocalTime: state.MTime / int64(time.Second), Reason: "未列入远端清单", snapshot: state})
			return nil
		})
	}
	return task, err
}

func upgradeCompare(ctx context.Context, local upgradeFile, file string, remote upgradeRemote, versioning string, sb3u func(context.Context, string) uint32) (bool, string, error) {
	method := "size"
	switch {
	case remote.SHA != "":
		method = "SHA-256"
		if local.Exists {
			state, err := upgradeFileState(ctx, file, true)
			return state.SHA == remote.SHA, method, err
		}
	case remote.CRC != 0:
		method = "CRC32"
		if local.Exists {
			crc := crc32.NewIEEE()
			err := upgradeHashFile(ctx, file, crc)
			return crc.Sum32() == remote.CRC, method, err
		}
	case versioning == "date":
		return local.Exists && (remote.Modified <= 0 || float64(local.MTime)/float64(time.Second) >= remote.Modified), "date", nil
	case versioning == "contents":
		method = "size-fallback"
		if local.Exists && remote.SB3U != 0 && sb3u != nil {
			if value := sb3u(ctx, file); value != 0 {
				if value == remote.SB3U || remote.contentCRC == 0 {
					return value == remote.SB3U, "SB3U", ctx.Err()
				}
			}
		}
		if remote.contentCRC != 0 {
			method = "CRC32"
			if local.Exists {
				crc := crc32.NewIEEE()
				err := upgradeHashFile(ctx, file, crc)
				return crc.Sum32() == remote.contentCRC, method, err
			}
		}
	}
	return local.Exists && local.Size == remote.Size, method, nil
}

func upgradeExpand(tasks []UpgradeTask) []string {
	byGUID := map[string]*UpgradeTask{}
	for i := range tasks {
		byGUID[tasks[i].ID] = &tasks[i]
	}
	var warnings []string
	for i := range tasks {
		origin := &tasks[i]
		next := origin.expands
		if next == "" {
			continue
		}
		seen := map[string]bool{origin.ID: true}
		var parents []*UpgradeTask
		for next != "" {
			parent := byGUID[next]
			if seen[next] || parent == nil {
				warnings = append(warnings, origin.Name+" · 扩展清单存在循环或缺少父级")
				parents = nil
				break
			}
			seen[next] = true
			parents = append(parents, parent)
			next = parent.expands
		}
		overlap := map[string]bool{}
		for _, item := range origin.Items {
			overlap[normalizedModKey(item.Target)] = true
		}
		for _, parent := range parents {
			parent.Items = slices.DeleteFunc(parent.Items, func(item UpgradeItem) bool { return overlap[normalizedModKey(item.Target)] })
		}
	}
	return warnings
}
