package desktop

import (
	"bufio"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type ShareOrganizeOptions struct {
	Mode              string              `json:"mode"`
	Source            string              `json:"source_root"`
	Output            string              `json:"output_parent"`
	OutputRoot        string              `json:"output_root,omitempty"`
	Recursive         bool                `json:"recursive"`
	SkipScene         bool                `json:"skipScene"`
	Package           SharePackageOptions `json:"package"`
	Move              bool                `json:"move_source_files"`
	Strict            bool                `json:"strict_duplicate_check"`
	Normalize         bool                `json:"normalize_mods"`
	SplitScene        bool                `json:"split_scene_timeline"`
	SkipArchives      bool                `json:"skip_unrelated_archives"`
	SkipResources     bool                `json:"skip_unrelated_resources"`
	Grouping          string              `json:"author_grouping"`
	Rules             string              `json:"author_rules"`
	SplitGenerations  bool                `json:"split_generations"`
	RemoveLayers      bool                `json:"remove_invalid_layers"`
	Flatten           bool                `json:"flatten_generations"`
	Recycle           bool                `json:"clean_garbage"`
	PreserveFolders   bool                `json:"preserve_top_level_folders"`
	TextureWords      []string            `json:"texture_keywords,omitempty"`
	HeelWords         []string            `json:"highheel_keywords,omitempty"`
	InvalidFolders    []string            `json:"invalid_folders,omitempty"`
	GarbageNames      []string            `json:"garbage_names,omitempty"`
	IgnoredExtensions []string            `json:"ignored_extensions,omitempty"`
	Gen1Words         []string            `json:"gen1_keywords,omitempty"`
	Gen2Words         []string            `json:"gen2_keywords,omitempty"`
}

func (a *App) SharePreviewOrganization(options ShareOrganizeOptions) (_ SharePlanView, logErr error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	ctx, done := a.share.begin("预览文件整理", &logErr)
	defer done()
	source, err := sharePath(options.Source)
	if err != nil {
		return SharePlanView{}, err
	}
	kind := options.Mode
	if kind != "repository" && kind != "cleanup" {
		return SharePlanView{}, errors.New("无效的整理类型")
	}
	var output string
	if kind == "repository" {
		if strings.TrimSpace(options.Output) != "" {
			output, err = sharePath(options.Output)
			if err != nil {
				return SharePlanView{}, err
			}
		}
	} else {
		parent := filepath.Dir(source)
		if strings.TrimSpace(options.Output) != "" {
			parent, err = sharePath(options.Output)
			if err != nil {
				return SharePlanView{}, err
			}
		}
		output, err = uniqueModTarget(filepath.Join(parent, shareSafeName(filepath.Base(source))+"_整理_"+time.Now().Format("20060102_150405")))
		if err != nil {
			return SharePlanView{}, err
		}
	}
	if output != "" {
		if err = shareSeparated(source, output); err != nil {
			return SharePlanView{}, err
		}
	}
	options.Source, options.OutputRoot = source, output
	plan := &sharePlan{SharePlanView: SharePlanView{Kind: kind, Source: source, Output: output, Move: options.Move || options.Recycle, Entries: []ShareEntry{}, Warnings: []string{}}, options: options}
	if kind == "repository" {
		err = a.planRepositoryShare(ctx, plan)
	} else {
		err = planDownloadCleanup(ctx, plan)
	}
	if err != nil {
		return SharePlanView{}, err
	}
	return a.putSharePlan(plan), nil
}

func (a *App) ShareSetOrganizationOutput(id, path string) (SharePlanView, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	plan := a.share.plans[id]
	if plan == nil || plan.Kind != "repository" {
		return SharePlanView{}, errors.New("整理预览已失效")
	}
	path, err := sharePath(path)
	if err != nil {
		return SharePlanView{}, err
	}
	if err = shareSeparated(plan.Source, path); err != nil {
		return SharePlanView{}, err
	}
	plan.Output, plan.options.Output, plan.options.OutputRoot = path, path, path
	for i := range plan.Entries {
		row := &plan.Entries[i]
		if row.Status == "pending" {
			row.dest = path
			row.Target = filepath.Join(path, row.relativeTarget)
		}
	}
	return plan.SharePlanView, nil
}
func (a *App) planRepositoryShare(ctx context.Context, p *sharePlan) error {
	catalog := shareCatalog{}
	var err error
	options := p.options
	if options.Package.Installed || options.Package.Repository {
		catalog, err = a.shareCatalogFor(ctx, &options.Package)
		if err != nil {
			return err
		}
		if len(catalog.guid) == 0 {
			p.Warnings = append(p.Warnings, "全局 Mod 索引为空，预览仍会整理卡片。")
		}
		p.Warnings = append(p.Warnings, catalog.warnings...)
	}
	baseline, err := shareBaselines(options.Package)
	if err != nil {
		return err
	}
	used, modTargets, missing := map[string]bool{}, map[string]bool{}, map[string]bool{}
	err = shareFiles(p.Source, options.Recursive, func(file shareInputFile) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if !strings.EqualFold(filepath.Ext(file.rel), ".png") {
			return nil
		}
		meta, err := shareCardMeta(file)
		if err != nil || meta == nil {
			return nil
		}
		item := newShareEntry(file)
		item.Kind, item.Category = meta.Kind, shareCardCategory(meta.Kind)
		item.Game = shareGame(meta, file.rel)
		if item.Game == "" {
			item.Game = "kk"
		}
		if options.SkipScene && item.Kind == "scene" {
			item.Status = "ignored"
			item.Reason = "跳过场景卡"
			p.Entries = append(p.Entries, item)
			return nil
		}
		if item.Kind == "character" {
			item.Reason = shareGenderFromCard(file, meta)
		}
		folder := shareUniqueArc(used, shareSafeName(strings.TrimSuffix(item.Name, filepath.Ext(item.Name))))
		cardFolder, modFolder := folder+"/card", folder+"/mods"
		if options.Package.Layout == "centralized" {
			cardFolder, modFolder = item.Category, "Mods"
			if meta.Kind == "scene" {
				item.scene = classifyShareScene(ctx, file, meta)
				cardFolder += "/" + item.scene.bucket
			}
		}
		item.relativeTarget = filepath.FromSlash(shareUniqueArc(used, cardFolder+"/"+item.Name))
		item.dest = p.Output
		item.move = options.Move
		p.Cards++
		addShareDestination(p, item)
		if !options.Package.Installed && !options.Package.Repository {
			return nil
		}
		guids, err := shareCardGUIDs(ctx, file, meta)
		if err != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if len(p.Warnings) < 40 {
				p.Warnings = append(p.Warnings, item.Name+" 的依赖无法完整解析："+err.Error())
			}
			return nil
		}
		for _, guid := range shareKeys(guids) {
			mod, ok := catalog.resolve(guid, item.Game, options.Package)
			if gPack, hf := baseline.matches(guid, mod); gPack || hf {
				continue
			}
			if !ok {
				missing[guid] = true
				continue
			}
			stat, err := os.Stat(mod.Path)
			if err != nil || !stat.Mode().IsRegular() {
				missing[guid] = true
				continue
			}
			relative, err := modRelative(mod.Root, mod.Path)
			if err != nil {
				continue
			}
			key := modFolder + "\x00" + normalizedModKey(mod.Path)
			if modTargets[key] {
				continue
			}
			modTargets[key] = true
			entry := newShareEntry(shareInputFile{mod.Root, relative, stat})
			entry.Kind, entry.Category, entry.Author, entry.Game = "mod", "Mod", mod.Author, item.Game
			entry.dest = p.Output
			entry.relativeTarget = filepath.FromSlash(shareUniqueArc(used, modFolder+"/"+filepath.Base(mod.Path)))
			p.Mods++
			addShareDestination(p, entry)
		}
		return nil
	})
	if len(missing) > 0 {
		keys := shareKeys(missing)
		p.Warnings = append(p.Warnings, fmt.Sprintf("未在索引找到 %d 个依赖：%s", len(keys), strings.Join(keys[:min(12, len(keys))], "、")))
	}
	return err
}

