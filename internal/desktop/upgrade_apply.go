package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"slices"
	"time"
)

const upgradeMaxFile = int64(16 << 30)

type UpgradeBatch struct {
	CatalogSHA  string             `json:"catalog_sha256,omitempty"`
	ID          string             `json:"batch_id"`
	Game        string             `json:"game"`
	SourceKey   string             `json:"source_key,omitempty"`
	Root        string             `json:"game_root"`
	GUIDs       []string           `json:"manifest_guids"`
	Items       []UpgradeBatchItem `json:"items"`
	Manifest    string             `json:"manifest_path"`
	Status      string             `json:"status"`
	Errors      []string           `json:"errors"`
	Warnings    []string           `json:"warnings"`
	Staging     string             `json:"staging_path"`
	Started     float64            `json:"started_at"`
	Finished    float64            `json:"finished_at"`
	Schema      int                `json:"schema_version"`
	HasStaging  bool               `json:"has_staging,omitempty"`
	Recoverable bool               `json:"recoverable,omitempty"`
}
type UpgradeBatchItem struct {
	selectionID  string  // Original plan key, even if GUID matching redirects the installation.
	Path         string  `json:"relative_path"`
	Target       string  `json:"target_path"`
	Backup       string  `json:"backup_path"`
	Action       string  `json:"action"`
	Status       string  `json:"status"`
	OldSize      int64   `json:"old_size"`
	NewSize      int64   `json:"new_size"`
	OldSHA       string  `json:"old_sha256"`
	NewSHA       string  `json:"new_sha256"`
	Error        string  `json:"error"`
	GUID         string  `json:"task_guid"`
	GameRel      string  `json:"game_relative_path"`
	BackupKind   string  `json:"backup_kind"`
	Journal      string  `json:"journal_state"`
	Staged       string  `json:"staged_path"`
	Method       string  `json:"verify_method"`
	Committed    float64 `json:"committed_at"`
	DownloadNode string  `json:"download_node,omitempty"`
	ResumedBytes int64   `json:"resumed_bytes,omitempty"`
	ModGUID      string  `json:"mod_guid,omitempty"`
	ModAuthor    string  `json:"mod_author,omitempty"`
}

type upgradeSelectedPack struct {
	id, name string
	items    []UpgradeItem
	torrent  *upgradeTorrentSpec
}

func (a *App) UpgradeApply(id string, choices []string, extras bool) (_ UpgradeBatch, logErr error) {
	ctx, finish, err := a.beginUpgradeJob("应用 Mod 更新", &logErr)
	if err != nil {
		return UpgradeBatch{}, err
	}
	defer finish()
	a.upgrade.mu.Lock()
	plan := a.upgrade.plan
	a.upgrade.mu.Unlock()
	if plan == nil || id == "" || plan.ID != id {
		return UpgradeBatch{}, errors.New("更新计划已失效，请重新检查")
	}
	target := a.upgradeSelectedGame(plan.Game)
	if !plan.matchesDestination(target) {
		return UpgradeBatch{}, errors.New("下载目录已更改，请重新检查")
	}
	packs, err := upgradeResolveSelection(plan, choices, extras)
	if err != nil {
		return UpgradeBatch{}, err
	}
	if !target.repositoryDestination() {
		if err = a.repository.gamesClosed(); err != nil {
			return UpgradeBatch{}, err
		}
	}
	needed, _ := upgradeSpaceEstimate(packs, plan.prefs, plan.prefs.UseAria && a.upgradeHelper("aria2") != "")
	free, err := upgradeAvailableSpace(target.Root)
	if err != nil {
		return UpgradeBatch{}, fmt.Errorf("无法读取下载目录可用空间：%w", err)
	}
	if err = upgradeRequireSpace(free, needed); err != nil {
		return UpgradeBatch{}, err
	}
	if plan.retry && plan.local != nil {
		current, err := a.upgradeLocalMods(ctx, target, upgradeIgnored(target))
		if err != nil {
			return UpgradeBatch{}, fmt.Errorf("重试前刷新 Mod 索引失败：%w", err)
		}
		plan.local = current
	}
	transfer := &upgradeTransfer{}
	defer transfer.closeFTP()
	a.upgrade.mu.Lock()
	a.upgrade.plan, a.upgrade.transfer = nil, transfer
	a.upgrade.mu.Unlock()
	defer func() { a.upgrade.mu.Lock(); a.upgrade.transfer = nil; a.upgrade.mu.Unlock() }()
	batch, err := a.upgradeRunBatch(ctx, target, packs, transfer, plan)
	a.rememberUpgradeRetry(plan, packs, batch)
	if batch.ID != "" {
		a.logs.add("Mod 升级", "%s 批次 %s · %s · %d 个文件，%d 项错误", batch.Game, batch.ID, batch.Status, len(batch.Items), len(batch.Errors))
	}
	return batch, err
}

