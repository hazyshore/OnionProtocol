package desktop

import (
	"fmt"
	"image/png"
	"io"
	"maps"
	"net/http"
	"slices"
	"strconv"
	"strings"
)

const scenePreviewPrefix = "/scene-preview/"

type sceneSource struct {
	Path       string `json:"path"`
	Name       string `json:"name"`
	Size       int64  `json:"size"`
	Width      int    `json:"width"`
	Height     int    `json:"height"`
	PreviewURL string `json:"previewUrl"`
	id         string
	input      shareInputFile
	pngSize    int64
}

type sceneObjectView struct {
	Name  string `json:"name"`
	Type  string `json:"type"`
	Kind  int32  `json:"kind"`
	Depth int    `json:"depth"`
}

type sceneCharacterView struct {
	Name       string `json:"name"`
	Version    string `json:"version"`
	Header     string `json:"header"`
	ModCount   int    `json:"modCount"`
	PreviewURL string `json:"previewUrl"`
}

type sceneDetails struct {
	IsScene           bool                 `json:"isScene"`
	Version           string               `json:"version"`
	Game              string               `json:"game"`
	ObjectCount       int                  `json:"objectCount"`
	ParsedObjectCount int                  `json:"parsedObjectCount"`
	Objects           []sceneObjectView    `json:"objects"`
	Characters        []sceneCharacterView `json:"characters"`
	ModCount          int                  `json:"modCount"`
	ModGUIDs          []string             `json:"modGuids"`
	MapID             int32                `json:"mapId"`
	Background        string               `json:"background"`
	Frame             string               `json:"frame"`
	Warnings          []string             `json:"warnings"`
	Timeline          SceneTimeline        `json:"timeline"`
	TimelineTracks    []sceneTimelineTrack `json:"timelineTracks"`
}

func (info *sceneAnalysis) details() sceneDetails {
	view := sceneDetails{
		IsScene: info.IsScene, Game: info.Game, Version: info.Version,
		ObjectCount: info.ObjectCount, ParsedObjectCount: len(info.Objects),
		MapID: info.Environment.MapID, Background: info.Environment.Background, Frame: info.Environment.Frame,
		Warnings: info.Warnings, Timeline: info.Timeline, TimelineTracks: info.Timeline.previewTracks,
	}
	for _, object := range info.Objects[:min(500, len(info.Objects))] {
		view.Objects = append(view.Objects, sceneObjectView{
			Name: upgradeFirst(object.Name, object.CharacterName, fmt.Sprintf("%s #%d", object.TypeLabel, object.DictionaryKey)),
			Type: object.TypeLabel, Kind: object.ObjectType, Depth: object.Depth,
		})
	}
	guids := make(map[string]struct{})
	for _, card := range info.EmbeddedCharacters {
		entry := sceneCharacterView{Name: card.name(), Version: card.Version, Header: card.Header, ModCount: card.ModCount}
		if card.FaceImageSize > 0 && card.FaceImageSize <= maxPreviewSize {
			entry.PreviewURL = scenePreviewPrefix + info.id + "/" + strconv.Itoa(card.Index)
		}
		view.Characters = append(view.Characters, entry)
		for _, guid := range card.Mods {
			guids[guid] = struct{}{}
		}
	}
	view.ModCount = len(guids)
	view.ModGUIDs = slices.Sorted(maps.Keys(guids))[:min(500, view.ModCount)]
	return view
}

// SceneSource reads the cover and file details before the user starts analysis.
func (a *App) SceneSource(path string) (sceneSource, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return sceneSource{}, err
	}
	file, err := input.open()
	if err != nil {
		return sceneSource{}, err
	}
	defer file.Close()
	source := sceneSource{Path: input.path(), Name: input.rel, Size: input.info.Size(), id: shareID(), input: input}
	_, source.pngSize, _ = scenePNGRange(file, source.Size)
	if source.pngSize > 0 {
		config, err := png.DecodeConfig(io.NewSectionReader(file, 0, source.pngSize))
		if err == nil && config.Width > 0 && config.Height > 0 {
			source.Width, source.Height = config.Width, config.Height
			if source.pngSize <= maxPreviewSize && int64(source.Width) <= maxImagePixels/int64(source.Height) {
				source.PreviewURL = scenePreviewPrefix + source.id
			}
		}
	}
	if err := checkSceneInput(input, file); err != nil {
		return sceneSource{}, err
	}
	a.scene.mu.Lock()
	a.scene.source = &source
	a.scene.mu.Unlock()
	return source, nil
}

func (a *App) scenePreview(w http.ResponseWriter, request *http.Request) {
	if request.Method != http.MethodGet && request.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	id, index, portrait := strings.Cut(strings.TrimPrefix(request.URL.Path, scenePreviewPrefix), "/")
	var input shareInputFile
	var offset, size int64
	if portrait {
		info, err := a.sceneResult(id)
		at, indexErr := strconv.Atoi(index)
		if err == nil && indexErr == nil && at >= 0 && at < len(info.EmbeddedCharacters) {
			card := info.EmbeddedCharacters[at]
			input, offset, size = info.input, info.PNGSize+card.layout.faceStart, card.layout.faceSize
		}
	} else {
		a.scene.mu.Lock()
		source := a.scene.source
		a.scene.mu.Unlock()
		if source != nil && source.id == id && source.PreviewURL != "" {
			input, size = source.input, source.pngSize
		}
	}
	if size <= 0 || size > maxPreviewSize {
		http.NotFound(w, request)
		return
	}
	file, err := input.open()
	if err != nil {
		http.NotFound(w, request)
		return
	}
	defer file.Close()
	preview := io.NewSectionReader(file, offset, size)
	config, err := png.DecodeConfig(preview)
	if err != nil || config.Width < 1 || config.Height < 1 ||
		int64(config.Width) > maxImagePixels/int64(config.Height) || checkSceneInput(input, file) != nil {
		http.NotFound(w, request)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "no-store")
	http.ServeContent(w, request, "preview.png", input.info.ModTime(), preview)
}
