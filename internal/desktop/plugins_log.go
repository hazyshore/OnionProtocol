package desktop

import (
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// Keep loader evidence separate from errors reported during execution.
// A plugin logging an error may itself have loaded successfully.
type PluginLogResult struct {
	Process string   `json:"process"`
	Path    string   `json:"path"`
	Load    string   `json:"load"`
	Message string   `json:"message,omitempty"`
	Runtime []string `json:"runtime,omitempty"`
	Reports []string `json:"reports,omitempty"`
}

type pluginLogFile struct {
	path, process string
	modified      time.Time
}

var (
	logGameHeader     = regexp.MustCompile(`(?im)^(?:\x{feff})?(?:\[\s*Message\s*:\s*BepInEx\]\s*)?BepInEx\s+\S+\s+-\s+([^\r\n(]+)`)
	logRecord         = regexp.MustCompile(`^\[\s*([^:\]]+)\s*:\s*([^\]]+)\]\s*(.*)$`)
	logLoading        = regexp.MustCompile(`(?i)^(?:Loading|Loaded|Loaded \d+ patcher methods? from)\s+\[(.+)\]\s*$`)
	logFailure        = regexp.MustCompile(`(?i)^(?:error (?:while )?loading|cannot load|could not load|failed to load|couldn't load|failed to initialize)\s+(?:(?:the )?(?:plugin|patcher)\s+)?\[([^\]]+)\]`)
	logFiltered       = regexp.MustCompile(`(?i)^Skipping\s+\[([^\]]+)\]\s+because of process filters?`)
	logStackFrame     = regexp.MustCompile(`^(?:(?:at|\S+)\s+)?([\w.$+]+)\s*\(`)
	logNumericVersion = regexp.MustCompile(`^\d+(?:\.\d+){0,3}$`)
)

// Use only this installation. LocalLow can contain logs from a different copy.
func pluginLogFiles(root, game string) []pluginLogFile {
	expected := pluginExpectedProcesses(game)
	latest := map[string]pluginLogFile{}
	consider := func(base, relative, process string) {
		file, err := upgradeTarget(base, relative, false)
		if err != nil {
			return
		}
		info, err := os.Lstat(file)
		if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			return
		}
		f, err := os.Open(file)
		if err != nil {
			return
		}
		head := make([]byte, min(info.Size(), 4096))
		n, _ := f.ReadAt(head, 0)
		f.Close()
		if m := logGameHeader.FindSubmatch(head[:n]); m != nil {
			process = pluginProcess(string(m[1]))
		}
		if process != "" && !slices.Contains(expected, process) {
			return
		}
		if process == "" && relative != "LogOutput.log" && relative != "output_log.txt" {
			return
		}
		group := "main"
		if process == "charastudio" {
			group = "studio"
		} else if process == "" {
			group = "unknown"
		}
		if old, ok := latest[group]; !ok || info.ModTime().After(old.modified) {
			latest[group] = pluginLogFile{file, process, info.ModTime()}
		}
	}
	consider(root, "LogOutput.log", "")
	for _, suffix := range []string{".1", ".2", ".3", ".4", ".5"} {
		consider(root, "LogOutput.log"+suffix, "")
	}
	directory := filepath.Dir(root)
	consider(directory, "output_log.txt", "")
	for _, process := range expected {
		consider(directory, process+"_Data/output_log.txt", process)
	}
	var out []pluginLogFile
	// An unlabelled Unity log is only a fallback. It must not override an
	// identified game or Studio session with errors from an unknown process.
	for _, group := range []string{"main", "studio"} {
		if f, ok := latest[group]; ok {
			out = append(out, f)
		}
	}
	if f, ok := latest["unknown"]; ok && len(out) == 0 {
		out = append(out, f)
	}
	return out
}