func (a *App) ShareSetCleanupMove(id string, move bool) (SharePlanView, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	plan := a.share.plans[id]
	if plan == nil || plan.Kind != "cleanup" {
		return SharePlanView{}, errors.New("整理预览已失效")
	}
	plan.options.Move = move
	plan.Move = move || plan.options.Recycle
	for i := range plan.Entries {
		item := &plan.Entries[i]
		item.move = move && item.Status == "pending" && !item.recycle
	}
	return plan.SharePlanView, nil
}
func shareGenderFromCard(file shareInputFile, meta *cardMetadata) string {
	if meta.Kind != "character" {
		return ""
	}
	f, err := file.open()
	if err != nil {
		return shareGender(filepath.Base(file.rel))
	}
	defer f.Close()
	reader := io.NewSectionReader(f, meta.PNGBytes, file.info.Size()-meta.PNGBytes)
	data, _, err := readModCharacterBlock(reader, 0, false, "Parameter")
	if err == nil {
		if fields, ok := data.(map[string]any); ok {
			if gender, ok := mpInt(fields["sex"]); ok {
				if gender == 0 {
					return "male"
				}
				if gender == 1 {
					return "female"
				}
			}
		}
	}
	return shareGender(filepath.Base(file.rel))
}

func shareCharacterDisplayName(file shareInputFile, meta *cardMetadata) string {
	if meta.Kind != "character" {
		return ""
	}
	f, err := file.open()
	if err != nil {
		return ""
	}
	defer f.Close()
	return characterDisplayName(io.NewSectionReader(f, meta.PNGBytes, file.info.Size()-meta.PNGBytes))
}

