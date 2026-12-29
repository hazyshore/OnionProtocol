package desktop

import (
	"cmp"
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"path"
	"regexp"
	"slices"
	"strings"
	"unicode"
)

type CardBrowserDuplicateGroup struct {
	ID     string `json:"id"`
	SHA256 string `json:"sha256"`
	Keep   string `json:"keep"`
	Cards  []Card `json:"cards"`
}

type CardBrowserQuery struct {
	Query     string `json:"query"`
	Filter    string `json:"filter"`
	Folder    string `json:"folder"`
	Recursive bool   `json:"recursive"`
}

func cardBrowserSHA(ctx context.Context, card Card) (string, error) {
	file, err := browserCardSource(card)
	if err != nil {
		return "", err
	}
	handle, err := file.open()
	if err != nil {
		return "", err
	}
	defer handle.Close()
	value, err := shareFileHash(shareReader{ctx, handle})
	if err != nil {
		return "", err
	}
	if _, err := browserCardSource(card); err != nil {
		return "", err
	}
	return hex.EncodeToString(value[:]), nil
}

var browserRandomName = regexp.MustCompile(`(?i)^[a-z0-9]{7,}$`)

func cardBrowserNameQuality(stem string) int {
	lower := strings.ToLower(strings.TrimSpace(stem))
	score := 0
	if strings.HasPrefix(lower, "koikatu_f") {
		score += 1000
	} else if strings.Contains(lower, "koikatu_f") {
		score += 900
	}
	if lower == "kk" || strings.HasPrefix(lower, "kk_") || strings.HasPrefix(lower, "kk ") || strings.HasPrefix(lower, "kk-") || strings.HasPrefix(lower, "kk.") {
		score += 650
	}
	if strings.ContainsAny(stem, "_ -.") {
		score += 40
	}
	if strings.ContainsFunc(stem, func(r rune) bool { return r > 127 }) {
		score += 30
	}
	if browserRandomName.MatchString(stem) {
		digit, low, upper := strings.ContainsFunc(stem, unicode.IsDigit), strings.ContainsFunc(stem, unicode.IsLower), strings.ContainsFunc(stem, unicode.IsUpper)
		if digit && (low || upper) || low && upper {
			score -= 300
		}
	}
	return score
}

func browserDuplicateWinner(cards []Card) Card {
	return slices.MinFunc(cards, func(a, b Card) int {
		if score := cmp.Compare(cardBrowserNameQuality(b.Name), cardBrowserNameQuality(a.Name)); score != 0 {
			return score
		}
		if when := b.Modified.Compare(a.Modified); when != 0 {
			return when
		}
		return strings.Compare(cardBrowserPathKey(cardBrowserFullPath(a)), cardBrowserPathKey(cardBrowserFullPath(b)))
	})
}

func browserCardMatch(card Card, tags []string, query CardBrowserQuery, root, folder string, terms []string, filter BrowserTagFilter) bool {
	if !filter.acceptsCard(card) || !filter.matches(tags) {
		return false
	}
	if root != "" && !sameModPath(root, card.Root) {
		return false
	}
	if folder != "" {
		parent := path.Dir(card.File)
		if parent != folder && !(query.Recursive && (folder == "." || strings.HasPrefix(parent, folder+"/"))) {
			return false
		}
	}
	search := card.search
	if len(terms) > 0 && len(tags) > 0 {
		search += " " + strings.ToLower(strings.Join(tags, " "))
	}
	for _, term := range terms {
		if !strings.Contains(search, term) {
			return false
		}
	}
	return true
}

