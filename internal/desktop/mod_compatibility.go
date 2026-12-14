package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"io"
	"slices"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/japanese"
)

type ModIssue struct {
	Code     string `json:"code"`
	Severity string `json:"severity"`
	GUID     string `json:"guid"`
	Path     string `json:"path"`
	Details  string `json:"details"`
	Name     string `json:"name,omitempty"`
	Author   string `json:"author,omitempty"`
	Relative string `json:"relative_path,omitempty"`
}

type ModCompatibility struct {
	Source     string     `json:"source_key"`
	Label      string     `json:"source_label"`
	Game       string     `json:"game"`
	Root       string     `json:"root"`
	Status     string     `json:"status"`
	Valid      int        `json:"valid_mods"`
	Severe     int        `json:"severe_count"`
	Warnings   int        `json:"warning_count"`
	Mismatches int        `json:"game_mismatch_count"`
	Duplicates int        `json:"duplicate_guid_count"`
	Special    int        `json:"special_resource_count"`
	Issues     []ModIssue `json:"issues"`
}

type ModDuplicate struct {
	GUID   string             `json:"guid"`
	Source string             `json:"source"`
	Files  []ModDuplicateFile `json:"files"`
}

type ModDuplicateFile struct {
	PreviewID    string   `json:"preview_id,omitempty"`
	Source       string   `json:"source"`
	Label        string   `json:"label"`
	Name         string   `json:"name"`
	Version      string   `json:"version"`
	Author       string   `json:"author"`
	Path         string   `json:"path"`
	Size         int64    `json:"size"`
	Game         string   `json:"game"`
	Relative     string   `json:"relative"`
	Uncompressed int64    `json:"uncompressed"`
	Flags        []string `json:"flags"`
	SHA256       string   `json:"sha256"`
}

type ModReview struct {
	Reports    []ModCompatibility `json:"reports"`
	Duplicates []ModDuplicate     `json:"duplicates"`
}