func characterDisplayName(payload *io.SectionReader) string {
	name, _ := characterNameAndGender(payload)
	return name
}

// Read Parameter once for both browser fields. Never infer gender from a
// filename or directory when filtering the library.
func characterNameAndGender(payload *io.SectionReader) (string, string) {
	data, _, err := readModCharacterBlock(payload, 0, false, "Parameter")
	fields, ok := data.(map[string]any)
	if err != nil || !ok {
		return "", "unknown"
	}
	gender := "unknown"
	if sex, ok := mpInt(fields["sex"]); ok {
		switch sex {
		case 0:
			gender = "male"
		case 1:
			gender = "female"
		}
	}
	text := func(names ...string) string {
		value, _ := modMapValue(fields, names...)
		str, _ := value.(string)
		return strings.TrimSpace(str)
	}
	if name := text("fullname", "fullName"); name != "" {
		return name, gender
	}
	return strings.TrimSpace(text("lastname", "lastName", "familyName") + " " + text("firstname", "firstName", "givenName")), gender
}

func shareContains(text string, items ...string) bool {
	for _, item := range items {
		if strings.Contains(text, item) {
			return true
		}
	}
	return false
}

func shareCleanRelative(rel string, options ShareOrganizeOptions) string {
	parts := cleanupParts(rel)
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if options.RemoveLayers && cleanupEqual(p, options.InvalidFolders) {
			continue
		}
		if options.Flatten && cleanupEqual(p, []string{"gen1", "gen2", "一代", "二代", "_一代", "_二代"}) {
			continue
		}
		if len(out) > 0 && strings.EqualFold(out[len(out)-1], p) {
			continue
		}
		out = append(out, p)
	}
	if len(out) == 0 {
		return filepath.Base(rel)
	}
	return filepath.Join(out...)
}

type cleanupModDir struct {
	input    shareInputFile
	manifest modManifest
}

