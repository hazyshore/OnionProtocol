package desktop

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

var logURL = regexp.MustCompile(`(?i)\b(?:https?|ftp)://[^\s<>"]+`)
var logSecretAssignment = regexp.MustCompile(`(?im)\b(?:set-cookie|cookie|authorization|password|passwd|formhash|access_token|refresh_token|api[_-]?key)\s*[:=]\s*[^\r\n]*`)
var logPlainText = strings.NewReplacer("\r\n", "\n", "\r", "\n", "\u2028", "\n", "\u2029", "\n", "\u00a0", " ")
var logWindowsNewline = strings.NewReplacer("\n", "\r\n")

type runtimeLog struct {
	mu    sync.Mutex
	first uint64
	lines []string
}

type RuntimeLogChunk struct {
	Next       uint64 `json:"next"`
	Reset      bool   `json:"reset"`
	Text       string `json:"text"`
	EntryLines []int  `json:"entryLines,omitempty"`
}

func runtimeLogMessage(message string) string {
	message = logPlainText.Replace(strings.ToValidUTF8(message, "�"))
	message = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) && r != '\n' && r != '\t' {
			return ' '
		}
		return r
	}, message)
	message = logURL.ReplaceAllStringFunc(message, func(address string) string {
		prefix := strings.Index(address, "://") + 3
		head, rest := address[:prefix], address[prefix:]
		authority, _, _ := strings.Cut(rest, "/")
		authority = authority[:strings.IndexAny(authority+"?#", "?#")]
		if at := strings.LastIndexByte(authority, '@'); at >= 0 {
			authority = authority[at+1:]
		}
		return head + authority
	})
	return logSecretAssignment.ReplaceAllString(message, "[敏感信息已隐藏]")
}

func (l *runtimeLog) add(scope, format string, values ...any) {
	if l == nil {
		return
	}
	message := runtimeLogMessage(fmt.Sprintf(format, values...))
	if strings.TrimSpace(message) == "" {
		return
	}
	line := fmt.Sprintf("[%s] [%s] %s", time.Now().Format("15:04:05"), scope, message)
	l.mu.Lock()
	defer l.mu.Unlock()
	l.lines = append(l.lines, line)
}

func (l *runtimeLog) snapshot(after uint64) ([]string, uint64, bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	next := l.first + uint64(len(l.lines))
	reset := after < l.first || after > next
	if reset {
		after = l.first
	}
	return slices.Clone(l.lines[after-l.first:]), next, reset
}

func (l *runtimeLog) read(after uint64) RuntimeLogChunk {
	lines, next, reset := l.snapshot(after)
	entryLines := make([]int, len(lines))
	for i, line := range lines {
		entryLines[i] = strings.Count(line, "\n") + 1
	}
	return RuntimeLogChunk{Next: next, Reset: reset, Text: strings.Join(lines, "\n"), EntryLines: entryLines}
}

func (l *runtimeLog) clear() RuntimeLogChunk {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.first += uint64(len(l.lines)) + 1
	l.lines = nil
	return RuntimeLogChunk{Next: l.first, Reset: true}
}

func (a *App) RuntimeLogRead(after uint64) RuntimeLogChunk { return a.logs.read(after) }
func (a *App) RuntimeLogClear() RuntimeLogChunk            { return a.logs.clear() }

var errRuntimeLogEmpty = errors.New("当前没有可导出的日志。")

func (a *App) RuntimeLogExport() (string, error) {
	return a.logs.export(func() (string, error) {
		<-a.ready
		return a.saveFileDialog(runtime.SaveDialogOptions{
			Title:           "导出运行日志",
			DefaultFilename: "OnionProtocol_log.txt",
			Filters: []runtime.FileFilter{
				{DisplayName: "文本文件", Pattern: "*.txt"},
				{DisplayName: "所有文件", Pattern: "*.*"},
			},
		})
	})
}

func (l *runtimeLog) export(chooseFile func() (string, error)) (string, error) {
	lines, _, _ := l.snapshot(0)
	if len(lines) == 0 {
		return "", errRuntimeLogEmpty
	}
	target, err := chooseFile()
	if err != nil || target == "" {
		return "", err
	}
	if err = writeRuntimeLog(target, lines); err != nil {
		return "", err
	}
	return target, nil
}

func writeRuntimeLog(target string, lines []string) error {
	target, err := sharePath(target)
	if err != nil {
		return err
	}
	return writeCompletionExport(target, func(file *os.File) error {
		writer := bufio.NewWriter(file)
		for i, line := range lines {
			if i > 0 {
				if _, err := writer.WriteString("\r\n"); err != nil {
					return err
				}
			}
			if _, err := logWindowsNewline.WriteString(writer, line); err != nil {
				return err
			}
		}
		return writer.Flush()
	})
}

type runtimeLogTask struct {
	log     *runtimeLog
	scope   string
	action  string
	phase   string
	percent int
	last    time.Time
}

func (l *runtimeLog) start(scope, action string) runtimeLogTask {
	l.add(scope, "开始%s", action)
	return runtimeLogTask{log: l, scope: scope, action: action}
}

func (t *runtimeLogTask) progress(p ModProgress) {
	if t.log == nil || t.scope == "" || p.Phase == "" {
		return
	}
	now := time.Now()
	percent := 0
	if p.Total > 0 {
		percent = int(100 * max(0, min(float64(p.Current)/float64(p.Total), 1)))
	}
	if t.phase == p.Phase && now.Sub(t.last) < 5*time.Second && (percent <= t.percent || percent < 100) {
		return
	}
	t.phase, t.percent, t.last = p.Phase, percent, now
	detail := p.Phase
	if p.Total > 0 {
		detail += fmt.Sprintf("（%d%%）", percent)
	} else if p.Current > 0 {
		detail += fmt.Sprintf("（已处理 %d 项）", p.Current)
	}
	if p.File != "" {
		detail += " · " + p.File
	}
	t.log.add(t.scope, "%s", detail)
}

func (t runtimeLogTask) finish(ctx context.Context, result *error) {
	if t.log == nil || t.scope == "" {
		return
	}
	switch {
	case ctx.Err() != nil:
		t.log.add(t.scope, "%s已取消", t.action)
	case result != nil && *result != nil:
		t.log.add(t.scope, "%s失败：%v", t.action, *result)
	default:
		t.log.add(t.scope, "%s结束", t.action)
	}
}
