package desktop

import (
	"bytes"
	"context"
	"encoding/hex"
	"errors"
	"image/color"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"unicode/utf8"
)

func TestRuntimeLogV2ExportParity(t *testing.T) {
	fixture := os.Getenv("ONION_TEST_LOGS_V2")
	if fixture == "" {
		t.Skip("provide V2 log export references")
	}
	var reference struct {
		Exports []struct {
			Name    string
			Entries []string
			Hex     string
		}
	}
	if err := readJSON(fixture, &reference); err != nil || len(reference.Exports) == 0 {
		t.Fatalf("V2 references: %v", err)
	}
	for _, sample := range reference.Exports {
		t.Run(sample.Name, func(t *testing.T) {
			expected, err := hex.DecodeString(sample.Hex)
			if err != nil {
				t.Fatal(err)
			}
			lines := make([]string, 0, len(sample.Entries))
			for _, line := range sample.Entries {
				lines = append(lines, runtimeLogMessage(line))
			}
			file := filepath.Join(t.TempDir(), sample.Name)
			if err := writeRuntimeLog(file, lines); err != nil {
				t.Fatal(err)
			}
			actual, err := os.ReadFile(file)
			if err != nil || !bytes.Equal(expected, actual) {
				t.Fatalf("TXT export differs from V2: size %d vs %d, %v", len(actual), len(expected), err)
			}
		})
	}
}

func TestRuntimeLogActionsAndUTF8Export(t *testing.T) {
	temp := t.TempDir()
	app := &App{
		library:    newLibrary(filepath.Join(temp, "index")),
		repository: newModRepository(filepath.Join(temp, "settings"), filepath.Join(temp, "cache"), nil),
	}
	app.library.logs, app.repository.logs = &app.logs, &app.logs
	t.Cleanup(func() {
		if app.repository.db != nil {
			_ = app.repository.db.Close()
		}
	})
	root := filepath.Join(temp, "卡片测试")
	if err := os.Mkdir(root, 0o700); err != nil {
		t.Fatal(err)
	}
	fixture := filepath.Join(root, "示例.png")
	png := makeEditorPNG(t, 24, 16, color.RGBA{30, 50, 70, 255})
	if err := os.WriteFile(fixture, append(png, []byte("\x051.0.0\x00\x00\x00\x00")...), 0o600); err != nil {
		t.Fatal(err)
	}
	app.library.open(root, true)
	if status := waitForScan(t, app.library); status.Found != 1 {
		t.Fatal("fixture was not indexed")
	}
	initial := app.RuntimeLogRead(0)
	for _, expected := range []string{"[卡片浏览器] 已打开目录", "扫描完成", "识别 1 张卡片"} {
		if !strings.Contains(initial.Text, expected) {
			t.Fatalf("missing %q in %s", expected, initial.Text)
		}
	}

	if _, err := app.SceneAnalyze(fixture); err != nil {
		t.Fatal(err)
	}
	if _, err := app.ModRepositoryBuild(); err == nil {
		t.Fatal("a repository without sources should report failure")
	}
	delta := app.RuntimeLogRead(initial.Next)
	if delta.Reset || delta.Next <= initial.Next || strings.Contains(delta.Text, "已打开目录") {
		t.Fatalf("invalid incremental log: %+v", delta)
	}
	for _, expected := range []string{"[场景卡工具] 开始分析场景卡 示例.png", "场景版本 1.0.0", "[Mod 仓库] 建立全局索引失败"} {
		if !strings.Contains(delta.Text, expected) {
			t.Fatalf("missing %q in %s", expected, delta.Text)
		}
	}
	snapshot := app.RuntimeLogRead(0)
	if selected, err := app.logs.export(func() (string, error) { return "", nil }); selected != "" || err != nil {
		t.Fatalf("cancelled export reported an output: %q, %v", selected, err)
	}
	filename := filepath.Join(temp, "OnionProtocol_log")
	if err := os.WriteFile(filename, []byte("old text"), 0o600); err != nil {
		t.Fatal(err)
	}
	saved, err := app.logs.export(func() (string, error) {
		app.RuntimeLogClear()
		app.logs.add("测试", "保存对话框打开时的新日志")
		return filename, nil
	})
	if err != nil || saved != filename {
		t.Fatalf("export did not keep the selected filename: %v", err)
	}
	data, err := os.ReadFile(filename)
	expected := strings.ReplaceAll(snapshot.Text, "\n", "\r\n")
	if err != nil || !utf8.Valid(data) || !bytes.Equal(data, []byte(expected)) {
		t.Fatalf("TXT export differs from the snapshot: %v", err)
	}
	if newSnapshot := app.RuntimeLogClear(); !newSnapshot.Reset || newSnapshot.Text != "" || newSnapshot.Next <= snapshot.Next {
		t.Fatalf("clear did not invalidate previous reads: %+v", newSnapshot)
	}
	if _, err := app.RuntimeLogExport(); !errors.Is(err, errRuntimeLogEmpty) {
		t.Fatalf("empty export returned %v", err)
	}
}

