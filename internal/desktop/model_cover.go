package desktop

import (
	"bytes"
	"image/png"
	"io"
	"net/http"
	"os"
	"path/filepath"
)

// A separate reader and player let the game model wear the exported outfit
// without replacing the editor's live character, camera, drafts or timeline.
type outfitStudio struct {
	app  *App
	id   string
	file string
}
type ModelCoverSession struct {
	Model   ModelInfo `json:"model"`
	Session string    `json:"session"`
	Back    []byte    `json:"back"`
	Front   []byte    `json:"front"`
}

func outfitFrame(bundle []byte, name string) []byte {
	if !bytes.HasPrefix(bundle, []byte("UnityFS\x00")) {
		return nil
	}
	data := stockTextAsset(bundle, name)
	if end, e := editorPNGSize(data); e != nil || end != len(data) {
		return nil
	}
	cfg, e := png.DecodeConfig(bytes.NewReader(data))
	if e != nil || cfg.Width != 528 || cfg.Height != 720 {
		return nil
	}
	return data
}

func gameOutfitFrames(root string) (back, front []byte) {
	f, err := os.Open(filepath.Join(root, "abdata", "custom", "custom_etc.unity3d"))
	if err != nil {
		return
	}
	defer f.Close()
	const limit = 16 << 20
	raw, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || len(raw) > limit {
		return
	}
	return outfitFrame(raw, "coorde_frame_back_f"), outfitFrame(raw, "coorde_frame_front_f")
}

func (s *outfitStudio) close() {
	s.app.ModelUnityStop("")
	s.app.ModelStop()
	os.Remove(s.file)
}

func (a *App) coverFrame(w http.ResponseWriter, r *http.Request) {
	s := a.cover.Load()
	if s == nil {
		w.WriteHeader(http.StatusGone)
		return
	}
	s.app.unityFrame(w, r)
}

func (a *App) ModelCloseCover(id string) {
	a.coverMu.Lock()
	defer a.coverMu.Unlock()
	if s := a.cover.Load(); s != nil && (id == "" || id == s.id) {
		a.cover.Store(nil)
		s.close()
	}
}

func (a *App) ModelOpenCover(id string, changes []ModelMaterialChange) (*ModelCoverSession, error) {
	a.coverMu.Lock()
	defer a.coverMu.Unlock()
	a.model.Lock()
	root, game, shoes, current := a.model.root, a.model.unityInfo.Game, a.model.unityInfo.Shoes, a.model.id
	a.model.Unlock()
	if id == "" || id != current || root == "" {
		return nil, nil
	}
	if prior := a.cover.Swap(nil); prior != nil {
		prior.close()
	}
	back, front := gameOutfitFrames(root)
	if back == nil || front == nil {
		return nil, nil
	}
	path, err := a.fittingCharacter(game, root)
	if err != nil || path == "" {
		return nil, err
	}
	a.editorMu.Lock()
	data, err := a.outfitData(id, "cover.png", back, changes)
	a.editorMu.Unlock()
	if err != nil {
		return nil, err
	}
	f, err := os.CreateTemp("", "onion-fitting-*.png")
	if err != nil {
		return nil, err
	}
	child := &App{repository: a.repository, ready: a.ready}
	studio := &outfitStudio{app: child, file: f.Name()}
	keep := false
	defer func() {
		if !keep {
			studio.close()
		}
	}()
	_, err = f.Write(data)
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return nil, err
	}
	info, err := child.ModelTryOn(path, -2, shoes, studio.file)
	if err != nil {
		return nil, err
	}
	session, err := child.ModelUnityOpen(info.ID, UnityPluginChoices{}, map[string]any{"materials": true, "overlays": true, "bones": true, "fit": true, "coverage": true})
	if err != nil {
		return nil, err
	}
	studio.id = info.ID
	a.cover.Store(studio)
	keep = true
	return &ModelCoverSession{Model: info, Session: session, Back: back, Front: front}, nil
}
