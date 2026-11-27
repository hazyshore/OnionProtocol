package desktop

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
)

var pluginVersionDigits = regexp.MustCompile(`[0-9]+`)
var pluginVersionSuffix = regexp.MustCompile(`alpha|beta|rc|preview|dev|nightly`)

func pluginVersionOrder(left, right string) (int, bool) {
	parse := func(raw string) ([4]int, []string, bool) {
		text := strings.TrimLeft(strings.ToLower(strings.TrimSpace(raw)), "v")
		text = strings.ReplaceAll(text, "_", "-")
		base, pre, split := strings.Cut(text, "-")
		if !split {
			if where := pluginVersionSuffix.FindStringIndex(base); where != nil {
				base, pre = base[:where[0]], base[where[0]:]
			}
		}
		var out [4]int
		numbers := pluginVersionDigits.FindAllString(base, 4)
		for i, n := range numbers {
			value, err := strconv.Atoi(n)
			if err != nil {
				return out, nil, false
			}
			out[i] = value
		}
		return out, strings.FieldsFunc(pre, func(r rune) bool { return r == '.' || r == '-' || r == '_' || unicode.IsSpace(r) }), len(numbers) > 0
	}
	a, as, ok := parse(left)
	b, bs, known := parse(right)
	if !ok || !known {
		return 0, false
	}
	if order := slices.Compare(a[:], b[:]); order != 0 {
		return order, true
	}
	if len(as) == 0 && len(bs) > 0 {
		return 1, true
	}
	if len(bs) == 0 && len(as) > 0 {
		return -1, true
	}
	rank := map[string]int{"dev": 0, "nightly": 0, "snapshot": 0, "alpha": 1, "a": 1, "preview": 1, "beta": 2, "b": 2, "rc": 3, "releasecandidate": 3}
	key := func(tokens []string, i int) (int, int, string) {
		if i >= len(tokens) {
			return 10, 0, ""
		}
		token := tokens[i]
		if !strings.ContainsFunc(token, func(r rune) bool { return r < '0' || r > '9' }) {
			if n, err := strconv.Atoi(token); err == nil {
				return 10, n, ""
			}
		}
		r, ok := rank[token]
		if !ok {
			r = 1
		}
		return r, 0, token
	}
	for i := 0; i < max(len(as), len(bs)); i++ {
		ar, an, at := key(as, i)
		br, bn, bt := key(bs, i)
		if ar != br {
			return signPluginVersion(ar - br), true
		}
		if an != bn {
			if an < bn {
				return -1, true
			}
			return 1, true
		}
		if at != bt {
			return strings.Compare(at, bt), true
		}
	}
	return 0, true
}

func signPluginVersion(n int) int {
	if n < 0 {
		return -1
	}
	if n > 0 {
		return 1
	}
	return 0
}

func pluginCompareVersion(left, right string) int {
	order, _ := pluginVersionOrder(left, right)
	return order
}

func pluginAddText(list *[]string, value string) {
	if value != "" && !slices.Contains(*list, value) {
		*list = append(*list, value)
	}
}

func pluginProcess(value string) string {
	return strings.TrimSuffix(strings.ToLower(strings.TrimSpace(value)), ".exe")
}

func pluginExpectedProcesses(game string) []string {
	if game == "kks" {
		return []string{"koikatsusunshine", "charastudio"}
	}
	return []string{"koikatu", "koikatsu", "koikatsu party", "koikatsu party vr", "koikatuvr", "charastudio"}
}

type pluginProvider struct {
	record  int
	version string
}

func pluginProviders(rows []PluginRecord) map[string][]pluginProvider {
	out := map[string][]pluginProvider{}
	for i, p := range rows {
		for _, decl := range p.Declarations {
			key := strings.ToLower(decl.GUID)
			if key != "" {
				out[key] = append(out[key], pluginProvider{i, decl.Version})
			}
		}
	}
	return out
}

