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
	Primary   string            `json:"primary,omitempty"`
	Candidate *ModDuplicateFile `json:"candidate,omitempty"`
	Thumbnail string            `json:"thumbnail,omitempty"`
	Name      string            `json:"name"`
	Version   string            `json:"version,omitempty"`
	Folder    string            `json:"folder"`
	File      string            `json:"file"`
	Enabled   bool              `json:"enabled"`
}

type CardFocusDependency struct {
	targetFolder string
	ResolvedGUID string             `json:"resolvedGUID,omitempty"`
	GUID         string             `json:"guid"`
	State        string             `json:"state"`
	Packages     []CardFocusPackage `json:"packages,omitempty"`
}

type CardFocusInfo struct {
	ImportID    string                `json:"importID,omitempty"`
	Title       string                `json:"title,omitempty"`
	Nickname    string                `json:"nickname,omitempty"`
	Game        string                `json:"game,omitempty"`
	Indexed     bool                  `json:"indexed"`
	Mods        []CardFocusDependency `json:"mods"`
	ShaderCount int                   `json:"shaderCount"`
}

type browserFocusJob struct {
	token  int
	cancel context.CancelFunc
}

func (a *App) CancelCardBrowserFocus(token int) {
	a.library.cancelBrowserFocus(0, token)
}

func (l *library) cancelBrowserFocus(window, token int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if job := l.focusWindows[window]; job != nil && (job.token == token || token < 0) {
		job.cancel()
		delete(l.focusWindows, window)
	}
}

// No global completion job, cloud requests, or updates to the user's queue.
func (a *App) CardBrowserFocus(id string, token int) (CardFocusInfo, error) {
	return a.browserFocus(0, id, token, &a.cardModImports)
}

func (l *library) browserCardMetaLocked(c *catalog, card *Card) *cardMetadata {
	source := l.current
	if l.managed {
		source = l.rootCatalogs[card.Root]
	}
	var meta *cardMetadata
	if source != nil {
		meta = source.files[card.File].Card
		// Restored and command-line roots can use a Windows 8.3 alias.
		if source.resolvedRoot != "" {
			card.Root = source.resolvedRoot
		}
	}
	if job := c.byName[c.byID[card.ID]].job; job != nil {
		meta = job.result.Load()
	}
	if meta == nil {
		meta = browserMetadata(*card)
	}
	return meta
}

func (a *App) browserRequirements(ctx context.Context, file shareInputFile, meta *cardMetadata, indexed bool) (completionCacheRecord, error) {
	if indexed {
		if db, err := a.repository.connection(); err == nil {
			if record, ok := readCompletionCache(ctx, db, file, meta); ok {
				return record, nil
			}
		}
	}
	reqs, shaders, err := completionCardDependencies(ctx, file, meta)
	return completionCacheRecord{requirements: reqs, shaders: shaders}, err
}

func (a *App) browserFocus(window int, id string, token int, imports *cardModSession) (CardFocusInfo, error) {
	var out CardFocusInfo
	l := a.library
	l.mu.Lock()
	c := l.browserListingLocked()
	card, ok := c.cardByID(id)
	if !ok {
		l.mu.Unlock()
		return out, errors.New("卡片已变化，请重新选择")
	}
	if prev := l.focusWindows[window]; prev != nil {
		prev.cancel()
	}
	imports.cancel("")
	if l.focusWindows == nil {
		l.focusWindows = make(map[int]*browserFocusJob)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	job := &browserFocusJob{token, cancel}
	l.focusWindows[window] = job
	meta := l.browserCardMetaLocked(c, &card)
	l.mu.Unlock()
	defer func() {
		cancel()
		l.mu.Lock()
		if l.focusWindows[window] == job {
			delete(l.focusWindows, window)
		}
		l.mu.Unlock()
	}()
	out, err := a.readBrowserFocus(ctx, card, meta)
	if err != nil || len(out.Mods) == 0 {
		return out, err
	}
	l.mu.Lock()
	if l.focusWindows[window] == job && ctx.Err() == nil {
		out.ImportID = shareID()
		imports.bind(card, out)
	}
	l.mu.Unlock()
	return out, nil
}

func (a *App) readBrowserFocus(ctx context.Context, card Card, meta *cardMetadata) (CardFocusInfo, error) {
	var out CardFocusInfo
	file, err := browserCardSource(card)
	if err != nil {
		return out, err
	}
	out.Title, out.Nickname = meta.Title, meta.Nickname
	out.Game = a.completionGame(meta, file.path(), card.Game)
	r := a.repository
	r.mu.Lock()
	database := r.database
	r.mu.Unlock()
	_, statErr := os.Stat(database)
	record, err := a.browserRequirements(ctx, file, meta, statErr == nil)
	if err != nil {
		return out, err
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
		if record.requirements[guid].Source == "scene_modid" {
			row.targetFolder = completionSceneFolder
		}
		match := index.lookup(record.requirements[guid], out.Game)
		hits := match.installed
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
		} else if hits = match.repository; len(hits) > 0 {
			row.State = "repository"
		} else if out.Indexed {
			row.State = "missing"
		}
		if len(hits) > 0 && hits[0].Primary != "" && !slices.Contains(shareGUIDCandidates(guid), hits[0].Primary) {
			row.ResolvedGUID = hits[0].Primary
		}
		for _, hit := range hits {
			var thumbnail string
			if thumbnails {
				thumbnail = modDuplicatePreviewID(hit.Source, hit.GUID, hit.Path)
			}
			pack := CardFocusPackage{
				Thumbnail: thumbnail,
				Name:      strings.TrimSpace(hit.Name), Version: hit.Version, File: filepath.Base(hit.Path),
				Folder: filepath.Dir(hit.Path), Enabled: hit.Enabled,
			}
			if row.State == "duplicate" {
				// Alias matches can have different manifest GUIDs. Only the
				// primary GUID identifies a group in the repository review.
				pack.Primary = hit.Primary
				pack.Candidate = &ModDuplicateFile{
					Source: hit.Source, Path: hit.Path, Relative: hit.Relative, Name: hit.Name,
					Author: hit.Author, Version: hit.Version, Size: hit.Size, Game: hit.Game,
				}
			}
			row.Packages = append(row.Packages, pack)
		}
		out.Mods = append(out.Mods, row)
	}
	return out, nil
}
