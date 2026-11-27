package desktop

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math/rand/v2"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

type ArchivePackOptions struct {
	Password     string `json:"password"`
	Onion        bool   `json:"onion"`
	KeyMode      string `json:"key_mode"`
	Layers       int    `json:"layers"`
	Volume       string `json:"volume"`
	Level        int    `json:"level"`
	Method       string `json:"method"`
	Dictionary   string `json:"dictionary"`
	Word         int    `json:"word"`
	Solid        string `json:"solid"`
	Threads      int    `json:"threads"`
	UseMediaName bool   `json:"use_media_name"`
	PlainCopy    bool   `json:"plain_copy"`
	RemoveMedia  bool   `json:"remove_media"`
}

var archiveToolSize = regexp.MustCompile(`^[1-9][0-9]{0,5}\s*[KMG]B?$`)
var archiveMediaPartSuffix = regexp.MustCompile(`(?i)(?:[_\-\s]*part\s*\d+)+$`)

func archiveSizeSwitch(value string) (string, bool) {
	value = strings.ToUpper(strings.TrimSpace(value))
	if !archiveToolSize.MatchString(value) {
		return "", false
	}
	return strings.ToLower(strings.ReplaceAll(strings.TrimSuffix(value, "B"), " ", "")), true
}

func archiveCompressionArgs(o ArchivePackOptions) ([]string, error) {
	if o.Level < 0 || o.Level > 9 || o.Threads < 1 || o.Threads > 512 || strings.ContainsAny(o.Password, "\x00\r\n") {
		return nil, errors.New("压缩参数无效")
	}
	volume, valid := archiveSizeSwitch(o.Volume)
	if !valid {
		return nil, errors.New("分卷大小无效")
	}
	args := []string{fmt.Sprintf("-mx=%d", o.Level), fmt.Sprintf("-mmt=%d", o.Threads), "-v" + volume}
	if o.Level > 0 {
		if !slices.Contains([]string{"LZMA2", "LZMA", "PPMd", "BZip2"}, o.Method) {
			return nil, errors.New("压缩方法无效")
		}
		args = append(args, "-m0="+strings.ToLower(o.Method))
		if o.Method == "LZMA" || o.Method == "LZMA2" {
			dict, valid := archiveSizeSwitch(o.Dictionary)
			if !valid || o.Word < 8 || o.Word > 273 {
				return nil, errors.New("压缩字典或单词大小无效")
			}
			args = append(args, "-md="+dict, "-mfb="+strconv.Itoa(o.Word))
		}
		solid := map[string]string{"non_solid": "off", "solid": "on"}[o.Solid]
		if solid == "" {
			solid, valid = archiveSizeSwitch(o.Solid)
			if !valid {
				return nil, errors.New("固实大小无效")
			}
		}
		args = append(args, "-ms="+solid)
	}
	return args, nil
}

func archiveMediaFile(name string) bool {
	return slices.Contains([]string{".jpeg", ".jpg", ".png", ".gif", ".mp4", ".mp3", ".wav", ".avi", ".bmp"}, strings.ToLower(filepath.Ext(name)))
}

func archiveCarrierPool(dir string) ([]shareInputFile, error) {
	if dir == "" {
		return nil, nil
	}
	files, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	var pool []shareInputFile
	for _, file := range files {
		ext := strings.ToLower(filepath.Ext(file.Name()))
		if !file.Type().IsRegular() || !slices.Contains([]string{".jpeg", ".jpg", ".png", ".gif", ".mp4", ".mp3"}, ext) {
			continue
		}
		if candidate, err := shareSingleFile(filepath.Join(dir, file.Name())); err == nil {
			pool = append(pool, candidate)
		}
	}
	if len(pool) == 0 {
		return nil, errors.New("素材池没有可用的媒体文件")
	}
	return pool, nil
}

func archiveCopyNew(ctx context.Context, source, target string) error {
	input, err := shareSingleFile(source)
	if err != nil {
		return err
	}
	return shareWriteNew(target, func(out *os.File) error {
		from, err := input.open()
		if err != nil {
			return err
		}
		defer from.Close()
		n, err := io.Copy(out, shareReader{ctx, from})
		if err == nil && n != input.info.Size() {
			err = errors.New("文件在复制时发生变化")
		}
		return errors.Join(err, ctx.Err())
	})
}

