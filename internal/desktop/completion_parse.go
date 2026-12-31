package desktop

import (
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"sync"

	"golang.org/x/sync/semaphore"
)

type parsedCompletionCard struct {
	completionCacheRecord
	game    string
	warning string
	fresh   bool
}

type completionParser struct {
	app                     *App
	db                      *sql.DB
	regular, scenes, memory *semaphore.Weighted
	budget                  int64
	kkFallback              bool
}

func (p *completionParser) parse(ctx context.Context, file shareInputFile, card CompletionCard) parsedCompletionCard {
	invalid := parsedCompletionCard{warning: card.Name + " · 无法识别卡片"}
	root, err := os.OpenRoot(file.root)
	if err != nil {
		return invalid
	}
	defer root.Close()
	f, err := root.Open(file.rel)
	if err != nil {
		return invalid
	}
	defer f.Close()
	// A scene has no game hint in its header. For an already identified scene,
	// a valid cache entry lets us avoid seeking through every PNG chunk again
	// on an external drive. Never trust the queue hint alone on a cache miss.
	meta := &cardMetadata{Kind: card.Kind}
	var record completionCacheRecord
	var cached bool
	if card.Kind == "scene" {
		record, cached = readCompletionCache(ctx, p.db, file, meta)
	}
	if !cached {
		meta, err = inspectOpenCard(f, file.info.Size(), cardProbeBytes)
		if err != nil || meta == nil {
			return invalid
		}
		if record.kind != meta.Kind {
			record, cached = readCompletionCache(ctx, p.db, file, meta)
		}
	}
	game := p.app.completionGame(meta, file.path(), card.Game)
	if game == "kk" && p.kkFallback {
		game = "kks"
	}
	if !cached {
		limit := p.regular
		if meta.Kind == "scene" {
			limit = p.scenes
		}
		if err := limit.Acquire(ctx, 1); err != nil {
			return parsedCompletionCard{}
		}
		defer limit.Release(1)
		// Match the repository scanner's memory estimate. The payload is
		// streamed in chunks, and individual decoded blocks have a size cap.
		weight := min(p.budget, modSceneMemory(min(file.info.Size()-meta.PNGBytes, cardMPMaxBlob)))
		if err := p.memory.Acquire(ctx, weight); err != nil {
			return parsedCompletionCard{}
		}
		defer p.memory.Release(weight)
		record.requirements, record.shaders, err = completionOpenDependencies(ctx, f, file.info.Size(), meta)
		if err != nil {
			return parsedCompletionCard{warning: file.rel + " · " + err.Error()}
		}
	}
	if !cached || card.Kind == "scene" {
		if stat, err := f.Stat(); err != nil || stat.Size() != file.info.Size() || !stat.ModTime().Equal(file.info.ModTime()) {
			return parsedCompletionCard{warning: file.rel + " · 解析期间卡片已改变，请重新检查"}
		}
	}
	return parsedCompletionCard{completionCacheRecord: record, game: game, fresh: !cached}
}

// Deduplicate before dispatch and collect by original queue position. Worker
// scheduling must not change row IDs, warning order or which game hint wins.
func (a *App) parseCompletionCards(ctx context.Context, db *sql.DB, cards []CompletionCard) ([]parsedCompletionCard, error) {
	rules := a.repository.ruleSettings("unused")
	_, available := modSystemMemory()
	budget := max(256<<20, min(1<<30, available/4))
	parser := completionParser{
		app: a, db: db,
		regular: semaphore.NewWeighted(int64(rules.Workers)),
		scenes:  semaphore.NewWeighted(int64(rules.SceneWorkers)),
		memory:  semaphore.NewWeighted(budget), budget: budget,
		kkFallback: a.repository.configuredPath("kk_mods") == "" && a.repository.configuredPath("kks_mods") != "",
	}
	type task struct {
		index int
		file  shareInputFile
	}
	results := make([]parsedCompletionCard, len(cards))
	workers := min(len(cards), max(rules.Workers, rules.SceneWorkers))
	jobs := make(chan task, workers)
	var wg sync.WaitGroup
	var progress sync.Mutex
	done := 0
	advance := func(name string) {
		progress.Lock()
		defer progress.Unlock()
		done++
		if done%8 == 0 || done == len(cards) {
			a.repository.report("正在检查卡片依赖", done, len(cards), name)
		}
	}
	a.repository.report("正在检查卡片依赖", 0, len(cards), "")
	for range workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for job := range jobs {
				if ctx.Err() != nil {
					return
				}
				results[job.index] = parser.parse(ctx, job.file, cards[job.index])
				advance(job.file.rel)
			}
		}()
	}
	seen := make(map[string]bool, len(cards))
dispatch:
	for i, card := range cards {
		if ctx.Err() != nil {
			break
		}
		file, err := shareSingleFile(card.Path)
		if err != nil {
			results[i].warning = filepath.Base(card.Path) + " · " + err.Error()
			advance(card.Name)
			continue
		}
		key := normalizedModKey(file.path())
		if seen[key] {
			advance(file.rel)
			continue
		}
		seen[key] = true
		select {
		case jobs <- task{i, file}:
		case <-ctx.Done():
			break dispatch
		}
	}
	close(jobs)
	wg.Wait()
	if ctx.Err() != nil {
		return nil, modErr("检查卡片", ctx.Err())
	}
	return results, nil
}
