package desktop

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"sync/atomic"

	"golang.org/x/sync/semaphore"
)

var modCardTypes = []string{"character", "coordinate", "scene"}

const modCardParserVersion = 3

func (a *App) ModRepositoryWorkerLimits() [2]int {
	return modWorkerLimits()
}

func modWorkerLimits() [2]int {
	total, _ := modSystemMemory()
	scenes := 4
	if total > 0 {
		scenes = max(1, min(16, int(total/(2<<30))))
	}
	return [2]int{max(1, min(16, runtime.NumCPU())), scenes}
}

func modSceneWorkers(requested, uiLimit, cpus, count int, total, available, largestExtra int64) int {
	memoryLimit := uiLimit
	if total > 0 && available >= 0 {
		reserve := max(1<<30, min(4<<30, total*15/100))
		estimated := modSceneMemory(largestExtra)
		memoryLimit = max(1, int(max(0, available-reserve)/estimated))
	}
	return min(requested, uiLimit, max(1, cpus), max(0, count), memoryLimit, 16)
}

func modSceneMemory(extra int64) int64 { return (64 << 20) + (max(0, extra)*13+3)/4 }

func normalizeModScanRules(rules ModRules) ModRules {
	limits := modWorkerLimits()
	if rules.Workers < 1 {
		rules.Workers = 3
	}
	if rules.SceneWorkers < 1 {
		rules.SceneWorkers = 4
	}
	rules.Workers = min(rules.Workers, limits[0])
	rules.SceneWorkers = min(rules.SceneWorkers, limits[1])
	if len(rules.CardTypes) == 0 {
		rules.CardTypes = slices.Clone(modCardTypes)
	}
	return rules
}

type modCardTask struct {
	Rel  string
	Key  string
	Info fs.FileInfo
	Meta *cardMetadata
}
type modCardParsed struct {
	Task  modCardTask
	GUIDs []string
	Err   error
}

func readV3CardDependencies(ctx context.Context, db *sql.DB) (map[string]modDependencyRecord, error) {
	rows, err := db.QueryContext(ctx, `SELECT path_key,file_size,mtime_ns,guids FROM zipmod_v3_card_dependencies WHERE parser_version=?`, modCardParserVersion)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := map[string]modDependencyRecord{}
	for rows.Next() {
		var key, raw string
		value := modDependencyRecord{Status: "ok"}
		if err := rows.Scan(&key, &value.Size, &value.MTime, &raw); err != nil {
			return nil, err
		}
		if json.Unmarshal([]byte(raw), &value.GUIDs) == nil {
			result[key] = value
		}
	}
	return result, rows.Err()
}

