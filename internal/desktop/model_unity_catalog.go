package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// Local choices are bound to the scanned file and edition. Replacing a DLL
// at the same path cannot silently inherit its permission to run.
type UnityLocalPlugin struct {
	Key           string   `json:"key"`
	Name          string   `json:"name"`
	File          string   `json:"file"`
	GUID          string   `json:"guid"`
	Version       string   `json:"version"`
	Kind          string   `json:"kind"`
	GameEnabled   bool     `json:"gameEnabled"`
	Needs         []string `json:"needs"`
	Missing       []string `json:"missing"`
	Skipped       []string `json:"skipped,omitempty"`
	Block         string   `json:"block,omitempty"`
	Entries       int      `json:"entries"`
	relative, sha string
}

func isLocalPluginKey(k string) bool {
	if len(k) != 68 || !strings.HasPrefix(k, "dll-") {
		return false
	}
	_, err := hex.DecodeString(k[4:])
	return err == nil
}

func previewBuiltin(game string, r PluginRecord) string {
	if !r.Enabled {
		return ""
	}
	prefix := game + "_"
	addon := prefix
	if game == "kk" {
		addon = ""
	}
	switch strings.ToLower(r.File) {
	case game + "api.dll", addon + "extensiblesaveformat.dll":
		return "api"
	case prefix + "materialeditor.dll":
		return "material"
	case prefix + "dynamicboneeditor.dll":
		return "bones"
	case addon + "colorcorrector.dll":
		return "color"
	case addon + "breastphysicscontroller.dll":
		return "bpc"
	case prefix + "colliders.dll":
		return "colliders"
	}
	return ""
}

// Match individual entry points. A single assembly can contain both runtime
// and Studio-only plugins, with very different dependency graphs.
func previewEntry(game string, decl PluginDeclaration) string {
	if decl.GUID == "KSOX_GUI" || decl.GUID == "KCOX_GUI" {
		return "需要 Maker 界面"
	}
	for _, p := range decl.Processes {
		name := pluginProcess(p)
		if game == "kks" && name == "koikatsusunshine" || game == "kk" && (name == "koikatu" || name == "koikatsu" || name == "koikatsu party") {
			return ""
		}
	}
	if len(decl.Processes) != 0 {
		return "仅限 " + strings.Join(decl.Processes, " / ")
	}
	return ""
}

func unityCatalog(inv PluginInventory) []UnityLocalPlugin {
	rows := make([]UnityLocalPlugin, len(inv.Records))
	type provider struct {
		key, version string
		enabled      bool
	}
	byGUID, byAssembly := map[string]provider{}, map[string]provider{}
	prefer := func(prior provider, k, version string, enabled bool) provider {
		cmp, _ := pluginVersionOrder(version, prior.version)
		if prior.key == "" || enabled && !prior.enabled || enabled == prior.enabled && (cmp > 0 || cmp == 0 && k < prior.key) {
			return provider{k, version, enabled}
		}
		return prior
	}
	for i, r := range inv.Records {
		k := previewBuiltin(inv.Game, r)
		if k == "" {
			k = fmt.Sprintf("dll-%x", sha256.Sum256([]byte(inv.Game+"\x00"+strings.ToLower(r.Relative)+"\x00"+r.SHA256)))
		}
		rows[i] = UnityLocalPlugin{Key: k, Name: r.Name, File: r.File, Version: r.Version, GUID: r.GUID, Kind: r.Kind,
			GameEnabled: r.Enabled, relative: r.Relative, sha: r.SHA256}
		for _, decl := range r.Declarations {
			if why := previewEntry(inv.Game, decl); why != "" {
				rows[i].Skipped = append(rows[i].Skipped, decl.GUID+" · "+why)
				continue
			}
			rows[i].Entries++
			guid := decl.GUID
			id := strings.ToLower(guid)
			byGUID[id] = prefer(byGUID[id], k, decl.Version, r.Enabled)
		}
		if id := strings.ToLower(r.Assembly); id != "" {
			byAssembly[id] = prefer(byAssembly[id], k, r.Version, r.Enabled)
		}
	}
	for i, r := range inv.Records {
		row := &rows[i]
		if !isLocalPluginKey(row.Key) {
			continue
		}
		if row.Entries == 0 && len(row.Skipped) > 0 {
			row.Block = row.Skipped[0]
			continue
		}
		require := func(dep string) {
			if dep != "" && dep != row.Key && !slices.Contains(row.Needs, dep) {
				row.Needs = append(row.Needs, dep)
			}
		}
		valid := 0
		optional := map[string]bool{}
		for _, decl := range r.Declarations {
			if previewEntry(inv.Game, decl) != "" {
				continue
			}
			var missing, needs []string
			for _, dep := range decl.Dependencies {
				if dep.Kind == "soft" {
					optional[byGUID[strings.ToLower(dep.GUID)].key] = true
					continue
				}
				if p := byGUID[strings.ToLower(dep.GUID)]; p.key != "" {
					if cmp, known := pluginVersionOrder(p.version, dep.Minimum); known && cmp < 0 {
						missing = append(missing, dep.GUID+" ≥ "+dep.Minimum+"，当前 "+p.version)
					} else {
						needs = append(needs, p.key)
					}
				} else if dep.GUID != "" {
					missing = append(missing, dep.GUID)
				}
			}
			if len(missing) > 0 {
				row.Missing = append(row.Missing, missing...)
				row.Skipped = append(row.Skipped, decl.GUID+" · 缺少依赖 "+missing[0])
				continue
			}
			valid++
			for _, key := range needs {
				require(key)
			}
		}
		if valid > 0 {
			row.Missing = nil
		}
		row.Entries = valid
		for _, ref := range r.References {
			name, _, _ := strings.Cut(ref, ",")
			// An assembly reference can be confined to a soft integration
			// (e.g. Pushup + MoreOutfits). Do not promote it to a hard one.
			key := byAssembly[strings.ToLower(strings.TrimSpace(name))].key
			if key != "" && !optional[key] {
				require(key)
			}
		}
		slices.Sort(row.Needs)
	}
	return rows
}

