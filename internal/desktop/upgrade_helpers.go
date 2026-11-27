package desktop

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

func (a *App) upgradeHelper(kind string) string {
	if kind == "7zip" {
		return a.archiveSevenZipPath(a.archiveConfiguredTools())
	}
	names := map[string]string{"aria2": "aria2c.exe", "monotorrent": "OnionProtocol.MonoTorrentHost.exe", "megacmd": "MEGAcmdShell.exe", "plugin_metadata": "OnionProtocol.PluginMetadataHost.exe"}
	name := names[kind]
	if name == "" {
		return ""
	}
	keys := []string{kind + "_path", "mod_upgrade_" + kind + "_path"}
	var settings map[string]any
	_ = readUpgradeLegacySettings(a.repository, &settings)
	var candidates []string
	for _, key := range keys {
		value, _ := settings[key].(string)
		candidates = append(candidates, strings.TrimSpace(value), modConfigString(a.repository.legacy, key))
	}
	if executable, err := os.Executable(); err == nil {
		base := filepath.Dir(executable)
		candidates = append(candidates, filepath.Join(base, "tools", kind, name))
		for i := 0; i < 5; i++ {
			candidates = append(candidates, filepath.Join(base, "third_party", kind, name))
			parent := filepath.Dir(base)
			if parent == base {
				break
			}
			base = parent
		}
	}
	if wd, err := os.Getwd(); err == nil {
		candidates = append(candidates, filepath.Join(wd, "third_party", kind, name), filepath.Join(wd, "..", "third_party", kind, name))
	}
	if kind == "megacmd" {
		for _, env := range []string{"LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"} {
			if base := os.Getenv(env); filepath.IsAbs(base) {
				candidates = append(candidates, filepath.Join(base, "MEGAcmd", name))
			}
		}
	}
	if explicit, err := exec.LookPath(name); err == nil {
		candidates = append(candidates, explicit)
	}
	for _, file := range candidates {
		if !filepath.IsAbs(file) {
			continue
		}
		if info, err := os.Stat(file); err == nil && info.IsDir() {
			file = filepath.Join(file, name)
		}
		if info, err := os.Stat(file); err == nil && info.Mode().IsRegular() && strings.EqualFold(filepath.Ext(file), ".exe") {
			return filepath.Clean(file)
		}
	}
	return ""
}

func upgradeHiddenCommand(ctx context.Context, binary string, args ...string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, binary, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return cmd
}

var errUpgradePaused = errors.New("传输已暂停")

func upgradeMonitorProcess(ctx context.Context, cmd *exec.Cmd, done <-chan error, transfer *upgradeTransfer, probe func() int64, report func(int64)) error {
	tick := time.NewTicker(250 * time.Millisecond)
	defer tick.Stop()
	lastChanged := time.Now()
	var previous int64
	for {
		select {
		case err := <-done:
			return err
		case <-ctx.Done():
			_ = cmd.Process.Kill()
			<-done
			return ctx.Err()
		case <-tick.C:
			if transfer != nil && transfer.paused() {
				_ = cmd.Process.Kill()
				<-done
				return errUpgradePaused
			}
			current := probe()
			if previous != current {
				previous, lastChanged = current, time.Now()
				if report != nil {
					report(current)
				}
			}
			if time.Since(lastChanged) > 3*time.Minute {
				_ = cmd.Process.Kill()
				<-done
				return errors.New("下载长时间没有进展")
			}
		}
	}
}
