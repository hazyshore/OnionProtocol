package desktop

import "errors"

// Ratings have their own table so they never count as tags or modify a PNG.
func browserAnnotations(database string) (map[string][]string, map[string]int) {
	db, err := openBrowserTagDatabase(database, true)
	if err != nil {
		return nil, nil
	}
	defer db.Close()
	tags := browserTagsFromDB(db)
	rows, err := db.Query("SELECT path_key,rating FROM resource_card_ratings")
	if err != nil { // Older profiles create the table on their first edit.
		return tags, nil
	}
	defer rows.Close()
	ratings := map[string]int{}
	for rows.Next() {
		var key string
		var rating int
		if rows.Scan(&key, &rating) == nil {
			ratings[key] = rating
		}
	}
	return tags, ratings
}

func (q BrowserTagFilter) acceptsRating(rating int) bool {
	switch q.Rating {
	case "":
		return true
	case "1+", "2+", "3+", "4+", "5+":
		return rating >= int(q.Rating[0]-'0')
	case "0", "1", "2", "3", "4", "5":
		return rating == int(q.Rating[0]-'0')
	default:
		return false
	}
}

type CardRatingResult struct {
	Before   int `json:"before"`
	Revision int `json:"revision"`
}

func (a *App) SetCardBrowserRating(id string, rating int) (CardRatingResult, error) {
	var result CardRatingResult
	if rating < 0 || rating > 5 {
		return result, errors.New("评分应为 1 到 5 星，0 表示清除")
	}
	l := a.library
	l.tagHistory.Lock()
	defer l.tagHistory.Unlock()
	result.Before = l.status().Revision
	cards, store, err := l.selectedBrowserCards([]string{id})
	if err != nil {
		return result, err
	}
	path := cardBrowserFullPath(cards[0])
	key := cardBrowserPathKey(path)
	db, err := openBrowserTagDatabase(store.legacyResourceDatabase(), false)
	if err != nil {
		return result, err
	}
	defer db.Close()
	if rating == 0 {
		_, err = db.Exec("DELETE FROM resource_card_ratings WHERE path_key=?", key)
	} else {
		_, err = db.Exec("INSERT OR REPLACE INTO resource_card_ratings(path_key,path,rating) VALUES(?,?,?)", key, path, rating)
	}
	if err != nil {
		return result, err
	}
	l.mu.Lock()
	l.state.Revision++
	result.Revision = l.state.Revision
	l.mu.Unlock()
	return result, nil
}