func upgradeResolveSelection(plan *UpgradePlan, choices []string, extras bool) ([]upgradeSelectedPack, error) {
	wanted := map[string]bool{}
	for _, id := range choices {
		wanted[id] = true
	}
	pathOwners := map[string]bool{}
	var groups []upgradeSelectedPack
	for _, task := range plan.Tasks {
		group := upgradeSelectedPack{id: task.ID, name: task.Name, torrent: task.torrent}
		for _, item := range task.Items {
			if !wanted[item.ID] {
				continue
			}
			if !item.Safe || task.Status != "ready" || (item.Action == "extra" && !extras) {
				return nil, errors.New("选择中包含未获确认的文件或清单外文件")
			}
			key := normalizedModKey(item.Target)
			if pathOwners[key] {
				return nil, fmt.Errorf("多个更新项目指向同一个文件：%s", item.Path)
			}
			pathOwners[key] = true
			group.items = append(group.items, item)
			delete(wanted, item.ID)
		}
		if len(group.items) > 0 {
			groups = append(groups, group)
		}
	}
	if len(wanted) > 0 || len(groups) == 0 {
		return nil, errors.New("请选择有效的更新文件")
	}
	return groups, nil
}

func saveUpgradeBatch(batch *UpgradeBatch) error {
	if target, err := upgradeBatchPath(batch.Root, batch.ID); err != nil || !sameModPath(target, batch.Manifest) {
		return errors.New("升级记录目录无效")
	}
	temp, err := stageJSON(batch.Manifest, batch)
	if err != nil {
		return err
	}
	defer os.Remove(temp)
	return os.Rename(temp, batch.Manifest)
}

func newUpgradeBatch(target UpgradeGame) (UpgradeBatch, error) {
	id := time.Now().Format("20060102_150405") + "_" + shareID()[:10]
	rel := path.Join(upgradeHistoryDir, id)
	if err := safeModDir(target.Root, filepath.FromSlash(rel)); err != nil {
		return UpgradeBatch{}, err
	}
	folder := filepath.Join(target.Root, filepath.FromSlash(rel))
	batch := UpgradeBatch{ID: id, Game: target.Game, SourceKey: target.SourceKey, Root: target.Root, GUIDs: []string{}, Items: []UpgradeBatchItem{},
		Manifest: filepath.Join(folder, "batch.json"), Status: "pending", Errors: []string{}, Warnings: []string{},
		Staging: filepath.Join(folder, "staging"), Started: modTimestamp(), Schema: 2}
	return batch, saveUpgradeBatch(&batch)
}