func shareModDirectories(ctx context.Context, source string, options ShareOrganizeOptions) ([]cleanupModDir, error) {
	var dirs []cleanupModDir
	err := shareFiles(source, options.Recursive, func(file shareInputFile) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if !strings.EqualFold(filepath.Base(file.rel), "manifest.xml") || cleanupSkipPath(file.rel, false, options) {
			return nil
		}
		folder := filepath.Dir(file.rel)
		if folder == "." {
			return nil
		}
		base := filepath.Join(source, folder)
		if st, err := os.Lstat(filepath.Join(base, "abdata")); err != nil || !st.IsDir() || st.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return nil
		}
		f, err := file.open()
		if err != nil {
			return nil
		}
		raw, err := io.ReadAll(io.LimitReader(f, (2<<20)+1))
		f.Close()
		if err != nil || len(raw) > 2<<20 {
			return nil
		}
		manifest, err := parseModManifest(raw)
		if err != nil {
			return nil
		}
		info, err := os.Lstat(base)
		if err == nil && info.IsDir() && info.Mode().IsRegular() == false && info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) == 0 {
			dirs = append(dirs, cleanupModDir{shareInputFile{source, folder, info}, manifest})
		}
		return nil
	})
	return dirs, err
}

func planDownloadCleanup(ctx context.Context, plan *sharePlan) error {
	options := cleanupDefaultOptions(plan.options)
	plan.options = options
	var rules []cleanupAuthorRule
	var err error
	if options.Grouping == "rules" {
		rules, err = cleanupAuthorRules(options.Rules)
		if err != nil {
			return err
		}
	}
	dirs, err := shareModDirectories(ctx, plan.Source, options)
	if err != nil {
		return err
	}
	directoryRoots := map[string]bool{}
	for _, group := range dirs {
		if err := ctx.Err(); err != nil {
			return err
		}
		f := group.input
		if cleanupUnderModDir(f.path(), plan.Source, directoryRoots) {
			continue
		}
		item := newShareEntry(f)
		item.Relative = filepath.ToSlash(shareCleanRelative(f.rel, options))
		item.Kind, item.Category, item.Generation = "mod_dir", "Mod", "shared"
		item.Name = group.manifest.Name
		if item.Name == "" {
			item.Name = filepath.Base(f.rel)
		}
		item.Author = group.manifest.Author
		item.Reason = "directory:manifest+abdata"
		if item.Author != "" {
			cleanupAppendReason(&item, "manifest:author")
		}
		if group.manifest.Version == "" {
			cleanupAppendReason(&item, "manifest:version_missing")
		}
		getCleanupContext(f.rel).apply(&item, options)
		if item.Author == "" {
			item.Author = "未知作者"
		}
		item.relativeTarget = cleanupTarget(item)
		cleanupGroup(&item, options, rules)
		item.dest, item.pack, item.move = plan.Output, options.Normalize, options.Move
		item.Bytes = 0
		if err := shareFiles(f.path(), true, func(child shareInputFile) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			item.Bytes += child.info.Size()
			return nil
		}); err != nil {
			return err
		}
		directoryRoots[normalizedModKey(f.path())] = true
		plan.Mods++
		addShareDestination(plan, item)
	}
	return shareFiles(plan.Source, options.Recursive, func(file shareInputFile) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if cleanupSkipPath(file.rel, false, options) || cleanupUnderModDir(file.path(), plan.Source, directoryRoots) {
			return nil
		}
		item, keep := cleanupClassify(ctx, file, options)
		if !keep {
			plan.ignored = append(plan.ignored, filepath.ToSlash(file.rel))
			plan.Ignored++
			return ctx.Err()
		}
		cleanupGroup(&item, options, rules)
		item.dest = plan.Output
		item.move = options.Move && !item.recycle
		if item.Kind == "mod" {
			plan.Mods++
		}
		if shareIsCard(item.Kind) {
			plan.Cards++
		}
		addShareDestination(plan, item)
		return ctx.Err()
	})
}

func cleanupUnderModDir(file, source string, roots map[string]bool) bool {
	for parent := filepath.Dir(file); !sameModPath(parent, source); parent = filepath.Dir(parent) {
		if roots[normalizedModKey(parent)] {
			return true
		}
		if filepath.Dir(parent) == parent {
			break
		}
	}
	return false
}

