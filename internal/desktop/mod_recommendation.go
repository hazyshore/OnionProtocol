package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"golang.org/x/text/encoding/japanese"
)

type ModRecommendation struct {
	Side       string   `json:"side"`
	Confidence string   `json:"confidence"`
	Reason     string   `json:"reason"`
	LeftList   []string `json:"leftList,omitempty"`
	RightList  []string `json:"rightList,omitempty"`
}

type modDuplicateEvidence struct {
	Signature string
	ChaList   map[string]bool
	Size      int64
	Version   string
	Stamp     string
	Total     uint64
}

func (a *App) ModRepositoryRecommend(left, right ModDuplicateFile) (ModRecommendation, error) {
	return a.repository.recommendDuplicate(context.Background(), left, right)
}

func (r *modRepository) recommendDuplicate(ctx context.Context, left, right ModDuplicateFile) (ModRecommendation, error) {
	if sameModPath(left.Path, right.Path) {
		return ModRecommendation{Reason: "same_candidate"}, nil
	}
	db, err := r.connection()
	if err != nil {
		return ModRecommendation{}, err
	}
	sources, err := r.sources(ctx, db)
	if err != nil {
		return ModRecommendation{}, err
	}
	lookup := func(file ModDuplicateFile) (modDuplicateEvidence, error) {
		for _, source := range sources {
			if source.Key == file.Source {
				return modEvidence(ctx, ModRow{Root: source.Root, Path: file.Path}, file.Version)
			}
		}
		return modDuplicateEvidence{}, errors.New("来源不可用")
	}
	l, err := lookup(left)
	if err != nil {
		return ModRecommendation{Reason: "content_unavailable"}, nil
	}
	rightEvidence, err := lookup(right)
	if err != nil {
		return ModRecommendation{Reason: "content_unavailable"}, nil
	}
	advice := compareModEvidence(l, rightEvidence)
	if leftDigest, rightDigest := readModDeepPair(ctx, db, left.Path, right.Path, l, rightEvidence); leftDigest != "" && rightDigest != "" {
		advice = ModRecommendation{Reason: "deep_fingerprint_differs"}
		if leftDigest == rightDigest {
			advice = ModRecommendation{Side: deepPreferredSide(l.Size, l.Total, rightEvidence.Size, rightEvidence.Total), Confidence: "exact", Reason: "deep_logically_identical"}
		}
	}
	advice.LeftList = describeChaList(l.ChaList)
	advice.RightList = describeChaList(rightEvidence.ChaList)
	return advice, nil
}

func describeChaList(values map[string]bool) []string {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	result := []string{fmt.Sprintf("ChaList：%d 条", len(keys))}
	for _, key := range keys[:min(60, len(keys))] {
		var fields []any
		if json.Unmarshal([]byte(key), &fields) == nil && len(fields) == 7 {
			result = append(result, fmt.Sprintf("类别 %v · ID %v · %v\n  主资源：%v / %v\n  缩略图：%v / %v", fields[0], fields[1], fields[2], fields[3], fields[4], fields[5], fields[6]))
		}
	}
	if len(keys) > 60 {
		result = append(result, fmt.Sprintf("另有 %d 条", len(keys)-60))
	}
	return result
}