func (a *App) upgradeRunBatch(ctx context.Context, target UpgradeGame, groups []upgradeSelectedPack, transfer *upgradeTransfer, plan *UpgradePlan) (UpgradeBatch, error) {
	ctx = plan.publicFTP.bind(ctx)
	transfer.link = newUpgradeLinkSession(plan.local, groups)
	defer transfer.link.flush()
	batch, err := newUpgradeBatch(target)
	if err != nil {
		return batch, err
	}
	batch.CatalogSHA = plan.catalogSHA
	if _, unknown := upgradeSpaceEstimate(groups, plan.prefs, false); unknown > 0 {
		batch.Warnings = append(batch.Warnings, fmt.Sprintf("%d 个文件大小未知，空间预检仅计算已知大小", unknown))
	}
	client := a.upgradeClient()
	defer client.CloseIdleConnections()
	var completed int
	var installed bool
	for i, group := range groups {
		if ctx.Err() != nil {
			break
		}
		batch.GUIDs = append(batch.GUIDs, group.id)
		start := len(batch.Items)
		err := a.upgradeRunPack(ctx, client, &batch, group, transfer, i, len(groups), plan.prefs)
		if err == nil || errors.Is(err, errUpgradeIncomplete) {
			if transfer.link != nil {
				transfer.link.committed(batch.Items[start:])
			}
			if err == nil {
				completed++
			}
			for _, entry := range batch.Items[start:] {
				if entry.Status == "failed" {
					batch.Errors = append(batch.Errors, group.name+" · "+entry.Path+" · "+entry.Error)
				}
				installed = installed || entry.Journal == "committed"
			}
			continue
		}
		batch.Errors = append(batch.Errors, group.name+" · "+err.Error())
		for k := len(batch.Items) - 1; k >= start; k-- {
			item := &batch.Items[k]
			// A completed replace can precede the final journal write.
			switch item.Journal {
			case "skipped":
				continue
			case "committed", "replace_planned", "extra_move_planned":
				if rollbackErr := upgradeRestoreItem(context.Background(), &batch, item); rollbackErr != nil {
					item.Status, item.Error = "rollback_conflict", rollbackErr.Error()
					batch.Errors = append(batch.Errors, item.Path+" · "+item.Error)
				} else {
					item.Status, item.Journal = "rolled_back", "rolled_back"
				}
			default:
				// Do not expose partial staging to the history "resume" action.
				// Retry uses these bytes only after rechecking the full selection.
				if (item.Journal == "verified" || item.Status == "staged") && item.NewSHA != "" && item.Action != "extra" && item.Error == "" {
					item.Status = "cached"
				} else if item.Status != "failed" {
					item.Status = "rolled_back"
				}
				item.Journal = "rolled_back"
			}
		}
		if saveErr := saveUpgradeBatch(&batch); saveErr != nil {
			return batch, errors.Join(err, saveErr)
		}
	}
	switch {
	case ctx.Err() != nil:
		batch.Status = "cancelled"
	case completed == len(groups):
		batch.Status = "completed"
	case installed || completed > 0:
		batch.Status = "partial"
	default:
		batch.Status = "failed"
	}
	batch.Finished = modTimestamp()
	if slices.ContainsFunc(batch.Items, func(item UpgradeBatchItem) bool {
		return item.Journal == "committed" || item.Status == "rollback_conflict"
	}) {
		a.upgradeRefreshChanges(target, &batch)
	}
	// Installed files have already moved out. Remove the temporary torrent
	// payload too unless it is still being seeded or a retry needs the bytes.
	if !slices.ContainsFunc(batch.Items, func(i UpgradeBatchItem) bool { return i.Status == "cached" || upgradeCanResume(i) }) {
		if rel, ok := a.upgradeDisposableStaging(batch); ok {
			if err := upgradeRemoveTree(context.Background(), batch.Root, rel, ""); err != nil {
				batch.Warnings = append(batch.Warnings, "清理下载暂存失败 · "+err.Error())
			}
		}
	}
	return batch, saveUpgradeBatch(&batch)
}

