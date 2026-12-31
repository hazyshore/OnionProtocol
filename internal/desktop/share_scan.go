package desktop

import (
	"context"
	"io"
	"os"
	"path/filepath"
	"sync"
	"time"

	"golang.org/x/sync/semaphore"
)

// Cache only card data, never destinations, grouping decisions or Mod matches.
// The enclosing share job lock serializes scans. Workers share the scan mutex.
type organizationCard struct {
	size                   int64
	modified               time.Time
	meta                   *cardMetadata
	cardType, name, gender string
	scene                  *shareSceneClass
	guids                  []string
	dependencyErr          error
}

type organizationScan struct {
	ctx                     context.Context
	state                   *shareState
	root                    *os.Root
	options                 ShareOrganizeOptions
	workers                 int
	regular, scenes, memory *semaphore.Weighted
	budget                  int64
	mu                      sync.Mutex
}

func (a *App) organizationScan(ctx context.Context, options ShareOrganizeOptions) (*organizationScan, error) {
	root, err := os.OpenRoot(options.Source)
	if err != nil {
		return nil, err
	}
	rules := normalizeModScanRules(ModRules{})
	if a.repository != nil {
		rules = a.repository.ruleSettings("unused")
	}
	_, available := modSystemMemory()
	budget := max(256<<20, min(1<<30, available/4))
	if a.share.cards == nil {
		a.share.cards = make(map[string]organizationCard)
	}
	return &organizationScan{ctx: ctx, state: &a.share, root: root, options: options,
		workers: max(rules.Workers, rules.SceneWorkers), regular: semaphore.NewWeighted(int64(rules.Workers)),
		scenes: semaphore.NewWeighted(int64(rules.SceneWorkers)), memory: semaphore.NewWeighted(budget), budget: budget}, nil
}

// Limit both outstanding results and live decoders. Commit in traversal order
// so worker timing never changes collision suffixes, warnings or move order.
func scanOrganizationFiles[T any](s *organizationScan, files []shareInputFile, parse func(shareInputFile) T, commit func(shareInputFile, T)) error {
	n := min(s.workers, len(files))
	if n == 0 {
		return s.ctx.Err()
	}
	type task struct {
		file   shareInputFile
		result chan T
	}
	jobs := make(chan task, n*2)
	var wg sync.WaitGroup
	var progress sync.Mutex
	done := 0
	s.state.report("正在识别整理文件", 0, len(files), "")
	for range n {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for job := range jobs {
				if s.ctx.Err() != nil {
					return
				}
				value := parse(job.file)
				progress.Lock()
				done++
				if done%8 == 0 || done == len(files) {
					s.state.report("正在识别整理文件", done, len(files), filepath.Base(job.file.rel))
				}
				progress.Unlock()
				job.result <- value
			}
		}()
	}
	defer func() { close(jobs); wg.Wait() }()
	slots := make([]chan T, min(len(files), cap(jobs)))
	for i := range slots {
		slots[i] = make(chan T, 1)
		jobs <- task{files[i], slots[i]}
	}
	for i, file := range files {
		out := slots[i%len(slots)]
		select {
		case <-s.ctx.Done():
			return s.ctx.Err()
		case value := <-out:
			if s.ctx.Err() != nil {
				return s.ctx.Err()
			}
			if next := i + len(slots); next < len(files) {
				jobs <- task{files[next], out}
			}
			commit(file, value)
		}
	}
	return s.ctx.Err()
}

