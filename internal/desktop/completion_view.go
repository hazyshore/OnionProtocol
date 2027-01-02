package desktop

import (
	"errors"
	"slices"
	"strings"

	"golang.org/x/text/collate"
	"golang.org/x/text/language"
)

// A large report stays in Go. The table holds only the visible page, and
// selection is keyed by stable row positions, independent of filters and sort.
const completionViewSize = 50

type CompletionViewQuery struct {
	Card   string `json:"card"`
	Filter string `json:"filter"`
	Search string `json:"search"`
	Group  bool   `json:"group"`
	Sort   string `json:"sort"`
	Desc   bool   `json:"desc"`
}
type CompletionViewChange struct {
	First   string `json:"first"`
	Last    string `json:"last"`
	Checked bool   `json:"checked"`
}
type CompletionViewItem struct {
	Row     CompletionRow `json:"row"`
	Members int           `json:"members"`
	Checked int           `json:"checked"`
	Cards   int           `json:"cards"`
	Sample  []string      `json:"sample,omitempty"`
	Thumbs  []string      `json:"thumbs,omitempty"`
}
type CompletionViewPage struct {
	Exportable bool                 `json:"exportable"`
	Items      []CompletionViewItem `json:"items"`
	Page       int                  `json:"page"`
	Groups     int                  `json:"groups"`
	Matches    int                  `json:"matches"`
	Counts     map[string]int       `json:"counts"`
	Scope      map[string]int       `json:"scope"`
	Selected   int                  `json:"selected"`
}
type completionView struct {
	exportable bool
	revision   int
	query      CompletionViewQuery
	order      []int
	members    map[int][]int
	counts     map[string]int
	matches    int
	// Only the last opened group needs a paging index. Rebuilding the view
	// for a different filter, grouping or report revision invalidates it.
	cardRowID string
	cardRows  []int
}
type completionGroupKey struct {
	game, dependency, category, slot, localSlot, property string
	source, local, cloud, path, copyDir, downloadDir      string
	diagnostic, candidates                                string
	pending                                               bool
}

func (r *CompletionRow) groupKey() completionGroupKey {
	var ids strings.Builder
	for _, c := range r.Candidates {
		ids.WriteString(c.ID)
		ids.WriteByte(0)
	}
	return completionGroupKey{
		r.Game, r.dependency(), r.Category, r.Slot, r.LocalSlot, r.Property,
		r.Source, r.Local, r.Cloud, r.ModPath, r.CopyDirectory, r.DownloadDirectory,
		r.Diagnostic, ids.String(), r.CloudPending,
	}
}
func (r *CompletionRow) missing() bool {
	switch r.Local {
	case "installed", "shader_installed", "shader_builtin", "downloaded":
		return false
	}
	return true
}
func (r *CompletionRow) passes(key string) bool {
	switch key {
	case "all":
		return true
	case "missing":
		return r.missing()
	case "installed":
		return !r.missing()
	case "available":
		return r.copyable()
	case "not_found":
		return r.Local == "not_found"
	case "review":
		return r.Cloud == "multiple" || r.Local == "guid_only" || r.Local == "version_mismatch"
	case "cloud_available":
		return r.Cloud == "available" || r.Cloud == "shader_available" || r.Cloud == "multiple"
	case "cloud_checked":
		return !r.CloudPending && r.Cloud != "unchecked"
	case "cloud_pending":
		return r.CloudPending && r.cloudCheckable()
	}
	return false
}
func (r *CompletionRow) countInto(counts map[string]int) {
	counts["all"]++
	if r.missing() {
		counts["missing"]++
	}
	if r.copyable() {
		counts["available"]++
	}
	if r.passes("cloud_available") {
		counts["cloud_available"]++
	}
	if r.cloudCheckable() {
		counts["query"]++
		if r.CloudPending {
			counts["retry"]++
		}
		if r.Cloud == "unchecked" {
			counts["unchecked"]++
		}
		if len(r.Candidates) > 0 {
			counts["download"]++
		}
		if r.GUID != "" {
			counts["export"]++
		}
	}
}
func (r *CompletionRow) contains(query string) bool {
	if query == "" {
		return true
	}
	for _, s := range []string{r.Name, r.GUID, r.ResolvedGUID, r.Shader, r.Card, r.CardPath} {
		if strings.Contains(strings.ToLower(s), query) {
			return true
		}
	}
	return false
}
func (r *CompletionRow) sortValue(key string) string {
	switch key {
	case "identifier":
		return r.dependency()
	case "card":
		return r.Card
	case "local":
		return r.Local
	case "cloud":
		return r.Cloud
	}
	if r.Name != "" {
		return r.Name
	}
	return r.dependency()
}