func pluginReadLog(root string, rows []PluginRecord, game string) {
	for i := range rows {
		p := &rows[i]
		p.Logs, p.LogPath, p.LoadMessage = nil, "", ""
		p.Load = "unavailable"
		if !p.Enabled {
			p.Load = "disabled"
		}
	}
	for _, file := range pluginLogFiles(root, game) {
		f, err := os.Open(file.path)
		if err != nil {
			continue
		}
		info, err := f.Stat()
		if err != nil {
			f.Close()
			continue
		}
		raw := make([]byte, min(info.Size(), 8<<20))
		start := info.Size() - int64(len(raw))
		n, err := f.ReadAt(raw, start)
		f.Close()
		if err != nil {
			continue
		}
		lines := strings.Split(strings.ToValidUTF8(string(raw[:n]), "�"), "\n")
		if start > 0 {
			lines = lines[1:]
		}
		file.apply(rows, lines)
	}
}

// Versions such as 21.01.04.0 appear as 21.1.4.0 in the chainloader.
func logVersionKey(v string) string {
	if !logNumericVersion.MatchString(v) {
		return v
	}
	parts := strings.Split(v, ".")
	for i, s := range parts {
		parts[i] = strings.TrimLeft(s, "0")
		if parts[i] == "" {
			parts[i] = "0"
		}
	}
	for len(parts) > 1 && parts[len(parts)-1] == "0" {
		parts = parts[:len(parts)-1]
	}
	return strings.Join(parts, ".")
}

type pluginLogIndex map[string][]int

func (idx pluginLogIndex) add(alias string, i int) {
	alias = strings.ToLower(strings.TrimSpace(alias))
	if alias != "" && !slices.Contains(idx[alias], i) {
		idx[alias] = append(idx[alias], i)
	}
}

// Never credit the same line to two DLLs. A prior loader line can disambiguate
// an unversioned logger or stack frame, but not two identical declarations.
func (idx pluginLogIndex) match(key string, results []PluginLogResult) int {
	hits := idx[strings.ToLower(strings.TrimSpace(key))]
	if len(hits) == 1 {
		return hits[0]
	}
	chosen := -1
	for _, i := range hits {
		if results[i].Load == "loaded" {
			if chosen >= 0 {
				return -1
			}
			chosen = i
		}
	}
	return chosen
}

