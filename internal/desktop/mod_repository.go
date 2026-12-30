package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"database/sql"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	_ "image/gif"
	_ "image/jpeg"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"

	_ "golang.org/x/image/webp"
	_ "modernc.org/sqlite"
)

//go:embed mod_schema.sql
var modSchema string

const modPreviewLimit = 500

type ModSource struct {
	Key        string  `json:"key"`
	Label      string  `json:"label"`
	Game       string  `json:"game"`
	Root       string  `json:"root"`
	Valid      int     `json:"valid"`
	Duplicates int     `json:"duplicates"`
	Bad        int     `json:"bad"`
	Updated    float64 `json:"updated"`
}

type ModRow struct {
	ID         string `json:"id"`
	SourceKey  string `json:"sourceKey"`
	ToggleFile string `json:"toggleFile,omitempty"`
	Source     string `json:"source"`
	Name       string `json:"name"`
	GUID       string `json:"guid"`
	Primary    string `json:"primary"`
	Version    string `json:"version"`
	Author     string `json:"author"`
	Enabled    bool   `json:"enabled"`
	File       string `json:"file"`
	Relative   string `json:"relative"`
	Path       string `json:"path"`
	Size       int64  `json:"size"`
	Issue      string `json:"issue,omitempty"`
	Root       string `json:"-"`
}

type ModPreview struct {
	Total      int      `json:"total"`
	Thumbnails bool     `json:"thumbnails"`
	Rows       []ModRow `json:"rows"`
}

type ModProgress struct {
	Phase   string `json:"phase"`
	Current int    `json:"current"`
	Total   int    `json:"total"`
	File    string `json:"file"`
}

type modPreferences struct {
	Thumbnails *bool             `json:"mod_repository_show_thumbnails,omitempty"`
	Paths      map[string]string `json:"paths,omitempty"`
	Author     *ModRules         `json:"author,omitempty"`
	Unused     *ModRules         `json:"unused,omitempty"`
}

type modRepository struct {
	profile       string
	database      string
	defaultIndex  string
	legacy        map[string]json.RawMessage
	prefs         modPreferences
	db            *sql.DB
	indexMu       sync.Mutex
	mu            sync.Mutex
	job           context.CancelFunc
	autoIndex     bool
	modWatch      *modWatcher
	progress      ModProgress
	logs          *runtimeLog
	logTask       runtimeLogTask
	thumbnailJobs chan struct{}
	plans         map[string]modPlan
	emptyFolders  *modEmptyPreview
	deep          *modDeepSession
	checkGames    func() error
	recycleFile   func(string) error
}

func newModRepository(profile, cache string, legacy map[string]json.RawMessage) *modRepository {
	defaultIndex := cache
	if dir := modConfigString(legacy, "zipmod_index_dir"); dir != "" {
		cache = dir
	}
	r := &modRepository{profile: profile, database: filepath.Join(cache, "koi_zipmod_cache.sqlite3"), defaultIndex: defaultIndex, legacy: legacy, thumbnailJobs: make(chan struct{}, 3), plans: make(map[string]modPlan)}
	_ = readJSON(r.preferenceFile(), &r.prefs)
	if r.prefs.Paths == nil {
		r.prefs.Paths = make(map[string]string)
	}
	if dir, override := r.prefs.Paths["zipmod_index_dir"]; override {
		if dir == "" {
			dir = defaultIndex
		}
		if filepath.IsAbs(dir) {
			r.database = filepath.Join(dir, "koi_zipmod_cache.sqlite3")
		}
	}
	return r
}

func legacyConfigFiles(profile string) []string {
	var bases []string
	if explicit := os.Getenv("ONION_V2_CONFIG"); explicit != "" {
		bases = append(bases, explicit)
	} else {
		for _, path := range []func() (string, error){os.Executable, os.Getwd} {
			base, err := path()
			if err != nil {
				continue
			}
			if info, err := os.Stat(base); err == nil && !info.IsDir() {
				base = filepath.Dir(base)
			}
			for {
				bases = append(bases, filepath.Join(base, "OnionProtocol_config.json"))
				parent := filepath.Dir(base)
				if parent == base {
					break
				}
				base = parent
			}
		}
		bases = append(bases, filepath.Join(profile, "OnionProtocol_config.json"))
	}
	return bases
}