func (v *completionView) group(i int) []int {
	if members := v.members[i]; members != nil {
		return members
	}
	return []int{i}
}
func buildCompletionView(report *CompletionReport, q CompletionViewQuery) *completionView {
	v := &completionView{revision: report.Revision, query: q, counts: map[string]int{}, members: map[int][]int{}}
	groups := map[completionGroupKey]int{}
	query := strings.ToLower(strings.TrimSpace(q.Search))
	for i := range report.Rows {
		row := &report.Rows[i]
		if row.GUID != "" && row.cloudCheckable() {
			v.exportable = true
		}
		if q.Card != "" && !strings.EqualFold(row.CardPath, q.Card) {
			continue
		}
		row.countInto(v.counts)
		if !row.passes(q.Filter) || !row.contains(query) {
			continue
		}
		v.matches++
		if q.Group {
			key := row.groupKey()
			if first, found := groups[key]; found {
				v.members[first] = append(v.group(first), i)
				continue
			}
			groups[key] = i
		}
		v.order = append(v.order, i)
	}
	if q.Sort != "" {
		compare := collate.New(language.SimplifiedChinese, collate.Numeric)
		slices.SortStableFunc(v.order, func(i, j int) int {
			if q.Desc {
				i, j = j, i
			}
			if q.Group && q.Sort == "card" {
				return len(v.group(i)) - len(v.group(j))
			}
			return compare.CompareString(report.Rows[i].sortValue(q.Sort), report.Rows[j].sortValue(q.Sort))
		})
	}
	return v
}

func (a *App) completionRevision(id string, revision int) (*CompletionReport, error) {
	report, err := a.completionCurrentReport(id)
	if err != nil {
		return nil, err
	}
	if revision != report.Revision {
		return nil, errors.New("检查结果已变化，请重新检查卡片")
	}
	return report, nil
}

type CompletionOverview struct {
	Counts map[string]int `json:"counts"`
	Next   int            `json:"next"`
}

// Bound the number of paths per callback. A card's rows are contiguous, so
// finish the card at the batch boundary before returning the next offset.
func (a *App) CompletionReportOverview(id string, revision, offset int) (CompletionOverview, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	out := CompletionOverview{Counts: map[string]int{}}
	report, err := a.completionRevision(id, revision)
	if err != nil {
		return out, err
	}
	if offset < 0 || offset > len(report.Rows) {
		return out, errors.New("卡片统计位置无效")
	}
	for i := offset; i < len(report.Rows); i++ {
		row := &report.Rows[i]
		n, seen := out.Counts[row.CardPath]
		if !seen && len(out.Counts) >= completionBatchSize {
			out.Next = i
			break
		}
		if row.missing() {
			n++
		}
		out.Counts[row.CardPath] = n
	}
	return out, nil
}

func (a *App) CompletionReportView(id string, revision int, q CompletionViewQuery, page int, selected bool, change CompletionViewChange) (CompletionViewPage, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	var out CompletionViewPage
	report, err := a.completionRevision(id, revision)
	if err != nil {
		return out, err
	}
	v := a.completion.view
	if v == nil || v.revision != revision || v.query != q {
		v = buildCompletionView(report, q)
		a.completion.view = v
	}
	if a.completion.selection == nil {
		a.completion.selection = map[int]bool{}
	}
	selection := a.completion.selection
	if selected && change.Last != "" {
		start, end := -1, -1
		for pos, i := range v.order {
			if report.Rows[i].ID == change.First {
				start = pos
			}
			if report.Rows[i].ID == change.Last {
				end = pos
			}
		}
		if end < 0 {
			return out, errors.New("勾选的记录已变化，请重新选择")
		}
		if start < 0 {
			start = end
		}
		for _, i := range v.order[min(start, end) : max(start, end)+1] {
			for _, index := range v.group(i) {
				if change.Checked {
					selection[index] = true
				} else {
					delete(selection, index)
				}
			}
		}
	}
	out.Exportable = v.exportable
	out.Matches, out.Groups, out.Counts = v.matches, len(v.order), v.counts
	out.Page = max(0, min(page, (out.Groups-1)/completionViewSize))
	out.Selected = len(selection)
	out.Scope = v.counts
	if selected {
		out.Scope = map[string]int{}
		for i := range selection {
			report.Rows[i].countInto(out.Scope)
		}
	}
	out.Items = []CompletionViewItem{}
	start := out.Page * completionViewSize
	for _, i := range v.order[start:min(start+completionViewSize, out.Groups)] {
		members := v.group(i)
		item := CompletionViewItem{Row: report.Rows[i], Members: len(members)}
		// Report rows for the same card are contiguous, including after filtering.
		var last string
		for _, idx := range members {
			if selection[idx] {
				item.Checked++
			}
			r := &report.Rows[idx]
			if item.Cards == 0 || r.CardPath != last {
				item.Cards++
				last = r.CardPath
				if len(item.Sample) < 5 {
					item.Sample = append(item.Sample, r.Card)
				}
				if len(item.Thumbs) < 3 && r.CardPath != "" && !slices.Contains(item.Thumbs, r.CardPath) {
					item.Thumbs = append(item.Thumbs, r.CardPath)
				}
			}
		}
		out.Items = append(out.Items, item)
	}
	return out, nil
}