func (a *App) previewInventory(game string, refresh bool) (PluginInventory, error) {
	inv := a.PluginInventory(game)
	if !inv.Ready {
		return inv, errors.New(inv.Problem)
	}
	if refresh || !inv.Scanned {
		return a.scanPluginInventoryMode(context.Background(), game, true)
	}
	return inv, nil
}

func (a *App) ModelUnityPluginCatalog(game string, refresh bool) ([]UnityLocalPlugin, error) {
	inv, err := a.previewInventory(game, refresh)
	if err != nil {
		return nil, err
	}
	return unityCatalog(inv), nil
}

// Poll metadata only while the plugin panel is visible. The content hash
// and execution permission are still checked at scan and stage time.
func (a *App) ModelUnityPluginStamp(game string) (string, error) {
	inv, err := a.pluginLocation(game)
	if err != nil {
		return "", err
	}
	return unityPluginStamp(inv.BepInEx)
}

func unityPluginStamp(root string) (string, error) {
	paths, err := pluginDiscover(context.Background(), root, []string{".", "plugins", "patchers", "core"})
	if err != nil {
		return "", err
	}
	h := sha256.New()
	for _, p := range paths {
		st, err := os.Stat(p)
		if err != nil {
			return "", err
		}
		fmt.Fprintf(h, "%s\x00%d\x00%d\n", p, st.Size(), st.ModTime().UnixNano())
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

type unityExtra struct {
	Key   string   `json:"key"`
	Hash  string   `json:"hash"`
	Kind  string   `json:"kind"`
	Needs []string `json:"needs"`
	Error string   `json:"error"`
}

func stageUnityFile(root *os.Root, dir string, item UnityLocalPlugin) error {
	if !isLocalPluginKey(item.Key) || !pluginDLL(item.relative) || !filepath.IsLocal(item.relative) {
		return errors.New("无效插件记录")
	}
	file, err := root.Open(filepath.FromSlash(item.relative))
	if err != nil {
		return err
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil || !stat.Mode().IsRegular() || stat.Size() > 128<<20 {
		return errors.New("文件异常或超过 128 MiB")
	}
	data, err := io.ReadAll(io.LimitReader(file, stat.Size()+1))
	if err != nil || int64(len(data)) != stat.Size() || !strings.EqualFold(fmt.Sprintf("%x", sha256.Sum256(data)), item.sha) {
		return errors.New("文件已变化，请重新扫描")
	}
	return os.WriteFile(filepath.Join(dir, item.Key+".dll"), data, 0600)
}

// The browser never supplies a path. Only selected local records are
// staged in the temporary player directory, without touching game files.
func (a *App) stageUnityPlugins(ctx context.Context, game, work string, selected []string, refresh bool) ([]string, bool, error) {
	base := make([]string, 0)
	enabled := map[string]bool{}
	for _, k := range selected {
		enabled[k] = true
		if !isLocalPluginKey(k) {
			base = append(base, k)
		}
	}
	if len(base) == len(selected) {
		return base, false, nil
	}
	inv, err := a.previewInventory(game, refresh)
	if err != nil {
		return nil, false, err
	}
	root, err := os.OpenRoot(inv.BepInEx)
	if err != nil {
		return nil, false, err
	}
	defer root.Close()
	table := map[string]UnityLocalPlugin{}
	for _, item := range unityCatalog(inv) {
		table[item.Key] = item
	}
	dir := filepath.Join(work, "local-plugins")
	if err = os.Mkdir(dir, 0700); err != nil {
		return nil, false, err
	}
	var list []unityExtra
	visited := map[string]bool{}
	var add func(string)
	add = func(k string) {
		if !enabled[k] || visited[k] || !isLocalPluginKey(k) || ctx.Err() != nil {
			return
		}
		visited[k] = true
		row, ok := table[k]
		entry := unityExtra{Key: k, Hash: row.sha, Kind: row.Kind, Needs: row.Needs}
		for _, dep := range row.Needs {
			if !enabled[dep] {
				entry.Error = "依赖未勾选，请重新扫描"
				break
			}
			add(dep)
		}
		switch {
		case !ok:
			entry.Error = "已移除或文件已更新，请重新勾选"
		case row.Block != "":
			entry.Error = row.Block
		case row.Kind == "native":
			entry.Error = "需要原生宿主"
		case row.Kind == "patcher":
			entry.Error = "需要游戏预加载阶段"
		case row.Kind == "error":
			entry.Error = "无法解析此文件"
		case len(row.Missing) > 0:
			entry.Error = "缺少依赖 " + row.Missing[0]
		case entry.Error == "":
			if _, e := upgradeTarget(inv.BepInEx, row.relative, false); e != nil {
				entry.Error = "插件路径不可用"
			} else if e = stageUnityFile(root, dir, row); e != nil {
				entry.Error = "文件不可用或已更新，请重新扫描"
			}
		}
		list = append(list, entry)
	}
	for _, k := range selected {
		add(k)
	}
	if err := ctx.Err(); err != nil {
		return nil, false, err
	}
	raw, err := json.Marshal(map[string]any{"items": list})
	if err != nil {
		return nil, false, err
	}
	return base, true, os.WriteFile(filepath.Join(work, "local-plugins.json"), raw, 0600)
}