func wrapArchiveVolume(ctx context.Context, tool, source, target string, cover shareInputFile) error {
	// V2 carves the stored payload directly from the ZIP local header, so
	// the header must contain its final sizes even when ZIP64 is required.
	work, err := os.MkdirTemp(filepath.Dir(source), ".archive-wrapper-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(work)
	wrapped := filepath.Join(work, "volume.zip")
	if _, err := runArchiveTool(ctx, tool, filepath.Dir(source), "a", "-tzip", "-mx0", "-bso0", "-bsp0", "--", wrapped, filepath.Base(source)); err != nil {
		return err
	}
	payload, err := shareSingleFile(wrapped)
	if err != nil {
		return err
	}
	return shareWriteNew(target, func(out *os.File) error {
		media, err := cover.open()
		if err != nil {
			return err
		}
		defer media.Close()
		coverSize, err := io.Copy(out, shareReader{ctx, media})
		if err != nil {
			return err
		}
		if coverSize != cover.info.Size() {
			return errors.New("素材文件在复制时发生变化")
		}
		in, err := payload.open()
		if err != nil {
			return err
		}
		defer in.Close()
		copied, err := io.Copy(out, shareReader{ctx, in})
		if err == nil && copied != payload.info.Size() {
			err = errors.New("媒体封装中的分卷大小不匹配")
		}
		return errors.Join(err, ctx.Err())
	})
}

func archiveVolumes(ctx context.Context, tool, source, stage, name string, options ArchivePackOptions, pass string) ([]string, error) {
	args, err := archiveCompressionArgs(options)
	if err != nil {
		return nil, err
	}
	command := append([]string{"a", "-t7z", "-y", "-bso0", "-bsp0"}, args...)
	if pass != "" {
		command = append(command, archivePasswordArg(pass), "-mhe=on")
	}
	target := filepath.Join(stage, name+".7z")
	if _, err = runArchiveTool(ctx, tool, filepath.Dir(source), append(command, "--", target, filepath.Base(source))...); err != nil {
		return nil, err
	}
	files, err := os.ReadDir(stage)
	if err != nil {
		return nil, err
	}
	var volumes []string
	for _, file := range files {
		if file.Type().IsRegular() && strings.HasPrefix(file.Name(), name+".7z.") {
			volumes = append(volumes, filepath.Join(stage, file.Name()))
		}
	}
	if len(volumes) == 0 {
		return nil, errors.New("7-Zip 没有生成压缩分卷")
	}
	for i, path := range volumes {
		if !strings.HasSuffix(path, fmt.Sprintf(".%03d", i+1)) {
			return nil, errors.New("压缩分卷编号不连续")
		}
	}
	if _, err = runArchiveTool(ctx, tool, "", "t", "-sccUTF-8", archivePasswordArg(pass), "--", volumes[0]); err != nil {
		return nil, errors.New("生成的压缩分卷未通过完整性校验")
	}
	return volumes, nil
}

func verifyArchiveSource(source string) error {
	return filepath.WalkDir(source, func(_ string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("待打包文件夹内包含链接")
		}
		if !entry.IsDir() && !entry.Type().IsRegular() {
			return errors.New("待打包文件夹内包含特殊文件")
		}
		return nil
	})
}

