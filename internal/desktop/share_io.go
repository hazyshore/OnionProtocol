package desktop

import (
	"archive/zip"
	"compress/flate"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type ShareResult struct {
	Output           string       `json:"output"`
	Cards            int          `json:"cards"`
	Mods             int          `json:"mods"`
	Copied           int          `json:"copied"`
	Skipped          int          `json:"skipped"`
	Moved            int          `json:"moved"`
	Errors           int          `json:"errors"`
	Cancelled        bool         `json:"cancelled"`
	Missing          []string     `json:"missing"`
	Warnings         []string     `json:"warnings"`
	Manifest         string       `json:"manifest,omitempty"`
	Report           string       `json:"report,omitempty"`
	Ignored          int          `json:"ignored"`
	Review           int          `json:"awaiting_review"`
	Normalized       int          `json:"normalized"`
	Packed           int          `json:"mod_packed"`
	Restructured     int          `json:"mod_restructured"`
	Standardized     int          `json:"mod_standardized"`
	SourceGarbage    int          `json:"source_garbage_recycled"`
	EmptyDirectories int          `json:"empty_directories_removed"`
	Entries          []ShareEntry `json:"entries,omitempty"`
}

type shareState struct {
	mu          sync.Mutex
	jobMu       sync.Mutex
	cancel      context.CancelFunc
	progress    ModProgress
	meter       *shareMeter
	logs        *runtimeLog
	logTask     runtimeLogTask
	plans       map[string]*sharePlan
	ledgerPaths []string
	cards       map[string]organizationCard
	cardBytes   int
	completedID string
	completed   []ShareEntry
}

func (s *shareState) begin(action string, result *error) (context.Context, func()) {
	ctx, cancel := context.WithCancel(context.Background())
	s.jobMu.Lock()
	s.cancel = cancel
	s.progress = ModProgress{}
	s.meter = nil
	s.logTask = s.logs.start("分享整理导入", action)
	s.jobMu.Unlock()
	return ctx, func() {
		s.jobMu.Lock()
		s.logTask.finish(ctx, result)
		s.cancel = nil
		s.progress = ModProgress{}
		s.meter = nil
		s.logTask = runtimeLogTask{}
		s.jobMu.Unlock()
		cancel()
	}
}

func (s *shareState) report(phase string, current, total int, file string) {
	s.jobMu.Lock()
	defer s.jobMu.Unlock()
	s.meter = nil
	s.progress = ModProgress{Phase: phase, Current: current, Total: total, File: file}
	s.logTask.progress(s.progress)
}

func (a *App) ShareCancel() {
	a.share.jobMu.Lock()
	defer a.share.jobMu.Unlock()
	if a.share.cancel != nil {
		a.share.cancel()
	}
}

type shareReader struct {
	ctx context.Context
	in  io.Reader
}

func (r shareReader) Read(out []byte) (int, error) {
	if err := r.ctx.Err(); err != nil {
		return 0, err
	}
	return r.in.Read(out)
}

func (a *App) ShareChooseOutput(kind string) (string, error) {
	<-a.ready
	ext, name := "zip", "OnionProtocol_分享包"
	switch kind {
	case "package":
	case "ledger":
		ext, name = "opledger", "OnionProtocol_Mod账本"
	case "report":
		ext, name = "txt", "OnionProtocol_对账报告"
	case "missing":
		name = "OnionProtocol_Mod补齐包"
	case "missing-manifest":
		ext, name = "json", "OnionProtocol_按人缺失清单"
	default:
		return "", errors.New("未知导出类型")
	}
	filename := name + "_" + time.Now().Format("20060102_150405") + "." + ext
	path, err := a.saveFileDialog(runtime.SaveDialogOptions{
		Title: a.uiTemplate("保存{v0}", a.uiText(name)), DefaultFilename: filename,
		Filters: []runtime.FileFilter{{DisplayName: strings.ToUpper(ext), Pattern: "*." + ext}},
	})
	if err == nil && path != "" && !strings.EqualFold(filepath.Ext(path), "."+ext) {
		path += "." + ext
	}
	return path, err
}

func shareID() string {
	var id [12]byte
	_, _ = rand.Read(id[:])
	return hex.EncodeToString(id[:])
}

func sharePath(path string) (string, error) {
	path = strings.Trim(strings.TrimSpace(path), "\"")
	if path == "" {
		return "", errors.New("请选择文件或文件夹")
	}
	return filepath.Abs(path)
}

func shareLocal(name string) (string, bool) {
	name = strings.ReplaceAll(name, "\\", "/")
	if strings.HasPrefix(name, "/") || strings.ContainsAny(name, ":\x00") {
		return "", false
	}
	for _, part := range strings.Split(strings.TrimSuffix(name, "/"), "/") {
		if part == "" || part == "." || part == ".." || strings.TrimRight(part, ". ") != part || strings.ContainsAny(part, "<>\"|?*") || !filepath.IsLocal(part) {
			return "", false
		}
	}
	return filepath.FromSlash(strings.TrimSuffix(name, "/")), true
}

func shareSafeName(name string) string {
	name = strings.TrimSpace(strings.Map(func(r rune) rune {
		if r < 32 || strings.ContainsRune("<>:\"/\\|?*", r) {
			return '_'
		}
		return r
	}, name))
	name = strings.TrimRight(name, ". ")
	if name == "" || !filepath.IsLocal(name) {
		return "item_" + shareID()[:8]
	}
	return name
}

func shareSeparated(source, output string) error {
	resolve := func(path string) (string, error) {
		base := path
		for {
			resolved, err := filepath.EvalSymlinks(base)
			if err == nil {
				rest, _ := filepath.Rel(base, path)
				return filepath.Join(resolved, rest), nil
			}
			if !errors.Is(err, fs.ErrNotExist) || filepath.Dir(base) == base {
				return "", err
			}
			base = filepath.Dir(base)
		}
	}
	src, err := resolve(source)
	if err != nil {
		return err
	}
	dst, err := resolve(output)
	if err != nil {
		return err
	}
	if _, err := modRelative(src, dst); err == nil {
		return errors.New("输出目录与来源目录必须分离")
	}
	if _, err := modRelative(dst, src); err == nil {
		return errors.New("输出目录与来源目录必须分离")
	}
	if sameModPath(src, dst) {
		return errors.New("输出目录与来源目录必须分离")
	}
	return nil
}

func shareWriteNew(path string, write func(*os.File) error) error {
	path, err := sharePath(path)
	if err != nil {
		return err
	}
	if _, err = os.Lstat(path); err == nil {
		return fmt.Errorf("目标已存在：%s", path)
	} else if !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	file, err := os.CreateTemp(filepath.Dir(path), ".onion-share-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	err = write(file)
	if err == nil {
		err = file.Sync()
	}
	err = errors.Join(err, file.Close())
	if err != nil {
		return err
	}
	return moveModNoReplace(file.Name(), path)
}

func shareZip(path string, write func(*zip.Writer) error) error {
	return shareWriteNew(path, func(file *os.File) error {
		writer := zip.NewWriter(file)
		var compressor *flate.Writer
		writer.RegisterCompressor(zip.Deflate, func(out io.Writer) (io.WriteCloser, error) {
			if compressor != nil {
				compressor.Reset(out)
				return compressor, nil
			}
			var err error
			compressor, err = flate.NewWriter(out, 6)
			return compressor, err
		})
		err := write(writer)
		return errors.Join(err, writer.Close())
	})
}

func shareZipFile(writer *zip.Writer, name string, source io.Reader) error {
	out, err := writer.CreateHeader(&zip.FileHeader{Name: filepath.ToSlash(name), Method: zip.Deflate})
	if err != nil {
		return err
	}
	_, err = io.Copy(out, source)
	return err
}

func shareReadJSON(path string, limit int64) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(b)) > limit {
		return nil, errors.New("JSON 文件过大")
	}
	return []byte(strings.TrimPrefix(string(b), "\ufeff")), nil
}