func (file pluginLogFile) apply(rows []PluginRecord, lines []string) {
	results := make([]PluginLogResult, len(rows))
	labels, names, types := pluginLogIndex{}, pluginLogIndex{}, pluginLogIndex{}
	for i, p := range rows {
		if !p.Enabled || p.Kind == "native" {
			continue
		}
		result := &results[i]
		*result = PluginLogResult{Process: file.process, Path: file.path, Load: "not_seen"}
		if file.modified.UnixNano()+2e9 < p.snapshot.MTime {
			result.Load = "outdated"
			continue
		}
		add := func(name, version string) {
			if name == "" {
				return
			}
			names.add(name, i)
			if version != "" {
				labels.add(name+" "+logVersionKey(version), i)
			}
		}
		applicable := len(p.Declarations) == 0
		for _, d := range p.Declarations {
			if file.process != "" && len(d.Processes) > 0 && !slices.ContainsFunc(d.Processes, func(s string) bool { return pluginProcess(s) == file.process }) {
				continue
			}
			applicable = true
			add(d.Name, d.Version)
			add(d.GUID, d.Version)
			types.add(d.TypeName, i)
		}
		if !applicable {
			result.Load = "process_filtered"
			continue
		}
		if len(p.Declarations) == 0 {
			add(p.Name, p.Version)
			add(p.GUID, p.Version)
			add(p.Assembly, p.FileVersion)
			add(strings.TrimSuffix(p.File, filepath.Ext(p.File)), p.FileVersion)
		} else {
			// A managed assembly's file version can differ from BepInPlugin.Version.
			// Its filename is useful for stack attribution, not for version matching.
			names.add(p.Assembly, i)
			names.add(strings.TrimSuffix(p.File, filepath.Ext(p.File)), i)
		}
	}
	identify := func(label string) int {
		label = strings.TrimSpace(label)
		if strings.HasPrefix(strings.ToLower(label), "guid:") {
			label = strings.TrimSpace(label[len("guid:"):])
		}
		if j := strings.LastIndexByte(label, ' '); j >= 0 {
			if i := labels.match(label[:j+1]+logVersionKey(label[j+1:]), results); i >= 0 {
				return i
			}
		}
		return names.match(label, results)
	}
	for j := 0; j < len(lines); j++ {
		line := strings.TrimSpace(strings.TrimPrefix(lines[j], "\ufeff"))
		if line == "" || len(line) > 16384 {
			continue
		}
		source, level, body := "", "", line
		if m := logRecord.FindStringSubmatch(line); m != nil {
			level, source, body = strings.TrimSpace(m[1]), strings.TrimSpace(m[2]), m[3]
		}
		loader := source == "" || strings.EqualFold(source, "BepInEx") || strings.EqualFold(source, "Chainloader")
		if loader {
			status, match := "loaded", logLoading.FindStringSubmatch(body)
			if match == nil {
				status, match = "failed", logFailure.FindStringSubmatch(body)
			}
			if match == nil {
				status, match = "process_filtered", logFiltered.FindStringSubmatch(body)
			}
			if match != nil {
				if i := identify(match[1]); i >= 0 {
					result := &results[i]
					if result.Load == "not_seen" || status == "failed" || status == "loaded" && result.Load == "process_filtered" {
						result.Load, result.Message = status, logExcerpt(line)
					}
				}
				continue
			}
		}
		if !strings.EqualFold(level, "error") && !strings.EqualFold(level, "fatal") {
			continue
		}
		owner, frame := pluginStackOwner(lines[j+1:min(len(lines), j+41)], types, names, results)
		if owner >= 0 {
			results[owner].Runtime = appendLogSample(results[owner].Runtime, logExcerpt(line)+"\n"+logExcerpt(frame))
		} else if !loader {
			if i := names.match(source, results); i >= 0 {
				results[i].Reports = appendLogSample(results[i].Reports, logExcerpt(line))
			}
		}
	}
	for i, r := range results {
		if r.Load == "" {
			continue
		}
		p := &rows[i]
		p.Logs = append(p.Logs, r)
		// The summary highlights an explicit failure in either process. The detail
		// view retains both results, including the other process's successful load.
		if logPriority(r.Load) > logPriority(p.Load) {
			p.Load, p.LogPath, p.LoadMessage = r.Load, r.Path, r.Message
		}
	}
}

// Only consider frames within this log entry. Stop at the first plugin frame
// rather than blaming the bridge that caught and logged a callback exception.
func pluginStackOwner(lines []string, types, names pluginLogIndex, results []PluginLogResult) (int, string) {
	for _, line := range lines {
		frame := strings.TrimSpace(line)
		if strings.HasPrefix(frame, "[") {
			break
		}
		if len(frame) > 4096 {
			continue
		}
		m := logStackFrame.FindStringSubmatch(frame)
		if m == nil {
			continue
		}
		symbol := m[1]
		for {
			end := strings.LastIndexAny(symbol, ".+")
			if end < 0 {
				break
			}
			symbol = symbol[:end]
			if i := types.match(symbol, results); i >= 0 {
				return i, frame
			}
			if i := names.match(symbol, results); i >= 0 {
				return i, frame
			}
		}
	}
	return -1, ""
}

func logPriority(status string) int {
	switch status {
	case "failed":
		return 5
	case "loaded":
		return 4
	case "not_seen":
		return 3
	case "outdated":
		return 2
	case "process_filtered":
		return 1
	}
	return 0
}

func logExcerpt(line string) string {
	chars := []rune(line)
	return string(chars[:min(len(chars), 600)])
}

func appendLogSample(samples []string, text string) []string {
	if !slices.Contains(samples, text) {
		if len(samples) == 3 {
			samples = samples[1:]
		}
		samples = append(samples, text)
	}
	return samples
}