func (a *App) FindCardBrowserDuplicates(query CardBrowserQuery) (_ []CardBrowserDuplicateGroup, logErr error) {
	catalog, store := a.library.browserCardSnapshot()
	if catalog == nil || catalog.queue != nil {
		return nil, errors.New("请先添加文件夹并完成扫描")
	}
	ctx, finish, err := a.repository.beginJob("卡片浏览器", "查找重复卡片", &logErr)
	if err != nil {
		return nil, err
	}
	defer finish()
	bySize := map[int64][]Card{}
	seen := map[string]bool{}
	tags, ratings := browserAnnotations(store.legacyResourceDatabase())
	root, folder, encoded := strings.Cut(query.Folder, "|")
	if !encoded {
		root, folder = "", query.Folder
	}
	terms := strings.Fields(strings.ToLower(query.Query))
	filter := parseBrowserTagFilter(query.Filter)
	for _, card := range catalog.byName {
		key := cardBrowserPathKey(cardBrowserFullPath(card))
		card.Rating = ratings[key]
		if seen[key] || card.Bytes <= 0 || !filter.acceptsRating(card.Rating) || !browserCardMatch(card, tags[key], query, root, folder, terms, filter) {
			continue
		}
		seen[key] = true
		bySize[card.Bytes] = append(bySize[card.Bytes], card)
	}
	total := 0
	for _, cards := range bySize {
		if len(cards) > 1 {
			total += len(cards)
		}
	}
	done := 0
	byHash := map[string][]Card{}
	for _, cards := range bySize {
		if len(cards) < 2 {
			continue
		}
		for _, card := range cards {
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			a.repository.report("正在核对重复卡片", done, total, card.Name)
			digest, err := cardBrowserSHA(ctx, card)
			done++
			if err == nil {
				byHash[digest] = append(byHash[digest], card)
			}
		}
	}
	keys := make([]string, 0, len(byHash))
	for hash, cards := range byHash {
		if len(cards) > 1 {
			keys = append(keys, hash)
		}
	}
	slices.Sort(keys)
	groups := make([]CardBrowserDuplicateGroup, 0, len(keys))
	for i, key := range keys {
		cards := byHash[key]
		slices.SortFunc(cards, func(a, b Card) int {
			return strings.Compare(cardBrowserPathKey(cardBrowserFullPath(a)), cardBrowserPathKey(cardBrowserFullPath(b)))
		})
		groups = append(groups, CardBrowserDuplicateGroup{ID: fmt.Sprintf("dup-%d", i+1), SHA256: key, Keep: browserDuplicateWinner(cards).ID, Cards: cards})
	}
	a.cardBrowserOps.mu.Lock()
	a.cardBrowserOps.duplicates = append([]CardBrowserDuplicateGroup(nil), groups...)
	a.cardBrowserOps.mu.Unlock()
	return groups, nil
}

func (a *App) SetCardBrowserDuplicateKeep(groupID, id string) error {
	state := &a.cardBrowserOps
	state.mu.Lock()
	defer state.mu.Unlock()
	for i := range state.duplicates {
		group := &state.duplicates[i]
		if group.ID != groupID {
			continue
		}
		if !slices.ContainsFunc(group.Cards, func(card Card) bool { return card.ID == id }) {
			break
		}
		group.Keep = id
		return nil
	}
	return errors.New("重复组已经变化，请重新查重")
}

func (a *App) PreviewCardBrowserDuplicateRemoval() (CardBrowserOperationView, error) {
	state := &a.cardBrowserOps
	state.mu.Lock()
	defer state.mu.Unlock()
	plan := cardBrowserOperation{CardBrowserOperationView: CardBrowserOperationView{ID: shareID(), Action: "delete", Items: []CardBrowserOperationItem{}}}
	for _, group := range state.duplicates {
		keep := slices.IndexFunc(group.Cards, func(card Card) bool { return card.ID == group.Keep })
		if keep < 0 {
			continue
		}
		for i, card := range group.Cards {
			if i == keep {
				continue
			}
			plan.Items = append(plan.Items, CardBrowserOperationItem{Source: cardBrowserFullPath(card), card: card, kept: &group.Cards[keep], digest: group.SHA256})
		}
	}
	if len(plan.Items) == 0 {
		return CardBrowserOperationView{}, errors.New("没有建议移入回收站的副本")
	}
	state.plan = &plan
	return plan.CardBrowserOperationView, nil
}