type shareInputFile struct {
	root string
	rel  string
	info fs.FileInfo
}

func (f shareInputFile) path() string { return filepath.Join(f.root, f.rel) }
func (f shareInputFile) open() (*os.File, error) {
	root, err := os.OpenRoot(f.root)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	stat, err := root.Lstat(f.rel)
	if err != nil {
		return nil, err
	}
	if !stat.Mode().IsRegular() || stat.Size() != f.info.Size() || !stat.ModTime().Equal(f.info.ModTime()) {
		return nil, fmt.Errorf("文件在预览后发生变化：%s", f.path())
	}
	file, err := root.Open(f.rel)
	if err != nil {
		return nil, err
	}
	current, err := file.Stat()
	if err != nil || !os.SameFile(stat, current) {
		file.Close()
		return nil, fmt.Errorf("文件已更换：%s", f.path())
	}
	return file, nil
}

func shareFiles(root string, recursive bool, visit func(shareInputFile) error) error {
	handle, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer handle.Close()
	return fs.WalkDir(handle.FS(), ".", func(rel string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if rel == "." {
			return nil
		}
		if entry.IsDir() {
			if !recursive || strings.EqualFold(entry.Name(), ".onion_resource_cache") {
				return fs.SkipDir
			}
			return nil
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return nil
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() {
			return nil
		}
		return visit(shareInputFile{root, filepath.FromSlash(rel), info})
	})
}

func shareSingleFile(path string) (shareInputFile, error) {
	p, err := sharePath(path)
	if err != nil {
		return shareInputFile{}, err
	}
	info, err := os.Lstat(p)
	if err != nil {
		return shareInputFile{}, err
	}
	if !info.Mode().IsRegular() {
		return shareInputFile{}, fmt.Errorf("不是普通文件：%s", p)
	}
	return shareInputFile{filepath.Dir(p), filepath.Base(p), info}, nil
}

func shareCardMeta(file shareInputFile) (*cardMetadata, error) {
	root, err := os.OpenRoot(file.root)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	return inspectCard(root, file.rel, file.info)
}

func shareCardGUIDs(ctx context.Context, file shareInputFile, meta *cardMetadata) (map[string]bool, error) {
	root, err := os.OpenRoot(file.root)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	return readArchiveCardGUIDs(ctx, root, file.rel, file.info, meta)
}

func shareFileHash(file io.Reader) ([32]byte, error) {
	hash := sha256.New()
	_, err := io.Copy(hash, file)
	var value [32]byte
	copy(value[:], hash.Sum(nil))
	return value, err
}

func shareCopy(ctx context.Context, src shareInputFile, destination, mode string, strict bool, digest *string) (string, bool, error) {
	file, err := src.open()
	if err != nil {
		return "", false, err
	}
	defer file.Close()
	stat, err := os.Lstat(destination)
	if err == nil {
		if !strict && mode == "cleanup" && stat.Mode().IsRegular() && stat.Size() == 0 {
			return destination, false, nil
		}
		if stat.Mode().IsRegular() && stat.Size() == src.info.Size() && (strict || mode != "cleanup") {
			equal := !strict && mode != "cleanup"
			if strict {
				other, e := os.Open(destination)
				if e != nil {
					return "", false, e
				}
				a, e1 := shareFileHash(shareStream(ctx, file, "compare", "", src.info.Size()))
				b, e2 := shareFileHash(shareStream(ctx, other, "compare", filepath.Base(destination), stat.Size()))
				other.Close()
				if err = errors.Join(e1, e2); err != nil {
					return "", false, err
				}
				if _, err = file.Seek(0, io.SeekStart); err != nil {
					return "", false, err
				}
				equal = a == b
			}
			if equal {
				return destination, false, nil
			}
		}
		if mode == "import" {
			return destination, false, nil
		}
		destination, err = uniqueShareTarget(destination)
		if err != nil {
			return "", false, err
		}
	} else if !errors.Is(err, fs.ErrNotExist) {
		return "", false, err
	}
	err = shareWriteNew(destination, func(out *os.File) error {
		var writer io.Writer = out
		hash := sha256.New()
		if digest != nil {
			writer = io.MultiWriter(out, hash)
		}
		n, err := io.Copy(writer, shareStream(ctx, file, "copy", "", src.info.Size()))
		if err == nil && n != src.info.Size() {
			return errors.New("复制期间来源大小发生变化")
		}
		if err == nil && digest != nil {
			*digest = hex.EncodeToString(hash.Sum(nil))
		}
		return errors.Join(err, ctx.Err())
	})
	return destination, err == nil, err
}

func uniqueShareTarget(target string) (string, error) {
	ext := filepath.Ext(target)
	base := strings.TrimSuffix(target, ext)
	for i := 1; i < 10000; i++ {
		candidate := target
		if i > 1 {
			candidate = fmt.Sprintf("%s_%d%s", base, i, ext)
		}
		if _, err := os.Lstat(candidate); errors.Is(err, fs.ErrNotExist) {
			return candidate, nil
		} else if err != nil {
			return "", err
		}
	}
	return "", errors.New("找不到可用的目标文件名")
}
func (s *shareState) clearPlans() {
	for _, p := range s.plans {
		if p.temp != "" {
			_ = os.RemoveAll(p.temp)
		}
	}
	s.plans = nil
}

func shareJSON(value any) ([]byte, error) { return json.MarshalIndent(value, "", "  ") }