func runPackFolder(ctx context.Context, tool, source, root, image string, options ArchivePackOptions, pool *[]shareInputFile) (string, string, error) {
	if err := verifyArchiveSource(source); err != nil {
		return "", "", err
	}
	if err := shareSeparated(source, root); err != nil {
		return "", "", err
	}
	work, err := os.MkdirTemp(root, ".onion-pack-")
	if err != nil {
		return "", "", err
	}
	defer os.RemoveAll(work)
	uncommitted := filepath.Join(work, "output")
	if err = os.Mkdir(uncommitted, 0o700); err != nil {
		return "", "", err
	}
	name := shareSafeName(filepath.Base(source))
	pass := options.Password
	if options.Onion {
		pass = ""
	}
	volumes, err := archiveVolumes(ctx, tool, source, work, name, options, pass)
	if err != nil {
		return "", "", err
	}
	if options.PlainCopy && (options.Onion || pass != "") {
		clearParts := volumes
		if pass != "" {
			clearParts, err = archiveVolumes(ctx, tool, source, work, name+"_plain", options, "")
			if err != nil {
				return "", "", err
			}
		}
		for _, path := range clearParts {
			part := strings.TrimPrefix(filepath.Base(path), name)
			part = strings.TrimPrefix(part, "_plain")
			if err := archiveCopyNew(ctx, path, filepath.Join(uncommitted, name+"_plain"+part)); err != nil {
				return "", "", err
			}
		}
	}
	carriers := *pool
	if options.RemoveMedia {
		carriers = slices.Clone(carriers)
		rand.Shuffle(len(carriers), func(i, j int) { carriers[i], carriers[j] = carriers[j], carriers[i] })
	}
	var used []shareInputFile
	if len(carriers) == 0 {
		return "", "", errors.New("素材池中没有可用的媒体文件")
	} else {
		layers := options.Layers
		if options.Onion {
			layers = 1
		}
		if layers < 1 || layers > 4 || options.RemoveMedia && len(carriers) < len(volumes)*layers {
			return "", "", errors.New("伪装层数无效或素材数量不足")
		}
		pkg, err := onionRandom(18)
		if err != nil {
			return "", "", err
		}
		for i, path := range volumes {
			for layer := 1; layer <= layers; layer++ {
				index := i*layers + layer - 1
				if !options.RemoveMedia {
					index = rand.IntN(len(carriers))
				}
				cover := carriers[index]
				if layer > 1 {
					nested := filepath.Join(work, fmt.Sprintf("nested_L%d_%d.7z", layer, i+1))
					args := []string{"a", "-t7z", "-mx0", "-bso0", "-bsp0"}
					if pass != "" {
						args = append(args, archivePasswordArg(pass), "-mhe=on")
					}
					if _, err := runArchiveTool(ctx, tool, filepath.Dir(path), append(args, "--", nested, filepath.Base(path))...); err != nil {
						return "", "", err
					}
					path = nested
				}
				ext := filepath.Ext(cover.rel)
				target := filepath.Join(work, fmt.Sprintf("shell_L%d_%d%s", layer, i+1, ext))
				if layer == layers {
					stem := name
					part := fmt.Sprintf("_part%d", i+1)
					if options.UseMediaName {
						stem = strings.Trim(archiveMediaPartSuffix.ReplaceAllString(strings.TrimSuffix(cover.rel, ext), ""), " _-")
						if stem == "" {
							stem = "disguised"
						}
						if i == 0 {
							part = ""
						}
					}
					target, err = archiveUniquePath(filepath.Join(uncommitted, shareSafeName(stem)+part+ext))
					if err != nil {
						return "", "", err
					}
				}
				if options.Onion {
					err = sealArchiveOnion(ctx, path, cover.path(), target, work, onionFooter{Mode: options.KeyMode, Package: pkg, Part: i + 1, Count: len(volumes)}, options.Password, image)
				} else {
					err = wrapArchiveVolume(ctx, tool, path, target, cover)
				}
				if err != nil {
					return "", "", err
				}
				used = append(used, cover)
				path = target
			}
		}
	}
	if err := publishArchiveOutput(ctx, uncommitted, root); err != nil {
		return "", "", err
	}
	if !options.RemoveMedia {
		return root, "", nil
	}
	*pool = carriers[len(used):]
	failed := 0
	for _, cover := range used {
		if !archiveRemoveUnchanged(cover) {
			failed++
		}
	}
	warning := ""
	if failed > 0 {
		warning = fmt.Sprintf("%d 个素材未能移除", failed)
	}
	return root, warning, nil
}

func archiveRemoveUnchanged(input shareInputFile) bool {
	info, err := os.Lstat(input.path())
	return err == nil && info.Mode().IsRegular() && os.SameFile(info, input.info) &&
		info.Size() == input.info.Size() && info.ModTime().Equal(input.info.ModTime()) && os.Remove(input.path()) == nil
}