func (a *App) upgradeRunPack(ctx context.Context, client *http.Client, batch *UpgradeBatch, pack upgradeSelectedPack, transfer *upgradeTransfer, index, total int, prefs upgradePreferences) error {
	start := len(batch.Items)
	batchDir := filepath.Dir(batch.Manifest)
	for _, item := range pack.items {
		if err := transfer.wait(ctx); err != nil {
			return err
		}
		rel, err := modRelative(batch.Root, item.Target)
		if err != nil {
			return err
		}
		gameRel := filepath.ToSlash(rel)
		target, err := upgradeTarget(batch.Root, gameRel, false)
		if err != nil {
			return err
		}
		current, err := upgradeFileState(ctx, target, item.snapshot.Exists)
		if err != nil {
			return err
		}
		if current != item.snapshot {
			return fmt.Errorf("预览后本地文件已变化：%s", item.Path)
		}
		entry := UpgradeBatchItem{selectionID: item.ID, Path: item.Path, Target: target, Action: item.Action, Status: "pending", OldSize: current.Size,
			OldSHA: current.SHA, NewSize: item.RemoteSize, GUID: pack.id, GameRel: gameRel, Journal: "staging", Method: item.Method}
		if item.Action != "new" {
			entry.Backup = filepath.Join(batchDir, "backup", filepath.FromSlash(gameRel))
			entry.BackupKind = item.Action
		}
		if item.Action != "extra" {
			entry.Staged = filepath.Join(batch.Staging, filepath.FromSlash(gameRel))
		}
		batch.Items = append(batch.Items, entry)
	}
	if err := saveUpgradeBatch(batch); err != nil {
		return err
	}
	stageErr := a.upgradeStagePack(ctx, client, batch, pack, start, transfer, prefs)
	if stageErr != nil {
		if !errors.Is(stageErr, errUpgradeIncomplete) {
			return stageErr
		}
		// A verified ZipMod is self-contained. Never move unlisted files
		// or install part of a loose multi-file payload on a failed download.
		for i := start; i < len(batch.Items); i++ {
			entry := &batch.Items[i]
			switch {
			case entry.Status == "failed":
				entry.Journal = "rolled_back"
			case entry.Action == "extra":
				entry.Status, entry.Journal, entry.Error = "skipped", "skipped", "同包有文件下载失败，保留清单外文件"
			case !upgradeIsZipMod(entry.Path):
				entry.Status, entry.Journal = "cached", "rolled_back"
			}
		}
		if err := saveUpgradeBatch(batch); err != nil {
			return err
		}
	}
	if transfer.link != nil {
		if err := transfer.link.checkPack(ctx, batch, pack, start); err != nil {
			return err
		}
	}
	if batch.SourceKey != "mod_repository" && batch.SourceKey != "mod_repository_2" {
		if err := a.repository.gamesClosed(); err != nil {
			return err
		}
	}
	for k := start; k < len(batch.Items); k++ {
		if err := transfer.wait(ctx); err != nil {
			return err
		}
		entry := &batch.Items[k]
		if entry.Journal != "verified" {
			continue
		}
		a.repository.report("正在提交更新", index, total, entry.Path)
		if err := upgradeCommitItem(ctx, batch, entry); err != nil {
			entry.Error = err.Error()
			return fmt.Errorf("%s · %w", entry.Path, err)
		}
	}
	return stageErr
}

var errUpgradeIncomplete = errors.New("部分文件下载或校验失败")