func modEvidence(ctx context.Context, row ModRow, version string) (modDuplicateEvidence, error) {
	file, err := modOpenIndexed(row)
	if err != nil {
		return modDuplicateEvidence{}, err
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil {
		return modDuplicateEvidence{}, err
	}
	archive, err := zip.NewReader(file, stat.Size())
	if err != nil {
		return modDuplicateEvidence{}, err
	}
	entries := []*zip.File{}
	for _, item := range archive.File {
		if !item.FileInfo().IsDir() {
			entries = append(entries, item)
		}
	}
	slices.SortStableFunc(entries, func(a, b *zip.File) int { return strings.Compare(modArchiveName(a.Name), modArchiveName(b.Name)) })
	hash := sha256.New()
	inputs := map[string]bool{}
	var total uint64
	for _, item := range entries {
		if ctx.Err() != nil {
			return modDuplicateEvidence{}, ctx.Err()
		}
		fmt.Fprintf(hash, "%s\x00%d\x00%08x\n", modArchiveName(item.Name), item.UncompressedSize64, item.CRC32)
		total += item.UncompressedSize64
		readModChaList(item, inputs)
	}
	return modDuplicateEvidence{Signature: hex.EncodeToString(hash.Sum(nil)), ChaList: inputs, Size: stat.Size(), Version: version, Stamp: fmt.Sprint(stat.ModTime().UnixNano()), Total: total}, nil
}

func deepPreferredSide(sizeLeft int64, totalLeft uint64, sizeRight int64, totalRight uint64) string {
	if sizeLeft > sizeRight || sizeLeft == sizeRight && totalLeft > totalRight {
		return "left"
	}
	return "right"
}

func readModDeepPair(ctx context.Context, db *sql.DB, leftPath, rightPath string, left, right modDuplicateEvidence) (string, string) {
	native := func(path string, m modDuplicateEvidence) string {
		var digest string
		_ = db.QueryRowContext(ctx, `SELECT digest FROM zipmod_v3_deep_comparison WHERE path_key=? AND file_size=? AND mtime_ns=?`, normalizedModKey(path), m.Size, m.Stamp).Scan(&digest)
		return digest
	}
	a, b := native(leftPath, left), native(rightPath, right)
	if a != "" && b != "" {
		return a, b
	}
	legacy := func(path string, m modDuplicateEvidence) string {
		var raw string
		if db.QueryRowContext(ctx, `SELECT payload FROM zipmod_duplicate_deep_analysis WHERE path_key=? AND file_size=? AND mtime_ns=CAST(? AS INTEGER) AND analyzer_version=1`, normalizedModKey(path), m.Size, m.Stamp).Scan(&raw) != nil {
			return ""
		}
		var cached struct {
			Digest string `json:"logical_fingerprint"`
		}
		_ = json.Unmarshal([]byte(raw), &cached)
		return cached.Digest
	}
	return legacy(leftPath, left), legacy(rightPath, right)
}

func readModChaList(entry *zip.File, result map[string]bool) {
	name := modArchiveName(entry.Name)
	if !strings.HasSuffix(name, ".csv") || entry.UncompressedSize64 > 8<<20 {
		return
	}
	studio := strings.Contains(name, "abdata/studio/info/") && strings.HasPrefix(filepath.Base(name), "itemlist_")
	if !studio && !strings.Contains("/"+name, "/list/characustom") {
		return
	}
	stream, err := entry.Open()
	if err != nil {
		return
	}
	defer stream.Close()
	data, err := io.ReadAll(io.LimitReader(stream, 8<<20))
	if err != nil {
		return
	}
	data = bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf})
	if !utf8.Valid(data) {
		if converted, err := japanese.ShiftJIS.NewDecoder().Bytes(data); err == nil {
			data = converted
		}
	}
	reader := csv.NewReader(bytes.NewReader(data))
	reader.FieldsPerRecord = -1
	var headers map[string]int
	category := -1
	for line := 0; ; line++ {
		row, err := reader.Read()
		if err != nil {
			return
		}
		if headers == nil {
			if !studio && line == 0 && len(row) > 0 {
				if num, err := strconv.Atoi(strings.TrimSpace(row[0])); err == nil {
					category = num
				}
			}
			if len(row) == 0 || (!studio && !strings.EqualFold(strings.TrimSpace(row[0]), "id")) {
				continue
			}
			headers = make(map[string]int, len(row))
			for i, field := range row {
				headers[strings.ToLower(strings.TrimSpace(field))] = i
			}
			continue
		}
		field := func(names ...string) string {
			for _, name := range names {
				if index, ok := headers[name]; ok && index < len(row) {
					return strings.ToLower(strings.TrimSpace(row[index]))
				}
			}
			return ""
		}
		id, err := strconv.Atoi(field("id", "管理番号"))
		if err != nil || id < 0 {
			continue
		}
		kind := category
		bundle := field("mainab")
		file := field("maindata")
		if studio {
			if value, err := strconv.Atoi(field("category", "中間項目")); err == nil {
				kind = value
			}
			bundle = strings.TrimRight(field("manifest", "マニフェスト"), "/") + "/" + strings.TrimLeft(field("bundlepath", "bundle path", "バンドルパス"), "/")
			bundle = strings.TrimLeft(bundle, "/")
			file = field("filepath", "file path", "ファイルパス")
		}
		result[rawModJSON([]any{kind, id, field("name", "名称"), bundle, file, field("thumbab"), field("thumbtex")})] = true
	}
}

