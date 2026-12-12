package desktop

import (
	"context"
	"database/sql"
	"strings"

	"modernc.org/sqlite"
)

const modBrowsePageSize = 200

type ModBrowseQuery struct {
	Search     string `json:"search"`
	Source     string `json:"source"`
	Status     string `json:"status"`
	Sort       string `json:"sort"`
	Descending bool   `json:"descending"`
	Page       int    `json:"page"`
}

type ModBrowseSource struct {
	Key   string `json:"key"`
	Label string `json:"label"`
	Count int    `json:"count"`
}

type ModBrowsePage struct {
	ModPreview
	Indexed int               `json:"indexed"`
	Updated float64           `json:"updated"`
	Sources []ModBrowseSource `json:"sources"`
	Page    int               `json:"page"`
	Limit   int               `json:"limit"`
}

const modBrowseColumns = `i.source_key, coalesce(s.source_label,i.source_key),
	i.guid, i.primary_guid, i.name, i.version, i.author, i.enabled, i.file_name, i.relative_path, i.path, i.file_size`
const modBrowseIndex = `zipmod_global_index i LEFT JOIN zipmod_global_sources s ON s.source_key=i.source_key`

// The shared compatibility cache stores at most the detailed issues shown in
// the compatibility review. Match file issues by path and pathless group
// warnings by GUID so a warning on one copy does not flag every other copy.
const modBrowseIssues = `WITH issue_keys AS MATERIALIZED (
	SELECT source_key,
		CASE WHEN coalesce(issue->>'path','') <> ''
			THEN 'p:' || lower(replace(issue->>'path','\','/'))
			ELSE 'g:' || lower(issue->>'guid') END AS entry_key,
		MAX(CASE issue->>'severity' WHEN 'critical' THEN 2 WHEN 'warning' THEN 1 ELSE 0 END) AS severity
	FROM (
		SELECT r.source_key, CASE WHEN j.type='object' THEN j.value ELSE '{}' END AS issue
		FROM zipmod_global_compatibility r,
		json_each(CASE WHEN json_valid(r.payload) THEN r.payload ELSE '{}' END, '$.issues') j
	)
	WHERE issue->>'severity' IN ('critical','warning')
	GROUP BY source_key, entry_key
) `
const modBrowseIssueJoins = ` LEFT JOIN issue_keys p ON p.source_key=i.source_key AND p.entry_key='p:' || lower(replace(i.path,'\','/'))
	LEFT JOIN issue_keys g ON g.source_key=i.source_key AND g.entry_key='g:' || lower(i.guid)`
const modBrowseSeverity = `max(coalesce(p.severity,0),coalesce(g.severity,0))`

var modBrowseSearchLiteral = strings.NewReplacer(`\`, `\\`, "%", `\%`, "_", `\_`)

func init() {
	sqlite.MustRegisterCollationUtf8("onion_mod_version", func(left, right string) int {
		l, r := modVersionNumbers.MatchString(left), modVersionNumbers.MatchString(right)
		if l != r {
			if l {
				return 1
			}
			return -1
		}
		if l {
			if order := modVersionOrder(left, right); order != 0 {
				return order
			}
		}
		return strings.Compare(strings.ToLower(left), strings.ToLower(right))
	})
}

func (query ModBrowseQuery) conditions() (string, []any) {
	terms := []string{}
	args := []any{}
	if needle := strings.ToLower(strings.TrimSpace(query.Search)); needle != "" {
		pattern := "%" + modBrowseSearchLiteral.Replace(needle) + "%"
		terms = append(terms, `(i.guid LIKE ? ESCAPE '\' OR i.primary_guid LIKE ? ESCAPE '\'
			OR lower(i.migration_guids) LIKE ? ESCAPE '\' OR lower(i.name) LIKE ? ESCAPE '\'
			OR lower(i.author) LIKE ? ESCAPE '\' OR lower(i.file_name) LIKE ? ESCAPE '\')`)
		args = append(args, pattern, pattern, pattern, pattern, pattern, pattern)
	}
	if query.Source != "" {
		terms = append(terms, "i.source_key=?")
		args = append(args, query.Source)
	}
	switch query.Status {
	case "enabled":
		terms = append(terms, "i.enabled<>0")
	case "disabled":
		terms = append(terms, "i.enabled=0")
	case "issue":
		terms = append(terms, modBrowseSeverity+">0")
	}
	if len(terms) == 0 {
		return "", args
	}
	return " WHERE " + strings.Join(terms, " AND "), args
}

