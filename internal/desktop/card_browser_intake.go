package desktop

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"path/filepath"
	"slices"
	"strings"
	"sync"

	wr "github.com/wailsapp/wails/v2/pkg/runtime"
)

type CardIntakeCard struct {
	ID       string `json:"id"`
	File     string `json:"file"`
	Name     string `json:"name"`
	Kind     string `json:"kind"`
	Game     string `json:"game"`
	Gender   string `json:"gender"`
	Source   string `json:"source"`
	Category string `json:"category"`
	Package  string `json:"package"`
	Mods     []int  `json:"mods"`
	Required int    `json:"required"`
	input    shareInputFile
	meta     *cardMetadata
}
type CardIntakeMod struct {
	GUID     string `json:"guid"`
	Name     string `json:"name"`
	Version  string `json:"version"`
	Source   string `json:"source"`
	input    shareInputFile
	manifest modManifest
}
type CardIntakePreview struct {
	ID       string           `json:"id"`
	Cards    []CardIntakeCard `json:"cards"`
	Mods     []CardIntakeMod  `json:"mods"`
	Ignored  int              `json:"ignored"`
	Warnings []string         `json:"warnings"`
}
type CardIntakeResult struct {
	Cards       int      `json:"cards"`
	Mods        int      `json:"mods"`
	Skipped     int      `json:"skipped"`
	Destination string   `json:"destination"`
	Warnings    []string `json:"warnings"`
}
type CardIntakeProgress struct {
	Phase   string `json:"phase"`
	Current int    `json:"current"`
	Total   int    `json:"total"`
}
type cardIntakeJob struct {
	CardIntakePreview
	ctx      context.Context
	cancel   context.CancelFunc
	busy     bool
	progress CardIntakeProgress
	archives cardArchives
	byID     map[string]int
}
type cardIntakeState struct {
	mu  sync.Mutex
	job *cardIntakeJob
}

func (s *cardIntakeState) report(j *cardIntakeJob, phase string, current, total int) {
	s.mu.Lock()
	j.progress = CardIntakeProgress{phase, current, total}
	s.mu.Unlock()
}
func (s *cardIntakeState) progress() CardIntakeProgress {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.job == nil {
		return CardIntakeProgress{}
	}
	return s.job.progress
}
func (s *cardIntakeState) close() {
	s.mu.Lock()
	j := s.job
	s.job = nil
	cleanup := j != nil && !j.busy
	if j != nil {
		j.cancel()
	}
	s.mu.Unlock()
	if cleanup {
		j.archives.close()
	}
}
func (s *cardIntakeState) finish(j *cardIntakeJob, keep bool) {
	s.mu.Lock()
	j.busy = false
	if s.job == j && keep && j.ctx.Err() == nil {
		s.mu.Unlock()
		return
	}
	if s.job == j {
		s.job = nil
	}
	s.mu.Unlock()
	j.cancel()
	j.archives.close()
}
func (a *App) CardIntakeProgress() CardIntakeProgress { return a.intake.progress() }
func (a *App) CancelCardIntake()                      { a.intake.close() }
func (a *App) ChooseCardIntakeFiles() ([]string, error) {
	return a.openMultipleFilesDialog(wr.OpenDialogOptions{Title: "选择卡片或压缩包", Filters: cardIntakeFilters()})
}
func cardIntakeFilters() []wr.FileFilter {
	return []wr.FileFilter{{DisplayName: "卡片、随卡 Mod 和压缩包", Pattern: "*.png;*.zipmod;*.zip;*.7z;*.rar"}}
}
func (a *App) ChooseCardIntakeFolder() (string, error) {
	return a.openDirectoryDialog(wr.OpenDialogOptions{Title: "选择文件夹"})
}
func (a *App) PreviewCardIntake(paths []string, password string) (CardIntakePreview, error) {
	return a.previewIntake(&a.intake, paths, password)
}
func (a *App) ApplyCardIntake(id string, ids []string, target, mode string, mods bool) (CardIntakeResult, error) {
	return a.applyIntake(&a.intake, id, ids, target, mode, mods)
}