func shareOtherBucket(ext string) string {
	switch ext {
	case ".zip", ".zipmod", ".rar", ".7z", ".tar", ".gz", ".bz2":
		return "压缩包"
	case ".txt", ".md", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".json", ".xml":
		return "文档"
	case ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tga", ".dds", ".psd":
		return "图片"
	case ".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".wma", ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv":
		return "媒体"
	case ".ttf", ".otf", ".woff", ".woff2":
		return "字体"
	case ".log", ".trace", ".dmp", ".index":
		return "日志"
	case ".py", ".pyw", ".js", ".jsx", ".ts", ".tsx", ".php", ".phtml", ".html", ".htm", ".css", ".scss", ".sass", ".less", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hlsl", ".shader", ".cs", ".java", ".go", ".rs", ".swift", ".m", ".mm", ".sh", ".ps1", ".yml", ".yaml":
		return "程序与源码"
	default:
		return "未识别"
	}
}

type shareCleanupPlanJSON struct {
	Schema   string               `json:"schema"`
	Options  ShareOrganizeOptions `json:"options"`
	Entries  []ShareEntry         `json:"entries"`
	Scanned  int                  `json:"scanned_files"`
	Bytes    int64                `json:"scanned_bytes"`
	Skipped  []string             `json:"skipped_paths"`
	Warnings []string             `json:"warnings"`
}
type shareCleanupJSON struct {
	Schema  string               `json:"schema"`
	Stage   string               `json:"stage"`
	Output  string               `json:"output_root"`
	Created string               `json:"created_at"`
	Stats   ShareResult          `json:"stats"`
	Plan    shareCleanupPlanJSON `json:"plan"`
}

func saveShareCleanupManifest(plan *sharePlan, result ShareResult, stage string) (string, error) {
	entries := make([]ShareEntry, len(plan.Entries))
	var scannedBytes int64
	for i, item := range plan.Entries {
		if item.Kind == "character" || item.Kind == "coordinate" || item.Kind == "scene" {
			item.Kind = "card"
		}
		if item.Target != "" {
			if rel, err := modRelative(plan.Output, item.Target); err == nil {
				item.Target = filepath.ToSlash(rel)
			} else {
				item.Target = filepath.ToSlash(item.relativeTarget)
			}
		}
		entries[i] = item
		scannedBytes += item.Bytes
	}
	raw, err := json.Marshal(plan.options)
	if err != nil {
		return "", err
	}
	var compatible map[string]any
	if err = json.Unmarshal(raw, &compatible); err != nil {
		return "", err
	}
	for _, key := range []string{"mode", "skipScene", "package"} {
		delete(compatible, key)
	}
	doc := map[string]any{"schema": "onion.resource_cleanup.v1", "stage": stage, "output_root": plan.Output,
		"created_at": time.Now().Format(time.RFC3339), "stats": result, "warnings": plan.Warnings,
		"plan": map[string]any{"schema": "onion.resource_cleanup.v1", "options": compatible, "entries": entries, "scanned_files": len(entries), "scanned_bytes": scannedBytes, "skipped_paths": plan.ignored, "warnings": plan.Warnings}}
	file, err := os.CreateTemp(plan.records, ".onion-cleanup-*")
	if err != nil {
		return "", err
	}
	defer os.Remove(file.Name())
	encoder := json.NewEncoder(file)
	encoder.SetIndent("", "  ")
	err = encoder.Encode(doc)
	if err == nil {
		err = file.Sync()
	}
	err = errors.Join(err, file.Close())
	if err != nil {
		return "", err
	}
	target := filepath.Join(plan.records, shareCleanupManifestName)
	if err = os.Rename(file.Name(), target); err != nil {
		return "", err
	}
	return target, nil
}

type shareMoveEvent struct {
	Source string `json:"source"`
	Target string `json:"target"`
	SHA256 string `json:"source_sha256"`
	Status string `json:"status"`
}

func appendShareMoveJournal(plan *sharePlan, item *ShareEntry) error {
	relative, err := modRelative(plan.Output, item.Target)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(filepath.Join(plan.records, shareCleanupJournalName), os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o600)
	if err != nil {
		return err
	}
	err = json.NewEncoder(f).Encode(shareMoveEvent{item.Source, filepath.ToSlash(relative), item.SHA256, "move_verified"})
	if err == nil {
		err = f.Sync()
	}
	return errors.Join(err, f.Close())
}

