package desktop

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"math"
	"os"
	"path/filepath"
	"slices"
)

// Native adapters use fixed names. Other selections use content-bound keys.
var unityPluginDefaults = []string{"api", "material", "bones", "color"}
var unityPluginKeys = []string{"api", "material", "bones", "color", "bpc", "colliders"}

type UnityPluginChoices struct {
	Trusted    []string       `json:"trusted,omitempty"`
	Parameters []float64      `json:"parameters,omitempty"`
	Enabled    []string       `json:"enabled"`
	Links      map[string]int `json:"links"`
}

func (p UnityPluginChoices) validate() error {
	if len(p.Trusted) > 128 {
		return errors.New("请清理旧的插件授权")
	}
	seenTrust := map[string]bool{}
	for _, token := range p.Trusted {
		if _, err := hex.DecodeString(token); len(token) != 64 || err != nil || seenTrust[token] {
			return errors.New("无效或重复的预览组件授权")
		}
		seenTrust[token] = true
	}
	if len(p.Parameters) != 0 && len(p.Parameters) != 4 {
		return errors.New("物理参数数量无效")
	}
	for _, n := range p.Parameters {
		if math.IsNaN(n) || n < 0 || n > 1 {
			return errors.New("物理参数应介于 0 和 1 之间")
		}
	}
	for key, group := range p.Links {
		if (!isLocalPluginKey(key) && !slices.Contains(unityPluginKeys, key)) || group < 0 || group > 99 {
			return errors.New("未知的 Unity 插件组")
		}
	}
	seen := map[string]bool{}
	for _, key := range p.Enabled {
		if seen[key] || (!isLocalPluginKey(key) && !slices.Contains(unityPluginKeys, key)) {
			return errors.New("未知或重复的 Unity 插件")
		}
		seen[key] = true
	}
	if (seen["material"] || seen["bones"] || seen["bpc"] || seen["colliders"]) && !seen["api"] {
		return errors.New("请同时启用角色扩展组件")
	}
	states := map[int]bool{}
	for key, group := range p.Links {
		if group == 0 {
			continue
		}
		if v, ok := states[group]; ok && seen[key] != v {
			return errors.New("同一联动组的插件需要一起启停")
		}
		states[group] = seen[key]
	}
	return nil
}

func (a *App) unityPrefsPath(game string) (string, error) {
	if game != "kk" && game != "kks" {
		return "", errors.New("请选择 KK 或 KKS")
	}
	return filepath.Join(a.repository.profile, "preview-plugins-"+game+".json"), nil
}

func (a *App) ModelUnityPluginDefaults(game string) (UnityPluginChoices, error) {
	var p UnityPluginChoices
	file, err := a.unityPrefsPath(game)
	if err != nil {
		return p, err
	}
	raw, err := os.ReadFile(file)
	if errors.Is(err, os.ErrNotExist) {
		return UnityPluginChoices{Enabled: slices.Clone(unityPluginDefaults), Links: map[string]int{}}, nil
	}
	if err != nil {
		return p, err
	}
	if err = json.Unmarshal(raw, &p); err != nil {
		return p, err
	}
	return p, p.validate()
}

func (a *App) ModelSaveUnityPluginDefaults(game string, p UnityPluginChoices) error {
	file, err := a.unityPrefsPath(game)
	if err != nil {
		return err
	}
	if err = p.validate(); err != nil {
		return err
	}
	if err = os.MkdirAll(a.repository.profile, 0700); err != nil {
		return err
	}
	raw, err := json.Marshal(p)
	if err != nil {
		return err
	}
	f, err := os.CreateTemp(a.repository.profile, ".preview-plugins-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(raw)
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), file)
}