type CompletionCardRef struct {
	Path string `json:"path"`
	Name string `json:"name"`
	Game string `json:"game"`
}
type CompletionCardsPage struct {
	Cards []CompletionCardRef `json:"cards"`
	Total int                 `json:"total"`
	Next  int                 `json:"next"`
}

const completionCardPageSize = 60

// CompletionRowCards lists the cards behind one visible result row. In the
// grouped view that is every card in the group; in the per-card view it is the
// row's own card. The table shows the first thumbnails and the card window
// pages through the rest.
func (a *App) CompletionRowCards(id string, revision int, rowID string, offset int) (CompletionCardsPage, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	out := CompletionCardsPage{Cards: []CompletionCardRef{}}
	report, err := a.completionRevision(id, revision)
	if err != nil {
		return out, err
	}
	v := a.completion.view
	if v == nil || v.revision != revision {
		return out, errors.New("检查结果已变化，请重新检查卡片")
	}
	if v.cardRows == nil || v.cardRowID != rowID {
		pos := slices.IndexFunc(v.order, func(i int) bool { return report.Rows[i].ID == rowID })
		if pos < 0 {
			return out, errors.New("检查结果已变化，请重新检查卡片")
		}
		// The parser deduplicates paths and keeps each card's rows contiguous.
		// Sorting a view changes group order, never the order within a group.
		members := v.group(v.order[pos])
		v.cardRows = slices.CompactFunc(slices.Clone(members), func(i, j int) bool {
			return report.Rows[i].CardPath == report.Rows[j].CardPath
		})
		v.cardRowID = rowID
	}
	out.Total = len(v.cardRows)
	start := min(max(0, offset), out.Total)
	end := min(start+completionCardPageSize, out.Total)
	out.Cards = make([]CompletionCardRef, 0, end-start)
	for _, idx := range v.cardRows[start:end] {
		r := &report.Rows[idx]
		out.Cards = append(out.Cards, CompletionCardRef{Path: r.CardPath, Name: r.Card, Game: r.Game})
	}
	if end < out.Total {
		out.Next = end
	}
	return out, nil
}

// Only fetch action-specific fields when the user starts an operation. Filtering
// the table does not narrow the scope of "all cards".
type CompletionActionPage struct {
	Rows []CompletionRow `json:"rows"`
	Next int             `json:"next"`
}

func (a *App) CompletionActionPage(id string, revision int, action, card string, selected bool, groupID string, offset int) (CompletionActionPage, error) {
	a.completion.mu.Lock()
	defer a.completion.mu.Unlock()
	out := CompletionActionPage{Rows: []CompletionRow{}}
	report, err := a.completionRevision(id, revision)
	if err != nil {
		return out, err
	}
	var members []int
	length := len(report.Rows)
	if groupID != "" {
		v := a.completion.view
		if v != nil && v.revision == revision {
			for _, i := range v.order {
				if report.Rows[i].ID == groupID {
					members = v.group(i)
					break
				}
			}
		}
		if members == nil {
			return out, errors.New("结果已变更，请重新选择下载项")
		}
		length = len(members)
	}
	for i := max(0, offset); i < length; i++ {
		idx := i
		if members != nil {
			idx = members[i]
		}
		r := &report.Rows[idx]
		if members == nil && (selected && !a.completion.selection[idx] || !selected && card != "" && !strings.EqualFold(r.CardPath, card)) {
			continue
		}
		row := CompletionRow{ID: r.ID}
		switch action {
		case "copy":
			if !r.copyable() {
				continue
			}
			row.CardPath, row.Game, row.CopyDirectory, row.TargetFolder, row.ModPath = r.CardPath, r.Game, r.CopyDirectory, r.TargetFolder, r.ModPath
			row.Local, row.GUID, row.Shader, row.Name = r.Local, r.GUID, r.Shader, r.Name
		case "download":
			if !r.cloudCheckable() || len(r.Candidates) == 0 {
				continue
			}
			row = *r
		case "retry":
			if !r.cloudCheckable() || !r.CloudPending {
				continue
			}
		case "query":
			if !r.cloudCheckable() {
				continue
			}
		default:
			return out, errors.New("未知补全操作")
		}
		out.Rows = append(out.Rows, row)
		if len(out.Rows) == completionBatchSize && i+1 < length {
			out.Next = i + 1
			break
		}
	}
	return out, nil
}