func (a *App) upgradeStagePack(ctx context.Context, client *http.Client, batch *UpgradeBatch, pack upgradeSelectedPack, start int, transfer *upgradeTransfer, prefs upgradePreferences) error {
	// Revalidate prior downloads before asking any network backend for files.
	pending := upgradeSelectedPack{id: pack.id, name: pack.name, torrent: pack.torrent}
	var indices []int
	var expired bool
	for i, item := range pack.items {
		if err := transfer.wait(ctx); err != nil {
			return err
		}
		entry := &batch.Items[start+i]
		if item.Cached && a.upgradeReuse(ctx, batch, entry, item, transfer) {
			if transfer.link != nil {
				entry.Journal = "staging"
			}
			continue
		}
		expired = expired || item.Cached
		item.Cached = false
		indices = append(indices, i)
		pending.items = append(pending.items, item)
	}
	if len(indices) != len(pack.items) {
		if err := saveUpgradeBatch(batch); err != nil {
			return err
		}
	}
	if len(indices) == 0 {
		return nil
	}
	if expired {
		// Missing/corrupt cache entries were excluded from the disk preflight.
		// Keep the backup allowance even for successfully reused files.
		recheck := pack
		recheck.items = slices.Clone(pack.items)
		for _, i := range indices {
			recheck.items[i].Cached = false
		}
		needed, _ := upgradeSpaceEstimate([]upgradeSelectedPack{recheck}, prefs, prefs.UseAria && a.upgradeHelper("aria2") != "")
		free, err := upgradeAvailableSpace(batch.Root)
		if err != nil {
			return err
		}
		if err = upgradeRequireSpace(free, needed); err != nil {
			return err
		}
	}
	torrent, err := a.upgradeTorrentPack(ctx, client, batch, pending, transfer, prefs)
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if err != nil {
		batch.Warnings = append(batch.Warnings, pack.name+" · "+err.Error()+"，将尝试直连下载")
	}
	aria := ""
	if prefs.UseAria {
		aria = a.upgradeHelper("aria2")
	}
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	type stagedItem struct {
		index int
		sha   string
		size  int64
		err   error
	}
	tasks := make(chan int, len(indices))
	results := make(chan stagedItem)
	stages := make([]string, len(pack.items))
	for _, i := range indices {
		stages[i] = batch.Items[start+i].Staged
		tasks <- i
	}
	close(tasks)
	for range min(len(indices), max(1, prefs.DirectWorkers)) {
		go func() {
			for index := range tasks {
				if ctx.Err() != nil {
					results <- stagedItem{index: index, err: ctx.Err()}
					continue
				}
				item := pack.items[index]
				result := stagedItem{index: index}
				if item.Action != "extra" {
					a.repository.report("正在下载并校验", index, len(pack.items), item.Path)
					result.sha, result.size, result.err = a.upgradeStageFile(ctx, client, batch, stages[index], item, transfer, aria, prefs.DownloadLimit, torrent[item.ID])
					if result.err == nil && item.RemoteTime > 0 {
						stamp := time.Unix(item.RemoteTime, 0)
						result.err = os.Chtimes(stages[index], stamp, stamp)
					}
				}
				results <- result
			}
		}()
	}
	var failure error
	for done := range indices {
		result := <-results
		entry := &batch.Items[start+result.index]
		if result.err != nil {
			if ctx.Err() == nil {
				entry.Status, entry.Error = "failed", result.err.Error()
				failure = errUpgradeIncomplete
			}
			continue
		}
		entry.NewSHA, entry.NewSize = result.sha, result.size
		transfer.mu.Lock()
		entry.DownloadNode = transfer.served[pack.items[result.index].ID]
		entry.ResumedBytes = transfer.resumed[pack.items[result.index].ID]
		transfer.mu.Unlock()
		entry.Status, entry.Journal = "staged", "verified"
		if transfer.link != nil {
			entry.Journal = "staging"
		}
		// Checkpoint downloads in chunks. No targets change during staging.
		if ctx.Err() == nil && (done+1)%64 == 0 {
			if err := saveUpgradeBatch(batch); err != nil {
				failure = err
				cancel()
			}
		}
	}
	if ctx.Err() == nil {
		if err := saveUpgradeBatch(batch); err != nil {
			return err
		}
	}
	if failure != nil {
		return failure
	}
	return ctx.Err()
}

func (a *App) upgradeStageFile(ctx context.Context, client *http.Client, batch *UpgradeBatch, staged string, item UpgradeItem, transfer *upgradeTransfer, aria string, limit int, torrentFile string) (string, int64, error) {
	item.Cached = false // A missing or invalid staged copy needs a new transfer.
	if _, err := upgradeBatchAsset(batch, staged); err != nil {
		return "", 0, err
	}
	parent, err := modRelative(batch.Root, filepath.Dir(staged))
	if err != nil {
		return "", 0, err
	}
	if err := safeModDir(batch.Root, parent); err != nil {
		return "", 0, err
	}
	if item.RemoteSize > upgradeMaxFile {
		return "", 0, errors.New("文件大小超过限制")
	}
	if torrentFile != "" {
		sha, n, err := a.upgradeCopyVerified(ctx, staged, item, transfer, func() (io.ReadCloser, error) { return os.Open(torrentFile) })
		if err == nil || item.remote.URL == "" && item.remote.fallback == "" {
			return sha, n, err
		}
	}
	return a.upgradeDownload(ctx, client, batch, staged, item, transfer, aria, limit)
}

