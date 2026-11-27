package desktop

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

type ArchivePreferences struct {
	Unpack      ArchiveUnpackOptions `json:"unpack"`
	Pack        ArchivePackOptions   `json:"pack"`
	UnpackImage string               `json:"unpack_image"`
	PackImage   string               `json:"pack_image"`
	ClearQueue  bool                 `json:"clear_queue"`
}

func (s *archiveState) preferencePath() string {
	return filepath.Join(filepath.Dir(s.file), "archive-preferences.json")
}

func importArchivePreferences(paths []string) ArchivePreferences {
	prefs := ArchivePreferences{
		Unpack: ArchiveUnpackOptions{Passwords: []string{}, Preserve: true},
		Pack: ArchivePackOptions{KeyMode: "password", Layers: 1, Volume: "4G", Level: 5, Method: "LZMA2",
			Dictionary: "32 MB", Word: 32, Solid: "8 GB", Threads: 20},
	}
	var values map[string]json.RawMessage
	readArchiveLegacy(paths, &values)
	defer func() {
		for _, raw := range values {
			clear(raw)
		}
	}()
	for key, target := range map[string]any{
		"passwords": &prefs.Unpack.Passwords, "keep_temp": &prefs.Unpack.KeepTemp,
		"unpack_preserve_relative_paths": &prefs.Unpack.Preserve, "clear_unpack_queue_done": &prefs.ClearQueue,
		"unpack_image_key": &prefs.UnpackImage, "pack_image_key": &prefs.PackImage,
		"pack_pwd": &prefs.Pack.Password, "pack_onion_encrypt": &prefs.Pack.Onion,
		"pack_export_plain_copy": &prefs.Pack.PlainCopy, "pack_key_mode": &prefs.Pack.KeyMode,
		"pack_vol": &prefs.Pack.Volume, "pack_dict_size": &prefs.Pack.Dictionary, "pack_method": &prefs.Pack.Method,
		"pack_solid_block": &prefs.Pack.Solid, "pack_use_media_name": &prefs.Pack.UseMediaName,
		"pack_remove_used_media": &prefs.Pack.RemoveMedia,
	} {
		if raw := values[key]; len(raw) > 0 {
			_ = json.Unmarshal(raw, target)
		}
	}
	for key, target := range map[string]*int{
		"pack_level": &prefs.Pack.Level, "pack_layers": &prefs.Pack.Layers,
		"pack_thread_count": &prefs.Pack.Threads, "pack_word_size": &prefs.Pack.Word,
	} {
		var asText string
		if json.Unmarshal(values[key], &asText) == nil {
			trimmed := strings.TrimSpace(asText)
			numeric, _, _ := strings.Cut(trimmed, " ")
			if number, err := strconv.Atoi(numeric); err == nil {
				*target = number
			}
		} else {
			_ = json.Unmarshal(values[key], target)
		}
	}
	switch strings.ToLower(strings.ReplaceAll(prefs.Pack.KeyMode, " ", "")) {
	case "图片", "image":
		prefs.Pack.KeyMode = "image"
	case "图片+密码", "image+password", "imagepassword":
		prefs.Pack.KeyMode = "image+password"
	case "无密码", "builtin", "none":
		prefs.Pack.KeyMode = "builtin"
	default:
		prefs.Pack.KeyMode = "password"
	}
	switch prefs.Pack.Solid {
	case "非固实":
		prefs.Pack.Solid = "non_solid"
	case "固实":
		prefs.Pack.Solid = "solid"
	}
	return prefs
}

func (a *App) ArchiveGetPreferences() (ArchivePreferences, error) {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	var protected []byte
	if err := readJSON(a.archive.preferencePath(), &protected); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return importArchivePreferences(a.archive.legacy), nil
		}
		return ArchivePreferences{}, errors.New("无法读取解包 / 打包选项")
	}
	raw, err := windowsUserData(protected, false, "")
	if err != nil {
		return ArchivePreferences{}, errors.New("当前 Windows 用户无法读取已保存的解包 / 打包选项")
	}
	defer clear(raw)
	var out ArchivePreferences
	if err := json.Unmarshal(raw, &out); err != nil {
		return out, errors.New("解包 / 打包选项格式无效")
	}
	out.Unpack.DeleteSource = false
	return out, nil
}

func (a *App) ArchiveSavePreferences(input ArchivePreferences) error {
	input.Unpack.DeleteSource = false
	raw, err := json.Marshal(input)
	if err != nil {
		return err
	}
	defer clear(raw)
	protected, err := windowsUserData(raw, true, "OnionProtocol Archive Preferences")
	if err != nil {
		return errors.New("无法保护解包 / 打包选项")
	}
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	file := a.archive.preferencePath()
	staged, err := stageJSON(file, protected)
	if err != nil {
		return err
	}
	defer os.Remove(staged)
	return os.Rename(staged, file)
}
