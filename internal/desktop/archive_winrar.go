package desktop

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func (s *archiveState) legacyTools() map[string]string {
	var source struct {
		Tools map[string]string `json:"tool_paths"`
	}
	readArchiveLegacy(s.legacy, &source)
	return source.Tools
}

func extractArchiveWithRepair(ctx context.Context, tool, repair, target, source, name string, unlock *archiveUnlock) (string, error) {
	first := unlock.extract(ctx, tool, target, source, name)
	if first == nil || repair == "" || ctx.Err() != nil || errors.Is(first, errArchivePasswordSkipped) {
		return "", first
	}
	rebuilt := rebuildArchive(ctx, repair, filepath.Dir(target), source, name)
	if rebuilt == "" {
		return "", first
	}
	if err := unlock.extract(ctx, tool, target, rebuilt, name); err != nil {
		return rebuilt, err
	}
	return "", nil
}

func rebuildArchive(ctx context.Context, tool, staging, source, name string) string {
	dir, err := os.MkdirTemp(staging, ".archive-repair-")
	if err != nil {
		return ""
	}
	name = filepath.Base(name)
	stem := strings.TrimSuffix(name, filepath.Ext(name))
	if stem == "" {
		stem = name
	}
	stem += "_temp"
	// WinRAR works on private copies. Try the ZIP and RAR names used by V2.
	repairCtx, cancel := context.WithTimeout(ctx, 20*time.Minute)
	defer cancel()
	for _, ext := range []string{".zip", ".rar"} {
		if repairCtx.Err() != nil {
			break
		}
		input := filepath.Join(dir, stem+ext)
		if err := archiveCopyNew(repairCtx, source, input); err != nil {
			break
		}
		cmd := upgradeHiddenCommand(repairCtx, tool, "r", "-y", "-p-", "-ibck", "-inul", input, dir+string(os.PathSeparator))
		cmd.Dir = dir
		_ = cmd.Run()
		if ctx.Err() != nil {
			break
		}
		for _, prefix := range []string{"rebuilt.", "fixed."} {
			candidate := filepath.Join(dir, prefix+filepath.Base(input))
			if info, err := os.Lstat(candidate); err == nil && info.Mode().IsRegular() {
				return candidate
			}
		}
	}
	return ""
}
