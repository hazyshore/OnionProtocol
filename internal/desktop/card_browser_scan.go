package desktop

import (
	"context"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// The file list is immutable once published. The first batch may already
// have a verified result when the full priority queue becomes visible.
type browserJob struct {
	name   string
	info   fs.FileInfo
	taken  bool
	result atomic.Pointer[cardMetadata]
}

type browserScan struct {
	previewOnly      bool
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
		meta := waitingPNG
		if q.previewOnly {
			meta = job.result.Load()
			if meta == nil {
				continue
			}
		}
		files[job.name] = indexedFile{Bytes: job.info.Size(), Modified: job.info.ModTime(), Card: meta}
		byName[job.name] = job
	}
	c := buildCatalogWithFolders(root, files, folders)
	c.files = nil
	c.queue = q
	if q.previewOnly {
		return c
	}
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

const browserFirstBatch = 24

// Read directories in bounded chunks. WalkDir sorts all entries before its
// first callback, which delays even a 24-card preview in a large flat folder.
func discoverBrowserFiles(ctx context.Context, root *os.Root, progress *ScanStatus, folder func(string), add func(*browserJob)) error {
	dirs := []string{"."}
	for len(dirs) > 0 {
		dir := dirs[0]
		dirs = dirs[1:]
		if err := ctx.Err(); err != nil {
			return err
		}
		f, err := root.Open(dir)
		if err != nil {
			if dir != "." && os.IsNotExist(err) {
				continue
			}
			return err
		}
		for {
			entries, readErr := f.ReadDir(256)
			if err := ctx.Err(); err != nil {
				f.Close()
				return err
			}
			for _, entry := range entries {
				if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
					continue
				}
				name := entry.Name()
				if dir != "." {
					name = dir + "/" + name
				}
				if entry.IsDir() {
					if strings.EqualFold(entry.Name(), ".onion_resource_cache") {
						continue
					}
					dirs = append(dirs, name)
					if folder != nil {
						folder(name)
					}
					continue
				}
				if !strings.EqualFold(filepath.Ext(name), ".png") {
					continue
				}
				info, err := entry.Info()
				if err != nil || !info.Mode().IsRegular() {
					progress.Scanned++
					progress.Skipped++
					continue
				}
				add(&browserJob{name: name, info: info})
			}
			if readErr != nil {
				f.Close()
				if readErr != io.EOF {
					return readErr
				}
				break
			}
		}
	}
	return nil
}

// Probe a fixed prefix concurrently with discovery. These jobs are shared
// with the final queue; only regular, verified cards can be opened.
func previewBrowserBatch(ctx context.Context, root *os.Root, jobs []*browserJob, workers int, show func(*browserScan)) {
	var wg sync.WaitGroup
	n := min(workers, 3)
	for worker := range n {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := worker; i < len(jobs) && ctx.Err() == nil; i += n {
				job := jobs[i]
				meta, err := readBrowserMetadata(root, job.name, job.info, nil, false, v2BrowserEntry{})
				if err == nil && meta != nil {
					job.result.Store(meta)
				}
			}
		}()
	}
	wg.Wait()
	if ctx.Err() == nil {
		show(&browserScan{jobs: jobs, previewOnly: true})
	}
}

func scanBrowserDirectory(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus,
	publish func(), folder func(string), prepare func(*browserScan) map[string]v2BrowserEntry, workerCount ...int) (map[string]indexedFile, error) {
	return scanBrowserWithPreview(ctx, path, previous, progress, publish, folder, prepare, nil, workerCount...)
}

func scanBrowserWithPreview(ctx context.Context, path string, previous map[string]indexedFile, progress *ScanStatus,
	publish func(), folder func(string), prepare func(*browserScan) map[string]v2BrowserEntry, preview func(*browserScan), workerCount ...int) (map[string]indexedFile, error) {
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	q := &browserScan{}
	workers := 1
	if len(workerCount) > 0 {
		workers = max(1, min(8, workerCount[0]))
	}
	var previewWG sync.WaitGroup
	err = discoverBrowserFiles(ctx, root, progress, folder, func(job *browserJob) {
		q.jobs = append(q.jobs, job)
		if preview != nil && previous == nil && len(q.jobs) == browserFirstBatch {
			previewWG.Add(1)
			go func(batch []*browserJob) {
				defer previewWG.Done()
				previewBrowserBatch(ctx, root, batch, workers, preview)
			}(q.jobs[:browserFirstBatch:browserFirstBatch])
		}
	})
	previewWG.Wait()
	if err != nil {
		return nil, err
	}
	var legacy map[string]v2BrowserEntry
	if prepare != nil {
		legacy = prepare(q)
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
				meta := job.result.Load()
				var err error
				if meta != nil && !legacy[name].matches(info) {
					// The directory walk may have taken minutes on slow drives.
					// Recheck the preview before committing it to the index.
					current, statErr := root.Stat(name)
					if statErr != nil || !current.Mode().IsRegular() || current.Size() != info.Size() || !current.ModTime().Equal(info.ModTime()) {
						err = fs.ErrInvalid
					}
				} else {
					meta, err = readBrowserMetadata(root, name, info, old.Card, reused, legacy[name])
				}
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