func TestRuntimeLogHistoryAndRedaction(t *testing.T) {
	var log runtimeLog
	log.add("测试", "Authorization: Bearer fake-secret\n访问 https://fake-user:fake-pass@invalid.example/path/token?api_key=fixture")
	start := log.read(0)
	if !strings.Contains(start.Text, "https://invalid.example") || !strings.Contains(start.Text, "[敏感信息已隐藏]") ||
		strings.Contains(start.Text, "fake-") || strings.Contains(start.Text, "/path") || strings.Contains(start.Text, "fixture") {
		t.Fatal("the log lost the site name or recorded sensitive values")
	}
	var group sync.WaitGroup
	const entries = 5200
	for worker := 0; worker < 4; worker++ {
		group.Add(1)
		go func() {
			defer group.Done()
			for line := 0; line < entries/4; line++ {
				log.add("测试", "并发记录 %d", line)
			}
		}()
	}
	group.Wait()
	view := log.read(start.Next)
	if view.Reset || len(strings.Split(view.Text, "\n")) != entries || !strings.Contains(log.read(0).Text, "[敏感信息已隐藏]") {
		t.Fatal("logs produced earlier in the session were lost")
	}
	large := strings.Repeat("测试", 360000)
	log.add("测试", "%s", large)
	sample := log.read(view.Next)
	if sample.Reset || !utf8.ValidString(sample.Text) || !strings.HasSuffix(sample.Text, large) {
		t.Fatal("session log truncated a long UTF-8 entry")
	}
	ctx, cancel := context.WithCancel(context.Background())
	task := log.start("测试", "扫描")
	task.progress(ModProgress{Phase: "读取文件", Current: 1, Total: 2})
	cancel()
	task.finish(ctx, nil)
	if text := log.read(sample.Next).Text; !strings.Contains(text, "读取文件（50%）") || !strings.Contains(text, "扫描已取消") {
		t.Fatalf("missing progress or cancellation: %s", text)
	}
	cleared := log.clear()
	log.add("测试", "清理后的新日志")
	if after := log.read(cleared.Next); after.Reset || !strings.Contains(after.Text, "清理后的新日志") || strings.Contains(after.Text, "并发记录") {
		t.Fatal("new logs did not resume after clearing")
	}
}

func TestRuntimeLogEntryLinesPreserveMultilineRecords(t *testing.T) {
	var log runtimeLog
	log.add("测试", "多行记录\r\n[12:34:56] [样例] 续行\n")
	first := log.read(0)
	if len(first.EntryLines) != 1 || first.EntryLines[0] != 3 {
		t.Fatalf("multiline entry boundaries: %v", first.EntryLines)
	}
	log.add("测试", "下一条")
	all := log.read(0)
	if len(all.EntryLines) != 2 || all.EntryLines[0] != 3 || all.EntryLines[1] != 1 {
		t.Fatalf("snapshot entry boundaries: %v", all.EntryLines)
	}
	delta := log.read(first.Next)
	if len(delta.EntryLines) != 1 || delta.EntryLines[0] != 1 || !strings.HasSuffix(delta.Text, "下一条") {
		t.Fatalf("invalid incremental entry: %+v", delta)
	}
}
