package desktop

import (
	"context"
	"errors"
	"os"
	"slices"
	"strings"
	"time"
)

type CardNetworkNode struct {
	ID    string   `json:"id"`
	Title string   `json:"title,omitempty"`
	Mods  []string `json:"mods"` // nil if the card changed or could not be read
}

// Re-centering the graph must not cancel the original preview or bind an
// import plan to a card the user has not opened.
func (a *App) CardBrowserNetworkMods(id string) ([]CardFocusDependency, error) {
	l := a.library
	l.mu.Lock()
	c := l.browserListingLocked()
	card, ok := c.cardByID(id)
	if !ok {
		l.mu.Unlock()
		return nil, errors.New("卡片已变化，请重新选择")
	}
	meta := l.browserCardMetaLocked(c, &card)
	l.mu.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	info, err := a.readBrowserFocus(ctx, card, meta)
	return info.Mods, err
}

// Read a short prefix per call so the viewer can pause, close or change
// direction between batches. Never replace the preview's import session.
func (a *App) CardBrowserNetwork(ids []string) ([]CardNetworkNode, error) {
	if len(ids) == 0 || len(ids) > 32 {
		return nil, errors.New("每批可读取 1 至 32 张卡片")
	}
	r := a.repository
	r.mu.Lock()
	database := r.database
	r.mu.Unlock()
	_, statErr := os.Stat(database)
	start := time.Now()
	nodes := make([]CardNetworkNode, 0, len(ids))
	l := a.library
	for i, id := range ids {
		if i > 0 && time.Since(start) >= 300*time.Millisecond {
			break
		}
		nodes = append(nodes, CardNetworkNode{ID: id})
		l.mu.Lock()
		c := l.browserListingLocked()
		card, ok := c.cardByID(id)
		var meta *cardMetadata
		if ok {
			meta = l.browserCardMetaLocked(c, &card)
		}
		l.mu.Unlock()
		if !ok {
			continue
		}
		file, err := browserCardSource(card)
		if err != nil {
			continue
		}
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		record, err := a.browserRequirements(ctx, file, meta, statErr == nil)
		cancel()
		if err != nil {
			continue
		}
		keys := make([]string, 0, len(record.requirements))
		for guid := range record.requirements {
			if key := strings.ToLower(strings.TrimSpace(guid)); key != "" {
				keys = append(keys, key)
			}
		}
		slices.Sort(keys)
		nodes[i].Mods = slices.Compact(keys)
		nodes[i].Title = meta.Title
	}
	return nodes, nil
}
