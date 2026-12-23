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

// The desktop renderer and offline probes use the same conversion inputs.
// Hold references to the immutable packet only, without blocking menu changes
// or motion reads during file I/O.
func (app *App) exportUnityData(id, dir, edition string, parse int64, start time.Time, settings map[string]any) error {
	m := &app.model
	m.Lock()
	info, token, top := m.unityInfo, m.unityToken, m.unityTop
	materials, packet, geometry := m.materials, m.packet, m.objGeometry
	path, root, emblemBundle := m.sourcePath, m.root, m.emblemBundle
	m.Unlock()
	stream := edition != ""
	if id == "" || info.ID != id || stream && !strings.EqualFold(info.Game, edition) {
		return fmt.Errorf("当前预览已变更")
	}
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
	needsTop := info.Game == "kks" && json.Unmarshal(packet, &diagnostic) == nil && slices.ContainsFunc(diagnostic.Warnings, func(s string) bool { return strings.Contains(s, "原游戏模型资源超过读取预算") })
	if stream || needsTop {
		source, e := readEditorCard(path)
		if e != nil || source.token != token {
			return fmt.Errorf("读取期间角色卡已改变")
		}
		if stream {
			if data := unityExtensions(source); data != nil {
				if err = put("extensions.json", data); err != nil {
					return err
				}
			}
		}
		if needsTop && top != nil && slices.Contains(diagnostic.Warnings, fmt.Sprintf("服装 %d：原游戏模型资源超过读取预算", top["slot"])) {
			meta["stockTop"] = top
		}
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