func pluginGraph(rows []PluginRecord, game string) {
	byGUID := pluginProviders(rows)
	assemblies := map[string]int{}
	for i := range rows {
		p := &rows[i]
		p.UsedBy, p.HardUsedBy, p.SoftUsedBy = nil, nil, nil
		p.Missing, p.Duplicates, p.Issues, p.ProcessMismatch = nil, nil, nil, false
		if p.Load == "" {
			p.Load = "unavailable"
			if !p.Enabled {
				p.Load = "disabled"
			}
		}
		if key := strings.ToLower(p.Assembly); key != "" {
			if _, ok := assemblies[key]; !ok {
				assemblies[key] = i
			}
		}
	}
	for guid, providers := range byGUID {
		if len(providers) > 1 {
			for _, provider := range providers {
				pluginAddText(&rows[provider.record].Duplicates, guid)
			}
		}
	}
	for i := range rows {
		p := &rows[i]
		var processes []string
		for _, decl := range p.Declarations {
			for _, process := range decl.Processes {
				pluginAddText(&processes, pluginProcess(process))
			}
			for _, dep := range decl.Dependencies {
				providers := byGUID[strings.ToLower(dep.GUID)]
				if len(providers) == 0 && dep.Kind != "soft" {
					pluginAddText(&p.Missing, dep.GUID)
				}
				for _, provider := range providers {
					if provider.record == i {
						continue
					}
					other := &rows[provider.record]
					pluginAddText(&other.UsedBy, p.Name)
					if dep.Kind == "soft" {
						pluginAddText(&other.SoftUsedBy, p.Name)
					} else {
						pluginAddText(&other.HardUsedBy, p.Name)
					}
				}
			}
		}
		p.ProcessMismatch = len(processes) > 0 && !slices.ContainsFunc(processes, func(value string) bool { return slices.Contains(pluginExpectedProcesses(game), value) })
		for _, reference := range p.References {
			name, _, _ := strings.Cut(reference, ",")
			if other, ok := assemblies[strings.ToLower(strings.TrimSpace(name))]; ok && other != i {
				pluginAddText(&rows[other].UsedBy, p.Name)
			}
		}
	}
	for i := range rows {
		p := &rows[i]
		for _, list := range [][]string{p.UsedBy, p.HardUsedBy, p.SoftUsedBy, p.Missing, p.Duplicates} {
			slices.SortFunc(list, func(x, y string) int { return strings.Compare(strings.ToLower(x), strings.ToLower(y)) })
		}
		hard := p.Error != "" || p.ProcessMismatch || len(p.Missing) > 0 || p.Load == "failed"
		warning := len(p.Duplicates) > 0
		if p.Error != "" {
			pluginAddText(&p.Issues, "程序集解析失败："+p.Error)
		}
		if p.ProcessMismatch {
			pluginAddText(&p.Issues, "进程限制与当前游戏不匹配")
		}
		for _, guid := range p.Missing {
			pluginAddText(&p.Issues, "缺少硬依赖："+guid)
		}
		for _, guid := range p.Duplicates {
			pluginAddText(&p.Issues, "重复 GUID："+guid)
		}
		for _, decl := range p.Declarations {
			for _, dep := range decl.Dependencies {
				providers := byGUID[strings.ToLower(dep.GUID)]
				soft := dep.Kind == "soft"
				if len(providers) == 0 {
					if soft {
						warning = true
						pluginAddText(&p.Issues, "缺少可选依赖："+dep.GUID)
					}
					continue
				}
				enabled := false
				var versions []string
				for _, match := range providers {
					if rows[match.record].Enabled {
						enabled = true
						pluginAddText(&versions, match.version)
					}
				}
				label := "硬依赖"
				if soft {
					label = "软依赖"
				}
				if !enabled {
					pluginAddText(&p.Issues, "依赖已安装但被禁用："+dep.GUID+"（"+label+"）")
					if soft {
						warning = true
					} else {
						hard = true
					}
					continue
				}
				if dep.Minimum == "" || len(versions) == 0 {
					continue
				}
				known, satisfied := false, false
				for _, version := range versions {
					if order, k := pluginVersionOrder(version, dep.Minimum); k {
						known = true
						if order >= 0 {
							satisfied = true
						}
					}
				}
				if known && !satisfied {
					latest := slices.MaxFunc(versions, func(x, y string) int { return strings.Compare(strings.ToLower(x), strings.ToLower(y)) })
					pluginAddText(&p.Issues, fmt.Sprintf("依赖版本不足：%s，当前 %s，要求不低于 %s（%s）", dep.GUID, latest, dep.Minimum, label))
					if soft {
						warning = true
					} else {
						hard = true
					}
				} else if !known {
					pluginAddText(&p.Issues, fmt.Sprintf("无法比较依赖版本：%s，当前 %s，要求 %s", dep.GUID, versions[0], dep.Minimum))
					warning = true
				}
			}
		}
		switch {
		case hard:
			p.Compatibility = "incompatible"
		case warning:
			p.Compatibility = "risk"
		case len(p.Declarations) > 0 && (p.Kind == "plugin" || p.Kind == "patcher"):
			p.Compatibility = "compatible"
		default:
			p.Compatibility = "unknown"
		}
	}
}

