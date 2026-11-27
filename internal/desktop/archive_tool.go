package desktop

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"unicode"
)

type archiveOutputBuffer struct{ bytes.Buffer }

func (b *archiveOutputBuffer) Write(p []byte) (int, error) {
	if b.Len()+len(p) > 32<<20 {
		return 0, errors.New("压缩工具输出超过可处理范围")
	}
	return b.Buffer.Write(p)
}

func runArchiveTool(ctx context.Context, tool, dir string, args ...string) ([]byte, error) {
	cmd := upgradeHiddenCommand(ctx, tool, args...)
	cmd.Dir = dir
	var output, diagnostics archiveOutputBuffer
	cmd.Stdout, cmd.Stderr = &output, &diagnostics
	if err := cmd.Run(); err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		if cmd.ProcessState == nil {
			return nil, errors.New("无法启动 7-Zip，请检查压缩工具路径")
		}
		// Some tools print their arguments, including the archive password.
		// Classify the diagnostic without sending its text to callers.
		if cmd.ProcessState.ExitCode() == 2 && archivePasswordDiagnostic(diagnostics.String()) {
			return nil, errArchivePasswordRequired
		}
		return nil, fmt.Errorf("7-Zip 执行失败（退出码 %d）", cmd.ProcessState.ExitCode())
	}
	return output.Bytes(), nil
}

func archivePasswordDiagnostic(diagnostic string) bool {
	for line := range strings.SplitSeq(diagnostic, "\n") {
		line, detail, _ := strings.Cut(strings.ToLower(strings.TrimSpace(line)), " : ")
		if strings.HasPrefix(line, "error: ") && (detail == "cannot open encrypted archive. wrong password?" || detail == "can not open encrypted archive. wrong password?") {
			return true
		}
		switch line {
		case "cannot open encrypted archive. wrong password?",
			"can not open encrypted archive. wrong password?",
			"error: wrong password",
			"error: incorrect password",
			"error: data error in encrypted file. wrong password?",
			"error: crc failed in encrypted file. wrong password?",
			"error: password is not defined":
			return true
		}
	}
	return false
}

func archiveSafeMember(raw string) (string, error) {
	if strings.ContainsFunc(raw, unicode.IsControl) {
		return "", errors.New("压缩包内文件名含有控制字符")
	}
	normal := strings.TrimSuffix(strings.ReplaceAll(raw, "\\", "/"), "/")
	clean, err := upgradeRelative(normal, false)
	if err != nil || clean != normal {
		return "", errors.New("压缩包内文件路径无效")
	}
	return clean, nil
}

type archiveMember struct {
	name      string
	size      int64
	directory bool
}