func (s *organizationScan) readCard(file shareInputFile) organizationCard {
	o := s.options
	key := file.path()
	s.mu.Lock()
	card := s.state.cards[key]
	s.mu.Unlock()
	if card.size != file.info.Size() || !card.modified.Equal(file.info.ModTime()) {
		card = organizationCard{size: file.info.Size(), modified: file.info.ModTime()}
	}
	needScene := o.Mode == "cleanup" && o.SplitScene || o.Mode == "repository" && !o.SkipScene && o.Package.Layout == "centralized"
	needMods := o.Mode == "repository" && (o.Package.Installed || o.Package.Repository)
	if card.meta != nil {
		skip := card.meta.Kind == "scene" && o.Mode == "repository" && o.SkipScene
		sceneReady := !needScene || card.meta.Kind != "scene" || card.scene != nil
		if skip || sceneReady && (!needMods || card.guids != nil) {
			return card
		}
	}
	f, err := s.root.Open(file.rel)
	if err != nil {
		return organizationCard{}
	}
	defer f.Close()
	fresh := card.meta == nil
	if fresh {
		card.meta, err = inspectOpenCard(f, card.size, cardProbeBytes)
		if err != nil || card.meta == nil {
			return organizationCard{}
		}
	}
	kind := card.meta.Kind
	if kind == "scene" && o.Mode == "repository" && o.SkipScene {
		return card
	}
	limit := s.regular
	if kind == "scene" {
		limit = s.scenes
	}
	if limit.Acquire(s.ctx, 1) != nil {
		return organizationCard{}
	}
	defer limit.Release(1)
	payload := io.NewSectionReader(f, card.meta.PNGBytes, card.size-card.meta.PNGBytes)
	weight := min(s.budget, modSceneMemory(min(payload.Size(), cardMPMaxBlob)))
	if s.memory.Acquire(s.ctx, weight) != nil {
		return organizationCard{}
	}
	defer s.memory.Release(weight)
	if fresh {
		card.cardType = cleanupCardType(card.meta, payload)
		if kind == "character" {
			card.name, card.gender = characterNameAndGender(payload)
		}
	}
	if needScene && kind == "scene" && card.scene == nil {
		scene := classifyShareScenePayload(s.ctx, payload)
		card.scene = &scene
	}
	if needMods && card.guids == nil {
		guids, err := organizationGUIDs(s.ctx, payload, kind)
		card.dependencyErr = err
		if err == nil {
			card.guids = shareKeys(guids)
		}
	}
	if s.ctx.Err() != nil {
		return organizationCard{}
	}
	stat, err := f.Stat()
	if err != nil || stat.Size() != card.size || !stat.ModTime().Equal(card.modified) {
		return organizationCard{}
	}
	if card.dependencyErr == nil && (card.scene == nil || card.scene.error == "") {
		s.remember(key, card)
	}
	return card
}

// Keep a bounded in-memory cache. Do not retain raw blocks or open files.
func (c organizationCard) cost() int {
	if c.meta == nil {
		return 0
	}
	size := 512 + len(c.name)
	for _, guid := range c.guids {
		size += len(guid) + 16
	}
	return size
}

func (s *organizationScan) remember(key string, card organizationCard) {
	const budget = 96 << 20
	cost := card.cost() + len(key)
	if cost > budget/4 {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if old, ok := s.state.cards[key]; ok {
		s.state.cardBytes -= old.cost() + len(key)
		delete(s.state.cards, key)
	}
	if s.state.cardBytes+cost > budget {
		for k, old := range s.state.cards {
			if s.state.cardBytes+cost <= budget {
				break
			}
			delete(s.state.cards, k)
			s.state.cardBytes -= old.cost() + len(k)
		}
	}
	s.state.cards[key] = card
	s.state.cardBytes += cost
}

func organizationGUIDs(ctx context.Context, payload *io.SectionReader, kind string) (map[string]bool, error) {
	if kind != "character" {
		return archiveCardGUIDs(ctx, payload, kind)
	}
	// Keep the repository's broader structured GUID matching for regular blocks.
	// Oversized blocks require the streaming resolver reader used by completion.
	data, _, err := readModCharacterBlockWith(payload, 0, false, "KKEx", func(block *io.SectionReader) (any, error) {
		if block.Size() > cardMPMaxBlob {
			return completionReadKKEx(block)
		}
		raw, err := readModCardRange(block, 0, block.Size())
		if err != nil {
			return nil, err
		}
		return mpDecodeBorrowed(raw)
	})
	if err != nil {
		return nil, err
	}
	guids := map[string]bool{}
	if collectModStructured(data, "kkex", guids, 0) {
		return guids, nil
	}
	return guids, scanModIDRecords(ctx, payload, guids)
}