func (a *App) upgradeCopyVerified(ctx context.Context, staged string, item UpgradeItem, transfer *upgradeTransfer, open func() (io.ReadCloser, error)) (string, int64, error) {
	var sha string
	var size int64
	err := shareWriteNew(staged, func(out *os.File) error {
		in, err := open()
		if err != nil {
			return err
		}
		defer in.Close()
		sha, size, err = a.upgradeVerifyPayload(ctx, out, item, transfer, in, out)
		return err
	})
	return sha, size, err
}

// Reuse and fresh downloads enforce the same checks. Cached files are read
// in place with io.Discard, then moved on the same volume after verification.
func (a *App) upgradeVerifyPayload(ctx context.Context, out *os.File, item UpgradeItem, transfer *upgradeTransfer, in io.Reader, dst io.Writer) (string, int64, error) {
	digest, crc := sha256.New(), crc32.NewIEEE()
	maxSize := upgradeMaxFile
	if item.RemoteSize >= 0 {
		maxSize = item.RemoteSize
	}
	phase := "正在下载并校验"
	if item.Cached {
		phase = "正在复核已下载文件"
	}
	stream := &upgradeProgressStream{Reader: upgradeStream{ctx, in, transfer}, onBytes: func(n int64) {
		a.repository.report(phase, int(n), int(max(0, item.RemoteSize)), item.Path)
	}}
	size, err := io.Copy(io.MultiWriter(dst, digest, crc), io.LimitReader(stream, maxSize+1))
	if err != nil {
		return "", 0, err
	}
	if size > maxSize || item.RemoteSize >= 0 && size != item.RemoteSize {
		return "", 0, errors.New("下载大小校验失败")
	}
	if item.remote.SHA != "" && hex.EncodeToString(digest.Sum(nil)) != item.remote.SHA {
		return "", 0, errors.New("下载 SHA-256 校验失败")
	}
	wantCRC := item.remote.contentCRC
	if wantCRC == 0 {
		wantCRC = item.remote.CRC
	}
	if wantCRC != 0 && crc.Sum32() != wantCRC {
		return "", 0, errors.New("下载 CRC32 校验失败")
	}
	if upgradeIsZipMod(item.Path) || upgradeIsZipMod(item.Target) {
		a.repository.report("正在校验 ZipMod", 0, 0, item.Path)
		if err := upgradeVerifyZipMod(ctx, out, size, transfer); err != nil {
			return "", 0, err
		}
	}
	if item.remote.SB3U != 0 {
		if !item.Cached {
			if err := out.Sync(); err != nil {
				return "", 0, err
			}
		}
		if actual := a.upgradeContentHash(ctx, out.Name()); actual != 0 && actual != item.remote.SB3U {
			return "", 0, errors.New("下载 SB3U 校验失败")
		}
	}
	if err := ctx.Err(); err != nil {
		return "", 0, err
	}
	return hex.EncodeToString(digest.Sum(nil)), size, nil
}

type upgradeProgressStream struct {
	io.Reader
	read, reported int64
	onBytes        func(int64)
}

func (r *upgradeProgressStream) Read(buffer []byte) (int, error) {
	n, err := r.Reader.Read(buffer)
	r.read += int64(n)
	if r.read-r.reported >= 512<<10 || err == io.EOF {
		r.onBytes(r.read)
		r.reported = r.read
	}
	return n, err
}

func upgradeBatchAsset(batch *UpgradeBatch, file string) (string, error) {
	if file == "" {
		return "", errors.New("升级批次缺少备份或暂存路径")
	}
	folder := filepath.Dir(batch.Manifest)
	rel, err := modRelative(folder, upgradeLongPath(file))
	if err != nil {
		return "", err
	}
	inside := path.Join(upgradeHistoryDir, batch.ID, filepath.ToSlash(rel))
	return upgradeTarget(batch.Root, inside, true)
}

