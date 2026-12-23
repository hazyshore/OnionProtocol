package desktop

import (
	"context"
	"errors"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

type CardFocusPackage struct {
	Thumbnail string `json:"thumbnail,omitempty"`
	Name      string `json:"name"`
	Version   string `json:"version,omitempty"`
	Folder    string `json:"folder"`
	File      string `json:"file"`
	Enabled   bool   `json:"enabled"`
}

type CardFocusDependency struct {
	GUID     string             `json:"guid"`
	State    string             `json:"state"`
	Packages []CardFocusPackage `json:"packages,omitempty"`
}

type CardFocusInfo struct {
	Title       string                `json:"title,omitempty"`
	Nickname    string                `json:"nickname,omitempty"`
	Game        string                `json:"game,omitempty"`
	Indexed     bool                  `json:"indexed"`
	Mods        []CardFocusDependency `json:"mods"`
	ShaderCount int                   `json:"shaderCount"`
}

func (a *App) CancelCardBrowserFocus(token int) {
	l := a.library
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.focusToken == token && l.focusCancel != nil {
		l.focusCancel()
		l.focusCancel = nil
	}
}

// No global completion job, cloud requests, or updates to the user's queue.
func (a *App) CardBrowserFocus(id string, token int) (CardFocusInfo, error) {
	var out CardFocusInfo
	l := a.library
	l.mu.Lock()
	c := l.browserListingLocked()
	card, ok := c.cardByID(id)
	if !ok {
		l.mu.Unlock()
		return out, errors.New("卡片已变化，请重新选择")
	}
	if l.focusCancel != nil {
		l.focusCancel()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	l.focusToken, l.focusCancel = token, cancel
	source := l.current
	if l.managed {
		source = l.rootCatalogs[card.Root]
	}
	var meta *cardMetadata
	if source != nil {
		meta = source.files[card.File].Card
		// Restored and command-line roots can use a Windows 8.3 alias.
		// Reuse the canonical root resolved at catalog publication.
		if source.resolvedRoot != "" {
			card.Root = source.resolvedRoot
		}
	}
	if job := c.byName[c.byID[id]].job; job != nil {
		meta = job.result.Load()
	}
	l.mu.Unlock()
	defer cancel()
	file, err := browserCardSource(card)
	if err != nil {
		return out, err
	}
	if meta == nil {
		meta = browserMetadata(card)
	}
	out.Title, out.Nickname = meta.Title, meta.Nickname
	out.Game = a.completionGame(meta, file.path(), card.Game)
	r := a.repository
	r.mu.Lock()
	database := r.database
	r.mu.Unlock()
	_, statErr := os.Stat(database)
	var record completionCacheRecord
	var cached bool
	if statErr == nil {
		if db, e := r.connection(); e == nil {
			record, cached = readCompletionCache(ctx, db, file, meta)
		}
	}
	if !cached {
		record.requirements, record.shaders, err = completionCardDependencies(ctx, file, meta)
		if err != nil {
			return out, err
		}
	}
	if ctx.Err() != nil {
		return out, ctx.Err()
	}
	out.ShaderCount = len(record.shaders)
	guids := slices.Sorted(maps.Keys(record.requirements))
	out.Mods = make([]CardFocusDependency, 0, len(guids))
	if len(guids) == 0 {
		return out, nil
	}
	var index completionCatalog
	gameSource := out.Game + "_mods"
	thumbnails := r.thumbnails()
	if statErr == nil {
		keys := make([]string, 0, len(guids)*2)
		for _, guid := range guids {
			keys = append(keys, shareGUIDCandidates(guid)...)
		}
		index, err = a.completionCatalogFor(ctx, false, keys)
		if err != nil {
			return out, err
		}
		out.Indexed = index[gameSource] != nil
	}
	for _, guid := range guids {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		row := CardFocusDependency{GUID: guid, State: "unknown"}
		hits := index.candidates(guid, gameSource)
		if len(hits) > 0 {
			row.State = "disabled"
			for _, hit := range hits {
				if hit.Enabled {
					row.State = "installed"
					break
				}
			}
			if len(hits) > 1 {
				row.State = "duplicate"
			}
		} else if hits = index.candidates(guid, "mod_repository", "mod_repository_2"); len(hits) > 0 {
			row.State = "repository"
		} else if out.Indexed {
			row.State = "missing"
		}
		for _, hit := range hits {
			var thumbnail string
			if thumbnails {
				thumbnail = modDuplicatePreviewID(hit.Source, hit.GUID, hit.Path)
			}
			row.Packages = append(row.Packages, CardFocusPackage{
				Thumbnail: thumbnail,
				Name:      strings.TrimSpace(hit.Name), Version: hit.Version, File: filepath.Base(hit.Path),
				Folder: filepath.Dir(hit.Path), Enabled: hit.Enabled,
			})
		}
		out.Mods = append(out.Mods, row)
	}
	return out, nil
}