func (a *App) previewIntake(s *cardIntakeState, paths []string, password string) (out CardIntakePreview, err error) {
	if len(paths) == 0 || len(paths) > 512 {
		return out, errors.New("请选择 1 到 512 个文件或文件夹")
	}
	s.mu.Lock()
	old := s.job
	if old != nil && old.busy {
		s.mu.Unlock()
		return out, errors.New("请等待当前收录任务结束")
	}
	ctx, cancel := context.WithCancel(context.Background())
	j := &cardIntakeJob{ctx: ctx, cancel: cancel, busy: true, byID: map[string]int{}}
	j.ID = shareID()
	s.job = j
	s.mu.Unlock()
	if old != nil {
		old.cancel()
		old.archives.close()
	}
	keep := false
	defer func() { s.finish(j, keep) }()
	seen := map[string]bool{}
	modIndex := map[string][]int{}
	warn := func(name string, problem error) {
		if len(j.Warnings) < 40 {
			j.Warnings = append(j.Warnings, filepath.Base(name)+" · "+problem.Error())
		}
	}
	for i, raw := range paths {
		if err = ctx.Err(); err != nil {
			return out, err
		}
		path := upgradeLongPath(filepath.Clean(raw))
		source, err := browserTransferInfo(path)
		if err != nil {
			warn(path, err)
			continue
		}
		packName := filepath.Base(path)
		s.report(j, "正在读取 "+packName, i+1, len(paths))
		unpack := !source.IsDir() && isCardArchive(path)
		if unpack {
			packName = strings.TrimSuffix(packName, filepath.Ext(packName))
			path, err = j.archives.unpack(ctx, a, path, password, false)
			if err != nil {
				warn(raw, err)
				continue
			}
		} else if !source.IsDir() {
			packName = filepath.Base(filepath.Dir(path))
		}
		packName = cleanModName(packName, "收录", 80)
		visit := func(file shareInputFile) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			ext := strings.ToLower(filepath.Ext(file.rel))
			if ext != ".png" && ext != ".zipmod" {
				j.Ignored++
				return nil
			}
			key := normalizedModKey(file.path())
			if seen[key] {
				return nil
			}
			if len(seen) >= 20000 {
				return errors.New("单次最多处理 20000 个候选文件，请分批收录")
			}
			seen[key] = true
			if len(seen)%30 == 0 {
				s.report(j, fmt.Sprintf("已识别 %d 张卡片 · %d 个 Mod", len(j.Cards), len(j.Mods)), i+1, len(paths))
			}
			origin := j.archives.origin(file.path())
			if ext == ".zipmod" {
				m, e := shareInspectMod(file)
				if e != nil {
					warn(file.rel, e)
					j.Ignored++
					return nil
				}
				for _, guid := range cardModKeys(m) {
					modIndex[guid] = append(modIndex[guid], len(j.Mods))
				}
				j.Mods = append(j.Mods, CardIntakeMod{GUID: m.GUID, Name: m.Name, Version: m.Version, Source: origin, input: file, manifest: m})
				return nil
			}
			meta, e := shareCardMeta(file)
			if e != nil || meta == nil || !shareIsCard(meta.Kind) {
				j.Ignored++
				return nil
			}
			c := CardIntakeCard{ID: shareID(), File: filepath.Base(file.rel), Kind: meta.Kind, Game: meta.Game, Source: origin, Package: packName, input: file, meta: meta}
			game := strings.ToUpper(c.Game)
			if game != "KK" && game != "KKS" {
				game = "未识别游戏"
			}
			c.Category = filepath.Join(game, shareCardCategory(c.Kind))
			if c.Kind == "character" {
				handle, e := file.open()
				if e != nil {
					warn(file.rel, e)
					return nil
				}
				c.Name, c.Gender = characterNameAndGender(io.NewSectionReader(handle, meta.PNGBytes, file.info.Size()-meta.PNGBytes))
				handle.Close()
				gender := map[string]string{"female": "女性", "male": "男性", "unknown": "性别未识别"}[c.Gender]
				c.Category = filepath.Join(c.Category, gender)
			}
			if c.Name == "" {
				c.Name = strings.TrimSuffix(c.File, filepath.Ext(c.File))
			}
			j.byID[c.ID] = len(j.Cards)
			j.Cards = append(j.Cards, c)
			return nil
		}
		if source.IsDir() || unpack {
			err = shareFiles(path, true, visit)
		} else {
			var file shareInputFile
			file, err = shareSingleFile(path)
			if err == nil {
				err = visit(file)
			}
		}
		if err != nil {
			if len(seen) >= 20000 || ctx.Err() != nil {
				return out, err
			}
			warn(raw, err)
		}
	}
	if len(j.Mods) > 0 {
		for i := range j.Cards {
			if ctx.Err() != nil {
				return out, ctx.Err()
			}
			c := &j.Cards[i]
			if i%10 == 0 {
				s.report(j, "正在匹配随卡 Mod", i+1, len(j.Cards))
			}
			deps, _, e := completionCardDependencies(ctx, c.input, c.meta)
			if e != nil {
				warn(c.File, e)
				continue
			}
			c.Required = len(deps)
			matched := map[int]bool{}
			for guid := range deps {
				// Prefer the version bundled with this card. Only fall back
				// to other inputs if its own package has no matching version.
				options := modIndex[strings.ToLower(guid)]
				compatible := func(index int) bool { return c.Game == "" || cardModCompatible(j.Mods[index].manifest, c.Game) }
				local := slices.ContainsFunc(options, func(index int) bool {
					return sameModPath(j.Mods[index].input.root, c.input.root) && compatible(index)
				})
				for _, index := range options {
					if matched[index] || !compatible(index) || local && !sameModPath(j.Mods[index].input.root, c.input.root) {
						continue
					}
					matched[index] = true
					c.Mods = append(c.Mods, index)
				}
			}
			slices.Sort(c.Mods)
		}
	}
	if ctx.Err() != nil {
		return out, ctx.Err()
	}
	keep = true
	return j.CardIntakePreview, nil
}

func (s *cardIntakeState) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	token, id, _ := strings.Cut(strings.TrimPrefix(r.URL.Path, "/card-intake/"), "/")
	s.mu.Lock()
	j := s.job
	if r.Method != "GET" || j == nil || j.busy || j.ID != token {
		s.mu.Unlock()
		http.NotFound(w, r)
		return
	}
	index, ok := j.byID[id]
	s.mu.Unlock()
	if !ok {
		http.NotFound(w, r)
		return
	}
	c := j.Cards[index]
	if c.meta.Width > 16384 || c.meta.Height > 16384 || int64(c.meta.Width)*int64(c.meta.Height) > 24<<20 {
		http.NotFound(w, r)
		return
	}
	file, err := c.input.open()
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer file.Close()
	var buf bytes.Buffer
	if encodeThumbnail(&buf, io.LimitReader(file, c.meta.PNGBytes)) != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(buf.Bytes())
}