func legacyModConfig(profile string) map[string]json.RawMessage {
	for _, file := range legacyConfigFiles(profile) {
		var config struct {
			KoiPaths map[string]json.RawMessage `json:"koi_paths"`
		}
		if data, err := os.ReadFile(file); err == nil {
			if json.Unmarshal(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf}), &config) == nil && config.KoiPaths != nil {
				return config.KoiPaths
			}
		}
	}
	return nil
}

func modConfigString(config map[string]json.RawMessage, key string) string {
	var value string
	_ = json.Unmarshal(config[key], &value)
	return strings.TrimSpace(value)
}

func (r *modRepository) preferenceFile() string {
	return filepath.Join(r.profile, "mod-repository.json")
}

func (r *modRepository) savePreferences() error {
	path := r.preferenceFile()
	stage, err := stageJSON(path, r.prefs)
	if err != nil {
		return err
	}
	defer os.Remove(stage)
	return os.Rename(stage, path)
}

func modSQLiteDSN(file string, readOnly bool) string {
	name := filepath.ToSlash(file)
	if !strings.HasPrefix(name, "/") {
		name = "/" + name
	}
	u := url.URL{Scheme: "file", Path: name}
	params := url.Values{"_pragma": {"busy_timeout(5000)"}}
	if readOnly {
		params.Set("mode", "ro")
	}
	u.RawQuery = params.Encode()
	return u.String()
}

func (r *modRepository) connection() (*sql.DB, error) {
	db, _, err := r.indexConnection()
	return db, err
}

func (r *modRepository) indexConnection() (*sql.DB, string, error) {
	// Opening SQLite can take longer than a game-path lookup. Serialize
	// opens and switches without blocking readers of the preferences.
	r.indexMu.Lock()
	defer r.indexMu.Unlock()
	if r.db == nil {
		db, err := openModIndex(r.database)
		if err != nil {
			return nil, "", err
		}
		r.db = db
	}
	return r.db, r.database, nil
}

