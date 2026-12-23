package desktop

import (
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
	"time"
)

func hasIrisLayer(set modelMaterialSet) bool {
	for k := range set.overlays {
		if strings.HasPrefix(k, "EyeUnder") || strings.HasPrefix(k, "EyeOver") {
			return true
		}
	}
	var edits []modelEdit
	if json.Unmarshal(set.edits, &edits) == nil {
		for _, e := range edits {
			if e.Object == 4 && strings.Contains(strings.ToLower(e.Name), "hitomi") && (e.Kind == "copy" || e.Texture != "" && strings.TrimLeft(e.Property, "_") == "MainTex") {
				return true
			}
		}
	}
	return false
}

// A custom head can leave EyeLookMaterialControll._renderer null until
// ChaControl binds the eyes. A static packet then contains an iris but no
// transform. Read the controller from the verified head bundle only.
type previewEyeMaterial struct {
	SourceProfile string
	RuntimeGaze   *struct{ Side int }
}

type previewEyeController struct {
	File                                          string  `json:"file"`
	Renderer                                      string  `json:"renderer"`
	Side                                          int     `json:"side"`
	Power                                         float64 `json:"power"`
	InsideWait, OutsideWait, UpWait, DownWait     float64
	InsideLimit, OutsideLimit, UpLimit, DownLimit float64
	Textures                                      map[string]bool `json:"textures"`
	Offset                                        [2]float64      `json:"offset"`
	Scale                                         [2]float64      `json:"scale"`
	Highlight                                     [2]float64      `json:"highlight"`
}

func bindPreviewEyes(rows []previewEyeController, meshes []accessoryMesh, face modelFields) []previewEyeController {
	var sliders [6]float64
	for i, k := range []string{"pupilX", "pupilY", "pupilWidth", "pupilHeight", "hlUpY", "hlDownY"} {
		v, ok := modelNumber(mpEditorValue(face[k]))
		if !ok {
			return nil
		}
		sliders[i] = min(1, max(0, v))
	}
	var pair [2]previewEyeController
	for _, r := range rows {
		if r.Side < 0 || r.Side > 1 || r.Power <= 0 || r.Power > .1 || r.File == "" || r.Renderer == "" || r.InsideLimit > r.OutsideLimit || r.UpLimit > r.DownLimit {
			continue
		}
		if _, ok := r.Textures["_MainTex"]; !ok {
			continue
		}
		for _, mesh := range meshes {
			if mesh.PreviewPart.Role != "head" || mesh.RendererSource.File != r.File || mesh.RendererSource.PathID != r.Renderer ||
				mesh.Name != [2]string{"cf_Ohitomi_L02", "cf_Ohitomi_R02"}[r.Side] {
				continue
			}
			if pair[r.Side].File != "" {
				return nil
			}
			r.Offset = [2]float64{(.2 - .8*sliders[0]) * float64(1-2*r.Side), sliders[1] - .5}
			r.Scale = [2]float64{1.8 - 2*sliders[2], 1.8 - 2*sliders[3]}
			r.Highlight = [2]float64{.1 - .2*sliders[4], .1 - .2*sliders[5]}
			pair[r.Side] = r
		}
	}
	if pair[0].File == "" || pair[0].File != pair[1].File || pair[0].Renderer == pair[1].Renderer {
		return nil
	}
	return pair[:]
}

func (a *App) recoverPreviewEyes(ctx context.Context, root string, ch modelFields, materials []previewEyeMaterial, meshes []accessoryMesh) []previewEyeController {
	count := 0
	for _, m := range materials {
		if m.RuntimeGaze != nil {
			return nil
		}
		if m.SourceProfile == "legacy-eye" {
			count++
		}
	}
	if count < 2 {
		return nil
	}
	dir := unityExecutableDir()
	if dir == "" {
		return nil
	}
	exe := filepath.Join(dir, "OnionBindings", "OnionBindings.exe")
	mods := a.repository.configuredPath("kk_mods")
	if mods == "" {
		mods = filepath.Join(root, "mods")
	}
	face, _ := ch["face"].(modelFields)
	for _, p := range ch["pieces"].([]modelFields) {
		if p["role"] != "head" || p["path"] == nil {
			continue
		}
		limited, cancel := context.WithTimeout(ctx, 10*time.Second)
		defer cancel()
		data, err := readAccessoryData(limited, exe, mods, p, "--gaze")
		var rows []previewEyeController
		if err != nil || len(data) > 128<<10 || json.Unmarshal(data, &rows) != nil || len(rows) > 128 {
			return nil
		}
		return bindPreviewEyes(rows, meshes, face)
	}
	return nil
}