var pluginLogLoad = regexp.MustCompile(`(?i)(?:Loading|Loaded)\s+\[([^\]]+)\]`)
var pluginLogProcess = regexp.MustCompile(`(?i)Skipping\s+\[[^\]]+\]\s+because of process filters?`)
var pluginLogGUID = regexp.MustCompile(`(?i)GUID:\s*([A-Za-z0-9_.-]+)`)
var pluginLogErrors = []string{"error", "exception", "failed", "could not load", "could not resolve"}

func pluginReadLog(root string, rows []PluginRecord) {
	home := strings.TrimSpace(os.Getenv("USERPROFILE"))
	directory := filepath.Dir(root)
	candidates := []string{filepath.Join(root, "LogOutput.log"), filepath.Join(directory, "output_log.txt")}
	other, _ := filepath.Glob(filepath.Join(directory, "*_Data", "output_log.txt"))
	candidates = append(candidates, other...)
	if filepath.IsAbs(home) {
		for _, sub := range []string{"Koikatu", "Koikatsu", "KoikatsuSunshine"} {
			candidates = append(candidates, filepath.Join(home, "AppData", "LocalLow", "ILLUSION", sub, "Player.log"))
		}
	}
	var selected string
	var newest os.FileInfo
	for _, file := range candidates {
		if info, err := os.Lstat(file); err == nil && info.Mode().IsRegular() && (newest == nil || info.ModTime().After(newest.ModTime())) {
			selected, newest = file, info
		}
	}
	if newest == nil {
		return
	}
	f, err := os.Open(selected)
	if err != nil {
		return
	}
	defer f.Close()
	raw := make([]byte, min(newest.Size(), 8<<20))
	_, _ = f.ReadAt(raw, newest.Size()-int64(len(raw)))
	lines := strings.Split(strings.ToValidUTF8(string(raw), "�"), "\n")
	lower := make([]string, len(lines))
	for i, line := range lines {
		lower[i] = strings.ToLower(line)
	}
	cut := func(value string, max int) string {
		runes := []rune(strings.TrimSpace(value))
		return string(runes[:min(len(runes), max)])
	}
	for i := range rows {
		p := &rows[i]
		p.LogPath = selected
		if !p.Enabled {
			p.Load = "disabled"
			continue
		}
		if newest.ModTime().UnixNano()+2e9 < p.snapshot.MTime {
			p.Load = "outdated"
			continue
		}
		aliases := []string{p.Assembly, p.GUID, p.Name, strings.TrimSuffix(p.File, filepath.Ext(p.File))}
		var versions []string
		for _, decl := range p.Declarations {
			aliases = append(aliases, decl.GUID, decl.Name)
			pluginAddText(&versions, strings.ToLower(decl.Version))
		}
		for j := range aliases {
			aliases[j] = strings.ToLower(strings.TrimSpace(aliases[j]))
		}
		var loaded, failed, filtered []string
		for j, line := range lower {
			if !slices.ContainsFunc(aliases, func(value string) bool { return len(value) >= 3 && strings.Contains(line, value) }) {
				continue
			}
			switch {
			case pluginLogProcess.MatchString(line):
				filtered = append(filtered, cut(lines[j], 600))
			case slices.ContainsFunc(pluginLogErrors, func(hint string) bool { return strings.Contains(line, hint) }):
				failed = append(failed, cut(strings.Join(lines[j:min(j+4, len(lines))], "\n"), 1200))
			default:
				var body string
				if match := pluginLogLoad.FindStringSubmatch(line); len(match) == 2 {
					body = match[1]
				} else if match := pluginLogGUID.FindStringSubmatch(line); len(match) == 2 && slices.Contains(aliases, match[1]) {
					body = line
				}
				if body != "" && (len(versions) == 0 ||
					slices.ContainsFunc(versions, func(value string) bool { return strings.Contains(body, value) }) ||
					slices.ContainsFunc(aliases, func(value string) bool { return len(value) >= 3 && strings.Contains(body, value) })) {
					loaded = append(loaded, cut(lines[j], 600))
				}
			}
		}
		p.Load = "not_seen"
		part := loaded
		if len(failed) > 0 {
			p.Load, part = "failed", failed
		} else if len(loaded) > 0 {
			p.Load = "loaded"
		} else if len(filtered) > 0 {
			p.Load, part = "process_filtered", filtered
		}
		p.LoadMessage = strings.Join(part[max(0, len(part)-5):], "\n")
	}
}