func openModIndex(database string) (*sql.DB, error) {
	if err := os.MkdirAll(filepath.Dir(database), 0o700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", modSQLiteDSN(database, false))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(6)
	if _, err := db.Exec(modSchema); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

func (r *modRepository) indexFile() string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.database
}

func (r *modRepository) switchIndex(path string) (string, error) {
	r.indexMu.Lock()
	defer r.indexMu.Unlock()
	r.mu.Lock()
	var retired *sql.DB
	defer func() {
		r.mu.Unlock()
		if retired != nil {
			_ = retired.Close()
		}
	}()
	if r.job != nil {
		return "", errors.New("请等待当前仓库操作完成")
	}
	dir := upgradeFirst(path, r.defaultIndex)
	file := filepath.Join(dir, "koi_zipmod_cache.sqlite3")
	var next *sql.DB
	if !sameModPath(file, r.database) {
		var err error
		next, err = openModIndex(file)
		if err != nil {
			return "", modErr("无法打开 Mod 索引", err)
		}
	}
	const key = "zipmod_index_dir"
	previous, existed := r.prefs.Paths[key]
	r.prefs.Paths[key] = path
	if err := r.savePreferences(); err != nil {
		if existed {
			r.prefs.Paths[key] = previous
		} else {
			delete(r.prefs.Paths, key)
		}
		if next != nil {
			_ = next.Close()
		}
		return "", err
	}
	if next != nil {
		retired, r.db, r.database = r.db, next, file
		clear(r.plans)
		r.reloadModWatchLocked()
	}
	r.logs.add("软件设置", "已切换 Mod 索引目录 · %s", dir)
	return dir, nil
}

func (r *modRepository) configuredPath(key string) string {
	r.mu.Lock()
	defer r.mu.Unlock()
	if val, ok := r.prefs.Paths[key]; ok {
		return val
	}
	return modConfigString(r.legacy, key)
}

func (r *modRepository) sources(ctx context.Context, db *sql.DB) ([]ModSource, error) {
	sources := []ModSource{{Key: "kk_mods", Label: "KK Mods", Game: "kk"}, {Key: "kks_mods", Label: "KKS Mods", Game: "kks"}, {Key: "mod_repository", Label: "Mod 仓库", Game: "repository"}, {Key: "mod_repository_2", Label: "Mod 仓库 2", Game: "repository"}}
	rows, err := db.QueryContext(ctx, `SELECT source_key, source_label, game, source_root, total_valid, duplicate_count, bad_file_count, updated_at FROM zipmod_global_sources`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	indexed := make(map[string]ModSource)
	for rows.Next() {
		var s ModSource
		if err := rows.Scan(&s.Key, &s.Label, &s.Game, &s.Root, &s.Valid, &s.Duplicates, &s.Bad, &s.Updated); err != nil {
			return nil, err
		}
		indexed[s.Key] = s
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for i := range sources {
		s := &sources[i]
		if old, ok := indexed[s.Key]; ok {
			*s = old
		}
		r.mu.Lock()
		path, override := r.prefs.Paths[s.Key]
		r.mu.Unlock()
		if !override {
			path = modConfigString(r.legacy, s.Key)
		}
		if override || path != "" {
			s.Root = path
		}
	}
	return sources, nil
}

func (r *modRepository) thumbnails() bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.prefs.Thumbnails != nil {
		return *r.prefs.Thumbnails
	}
	visible := true
	_ = json.Unmarshal(r.legacy["mod_repository_show_thumbnails"], &visible)
	return visible
}

func (r *modRepository) preview(ctx context.Context, query string, defaultRows bool) (ModPreview, error) {
	result := ModPreview{Rows: []ModRow{}, Thumbnails: r.thumbnails()}
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	needle := strings.ToLower(strings.TrimSpace(query))
	clause := ""
	args := []any{}
	if needle != "" {
		clause = ` WHERE i.guid LIKE ? OR i.primary_guid LIKE ? OR lower(i.migration_guids) LIKE ? OR lower(i.name) LIKE ?`
		needle = "%" + needle + "%"
		args = append(args, needle, needle, needle, needle)
	}
	if err := db.QueryRowContext(ctx, `SELECT count(*) FROM zipmod_global_index i`+clause, args...).Scan(&result.Total); err != nil {
		return result, err
	}
	if len(args) == 0 && !defaultRows {
		return result, nil
	}
	args = append(args, modPreviewLimit)
	rows, err := db.QueryContext(ctx, `SELECT `+modBrowseColumns+`, '' FROM `+modBrowseIndex+clause+` ORDER BY i.source_key,i.guid LIMIT ?`, args...)
	if err != nil {
		return result, err
	}
	result.Rows, err = readModRows(rows)
	return result, err
}

func readModRows(rows *sql.Rows) ([]ModRow, error) {
	defer rows.Close()
	result := []ModRow{}
	for rows.Next() {
		var row ModRow
		var key string
		if err := rows.Scan(&key, &row.Source, &row.GUID, &row.Primary, &row.Name, &row.Version, &row.Author, &row.Enabled, &row.File, &row.Relative, &row.Path, &row.Size, &row.Issue); err != nil {
			return nil, err
		}
		if key == "kk_mods" || key == "kks_mods" {
			row.Source += "（游戏目录）"
		}
		row.SourceKey = key
		row.ToggleFile = modToggleFile(row)
		row.ID = base64.RawURLEncoding.EncodeToString([]byte(key + "\x00" + row.GUID))
		result = append(result, row)
	}
	return result, rows.Err()
}

func (r *modRepository) find(ctx context.Context, id string) (ModRow, error) {
	var row ModRow
	key, err := base64.RawURLEncoding.DecodeString(id)
	if err != nil || len(key) > 2048 {
		return row, errors.New("索引项无效")
	}
	source, guid, ok := strings.Cut(string(key), "\x00")
	if !ok || source == "" || guid == "" {
		return row, errors.New("索引项无效")
	}
	db, err := r.connection()
	if err != nil {
		return row, err
	}
	row.SourceKey = source
	err = db.QueryRowContext(ctx, `SELECT path,source_root,relative_path,file_name,guid,primary_guid,enabled,file_size FROM zipmod_global_index WHERE source_key=? AND guid=?`, source, guid).Scan(&row.Path, &row.Root, &row.Relative, &row.File, &row.GUID, &row.Primary, &row.Enabled, &row.Size)
	return row, err
}

func modDuplicatePreviewID(source, guid, path string) string {
	return "~" + base64.RawURLEncoding.EncodeToString([]byte(source+"\x00"+guid+"\x00"+path))
}

func (r *modRepository) findThumbnail(ctx context.Context, id string) (ModRow, error) {
	if len(id) > 4096 {
		return ModRow{}, errors.New("缩略图索引无效")
	}
	encoded, duplicate := strings.CutPrefix(id, "~")
	if !duplicate {
		return r.find(ctx, id)
	}
	key, err := base64.RawURLEncoding.DecodeString(encoded)
	source, rest, _ := strings.Cut(string(key), "\x00")
	guid, path, _ := strings.Cut(rest, "\x00")
	if err != nil || source == "" || guid == "" || path == "" {
		return ModRow{}, errors.New("重复候选预览无效")
	}
	db, err := r.connection()
	if err != nil {
		return ModRow{}, err
	}
	row := ModRow{Path: path}
	err = db.QueryRowContext(ctx, `SELECT source_root FROM zipmod_global_index WHERE source_key=? AND guid=? AND path=?`, source, guid, path).Scan(&row.Root)
	if errors.Is(err, sql.ErrNoRows) {
		err = db.QueryRowContext(ctx, `SELECT s.source_root FROM zipmod_global_sources s WHERE s.source_key=? AND EXISTS (
			SELECT 1 FROM json_each(s.duplicates) d WHERE d.value->>'guid'=? AND d.value->>'path'=?
		)`, source, guid, path).Scan(&row.Root)
	}
	return row, err
}

func sameModPath(a, b string) bool { return strings.EqualFold(filepath.Clean(a), filepath.Clean(b)) }

func modRelative(root, path string) (string, error) {
	if !filepath.IsAbs(root) || !filepath.IsAbs(path) {
		return "", errors.New("Mod 路径无效")
	}
	rel, err := filepath.Rel(root, path)
	if err != nil || rel == "." || !filepath.IsLocal(rel) || strings.Contains(rel, ":") {
		return "", errors.New("Mod 不在已索引的来源目录内")
	}
	return rel, nil
}

func modOpenIndexed(row ModRow) (*os.File, error) {
	rel, err := modRelative(row.Root, row.Path)
	if err != nil {
		return nil, err
	}
	root, err := os.OpenRoot(row.Root)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	return root.Open(rel)
}

func (r *modRepository) ServeHTTP(w http.ResponseWriter, req *http.Request) {
	if req.Method != http.MethodGet {
		http.NotFound(w, req)
		return
	}
	id, ok := strings.CutPrefix(req.URL.Path, "/mods/thumb/")
	if !ok || len(id) > 4096 {
		http.NotFound(w, req)
		return
	}
	select {
	case r.thumbnailJobs <- struct{}{}:
		defer func() { <-r.thumbnailJobs }()
	case <-req.Context().Done():
		return
	}
	row, err := r.findThumbnail(req.Context(), id)
	if err != nil {
		http.NotFound(w, req)
		return
	}
	var data []byte
	if texture := req.URL.Query().Get("texture"); texture != "" {
		data, err = partThumbnail(row, texture)
	} else {
		data, err = r.thumbnail(req.Context(), row)
	}
	if err != nil {
		http.NotFound(w, req)
		return
	}
	w.Header().Set("Content-Type", http.DetectContentType(data))
	w.Header().Set("Cache-Control", "private, max-age=60")
	_, _ = w.Write(data)
}

const modThumbnailMax = 12 << 20

// Loose virtual icons are addressed by texture name within the indexed
// package. A miss must not return another item's cached package thumbnail.
func partThumbnail(row ModRow, texture string) ([]byte, error) {
	if len(texture) > 512 {
		return nil, errors.New("缩略图名称过长")
	}
	file, err := modOpenIndexed(row)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	archive, err := zip.NewReader(file, info.Size())
	if err != nil {
		return nil, err
	}
	for _, entry := range archive.File {
		name := strings.ToLower(strings.ReplaceAll(entry.Name, "\\", "/"))
		if entry.UncompressedSize64 > modThumbnailMax || !strings.HasPrefix(name, "abdata/") || !strings.Contains(name, "/thumb/") {
			continue
		}
		base := filepath.Base(name)
		switch ext := filepath.Ext(base); ext {
		case ".png", ".jpg", ".jpeg", ".webp":
			if !strings.EqualFold(base, texture) && !strings.EqualFold(strings.TrimSuffix(base, ext), texture) {
				continue
			}
			in, err := entry.Open()
			if err != nil {
				return nil, err
			}
			defer in.Close()
			return boundedModImage(in)
		}
	}
	return nil, errors.New("部件没有独立缩略图")
}

func (r *modRepository) thumbnail(ctx context.Context, row ModRow) ([]byte, error) {
	file, err := modOpenIndexed(row)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return nil, errors.New("Mod 文件不可用")
	}
	db, database, err := r.indexConnection()
	if err != nil {
		return nil, err
	}
	var thumbnail string
	if db.QueryRowContext(ctx, `SELECT thumbnail_path FROM zipmod_thumbnail_cache WHERE path_key=? AND file_size=? AND mtime_ns=? AND status='ready'`, strings.ToLower(filepath.Clean(row.Path)), info.Size(), info.ModTime().UnixNano()).Scan(&thumbnail) == nil {
		cache := ModRow{Root: filepath.Join(filepath.Dir(database), "zipmod_thumbnails"), Path: thumbnail}
		if png, err := modOpenIndexed(cache); err == nil {
			data, err := boundedModImage(png)
			_ = png.Close()
			if err == nil {
				return data, nil
			}
		}
	}
	if cached, err := os.Open(r.unityCacheFile(row, info)); err == nil {
		data, err := boundedModImage(cached)
		_ = cached.Close()
		if err == nil {
			return data, nil
		}
	}
	archive, err := zip.NewReader(file, info.Size())
	if err != nil {
		return nil, err
	}
	var best *zip.File
	rank, depth := 3, 0
	for _, entry := range archive.File {
		if entry.UncompressedSize64 > modThumbnailMax {
			continue
		}
		name := strings.ToLower(strings.ReplaceAll(entry.Name, `\`, "/"))
		ext := filepath.Ext(name)
		switch ext {
		case ".png", ".jpg", ".jpeg", ".webp":
		default:
			continue
		}
		base := strings.TrimSuffix(filepath.Base(name), ext)
		score := 3
		if ext != ".webp" && (base == "mod" || base == "thumbnail" || base == "preview" || base == "icon") {
			score = 0
		} else if containsModText("/"+name, "/thumb/", "/thumbnail/", "/thumbnails/", "/preview/", "/previews/") {
			score = 1
		} else if containsModText(base, "thumb", "preview", "icon") {
			score = 2
		}
		inner := strings.Count(name, "/")
		if score < rank || score == rank && best != nil && (inner < depth || inner == depth && name < strings.ToLower(best.Name)) {
			best, rank, depth = entry, score, inner
		}
	}
	if best == nil {
		return nil, errors.New("此 Mod 没有可显示的缩略图")
	}
	reader, err := best.Open()
	if err != nil {
		return nil, err
	}
	defer reader.Close()
	return boundedModImage(reader)
}

func boundedModImage(reader io.Reader) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(reader, modThumbnailMax+1))
	if err != nil || len(data) > modThumbnailMax {
		return nil, errors.New("缩略图超出大小限制")
	}
	cfg, _, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Width < 1 || cfg.Height < 1 || int64(cfg.Width)*int64(cfg.Height) > 16_000_000 {
		return nil, errors.New("缩略图不可用")
	}
	return data, nil
}

func (r *modRepository) beginJob(scope, action string, result *error) (context.Context, func(), error) {
	return r.startJob(context.Background(), scope, action, result, false)
}

func (r *modRepository) startJob(parent context.Context, scope, action string, result *error, automatic bool) (context.Context, func(), error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.job != nil {
		return nil, nil, errors.New("请等待当前仓库操作完成")
	}
	ctx, cancel := context.WithCancel(parent)
	r.autoIndex = automatic
	r.job = cancel
	r.progress = ModProgress{}
	r.logTask = r.logs.start(scope, action)
	return ctx, func() {
		r.mu.Lock()
		defer r.mu.Unlock()
		r.logTask.finish(ctx, result)
		cancel()
		r.autoIndex = false
		r.job, r.progress, r.logTask = nil, ModProgress{}, runtimeLogTask{}
	}, nil
}

func (r *modRepository) report(phase string, current, total int, file string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.progress = ModProgress{Phase: phase, Current: current, Total: total, File: file}
	r.logTask.progress(r.progress)
}

func modErr(action string, err error) error {
	if errors.Is(err, context.Canceled) {
		return errors.New("操作已取消")
	}
	return fmt.Errorf("%s：%w", action, err)
}