func modStudioIssues(entry *zip.File) []map[string]any {
	if !strings.Contains("/"+strings.ToLower(strings.ReplaceAll(entry.Name, `\`, "/")), "/studio/info/") {
		return nil
	}
	issue := func(kind string, line, columns, count int, details string) []map[string]any {
		return []map[string]any{{"kind": kind, "path": entry.Name, "line": line, "actual_columns": columns, "expected_columns": 16, "bad_row_count": count, "details": details}}
	}
	if entry.UncompressedSize64 > 16<<20 {
		return issue("parse_error", 0, 0, 0, "CSV 过大")
	}
	file, err := entry.Open()
	if err != nil {
		return issue("parse_error", 0, 0, 0, err.Error())
	}
	raw, err := io.ReadAll(io.LimitReader(file, (16<<20)+1))
	_ = file.Close()
	if err != nil {
		return issue("parse_error", 0, 0, 0, err.Error())
	}
	raw = bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf})
	if !utf8.Valid(raw) {
		if decoded, err := japanese.ShiftJIS.NewDecoder().Bytes(raw); err == nil {
			raw = decoded
		}
	}
	reader := csv.NewReader(bytes.NewReader(raw))
	reader.FieldsPerRecord = -1
	if _, err = reader.Read(); err == io.EOF {
		return nil
	} else if err != nil {
		return issue("parse_error", 0, 0, 0, err.Error())
	}
	first, columns, bad := 0, 0, 0
	for {
		row, err := reader.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return issue("parse_error", 0, 0, 0, err.Error())
		}
		if len(row) >= 16 || strings.TrimSpace(strings.Join(row, "")) == "" {
			continue
		}
		bad++
		if first == 0 {
			first, _ = reader.FieldPos(0)
			columns = len(row)
		}
	}
	if bad > 0 {
		return issue("short_row", first, columns, bad, "")
	}
	return nil
}

func modGame(text string) string {
	switch strings.NewReplacer("-", "", "_", "").Replace(strings.ToLower(strings.TrimSpace(text))) {
	case "kk", "koikatsu", "koikatu", "koikatsupartystyle":
		return "kk"
	case "kks", "koikatsusunshine", "sunshine":
		return "kks"
	default:
		return ""
	}
}

func compatibilityForScan(scan modScanSource) ModCompatibility {
	s := scan.Source
	report := ModCompatibility{Source: s.Key, Label: s.Label, Game: s.Game, Root: s.Root, Status: "ok", Issues: []ModIssue{}}
	add := func(code, severity, guid, path, detail string) {
		if len(report.Issues) < 200 {
			report.Issues = append(report.Issues, ModIssue{Code: code, Severity: severity, GUID: guid, Path: path, Details: detail})
		}
		switch severity {
		case "critical":
			report.Severe++
		case "warning":
			report.Warnings++
		}
	}
	for _, bad := range scan.Bad {
		code := "invalid_zipmod"
		if strings.Contains(bad, "不可见") {
			code = "suspicious_path"
		}
		add(code, "critical", "", bad, "")
	}
	seen := make(map[string]bool)
	dups := make(map[string]int)
	apply := func(m modManifest) {
		if seen[normalizedModKey(m.Path)] {
			return
		}
		seen[normalizedModKey(m.Path)] = true
		report.Valid++
		dups[m.GUID]++
		games := make(map[string]bool)
		for _, value := range strings.FieldsFunc(m.Game, func(r rune) bool { return r == ',' || r == ';' || r == '/' }) {
			if game := modGame(value); game != "" {
				games[game] = true
			}
		}
		if s.Game != "repository" && len(games) > 0 && !games[s.Game] {
			report.Mismatches++
			add("game_mismatch", "warning", m.GUID, m.Path, m.Game)
		}
		var special []string
		for _, f := range []string{"map_or_studio", "pose_or_animation", "shader", "uncensor_or_base"} {
			if slices.Contains(m.Flags, f) {
				special = append(special, f)
			}
		}
		if len(special) > 0 {
			report.Special++
			add("special_resource", "info", m.GUID, m.Path, strings.Join(special, ","))
			if slices.Contains(m.Flags, "character_custom") {
				add("mixed_content", "warning", m.GUID, m.Path, strings.Join(special, ","))
			}
		}
		for _, issue := range m.CSVIssues {
			add("studio_csv_invalid", "critical", m.GUID, m.Path, fmt.Sprintf("csv=%v; line=%v; columns=%v; expected>=%v; bad_rows=%v", issue["path"], issue["line"], issue["actual_columns"], issue["expected_columns"], issue["bad_row_count"]))
		}
	}
	for _, m := range scan.Index {
		apply(m)
	}
	for _, m := range scan.Duplicates {
		apply(m)
	}
	for g, count := range dups {
		if count > 1 {
			report.Duplicates++
			add("duplicate_guid", "warning", g, "", fmt.Sprintf("versions=%d", count))
		}
	}
	if report.Severe > 0 {
		report.Status = "critical"
	} else if report.Warnings > 0 {
		report.Status = "warning"
	}
	return report
}

func readModCompatibilityReports(ctx context.Context, db *sql.DB) ([]ModCompatibility, error) {
	reports := []ModCompatibility{}
	rows, err := db.QueryContext(ctx, `SELECT payload FROM zipmod_global_compatibility ORDER BY source_key`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var payload string
		var rep ModCompatibility
		if err := rows.Scan(&payload); err != nil {
			return nil, err
		}
		if json.Unmarshal([]byte(payload), &rep) == nil {
			reports = append(reports, rep)
		}
	}
	return reports, rows.Err()
}

func (r *modRepository) reviewSummary(ctx context.Context) ([]ModCompatibility, error) {
	db, err := r.connection()
	if err != nil {
		return nil, err
	}
	reports, err := readModCompatibilityReports(ctx, db)
	for i := range reports {
		reports[i].Issues = nil
	}
	return reports, err
}

func (r *modRepository) review(ctx context.Context) (ModReview, error) {
	response := ModReview{Reports: []ModCompatibility{}, Duplicates: []ModDuplicate{}}
	db, err := r.connection()
	if err != nil {
		return response, err
	}
	response.Reports, err = readModCompatibilityReports(ctx, db)
	if err != nil {
		return response, err
	}
	if len(response.Reports) == 0 {
		return response, nil
	}
	groups := make(map[string][]ModDuplicateFile)
	labels := make(map[string]string)
	byPath := make(map[string]ModDuplicateFile)
	byGUID := make(map[string]ModDuplicateFile)
	for _, s := range response.Reports {
		labels[s.Source] = s.Label
		for _, issue := range s.Issues {
			if issue.Path != "" {
				byPath[s.Source+"\x00"+normalizedModKey(issue.Path)] = ModDuplicateFile{}
			}
			if issue.GUID != "" {
				byGUID[s.Source+"\x00"+strings.ToLower(issue.GUID)] = ModDuplicateFile{}
			}
		}
	}
	recordIssueFile := func(guid string, file ModDuplicateFile, primary bool) {
		pathKey := file.Source + "\x00" + normalizedModKey(file.Path)
		if _, wanted := byPath[pathKey]; wanted {
			byPath[pathKey] = file
		}
		guidKey := file.Source + "\x00" + strings.ToLower(guid)
		if previous, wanted := byGUID[guidKey]; wanted && (primary || previous.Path == "") {
			byGUID[guidKey] = file
		}
	}
	dups, err := db.QueryContext(ctx, `SELECT source_key,duplicates FROM zipmod_global_sources WHERE duplicate_count>0`)
	if err != nil {
		return response, err
	}
	for dups.Next() {
		var key, payload string
		if err := dups.Scan(&key, &payload); err != nil {
			dups.Close()
			return response, err
		}
		var files []modManifest
		if json.Unmarshal([]byte(payload), &files) != nil {
			continue
		}
		for _, m := range files {
			if m.GUID != "" {
				group := key + "\x00" + m.GUID
				file := ModDuplicateFile{Source: key, Label: labels[key], Name: m.Name, Version: m.Version, Author: m.Author, Path: m.Path, Size: m.Size, Game: m.Game, Relative: m.Relative, Uncompressed: m.Uncompressed, Flags: m.Flags, SHA256: m.SHA256}
				groups[group] = append(groups[group], file)
				recordIssueFile(m.GUID, file, false)
			}
		}
	}
	if err := dups.Err(); err != nil {
		dups.Close()
		return response, err
	}
	dups.Close()
	if len(groups) == 0 && len(byPath) == 0 && len(byGUID) == 0 {
		return response, nil
	}
	keys := make([][2]string, 0, len(groups))
	for key := range groups {
		source, guid, _ := strings.Cut(key, "\x00")
		keys = append(keys, [2]string{source, guid})
	}
	rows, err := db.QueryContext(ctx, `WITH duplicate_keys AS MATERIALIZED (
		SELECT value->>0 AS source_key, value->>1 AS guid FROM json_each(?)
	)
	SELECT i.source_key,i.primary_guid,i.name,i.version,i.author,i.path,i.file_size,i.game,i.relative_path,i.total_uncompressed_size,i.sha256,
		CASE WHEN d.guid IS NULL THEN '[]' ELSE coalesce(json_extract(i.payload,'$.content_flags'),'[]') END
	FROM zipmod_global_index i
	LEFT JOIN duplicate_keys d ON d.source_key=i.source_key AND d.guid=i.guid
	WHERE i.guid=i.primary_guid`, rawModJSON(keys))
	if err != nil {
		return response, err
	}
	defer rows.Close()
	for rows.Next() {
		var file ModDuplicateFile
		var guid string
		var flags string
		if err := rows.Scan(&file.Source, &guid, &file.Name, &file.Version, &file.Author, &file.Path, &file.Size, &file.Game, &file.Relative, &file.Uncompressed, &file.SHA256, &flags); err != nil {
			return response, err
		}
		recordIssueFile(guid, file, true)
		group := file.Source + "\x00" + guid
		if _, ok := groups[group]; ok {
			file.Label = labels[file.Source]
			_ = json.Unmarshal([]byte(flags), &file.Flags)
			groups[group] = append(groups[group], file)
		}
	}
	for _, report := range response.Reports {
		for i := range report.Issues {
			issue := &report.Issues[i]
			file := byPath[report.Source+"\x00"+normalizedModKey(issue.Path)]
			if file.Path == "" {
				file = byGUID[report.Source+"\x00"+strings.ToLower(issue.GUID)]
			}
			if file.Path != "" {
				issue.Path, issue.Name, issue.Author, issue.Relative = file.Path, file.Name, file.Author, file.Relative
			}
		}
	}
	for key, files := range groups {
		slices.SortFunc(files, func(a, b ModDuplicateFile) int {
			return strings.Compare(normalizedModKey(a.Path), normalizedModKey(b.Path))
		})
		files = slices.CompactFunc(files, func(a, b ModDuplicateFile) bool { return sameModPath(a.Path, b.Path) })
		if len(files) > 1 {
			source, guid, _ := strings.Cut(key, "\x00")
			for i := range files {
				files[i].PreviewID = modDuplicatePreviewID(source, guid, files[i].Path)
			}
			response.Duplicates = append(response.Duplicates, ModDuplicate{guid, labels[source], files})
		}
	}
	slices.SortFunc(response.Duplicates, func(a, b ModDuplicate) int {
		if order := strings.Compare(strings.ToLower(a.Source), strings.ToLower(b.Source)); order != 0 {
			return order
		}
		return strings.Compare(a.GUID, b.GUID)
	})
	return response, rows.Err()
}
