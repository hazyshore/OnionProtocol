package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type ArchiveSettings struct {
	Unpack string `json:"out_unpack"`
	Pack   string `json:"out_pack"`
	Media  string `json:"media_pool"`
	Source bool   `json:"unpack_output_to_source"`
}

func (s ArchiveSettings) output(mode string) string {
	if mode == "pack" {
		return s.Pack
	}
	return s.Unpack
}

func (s *archiveState) settings() (ArchiveSettings, error) {
	var out ArchiveSettings
	if err := readJSON(s.file, &out); err == nil {
		return out, nil
	} else if !errors.Is(err, os.ErrNotExist) {
		return out, errors.New("无法读取 V3 解包与打包目录")
	}
	readArchiveLegacy(s.legacy, &out)
	if exe, err := os.Executable(); err == nil {
		out.Unpack = upgradeFirst(out.Unpack, filepath.Join(filepath.Dir(exe), "Unpacked_Output"))
		out.Pack = upgradeFirst(out.Pack, filepath.Join(filepath.Dir(exe), "Packed_Output"))
		if cwd, err := os.Getwd(); err == nil {
			if sameModPath(out.Unpack, filepath.Join(cwd, "wenjian")) {
				out.Unpack = filepath.Join(filepath.Dir(exe), "Unpacked_Output")
			}
			if sameModPath(out.Pack, filepath.Join(cwd, "packed_output")) {
				out.Pack = filepath.Join(filepath.Dir(exe), "Packed_Output")
			}
		}
	}
	return out, nil
}

func readArchiveLegacy(files []string, target any) {
	for _, name := range files {
		raw, err := os.ReadFile(name)
		if err != nil {
			continue
		}
		err = json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), target)
		clear(raw)
		if err == nil {
			return
		}
	}
}

func (a *App) ArchiveGetSettings() (ArchiveSettings, error) {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	return a.archive.settings()
}

func (a *App) ArchiveSaveSettings(input ArchiveSettings) (ArchiveSettings, error) {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	return a.saveArchiveSettingsLocked(input)
}

func (a *App) saveArchiveSettingsLocked(input ArchiveSettings) (ArchiveSettings, error) {
	if a.archive.cancel != nil {
		return ArchiveSettings{}, errors.New("请等待解包或打包任务结束")
	}
	for _, path := range []*string{&input.Unpack, &input.Pack, &input.Media} {
		*path = strings.TrimSpace(*path)
		if *path == "" {
			continue
		}
		if !filepath.IsAbs(*path) || filepath.Clean(*path) == filepath.VolumeName(*path)+`\` {
			return ArchiveSettings{}, errors.New("请选择有效的绝对目录，不能使用盘符根目录")
		}
		*path = filepath.Clean(*path)
	}
	stage, err := stageJSON(a.archive.file, input)
	if err != nil {
		return ArchiveSettings{}, err
	}
	defer os.Remove(stage)
	if err := os.Rename(stage, a.archive.file); err != nil {
		return ArchiveSettings{}, err
	}
	a.logs.add("解包 / 打包", "已保存输出目录和素材池设置")
	return input, nil
}

func (a *App) ArchiveChooseLocation(kind string, current string) (string, error) {
	titles := map[string]string{"unpack": "选择解包输出目录", "pack": "选择打包输出目录", "media": "选择素材池目录"}
	if titles[kind] == "" {
		return "", errors.New("目录用途无效")
	}
	<-a.ready
	if stat, err := os.Stat(current); err != nil || !stat.IsDir() || !filepath.IsAbs(current) {
		current = ""
	}
	return a.openDirectoryDialog(runtime.OpenDialogOptions{Title: titles[kind], DefaultDirectory: current})
}

func (a *App) ArchiveOpenOutput(mode string) error {
	if !archiveModeValid(mode) {
		return errors.New("输出用途无效")
	}
	settings, err := a.ArchiveGetSettings()
	if err != nil {
		return err
	}
	path := settings.output(mode)
	if !filepath.IsAbs(path) {
		return errors.New("请先配置输出目录")
	}
	if err := os.MkdirAll(path, 0o700); err != nil {
		return err
	}
	return a.ShareOpenFolder(path)
}

type ArchiveImage struct {
	Path        string `json:"path"`
	Name        string `json:"name"`
	Fingerprint string `json:"fingerprint"`
	Preview     []byte `json:"preview,omitempty"`
}

func (a *App) ArchiveChooseImage() (*ArchiveImage, error) {
	<-a.ready
	path, err := a.openFileDialog(runtime.OpenDialogOptions{
		Title:   "选择原始图片密钥",
		Filters: []runtime.FileFilter{{DisplayName: "图片", Pattern: "*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp;*.tiff"}},
	})
	if err != nil || path == "" {
		return nil, err
	}
	return archiveImageInfo(a.ctx, path)
}

func (a *App) ArchiveImageInfo(path string) (*ArchiveImage, error) {
	ctx := a.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	return archiveImageInfo(ctx, path)
}

func archiveImageInfo(ctx context.Context, path string) (*ArchiveImage, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return nil, err
	}
	file, err := input.open()
	if err != nil {
		return nil, err
	}
	defer file.Close()
	hash := sha256.New()
	if _, err := io.Copy(hash, shareReader{ctx, file}); err != nil {
		return nil, err
	}
	result := ArchiveImage{Path: input.path(), Name: input.rel, Fingerprint: hex.EncodeToString(hash.Sum(nil))}
	if input.info.Size() <= 2<<20 {
		if _, err := file.Seek(0, io.SeekStart); err == nil {
			result.Preview, _ = io.ReadAll(io.LimitReader(file, 2<<20))
		}
	}
	return &result, nil
}
