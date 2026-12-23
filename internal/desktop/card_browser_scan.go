package desktop

import (
	"context"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// The file list is immutable once published. A worker publishes the result
// for each slot exactly once, without rebuilding the sorted list under it.
type browserJob struct {
	name   string
	info   fs.FileInfo
	taken  bool
	result atomic.Pointer[cardMetadata]
}

type browserScan struct {
	mu               sync.Mutex
	jobs             []*browserJob
	cursor           int
	urgent           []*browserJob
	interactiveUntil time.Time
}

type browserDraft struct {
	root, view *catalog
}

var (
	waitingPNG    = &cardMetadata{Kind: "pending"}
	ordinaryPNG   = &cardMetadata{Kind: "ordinary"}
	unreadablePNG = &cardMetadata{Kind: "failed"}
)

func (q *browserScan) catalog(root string, folders []string) *catalog {
	files := make(map[string]indexedFile, len(q.jobs))
	byName := make(map[string]*browserJob, len(q.jobs))
	for _, job := range q.jobs {
		files[job.name] = indexedFile{Bytes: job.info.Size(), Modified: job.info.ModTime(), Card: waitingPNG}
		byName[job.name] = job
	}
	c := buildCatalogWithFolders(root, files, folders)
	c.files = nil
	c.queue = q
	for i := range c.byName {
		c.byName[i].job = byName[c.byName[i].File]
	}
	// Default to the first screen in the actual display order.
	for i := 0; i < min(pageSize, len(c.byName)); i++ {
		q.urgent = append(q.urgent, c.byName[i].job)
	}
	return c
}

func (l *library) publishDraft(id int, root string, c *catalog) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.scanID != id || !l.state.Running || l.state.Root != root || l.current != nil {
		return
	}
	l.draft = &browserDraft{root: c, view: c}
	if l.managed {
		l.draft.view = l.combineBrowserRootsLocked(c)
	}
	l.state.Revision++
}

func (card Card) resolved() Card {
	if card.job == nil {
		return card
	}
	meta := card.job.result.Load()
	if meta == nil {
		return card
	}
	if meta == ordinaryPNG || meta == unreadablePNG {
		card.Kind = meta.Kind
		return card
	}
	card.job = nil
	return card.withMetadata(meta)
}

// Only the latest viewport matters. Displaced jobs remain in the sequential
// pass, so repeated jumps cannot drop files or start duplicate readers.
func (q *browserScan) prioritize(jobs []*browserJob) {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.urgent = jobs
	q.interactiveUntil = time.Now().Add(160 * time.Millisecond)
}

func (q *browserScan) next(worker int) (*browserJob, bool) {
	q.mu.Lock()
	defer q.mu.Unlock()
	for len(q.urgent) > 0 {
		job := q.urgent[0]
		q.urgent = q.urgent[1:]
		if !job.taken {
			job.taken = true
			return job, false
		}
	}
	if worker >= 2 && q.cursor < len(q.jobs) && time.Now().Before(q.interactiveUntil) {
		return nil, true
	}
	for q.cursor < len(q.jobs) {
		job := q.jobs[q.cursor]
		q.cursor++
		if !job.taken {
			job.taken = true
			return job, false
		}
	}
	return nil, false
}

func scanBrowserDirectory(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus,
	publish func(), folder func(string), prepare func(*browserScan) map[string]v2BrowserEntry, workerCount ...int) (map[string]indexedFile, error) {
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	q := &browserScan{}
	err = fs.WalkDir(root.FS(), ".", func(name string, entry fs.DirEntry, walkErr error) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if walkErr != nil {
			if name != "." && os.IsNotExist(walkErr) {
				return nil
			}
			return walkErr
		}
		if entry.IsDir() {
			if name != "." && strings.EqualFold(entry.Name(), ".onion_resource_cache") {
				return fs.SkipDir
			}
			if name != "." && folder != nil {
				folder(name)
			}
			return nil
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || !strings.EqualFold(filepath.Ext(name), ".png") {
			return nil
		}
		info, err := entry.Info()
		if err != nil || !info.Mode().IsRegular() {
			progress.Scanned++
			progress.Skipped++
			return nil
		}
		q.jobs = append(q.jobs, &browserJob{name: name, info: info})
		return nil
	})
	if err != nil {
		return nil, err
	}
	var legacy map[string]v2BrowserEntry
	if prepare != nil {
		legacy = prepare(q)
	}
	workers := 1
	if len(workerCount) > 0 {
		workers = max(1, min(8, workerCount[0]))
	}
	files := make(map[string]indexedFile, len(q.jobs))
	var results sync.Mutex
	var group sync.WaitGroup
	lastPublish := time.Now()
	for worker := range workers {
		group.Add(1)
		go func() {
			defer group.Done()
			for ctx.Err() == nil {
				job, yield := q.next(worker)
				if yield {
					select {
					case <-ctx.Done():
						return
					case <-time.After(15 * time.Millisecond):
						continue
					}
				}
				if job == nil {
					return
				}
				info, name := job.info, job.name
				old, reused := previous[name]
				reused = reused && old.Bytes == info.Size() && old.Modified.Equal(info.ModTime())
				meta, err := readBrowserMetadata(root, name, info, old.Card, reused, legacy[name])
				results.Lock()
				progress.Scanned++
				if err != nil {
					progress.Skipped++
					job.result.Store(unreadablePNG)
				} else {
					files[name] = indexedFile{Bytes: info.Size(), Modified: info.ModTime(), Card: meta}
					if reused {
						progress.Reused++
					}
					if meta != nil {
						progress.Found++
						if progress.Recognized != nil {
							progress.Recognized[meta.Kind]++
							if meta.Game != "" {
								progress.Recognized[meta.Game]++
							}
						}
						job.result.Store(meta)
					} else {
						job.result.Store(ordinaryPNG)
					}
				}
				if time.Since(lastPublish) >= 180*time.Millisecond {
					publish()
					lastPublish = time.Now()
				}
				results.Unlock()
			}
		}()
	}
	group.Wait()
	return files, ctx.Err()
}