func (query ModBrowseQuery) ordering() string {
	key := map[string]string{
		"name": "i.name COLLATE NOCASE", "guid": "i.guid COLLATE NOCASE", "author": "i.author COLLATE NOCASE",
		"version": "i.version COLLATE onion_mod_version", "source": "coalesce(s.source_label,i.source_key) COLLATE NOCASE",
		"status": "i.enabled", "size": "i.file_size", "file": "i.file_name COLLATE NOCASE", "relative": "i.relative_path COLLATE NOCASE",
	}[query.Sort]
	order := " ORDER BY "
	if key != "" {
		order += key
		if query.Descending {
			order += " DESC"
		}
		order += ", "
	}
	return order + "i.source_key,i.guid"
}

func (r *modRepository) browsePage(ctx context.Context, query ModBrowseQuery) (ModBrowsePage, error) {
	result := ModBrowsePage{
		ModPreview: ModPreview{Rows: []ModRow{}, Thumbnails: r.thumbnails()},
		Sources:    []ModBrowseSource{},
		Limit:      modBrowsePageSize,
	}
	db, err := r.connection()
	if err != nil {
		return result, err
	}
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return result, err
	}
	defer tx.Rollback()
	if err := tx.QueryRowContext(ctx, `SELECT coalesce(MAX(updated_at),0) FROM zipmod_global_sources`).Scan(&result.Updated); err != nil {
		return result, err
	}
	rows, err := tx.QueryContext(ctx, `SELECT i.source_key, coalesce(s.source_label,i.source_key), count(*)
		FROM `+modBrowseIndex+` GROUP BY i.source_key,s.source_label ORDER BY i.source_key`)
	if err != nil {
		return result, err
	}
	for rows.Next() {
		var source ModBrowseSource
		if err := rows.Scan(&source.Key, &source.Label, &source.Count); err != nil {
			rows.Close()
			return result, err
		}
		result.Indexed += source.Count
		result.Sources = append(result.Sources, source)
	}
	if err := rows.Close(); err != nil {
		return result, err
	}
	if err := rows.Err(); err != nil {
		return result, err
	}
	condition, args := query.conditions()
	switch {
	case condition == "":
		result.Total = result.Indexed
	case query.Status == "issue":
		err = tx.QueryRowContext(ctx, modBrowseIssues+"SELECT count(*) FROM "+modBrowseIndex+modBrowseIssueJoins+condition, args...).Scan(&result.Total)
	default:
		err = tx.QueryRowContext(ctx, "SELECT count(*) FROM zipmod_global_index i"+condition, args...).Scan(&result.Total)
	}
	if err != nil || result.Total == 0 {
		return result, err
	}
	result.Page = max(0, min(query.Page, (result.Total-1)/result.Limit))
	args = append(args, result.Limit, result.Page*result.Limit)
	rows, err = tx.QueryContext(ctx, modBrowseIssues+"SELECT "+modBrowseColumns+
		", CASE "+modBrowseSeverity+" WHEN 2 THEN 'critical' WHEN 1 THEN 'warning' ELSE '' END FROM "+
		modBrowseIndex+modBrowseIssueJoins+condition+query.ordering()+" LIMIT ? OFFSET ?", args...)
	if err != nil {
		return result, err
	}
	result.Rows, err = readModRows(rows)
	return result, err
}
