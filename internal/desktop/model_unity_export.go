package desktop

import (
	"bytes"
	"encoding/json"
	"fmt"
	"image"
	"image/png"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// Unity's packet uses PNG dimensions for validation and allocation. JPEG
// and WebP are valid MaterialEditor inputs. Convert only the staged copy.
func unityTextureBytes(t modelTexture) ([]byte, error) {
	if t.mime == "image/png" {
		return t.data, nil
	}
	if t.mime != "image/jpeg" && t.mime != "image/webp" {
		return nil, fmt.Errorf("未知贴图格式")
	}
	cfg, _, err := image.DecodeConfig(bytes.NewReader(t.data))
	if err != nil || cfg.Width < 1 || cfg.Height < 1 || cfg.Width > 8192 || cfg.Height > 8192 || int64(cfg.Width)*int64(cfg.Height) > 32<<20 {
		return nil, fmt.Errorf("贴图尺寸无效")
	}
	img, _, err := image.Decode(bytes.NewReader(t.data))
	if err != nil {
		return nil, err
	}
	var b bytes.Buffer
	enc := png.Encoder{CompressionLevel: png.BestSpeed}
	if err = enc.Encode(&b, img); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

// The packet and material buffers are immutable after publication. Take the
// same snapshot for cache lookup and export without holding a lock over I/O.
type unityInputs struct {
	info                            ModelInfo
	token, path, root, emblemBundle string
	top                             modelFields
	materials                       modelMaterialSet
	packet, geometry                []byte
	editionView                     *unityEditionView
}

func (app *App) unityInputs(id, edition string) (unityInputs, error) {
	m := &app.model
	m.Lock()
	defer m.Unlock()
	if id == "" || m.unityInfo.ID != id || edition != "" && !strings.EqualFold(m.unityInfo.Game, edition) {
		return unityInputs{}, fmt.Errorf("当前预览已变更")
	}
	return unityInputs{info: m.unityInfo, token: m.unityToken, path: m.sourcePath, root: m.root, emblemBundle: m.emblemBundle,
		top: m.unityTop, materials: m.materials, packet: m.packet, geometry: m.objGeometry}, nil
}

func (in *unityInputs) writeExtensions(dir string) error {
	source, err := readEditorCard(in.path)
	if err != nil || source.token != in.token {
		return fmt.Errorf("读取期间角色卡已改变")
	}
	if in.editionView != nil && in.info.SourceGame != "" {
		if source.game != in.info.SourceGame {
			return fmt.Errorf("角色卡来源版本已改变")
		}
		if err := in.editionView.publish(source, in.info.Game); err != nil {
			return fmt.Errorf("准备跨版本角色预览失败：%w", err)
		}
	}
	if data := unityExtensions(source); data != nil {
		return os.WriteFile(filepath.Join(dir, "extensions.json"), data, 0600)
	}
	return nil
}

func (app *App) exportUnityData(id, dir, edition string, parse int64, start time.Time, settings map[string]any) error {
	in, err := app.unityInputs(id, edition)
	if err != nil {
		return err
	}
	return in.export(dir, edition != "", parse, start, settings)
}

func (in *unityInputs) export(dir string, stream bool, parse int64, start time.Time, settings map[string]any) error {
	info, top, root, emblemBundle := in.info, in.top, in.root, in.emblemBundle
	materials, packet, geometry := in.materials, in.packet, in.geometry
	var err error
	refs := map[string]string{}
	put := func(name string, data []byte) error { return os.WriteFile(filepath.Join(dir, name), data, 0600) }
	for id, v := range materials.textures {
		data, decodeErr := unityTextureBytes(v)
		if decodeErr != nil {
			continue
		} // allow the prefab map fallback
		name := fmt.Sprintf("asset%d.bin", len(refs))
		if err = put(name, data); err != nil {
			return err
		}
		refs[id] = name
	}
	for key, data := range map[string][]byte{"packet.json": packet, "edits.json": materials.edits, "obj.bin": geometry} {
		if len(data) > 0 {
			if err = put(key, data); err != nil {
				return err
			}
		}
	}
	if emblemBundle != "" && !stream {
		raw, e := os.ReadFile(filepath.Join(root, "abdata", "chara", emblemBundle))
		if e == nil && len(raw) <= 24<<20 {
			if err = put("emblem.bin", raw); err != nil {
				return err
			}
		}
	}
	meta := map[string]any{"info": info, "assets": refs, "parseMs": parse, "stageMs": time.Since(start).Milliseconds() - parse}
	if stream && emblemBundle != "" {
		meta["liveEmblem"] = emblemBundle
	}
	// A stock KKS top can be in a bundle larger than the offline reader's
	// budget. Supply only the original slot and palette for a native lookup.
	var diagnostic struct{ Warnings []string }
	needsTop := info.Game == "kks" && json.Unmarshal(modelMetadata(packet), &diagnostic) == nil && slices.ContainsFunc(diagnostic.Warnings, func(s string) bool { return strings.Contains(s, "原游戏模型资源超过读取预算") })
	if stream {
		if err := in.writeExtensions(dir); err != nil {
			return err
		}
	} else if needsTop {
		source, e := readEditorCard(in.path)
		if e != nil || source.token != in.token {
			return fmt.Errorf("读取期间角色卡已改变")
		}
	}
	if needsTop && top != nil && slices.Contains(diagnostic.Warnings, fmt.Sprintf("服装 %d：原游戏模型资源超过读取预算", top["slot"])) {
		meta["stockTop"] = top
	}
	if settings != nil {
		meta["settings"] = settings
	}
	data, err := json.Marshal(meta)
	if err != nil {
		return err
	}
	return put("meta.json", data)
}
