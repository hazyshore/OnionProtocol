package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type accessoryBinding struct {
	File     string      `json:"file"`
	Renderer string      `json:"renderer"`
	Mesh     string      `json:"mesh"`
	Joints   []string    `json:"joints"`
	Bind     [][]float64 `json:"bind"`
	Position []byte      `json:"position"`
	Normal   []byte      `json:"normal"`
}

type accessoryMesh struct {
	Name           string
	Object         string
	RendererSource struct{ File, PathID string }
	PreviewPart    struct {
		Role      string
		PartIndex int
	}
	Skinning struct{ Mode string }
}

func (b accessoryBinding) valid() bool {
	if b.File == "" || b.Renderer == "" || b.Mesh == "" || len(b.Joints) == 0 || len(b.Joints) > 256 || len(b.Joints) != len(b.Bind) {
		return false
	}
	if len(b.Position) == 0 || len(b.Position)%12 != 0 || len(b.Position) != len(b.Normal) || len(b.Position) > 65536*12 {
		return false
	}
	for i, j := range b.Joints {
		if j == "" || len(j) > 512 || len(b.Bind[i]) != 16 {
			return false
		}
	}
	return true
}

// An accessory can deliberately use an eyewear slot for a full-body garment.
// Resolve only rendNormal entries on the same GameObject as ChaAccessoryClothes.
// The helper receives bytes on stdin and never executes embedded MonoBehaviours.
func readAccessoryBinding(ctx context.Context, exe, mods string, part modelFields) ([]accessoryBinding, error) {
	data, err := readAccessoryData(ctx, exe, mods, part)
	if err != nil || len(data) == 0 {
		return nil, err
	}
	var rows []accessoryBinding
	if len(data) > 3<<20 || json.Unmarshal(data, &rows) != nil || len(rows) > 24 {
		return nil, fmt.Errorf("invalid binding data")
	}
	for _, row := range rows {
		if !row.valid() {
			return nil, fmt.Errorf("invalid binding shape")
		}
	}
	return rows, nil
}

func readAccessoryData(ctx context.Context, exe, mods string, part modelFields, args ...string) ([]byte, error) {
	path, _ := part["path"].(string)
	bundle, _ := part["bundle"].(string)
	if path == "" || bundle == "" {
		return nil, nil
	}
	file, err := modOpenIndexed(ModRow{Root: mods, Path: path})
	if err != nil {
		return nil, err
	}
	defer file.Close()
	st, err := file.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() != part["size"] || st.ModTime().UnixNano() != part["modified"] {
		return nil, fmt.Errorf("resource changed")
	}
	z, err := zip.NewReader(file, st.Size())
	if err != nil {
		return nil, err
	}
	for _, e := range z.File {
		if !strings.EqualFold(e.Name, bundle) {
			continue
		}
		const limit = 96 << 20
		large := e.UncompressedSize64 > limit
		const maxRootBundle = 352 << 20
		if large && (len(args) == 0 || args[0] != "--roots" || e.UncompressedSize64 > maxRootBundle) {
			return nil, fmt.Errorf("bundle too large")
		}
		src, err := e.Open()
		if err != nil {
			return nil, err
		}
		defer src.Close()
		// Send the selection as data, not a file path or command-line switch.
		var prefabs string
		if len(args) == 2 && args[0] == "--roots" {
			prefabs, args = args[1], args[:1]
		}
		cmd := upgradeHiddenCommand(ctx, exe, args...)
		if len(args) == 1 && args[0] == "--roots" {
			cmd.Env = append(cmd.Environ(), "ONION_SELECTED_PREFABS="+prefabs)
		}
		cmd.Dir = filepath.Dir(exe)
		if large {
			// Unity 5.6 raw bundles often include large inline textures.
			// Reuse the bounded LZ4 stream packer, retaining every object ID.
			packed, err := packRawUnityBlocks(ctx, src, e.UncompressedSize64, maxRootBundle)
			if err != nil || len(packed) > limit {
				return nil, fmt.Errorf("unsupported accessory bundle")
			}
			cmd.Stdin = bytes.NewReader(packed)
		} else {
			cmd.Stdin = io.LimitReader(src, limit+1)
		}
		return cmd.Output()
	}
	return nil, nil
}

func (a *App) recoverAccessoryBindings(ctx context.Context, character modelFields, meshes []accessoryMesh, warnings []string) []accessoryBinding {
	if character["game"] != "KK" || !strings.Contains(strings.Join(warnings, "\n"), "饰品服装绑定") {
		return nil
	}
	dir := unityExecutableDir()
	if dir == "" {
		return nil
	}
	exe := filepath.Join(dir, "OnionBindings", "OnionBindings.exe")
	if info, err := os.Lstat(exe); err != nil || !info.Mode().IsRegular() {
		return nil
	}
	needed := map[int]bool{}
	for _, m := range meshes {
		if m.PreviewPart.Role == "accessory" && m.Skinning.Mode == "serialized-rest-pose" {
			needed[m.PreviewPart.PartIndex] = true
		}
	}
	mods := a.repository.configuredPath("kk_mods")
	if mods == "" {
		mods = filepath.Join(a.repository.configuredPath("kk_root"), "mods")
	}
	limited, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	seen := map[string]bool{}
	var result []accessoryBinding
	total := 0
	parts, _ := character["pieces"].([]modelFields)
	for _, p := range parts {
		if limited.Err() != nil || len(seen) >= 4 {
			break
		}
		index, ok := p["index"].(int)
		if !ok || !needed[index] || p["role"] != "accessory" {
			continue
		}
		path, _ := p["path"].(string)
		bundle, _ := p["bundle"].(string)
		key := path + "\x00" + bundle
		if path == "" || bundle == "" || seen[key] {
			continue
		}
		seen[key] = true
		rows, err := readAccessoryBinding(limited, exe, mods, p)
		if err != nil {
			continue
		}
		for _, row := range rows {
			total += len(row.Position)
			if total > 65536*12 {
				return result
			}
			result = append(result, row)
		}
	}
	return result
}