func upgradeBatchTarget(batch *UpgradeBatch, item *UpgradeBatchItem) (string, error) {
	relative := item.GameRel
	if relative == "" {
		rel, err := modRelative(batch.Root, upgradeLongPath(item.Target))
		if err != nil {
			return "", err
		}
		relative = filepath.ToSlash(rel)
	}
	target, err := upgradeTarget(batch.Root, relative, false)
	if err != nil {
		return "", err
	}
	if relative == "" || !sameModPath(target, upgradeLongPath(item.Target)) {
		return "", errors.New("升级记录的目标路径与当前下载目录不符")
	}
	return target, nil
}

func upgradeCopyBackup(ctx context.Context, batch *UpgradeBatch, target, backup string) error {
	info, err := os.Stat(target)
	if err != nil {
		return err
	}
	rel, err := modRelative(batch.Root, filepath.Dir(backup))
	if err != nil {
		return err
	}
	if err = safeModDir(batch.Root, rel); err != nil {
		return err
	}
	if err := shareWriteNew(backup, func(out *os.File) error { return upgradeHashFile(ctx, target, out) }); err != nil {
		return err
	}
	return os.Chtimes(backup, info.ModTime(), info.ModTime())
}

func upgradeCommitItem(ctx context.Context, batch *UpgradeBatch, item *UpgradeBatchItem) error {
	if !slices.Contains([]string{"new", "update", "extra"}, item.Action) {
		return errors.New("升级记录文件动作无效")
	}
	target, err := upgradeBatchTarget(batch, item)
	if err != nil {
		return err
	}
	current, err := upgradeFileState(ctx, target, true)
	if err != nil {
		return err
	}
	commit := func(status string) error {
		item.Status, item.Journal, item.Committed = status, "committed", modTimestamp()
		return saveUpgradeBatch(batch)
	}
	if item.Action != "extra" && item.NewSHA != "" && current.Exists && current.SHA == item.NewSHA && item.Journal == "replace_planned" {
		return commit("applied")
	}
	if item.Action == "new" && current.Exists {
		return errors.New("目标文件在预览后已出现")
	}
	var staged string
	if item.Action == "update" || item.Action == "new" {
		staged, err = upgradeBatchAsset(batch, item.Staged)
		if err != nil {
			return err
		}
		verified, err := upgradeFileState(ctx, staged, true)
		if err != nil || !verified.Exists || item.NewSHA == "" || verified.SHA != item.NewSHA {
			return errors.New("暂存文件不可用或已更改")
		}
		upgradeReadModInfo(item, staged)
	}
	if item.Action != "new" {
		backup, err := upgradeBatchAsset(batch, item.Backup)
		if err != nil {
			return err
		}
		saved, err := upgradeFileState(ctx, backup, true)
		if err != nil {
			return err
		}
		if item.Action == "extra" && !current.Exists && saved.Exists && (item.OldSHA == "" || saved.SHA == item.OldSHA) {
			return commit("backed_up")
		}
		if !current.Exists || (item.OldSHA != "" && current.SHA != item.OldSHA) {
			return errors.New("目标文件在预览后已更改")
		}
		if item.OldSHA == "" {
			item.OldSHA = current.SHA
		}
		if saved.Exists {
			if saved.SHA != item.OldSHA {
				return errors.New("现有备份内容不符")
			}
		} else {
			item.Journal = "backup_planned"
			if err := saveUpgradeBatch(batch); err != nil {
				return err
			}
			if err := upgradeCopyBackup(ctx, batch, target, backup); err != nil {
				return err
			}
			saved, err = upgradeFileState(ctx, backup, true)
			if err != nil || saved.SHA != item.OldSHA {
				return errors.New("备份校验失败")
			}
		}
		item.Journal = "backup_complete"
		if err := saveUpgradeBatch(batch); err != nil {
			return err
		}
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	if latest, err := upgradeFileState(ctx, target, current.Exists); err != nil || latest != current {
		return errors.New("目标文件在提交前已更改")
	}
	if item.Action == "extra" {
		item.Journal = "extra_move_planned"
		if err := saveUpgradeBatch(batch); err != nil {
			return err
		}
		if err := os.Remove(target); err != nil {
			return err
		}
		return commit("backed_up")
	}
	parent, err := filepath.Rel(batch.Root, filepath.Dir(target))
	if err != nil {
		return err
	}
	if err = safeModDir(batch.Root, parent); err != nil {
		return err
	}
	item.Journal = "replace_planned"
	if err := saveUpgradeBatch(batch); err != nil {
		return err
	}
	if item.Action == "new" {
		err = moveModNoReplace(staged, target)
	} else {
		err = os.Rename(staged, target)
	}
	if err != nil {
		return err
	}
	return commit("applied")
}

func upgradeRestoreItem(ctx context.Context, batch *UpgradeBatch, item *UpgradeBatchItem) error {
	if !slices.Contains([]string{"new", "update", "extra"}, item.Action) {
		return errors.New("升级记录文件动作无效")
	}
	target, err := upgradeBatchTarget(batch, item)
	if err != nil {
		return err
	}
	current, err := upgradeFileState(ctx, target, true)
	if err != nil {
		return err
	}
	if item.Action == "new" {
		if !current.Exists {
			return nil
		}
		if item.NewSHA == "" || current.SHA != item.NewSHA {
			return errors.New("本地文件已更改，保留当前文件")
		}
		return os.Remove(target)
	}
	if current.Exists && item.OldSHA != "" && current.SHA == item.OldSHA {
		return nil
	}
	if current.Exists && (item.NewSHA == "" || current.SHA != item.NewSHA) {
		return errors.New("本地文件已更改，保留当前文件")
	}
	backup, err := upgradeBatchAsset(batch, item.Backup)
	if err != nil {
		return err
	}
	saved, err := upgradeFileState(ctx, backup, true)
	if err != nil || !saved.Exists || item.OldSHA != "" && saved.SHA != item.OldSHA {
		return errors.New("备份不可用或已更改")
	}
	dir := filepath.Dir(target)
	rel, err := filepath.Rel(batch.Root, dir)
	if err != nil {
		return err
	}
	if err = safeModDir(batch.Root, rel); err != nil {
		return err
	}
	temp, err := os.CreateTemp(dir, ".onion-upgrade-restore-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	err = upgradeHashFile(ctx, backup, temp)
	if err == nil {
		err = temp.Sync()
	}
	if err = errors.Join(err, temp.Close()); err != nil {
		return err
	}
	modified := time.Unix(0, saved.MTime)
	if err := os.Chtimes(temp.Name(), modified, modified); err != nil {
		return err
	}
	latest, err := upgradeFileState(ctx, target, current.Exists)
	if err != nil || latest != current {
		return errors.New("本地文件在恢复前已更改")
	}
	if !current.Exists {
		return moveModNoReplace(temp.Name(), target)
	}
	return os.Rename(temp.Name(), target)
}

func (a *App) upgradeRefreshChanges(target UpgradeGame, batch *UpgradeBatch) {
	if target.repositoryDestination() || (target.Separate && target.InstallRoot == "") {
		if err := a.upgradeRefreshIndex(target, batch); err != nil {
			batch.Warnings = append(batch.Warnings, "Mod 仓库索引更新失败 · "+err.Error())
		}
		return
	}
	configured := a.repository.configuredPath(target.Game + "_bepinex")
	if configured == "" {
		configured = filepath.Join(upgradeFirst(target.InstallRoot, target.Root), "BepInEx")
	}
	// Post-install cleanup only touches the chosen game's BepInEx cache.
	if err := a.repository.gamesClosed(); err == nil {
		if err := removeModGameCache(configured); err != nil && !errors.Is(err, fs.ErrNotExist) {
			batch.Warnings = append(batch.Warnings, "Sideloader 缓存未清理 · "+err.Error())
		}
	}
	if err := a.upgradeRefreshIndex(target, batch); err != nil {
		batch.Warnings = append(batch.Warnings, "Mod 共用索引更新失败 · "+err.Error())
	}
}