func shareMoveJournal(dir string) map[string]shareMoveEvent {
	out := map[string]shareMoveEvent{}
	f, err := os.Open(filepath.Join(dir, shareCleanupJournalName))
	if err != nil {
		return out
	}
	defer f.Close()
	lines := bufio.NewScanner(f)
	for lines.Scan() {
		var item shareMoveEvent
		if json.Unmarshal(lines.Bytes(), &item) == nil && item.Source != "" && item.Status == "move_verified" {
			out[normalizedModKey(item.Source)] = item
		}
	}
	return out
}

func (a *App) ShareRestoreCleanup(path string) (SharePlanView, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	path = a.shareCleanupManifestPath(path)
	raw, err := shareReadJSON(path, 128<<20)
	if err != nil {
		return SharePlanView{}, err
	}
	var doc shareCleanupJSON
	if err = json.Unmarshal(raw, &doc); err != nil {
		return SharePlanView{}, err
	}
	if doc.Schema != "onion.resource_cleanup.v1" || doc.Plan.Options.Source == "" || doc.Plan.Options.OutputRoot == "" {
		return SharePlanView{}, errors.New("不是有效的整理清单")
	}
	options := cleanupDefaultOptions(doc.Plan.Options)
	source, err := sharePath(options.Source)
	if err != nil {
		return SharePlanView{}, err
	}
	output, err := sharePath(options.OutputRoot)
	if err != nil {
		return SharePlanView{}, err
	}
	if err = shareSeparated(source, output); err != nil {
		return SharePlanView{}, err
	}
	// A restored manifest only resumes verified copy operations.
	options.Move, options.Recycle = false, false
	plan := &sharePlan{SharePlanView: SharePlanView{Kind: "cleanup", Source: source, Output: output, Entries: []ShareEntry{}, Warnings: doc.Plan.Warnings, Ignored: len(doc.Plan.Skipped), Restored: &options}, options: options, ignored: doc.Plan.Skipped}
	journal := shareMoveJournal(filepath.Dir(path))
	for _, item := range doc.Plan.Entries {
		if item.Kind == "card" {
			switch item.Category {
			case "角色卡":
				item.Kind = "character"
			case "服装卡":
				item.Kind = "coordinate"
			case "场景卡":
				item.Kind = "scene"
			}
		}
		if event, ok := journal[normalizedModKey(item.Source)]; ok && item.Status == "pending" {
			item.Target, item.SHA256 = event.Target, event.SHA256
		}
		safe, valid := shareLocal(item.Target)
		if !valid || item.Kind == "garbage" || item.Status == "ignored" {
			continue
		}
		rel, err := modRelative(source, item.Source)
		if err != nil {
			continue
		}
		path := filepath.Join(source, rel)
		st, err := os.Lstat(path)
		if err != nil || st.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			continue
		}
		if st.Mode().IsRegular() && item.Bytes != 0 && item.Bytes != st.Size() {
			item.Status, item.Error = "stale", "来源文件大小变化"
			plan.Entries = append(plan.Entries, item)
			continue
		}
		if st.Mode().IsRegular() && item.SHA256 != "" {
			input := shareInputFile{source, rel, st}
			f, e := input.open()
			if e != nil {
				continue
			}
			hash, e := shareFileHash(f)
			f.Close()
			if e != nil || !strings.EqualFold(hex.EncodeToString(hash[:]), item.SHA256) {
				item.Status, item.Error = "stale", "来源文件内容变化"
				plan.Entries = append(plan.Entries, item)
				continue
			}
		}
		if item.Status == "copied" || item.Status == "moved" || item.Status == "normalized" || item.Status == "skipped" || item.Status == "move_verified" {
			if _, err = os.Stat(filepath.Join(output, safe)); err == nil {
				continue
			}
		}
		item.file = shareInputFile{source, rel, st}
		item.Status, item.Error = "pending", ""
		item.dest, item.relativeTarget = output, safe
		item.normalize = options.Normalize && item.Kind == "mod" && !strings.EqualFold(filepath.Ext(rel), ".zipmod")
		item.pack = options.Normalize && item.Kind == "mod_dir" && st.IsDir()
		addShareDestination(plan, item)
	}
	return a.putSharePlan(plan), nil
}
