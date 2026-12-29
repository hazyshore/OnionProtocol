package desktop

import (
	"encoding/json"
	"errors"
	"slices"
	"strings"
)

type BrowserTagFilter struct {
	Gender   string   `json:"gender,omitempty"`
	Rating   string   `json:"rating,omitempty"`
	Base     string   `json:"base,omitempty"`
	Include  []string `json:"include"`
	Exclude  []string `json:"exclude"`
	Any      bool     `json:"any"`
	Untagged bool     `json:"untagged"`
}

func parseBrowserTagFilter(filter string) BrowserTagFilter {
	if tag, ok := strings.CutPrefix(filter, "tag:"); ok {
		return BrowserTagFilter{Include: []string{tag}}
	}
	if raw, ok := strings.CutPrefix(filter, "tags:"); ok {
		var q BrowserTagFilter
		if json.Unmarshal([]byte(raw), &q) == nil {
			return q
		}
	}
	return BrowserTagFilter{Base: filter}
}

func (q BrowserTagFilter) acceptsCard(c Card) bool {
	if q.Gender != "" && (c.Kind != "character" || c.gender != q.Gender) {
		return false
	}
	return q.Base == "" || q.Base == "all" || q.Base == c.Kind || q.Base == c.Game
}
func (q BrowserTagFilter) active() bool { return q.Untagged || len(q.Include)+len(q.Exclude) > 0 }
func (q BrowserTagFilter) matches(tags []string) bool {
	if q.Untagged && len(tags) > 0 {
		return false
	}
	for _, tag := range q.Exclude {
		if slices.Contains(tags, tag) {
			return false
		}
	}
	for _, tag := range q.Include {
		found := slices.Contains(tags, tag)
		if found == q.Any {
			return found
		}
	}
	return len(q.Include) == 0 || !q.Any
}

func (a *App) SaveCardBrowserTagFilter(rawName string, filter BrowserTagFilter, remove bool) error {
	name, err := browserTagName(rawName)
	if err != nil {
		return err
	}
	if !remove && !filter.active() {
		return errors.New("请先选择筛选条件")
	}
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	path := browserTagSettingsPath(l.store)
	raw, settings, err := browserTagMetadata(path)
	if err != nil {
		return err
	}
	if settings.Filters == nil {
		settings.Filters = map[string]BrowserTagFilter{}
	}
	if remove {
		delete(settings.Filters, name)
	} else {
		settings.Filters[name] = filter
	}
	raw["card_tag_filters"], err = json.Marshal(settings.Filters)
	if err != nil {
		return err
	}
	if err := replaceJSON(path, raw); err != nil {
		return err
	}
	l.state.Revision++
	return nil
}
