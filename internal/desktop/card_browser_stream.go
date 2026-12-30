package desktop

import (
	"path"
	"path/filepath"
	"time"
)

// Only the displayed columns cross the bridge. Paths refer to the folder
// table already sent to the sidebar. Full card objects stay on the Go side.
type BrowserStrip struct {
	IDs      []string            `json:"ids"`
	Names    []string            `json:"names"`
	Dirs     []int               `json:"dirs"`
	Kinds    []string            `json:"kinds"`
	Games    []string            `json:"games"`
	Sizes    []int64             `json:"sizes"`
	Modified []int64             `json:"modified"`
	Tags     map[string][]string `json:"tags,omitempty"`
	Ratings  map[string]int      `json:"ratings,omitempty"`
}

func (a *App) CardBrowserList(query, filter, sortBy, folder string, recursive bool) BrowsePage {
	return a.library.browseWindow(query, filter, sortBy, 1, filepath.ToSlash(folder), recursive, true)
}

func (c *catalog) strip(result *browserMatches) *BrowserStrip {
	type directory struct{ root, path string }
	dirs := make(map[directory]int, len(c.folders))
	for i, f := range c.folders {
		dirs[directory{f.Root, f.Path}] = i
	}
	n := len(result.indices)
	s := &BrowserStrip{
		IDs: make([]string, n), Names: make([]string, n), Dirs: make([]int, n),
		Kinds: make([]string, n), Games: make([]string, n), Sizes: make([]int64, n), Modified: make([]int64, n),
		Tags:    map[string][]string{},
		Ratings: map[string]int{},
	}
	for i, index := range result.indices {
		card := c.byName[index]
		dir := path.Dir(card.File)
		j, ok := dirs[directory{card.Root, dir}]
		if !ok {
			j = dirs[directory{"", dir}]
		}
		s.Dirs[i] = j
		s.IDs[i], s.Names[i] = card.ID, path.Base(card.File)
		s.Kinds[i], s.Games[i] = card.Kind, card.Game
		s.Sizes[i], s.Modified[i] = card.Bytes, card.Modified.UnixMilli()
		if len(result.tags)+len(result.ratings) > 0 {
			key := cardBrowserPathKey(cardBrowserFullPath(card))
			if rating := result.ratings[key]; rating > 0 {
				s.Ratings[card.ID] = rating
			}
			if tags := result.tags[key]; len(tags) > 0 {
				s.Tags[card.ID] = tags
			}
		}
	}
	return s
}

// Resolve just the visible slots, in priority order. A slow drive must not
// hold the bridge indefinitely. The client retries only still-visible slots.
func (a *App) ResolveBrowserCards(revision int, ids []string) []Card {
	l := a.library
	l.mu.Lock()
	c := l.browserListingLocked()
	current := l.state.Revision
	l.mu.Unlock()
	// An open rating preview may still contain pending IDs after the scan
	// has published its final catalog. Resolve those IDs against that catalog.
	if current != revision || c == nil || len(ids) > 256 {
		return nil
	}
	cards := make([]Card, 0, len(ids))
	jobs := make([]*browserJob, 0, len(ids))
	for _, id := range ids {
		i, ok := c.byID[id]
		if !ok {
			continue
		}
		card := c.byName[i]
		cards = append(cards, card)
		if card.job != nil && card.job.result.Load() == nil {
			jobs = append(jobs, card.job)
		}
	}
	if c.queue != nil && len(jobs) > 0 {
		c.queue.prioritize(jobs)
		deadline := time.Now().Add(70 * time.Millisecond)
		for _, job := range jobs {
			for job.result.Load() == nil && time.Now().Before(deadline) {
				time.Sleep(3 * time.Millisecond)
			}
		}
	}
	for i := range cards {
		cards[i] = cards[i].resolved()
	}
	return cards
}
