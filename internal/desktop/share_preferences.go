package desktop

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
)

type SharePreferences struct {
	Organize json.RawMessage          `json:"organize"`
	Recent   map[string][]string      `json:"recent"`
	Baseline string                   `json:"baseline"`
	Package  *SharePackagePreferences `json:"package,omitempty"`
}

type SharePackagePreferences struct {
	ExcludeGPack  bool `json:"exclude_g_pack"`
	ExcludeHFPack bool `json:"exclude_hf_pack"`
}

func (a *App) ShareGetPreferences() (SharePreferences, error) {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	prefs := SharePreferences{
		Organize: a.repository.legacy["share_organize_options"],
		Recent:   map[string][]string{},
		Baseline: modConfigString(a.repository.legacy, "g_pack_baseline_json"),
	}
	_ = json.Unmarshal(a.repository.legacy["share_organize_recent_paths"], &prefs.Recent)
	path := filepath.Join(a.repository.profile, "share-preferences.json")
	raw, err := os.ReadFile(path)
	if err == nil {
		err = json.Unmarshal(raw, &prefs)
	} else if os.IsNotExist(err) {
		err = nil
	}
	if err != nil {
		return SharePreferences{}, err
	}
	if info, err := os.Stat(prefs.Baseline); err != nil || !info.Mode().IsRegular() {
		prefs.Baseline = ""
	}
	prefs.Recent = shareRecentPaths(prefs.Recent)
	return prefs, nil
}

func shareRecentPaths(input map[string][]string) map[string][]string {
	recent := map[string][]string{}
	for _, key := range []string{"queue_source", "queue_output"} {
		seen := map[string]bool{}
		for _, candidate := range input[key] {
			path, err := sharePath(candidate)
			if err != nil {
				continue
			}
			if info, err := os.Stat(path); err != nil || !info.IsDir() {
				continue
			}
			marker := normalizedModKey(path)
			if seen[marker] {
				continue
			}
			seen[marker] = true
			recent[key] = append(recent[key], path)
			if len(recent[key]) >= 10 {
				break
			}
		}
	}
	return recent
}

func (a *App) ShareSavePreferences(prefs SharePreferences) error {
	a.share.mu.Lock()
	defer a.share.mu.Unlock()
	if !json.Valid(prefs.Organize) {
		return errors.New("整理设置格式无效")
	}
	prefs.Recent = shareRecentPaths(prefs.Recent)
	prefs.Baseline = strings.TrimSpace(prefs.Baseline)
	filePath := filepath.Join(a.repository.profile, "share-preferences.json")
	if err := os.MkdirAll(filepath.Dir(filePath), 0o700); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(filePath), ".share-prefs-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	enc := json.NewEncoder(f)
	enc.SetIndent("", "  ")
	err = enc.Encode(prefs)
	if err == nil {
		err = f.Sync()
	}
	err = errors.Join(err, f.Close())
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), filePath)
}

func (a *App) ShareValidateBaseline(path string) error {
	if path == "" {
		_, err := shareBaselines(SharePackageOptions{ExcludeBaseline: true})
		return err
	}
	_, err := shareGUIDBaseline(path)
	return err
}