func archiveListing(raw []byte) (map[string]archiveMember, error) {
	s := bufio.NewScanner(bytes.NewReader(raw))
	s.Buffer(make([]byte, 8192), 1<<20)
	rows := map[string]archiveMember{}
	properties := map[string]string{}
	finish := func() error {
		if len(properties) == 0 {
			return nil
		}
		rawPath, ok := properties["Path"]
		if !ok {
			return errors.New("7-Zip 文件列表格式无效")
		}
		name, err := archiveSafeMember(rawPath)
		if err != nil {
			return err
		}
		attr := properties["Attributes"]
		for _, key := range []string{"Symbolic Link", "Hard Link", "Alternate Stream", "Reparse Point"} {
			if value := properties[key]; value != "" && value != "-" {
				return errors.New("压缩包包含链接或备用数据流")
			}
		}
		attrWords := strings.Fields(attr)
		for _, word := range attrWords {
			if strings.HasPrefix(word, "lrw") || strings.HasPrefix(word, "lr-") || strings.HasPrefix(word, "L") {
				return errors.New("压缩包包含链接")
			}
		}
		directory := properties["Folder"] == "+" || strings.HasPrefix(attr, "D")
		size, err := strconv.ParseInt(properties["Size"], 10, 64)
		if err != nil || size < 0 {
			return errors.New("压缩包内文件大小无效")
		}
		key := strings.ToLower(name)
		if _, ok := rows[key]; ok {
			return errors.New("压缩包包含重复路径")
		}
		rows[key] = archiveMember{name, size, directory}
		clear(properties)
		return nil
	}
	for s.Scan() {
		line := strings.TrimSuffix(s.Text(), "\r")
		if line == "" {
			if err := finish(); err != nil {
				return nil, err
			}
			continue
		}
		key, value, ok := strings.Cut(line, " = ")
		if !ok || key == "" {
			return nil, errors.New("7-Zip 文件列表格式无效")
		}
		if _, exists := properties[key]; exists {
			return nil, errors.New("7-Zip 文件列表中存在重复字段")
		}
		properties[key] = value
	}
	if err := s.Err(); err != nil {
		return nil, err
	}
	if err := finish(); err != nil {
		return nil, err
	}
	for _, row := range rows {
		for parent := filepath.ToSlash(filepath.Dir(row.name)); parent != "."; parent = filepath.ToSlash(filepath.Dir(parent)) {
			if candidate, ok := rows[strings.ToLower(parent)]; ok && !candidate.directory {
				return nil, errors.New("压缩包内的文件与目录路径冲突")
			}
		}
	}
	return rows, nil
}

func archivePasswordArg(password string) string {
	if password == "" {
		return "-p-"
	}
	return "-p" + password
}

func verifyArchiveTree(dir string, rows map[string]archiveMember) error {
	visited := map[string]bool{}
	err := filepath.WalkDir(dir, func(path string, entry fs.DirEntry, err error) error {
		if err != nil || path == dir {
			return err
		}
		if entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
			return errors.New("解包输出中检测到链接")
		}
		rel, err := filepath.Rel(dir, path)
		if err != nil {
			return err
		}
		key := strings.ToLower(filepath.ToSlash(rel))
		item, ok := rows[key]
		if entry.IsDir() {
			if ok && !item.directory {
				return errors.New("解包输出类型与清单不一致")
			}
			visited[key] = true
			return nil
		}
		info, err := entry.Info()
		if err != nil || !ok || item.directory || !info.Mode().IsRegular() || info.Size() != item.size {
			return errors.New("解包输出与清单不一致")
		}
		visited[key] = true
		return nil
	})
	if err != nil {
		return err
	}
	for key := range rows {
		if !visited[key] {
			return errors.New("解包输出缺少清单文件")
		}
	}
	return nil
}

func extractArchive(ctx context.Context, tool, target, source string, passwords []string) error {
	var failure error
	for _, password := range passwords {
		if err := ctx.Err(); err != nil {
			return err
		}
		pass := archivePasswordArg(password)
		raw, err := runArchiveTool(ctx, tool, "", "l", "-slt", "-ba", "-sccUTF-8", pass, "--", source)
		if err != nil {
			failure = err
			continue
		}
		rows, err := archiveListing(raw)
		if err != nil {
			return err
		}
		if len(rows) == 0 {
			return errors.New("压缩包没有可提取的文件")
		}
		attempt, err := os.MkdirTemp(filepath.Dir(target), ".attempt-")
		if err != nil {
			return err
		}
		_, err = runArchiveTool(ctx, tool, attempt, "x", "-y", "-aoa", "-sccUTF-8", pass, "-o"+attempt, "--", source)
		if err == nil {
			err = verifyArchiveTree(attempt, rows)
			if err == nil {
				err = ctx.Err()
			}
			if err == nil {
				err = moveModNoReplace(attempt, target)
			}
			if err == nil {
				return nil
			}
			_ = os.RemoveAll(attempt)
			return err
		}
		_ = os.RemoveAll(attempt)
		failure = err
	}
	return fmt.Errorf("无法解包，请检查密码和分卷完整性：%w", failure)
}
