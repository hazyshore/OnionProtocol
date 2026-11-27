package desktop

import (
	"context"
	"errors"
	"io"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

func upgradeIsSeven(file string) bool {
	switch strings.ToLower(filepath.Ext(file)) {
	case ".7z", ".rar":
		return true
	}
	return false
}

func (a *App) upgradeSevenFiles(ctx context.Context, file, prefix string, recursive bool) ([]upgradeRemote, error) {
	binary := a.upgradeHelper("7zip")
	if binary == "" {
		return nil, errors.New("找不到用于读取 7z 或 RAR 的 7-Zip 组件")
	}
	ctx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	cmd := upgradeHiddenCommand(ctx, binary, "l", "-slt", "-ba", "-sccUTF-8", "--", file)
	cmd.Stdin = strings.NewReader("")
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	data, err := upgradeReadLimited(pipe, upgradeMaxData)
	if err != nil {
		_ = cmd.Process.Kill()
	}
	if wait := cmd.Wait(); err != nil || wait != nil {
		return nil, errors.New("无法查看压缩包内的更新文件")
	}
	fields := map[string]string{}
	var result []upgradeRemote
	for _, line := range strings.Split(string(data)+"\n\n", "\n") {
		if key, value, ok := strings.Cut(strings.TrimSpace(line), " = "); ok {
			fields[strings.ToLower(key)] = value
			continue
		}
		entry := fields
		fields = map[string]string{}
		if entry["path"] == "" || entry["folder"] == "+" || strings.HasPrefix(entry["attributes"], "D") || entry["symbolic link"] != "" || entry["hard link"] != "" {
			continue
		}
		name, err := upgradeRelative(entry["path"], false)
		if err != nil {
			return nil, err
		}
		relative, ok := upgradeUnderPrefix(name, prefix)
		if !ok || relative == "" || !recursive && strings.Contains(relative, "/") {
			continue
		}
		size, err := strconv.ParseInt(entry["size"], 10, 64)
		if err != nil || size < 0 || size > upgradeMaxFile {
			continue
		}
		modified, _ := time.ParseInLocation("2006-01-02 15:04:05", entry["modified"], time.Local)
		result = append(result, upgradeRemote{Path: relative, URL: upgradeArchiveURL(file, entry["path"]), Size: size, Modified: upgradeTime(modified), CRC: upgradeCRC("0x" + entry["crc"])})
	}
	return result, nil
}

func (a *App) upgradeSevenOpen(ctx context.Context, file, member string) (io.ReadCloser, error) {
	binary := a.upgradeHelper("7zip")
	if binary == "" || !filepath.IsAbs(file) {
		return nil, errors.New("无法打开 7z 或 RAR 更新源")
	}
	if _, err := upgradeRelative(member, false); err != nil {
		return nil, err
	}
	cmd := upgradeHiddenCommand(ctx, binary, "e", "-so", "-spd", "-sccUTF-8", "--", file, member)
	cmd.Stdin = strings.NewReader("")
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		pipe.Close()
		return nil, err
	}
	return &upgradeProcessStream{pipe: pipe, cmd: cmd, failure: "无法从压缩包读取所选文件"}, nil
}