func modArchiveName(name string) string {
	return strings.TrimLeft(strings.ToLower(strings.ReplaceAll(name, `\`, "/")), "/")
}

var modVersionNumbers = regexp.MustCompile(`\d+`)

func modVersionOrder(left, right string) int {
	a, b := modVersionNumbers.FindAllString(left, -1), modVersionNumbers.FindAllString(right, -1)
	if len(a) == 0 || len(b) == 0 {
		return 0
	}
	value := func(parts []string, index int) string {
		if index >= len(parts) {
			return ""
		}
		return strings.TrimLeft(parts[index], "0")
	}
	for i := range max(len(a), len(b)) {
		x, y := value(a, i), value(b, i)
		if len(x) > len(y) {
			return 1
		}
		if len(x) < len(y) {
			return -1
		}
		if order := strings.Compare(x, y); order != 0 {
			return order
		}
	}
	return 0
}

func compareModEvidence(left, right modDuplicateEvidence) ModRecommendation {
	version := modVersionOrder(left.Version, right.Version)
	if left.Signature != "" && left.Signature == right.Signature {
		side := "right"
		if left.Size > right.Size || left.Size == right.Size && version < 0 {
			side = "left"
		}
		return ModRecommendation{Side: side, Confidence: "exact", Reason: "identical_contents"}
	}
	if len(left.ChaList) == 0 || len(right.ChaList) == 0 {
		return ModRecommendation{Reason: "insufficient_evidence"}
	}
	contained := func(a, b map[string]bool) bool {
		for key := range a {
			if !b[key] {
				return false
			}
		}
		return true
	}
	if len(left.ChaList) == len(right.ChaList) && contained(left.ChaList, right.ChaList) {
		return ModRecommendation{Reason: "same_chalist_content_differs"}
	}
	if version > 0 && len(right.ChaList) < len(left.ChaList) && contained(right.ChaList, left.ChaList) {
		return ModRecommendation{Side: "right", Confidence: "likely", Reason: "older_chalist_subset"}
	}
	if version < 0 && len(left.ChaList) < len(right.ChaList) && contained(left.ChaList, right.ChaList) {
		return ModRecommendation{Side: "left", Confidence: "likely", Reason: "older_chalist_subset"}
	}
	return ModRecommendation{Reason: "different_chalist"}
}

func (a *App) ModRepositoryArchiveRecommended(guid string, left, right ModDuplicateFile, expected string) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "归档比较结果", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	if err := a.repository.checkDuplicatePair(ctx, guid, left, right); err != nil {
		return ModActionResult{}, err
	}
	advice, err := a.repository.recommendDuplicate(ctx, left, right)
	if err != nil {
		return ModActionResult{}, err
	}
	target := ""
	if advice.Side == "left" {
		target = left.Path
	}
	if advice.Side == "right" {
		target = right.Path
	}
	if target == "" || !sameModPath(expected, target) {
		return ModActionResult{}, errors.New("归档建议已变化，请重新比较")
	}
	return a.repository.archiveDuplicate(ctx, guid, target, advice.Reason)
}

func (r *modRepository) checkDuplicatePair(ctx context.Context, guid string, left, right ModDuplicateFile) error {
	index, err := r.review(ctx)
	if err != nil {
		return err
	}
	for _, group := range index.Duplicates {
		if group.GUID != guid {
			continue
		}
		contains := func(file ModDuplicateFile) bool {
			return slices.ContainsFunc(group.Files, func(candidate ModDuplicateFile) bool {
				return candidate.Source == file.Source && sameModPath(candidate.Path, file.Path) && candidate.Version == file.Version
			})
		}
		if contains(left) && contains(right) {
			return nil
		}
	}
	return errors.New("对比文件已离开当前重复索引")
}

type ModDeepMatch struct {
	Digest  string `json:"digest"`
	Size    int64  `json:"size"`
	Stamp   string `json:"stamp"`
	Objects int    `json:"objects"`
	Total   uint64 `json:"total"`
}

func (a *App) ModRepositoryArchiveDeepMatch(guid string, left, right ModDuplicateFile, matchLeft, matchRight ModDeepMatch, expected string) (_ ModActionResult, logErr error) {
	ctx, done, err := a.repository.beginJob("Mod 仓库", "归档深度对比结果", &logErr)
	if err != nil {
		return ModActionResult{}, err
	}
	defer done()
	if sameModPath(left.Path, right.Path) || len(matchLeft.Digest) != 64 || matchLeft.Digest != matchRight.Digest {
		return ModActionResult{}, errors.New("两侧深度指纹未匹配")
	}
	if err := a.repository.checkDuplicatePair(ctx, guid, left, right); err != nil {
		return ModActionResult{}, err
	}
	if err := a.ModRepositorySaveDeepComparison([]ModDuplicateFile{left, right}, []ModDeepMatch{matchLeft, matchRight}); err != nil {
		return ModActionResult{}, err
	}
	target := right.Path
	if deepPreferredSide(matchLeft.Size, matchLeft.Total, matchRight.Size, matchRight.Total) == "left" {
		target = left.Path
	}
	if !sameModPath(expected, target) {
		return ModActionResult{}, errors.New("归档建议已变化，请重新比较")
	}
	return a.repository.archiveDuplicate(ctx, guid, target, "deep_logically_identical")
}

func (a *App) ModRepositorySaveDeepComparison(files []ModDuplicateFile, matches []ModDeepMatch) error {
	if len(files) != 2 || len(matches) != 2 || sameModPath(files[0].Path, files[1].Path) {
		return errors.New("深度对比候选无效")
	}
	sources, err := a.ModRepositorySources()
	if err != nil {
		return err
	}
	for i, file := range files {
		match := matches[i]
		if decoded, err := hex.DecodeString(match.Digest); err != nil || len(decoded) != 32 {
			return errors.New("深度指纹无效")
		}
		index := slices.IndexFunc(sources, func(s ModSource) bool { return s.Key == file.Source })
		if index < 0 {
			return errors.New("来源已变更")
		}
		opened, err := modOpenIndexed(ModRow{Root: sources[index].Root, Path: file.Path})
		if err != nil {
			return err
		}
		stat, err := opened.Stat()
		if err != nil || stat.Size() != match.Size || fmt.Sprint(stat.ModTime().UnixNano()) != match.Stamp {
			_ = opened.Close()
			return errors.New("文件在分析后已变化，请重新比较")
		}
		archive, err := zip.NewReader(opened, stat.Size())
		_ = opened.Close()
		if err != nil {
			return err
		}
		var total uint64
		for _, entry := range archive.File {
			if !entry.FileInfo().IsDir() {
				total += entry.UncompressedSize64
			}
		}
		if total != match.Total {
			return errors.New("压缩包资源总大小已变化")
		}
	}
	db, err := a.repository.connection()
	if err != nil {
		return err
	}
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	for i, file := range files {
		value := matches[i]
		if _, err := tx.Exec(`INSERT OR REPLACE INTO zipmod_v3_deep_comparison(path_key,file_size,mtime_ns,digest,objects) VALUES(?,?,?,?,?)`, normalizedModKey(file.Path), value.Size, value.Stamp, value.Digest, value.Objects); err != nil {
			return err
		}
	}
	return tx.Commit()
}