func saveV3CardDependencies(ctx context.Context, db *sql.DB, parsed []modCardParsed) error {
	if len(parsed) == 0 {
		return nil
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	stmt, err := tx.PrepareContext(ctx, `INSERT OR REPLACE INTO zipmod_v3_card_dependencies(path_key,file_size,mtime_ns,parser_version,guids) VALUES(?,?,?,?,?)`)
	if err != nil {
		return err
	}
	defer stmt.Close()
	for _, record := range parsed {
		if record.Err != nil {
			continue
		}
		if _, err = stmt.ExecContext(ctx, record.Task.Key, record.Task.Info.Size(), record.Task.Info.ModTime().UnixNano(), modCardParserVersion, rawModJSON(record.GUIDs)); err != nil {
			return err
		}
	}
	return tx.Commit()
}

func (r *modRepository) cardCoverage(ctx context.Context, db *sql.DB, roots []ModCardRoot, rules ModRules) (map[string]map[string]bool, map[string]bool, []string, error) {
	used := map[string]map[string]bool{"kk": {}, "kks": {}}
	unavailable := map[string]bool{}
	cardCount := map[string]int{}
	rules = normalizeModScanRules(rules)
	fullySelected := len(rules.CardTypes) == len(modCardTypes)
	warnings := []string{}
	legacy, err := readModDependencies(ctx, db)
	if err != nil {
		return nil, nil, nil, err
	}
	cache, err := readV3CardDependencies(ctx, db)
	if err != nil {
		return nil, nil, nil, err
	}
	for _, source := range roots {
		if source.Kind != "" && !slices.Contains(rules.CardTypes, source.Kind) {
			continue
		}
		r.report("检查卡片依赖", 0, 0, source.Path)
		root, err := os.OpenRoot(source.Path)
		if err != nil {
			unavailable[source.Game] = true
			warnings = append(warnings, "无法读取卡片目录："+source.Path)
			continue
		}
		var tasks []modCardTask
		missing := 0
		accept := func(guids []string) {
			cardCount[source.Game]++
			for _, guid := range guids {
				used[source.Game][guid] = true
			}
		}
		walkErr := fs.WalkDir(root.FS(), ".", func(path string, entry fs.DirEntry, walkErr error) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			if walkErr != nil {
				return walkErr
			}
			if entry.IsDir() && strings.EqualFold(entry.Name(), ".onion_resource_cache") {
				return fs.SkipDir
			}
			if entry.IsDir() || entry.Type()&(fs.ModeSymlink|fs.ModeIrregular) != 0 || !strings.EqualFold(filepath.Ext(path), ".png") {
				return nil
			}
			info, err := entry.Info()
			if err != nil {
				return err
			}
			key := normalizedModKey(filepath.Join(source.Path, filepath.FromSlash(path)))
			var metadata *cardMetadata
			if source.Kind == "" && !fullySelected {
				metadata, err = inspectCard(root, path, info)
				if err != nil {
					missing++
					return nil
				}
				if metadata == nil || !slices.Contains(rules.CardTypes, metadata.Kind) {
					return nil
				}
			}
			// Legacy caches can confirm a reference, but their absence of a
			// short ID cannot justify moving that mod out of the game.
			if old := legacy[key]; old.Status == "ok" && old.Size == info.Size() && old.MTime == info.ModTime().UnixNano() {
				for _, guid := range old.GUIDs {
					used[source.Game][guid] = true
				}
			}
			if known := cache[key]; known.Status == "ok" && known.Size == info.Size() && known.MTime == info.ModTime().UnixNano() {
				accept(known.GUIDs)
				return nil
			}
			if metadata == nil {
				metadata, err = inspectCard(root, path, info)
			}
			if err != nil {
				missing++
				return nil
			}
			if metadata != nil && slices.Contains(rules.CardTypes, metadata.Kind) {
				tasks = append(tasks, modCardTask{path, key, info, metadata})
			}
			return nil
		})
		parsed := r.parseModCards(ctx, root, tasks, rules)
		_ = root.Close()
		if ctx.Err() != nil {
			return nil, nil, nil, ctx.Err()
		}
		if err := saveV3CardDependencies(ctx, db, parsed); err != nil {
			return nil, nil, nil, err
		}
		for _, record := range parsed {
			if record.Err != nil {
				missing++
				continue
			}
			accept(record.GUIDs)
			cache[record.Task.Key] = modDependencyRecord{Size: record.Task.Info.Size(), MTime: record.Task.Info.ModTime().UnixNano(), Status: "ok", GUIDs: record.GUIDs}
		}
		if walkErr != nil || missing > 0 {
			unavailable[source.Game] = true
			warning := fmt.Sprintf("%s：%d 张卡片无法完整解析，未引用状态无法判断。", source.Path, missing)
			if walkErr != nil {
				warning += " " + walkErr.Error()
			}
			warnings = append(warnings, warning)
		}
	}
	complete := map[string]bool{"kk": !unavailable["kk"] && cardCount["kk"] > 0, "kks": !unavailable["kks"] && cardCount["kks"] > 0}
	return used, complete, warnings, nil
}

func (r *modRepository) parseModCards(ctx context.Context, root *os.Root, tasks []modCardTask, rules ModRules) []modCardParsed {
	results := make([]modCardParsed, len(tasks))
	var regular, scenes []int
	var largestScene int64
	for index, task := range tasks {
		if task.Meta.Kind == "scene" {
			scenes = append(scenes, index)
			largestScene = max(largestScene, task.Info.Size()-task.Meta.PNGBytes)
		} else {
			regular = append(regular, index)
		}
	}
	total, available := modSystemMemory()
	budget := int64(512 << 20)
	if total > 0 {
		budget = max(budget, available-min(max(total*15/100, 1<<30), 4<<30))
	}
	pool := semaphore.NewWeighted(budget)
	var complete atomic.Int64
	var group sync.WaitGroup
	parsePool := func(indexes []int, workers int) {
		var next atomic.Int64
		for range min(workers, len(indexes)) {
			group.Add(1)
			go func() {
				defer group.Done()
				for ctx.Err() == nil {
					n := int(next.Add(1)) - 1
					if n >= len(indexes) {
						return
					}
					i := indexes[n]
					task := tasks[i]
					size := min(task.Info.Size()-task.Meta.PNGBytes, cardMPMaxBlob)
					weight := min(budget, modSceneMemory(size))
					if err := pool.Acquire(ctx, weight); err != nil {
						return
					}
					guids, err := readArchiveCardGUIDs(ctx, root, task.Rel, task.Info, task.Meta)
					pool.Release(weight)
					if stat, statErr := root.Stat(task.Rel); statErr != nil || stat.Size() != task.Info.Size() || !stat.ModTime().Equal(task.Info.ModTime()) {
						err = fmt.Errorf("解析期间卡片已改变：%s", task.Rel)
					}
					values := make([]string, 0, len(guids))
					for guid := range guids {
						values = append(values, guid)
					}
					slices.Sort(values)
					results[i] = modCardParsed{task, values, err}
					done := int(complete.Add(1))
					if done%8 == 0 || done == len(tasks) {
						r.report("解析卡片依赖", done, len(tasks), filepath.Base(task.Rel))
					}
				}
			}()
		}
	}
	parsePool(regular, rules.Workers)
	parsePool(scenes, modSceneWorkers(rules.SceneWorkers, modWorkerLimits()[1], runtime.NumCPU(), len(scenes), total, available, largestScene))
	group.Wait()
	return results
}
