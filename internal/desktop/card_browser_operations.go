package desktop

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
)

type cardBrowserOperationState struct {
	mu         sync.Mutex
	clipboard  browserFileClipboard
	plan       *cardBrowserOperation
	recycle    func(string) error
	duplicates []CardBrowserDuplicateGroup
	undo       map[string][]browserUndoItem
	retry      map[string]*cardBrowserOperation
}

type CardBrowserOperationRequest struct {
	Action      string                    `json:"action"`
	IDs         []string                  `json:"ids"`
	Destination string                    `json:"destination"`
	Names       map[string]string         `json:"names"`
	Batch       *CardBrowserRenameOptions `json:"batch,omitempty"`
	Game        string                    `json:"game"`
	CheckMods   bool                      `json:"checkMods"`
}

type CardBrowserOperationItem struct {
	Source     string `json:"source"`
	Target     string `json:"target,omitempty"`
	Skip       string `json:"skip,omitempty"`
	IsDir      bool   `json:"isDir,omitempty"`
	Conflict   bool   `json:"conflict,omitempty"`
	CanReplace bool   `json:"canReplace,omitempty"`
	Overwrite  bool   `json:"overwrite,omitempty"`
	card       Card
	kept       *Card
	digest     string
	transfer   *browserTransferItem
}

type CardBrowserOperationView struct {
	ID     string                     `json:"id"`
	Action string                     `json:"action"`
	Items  []CardBrowserOperationItem `json:"items"`
}

type cardBrowserOperation struct {
	CardBrowserOperationView
	request         CardBrowserOperationRequest
	transfer        *browserTransferRequest
	destinationInfo os.FileInfo
	retryOf         string
}

type CardBrowserOperationResult struct {
	ID        string   `json:"id,omitempty"`
	Action    string   `json:"action"`
	Count     int      `json:"count"`
	Skipped   int      `json:"skipped"`
	Issues    []string `json:"issues"`
	Date      float64  `json:"date"`
	Undoable  bool     `json:"undoable,omitempty"`
	Retryable bool     `json:"retryable,omitempty"`
}

type browserUndoItem struct {
	action, original, published string
	sha256                      [32]byte
	directory                   bool
}

const browserExecuteAction = "执行文件操作"

func (a *App) CardBrowserOperationProgress() ModProgress {
	r := a.repository
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.job != nil && r.logTask.scope == "卡片浏览器" && r.logTask.action == browserExecuteAction {
		return r.progress
	}
	return ModProgress{}
}

func (a *App) CancelCardBrowserOperation() {
	r := a.repository
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.job != nil && r.logTask.scope == "卡片浏览器" && r.logTask.action == browserExecuteAction {
		r.job()
	}
}

func browserCardSource(card Card) (shareInputFile, error) {
	full := cardBrowserFullPath(card)
	real, err := filepath.EvalSymlinks(full)
	if err != nil || !sameModPath(real, full) {
		return shareInputFile{}, errors.New("卡片路径已经变化或包含链接")
	}
	source, err := shareSingleFile(full)
	if err != nil {
		return shareInputFile{}, err
	}
	if source.info.Size() != card.Bytes || !source.info.ModTime().Equal(card.Modified) {
		return shareInputFile{}, errors.New("卡片已变化，请刷新后重试")
	}
	return source, nil
}

func (l *library) browserDestination(encoded string) (string, error) {
	root, relative, ok := strings.Cut(encoded, "|")
	l.mu.Lock()
	defer l.mu.Unlock()
	if !ok {
		root, relative = l.state.Root, encoded
	}
	if root == "" || (l.managed && browserRootIndex(l.roots, root) < 0) || (!l.managed && !sameModPath(root, l.state.Root)) {
		return "", errors.New("请选择浏览器树中的目标文件夹")
	}
	if relative == "" {
		relative = "."
	}
	if !filepath.IsLocal(filepath.FromSlash(relative)) {
		return "", errors.New("目标文件夹无效")
	}
	full := filepath.Join(root, filepath.FromSlash(relative))
	real, err := filepath.EvalSymlinks(full)
	if err != nil || !sameModPath(full, real) {
		return "", errors.New("目标文件夹不存在或包含链接")
	}
	if stat, err := os.Stat(full); err != nil || !stat.IsDir() {
		return "", errors.New("目标不是文件夹")
	}
	return full, nil
}

func browserMetadata(card Card) *cardMetadata {
	return &cardMetadata{Kind: card.Kind, Game: card.Game, Version: card.Version, Width: card.Width, Height: card.Height, PNGBytes: card.pngBytes}
}

var browserMaleName = regexp.MustCompile(`(?i)(^|[_\- .])(m|male|chara_m|koikatu_m)([_\- .]|$)`)
var browserFemaleName = regexp.MustCompile(`(?i)(^|[_\- .])(f|female|chara_f|koikatu_f)([_\- .]|$)`)

func (a *App) browserImportTarget(source shareInputFile, card Card, preferred string) (string, string, error) {
	game := card.Game
	if game != "kk" && game != "kks" {
		game = preferred
		if game != "kk" && game != "kks" {
			game = a.completionGame(browserMetadata(card), source.path(), "")
		}
	}
	kind := card.Kind
	if kind == "character" {
		kind = ""
		for _, gender := range []string{"female", "male"} {
			if _, err := modRelative(a.repository.configuredPath(game+"_"+gender), source.path()); err == nil {
				kind = gender
				break
			}
		}
		if kind == "" {
			switch {
			case browserFemaleName.MatchString(source.rel), strings.HasPrefix(strings.ToLower(source.rel), "koikatu_f"):
				kind = "female"
			case browserMaleName.MatchString(source.rel), strings.HasPrefix(strings.ToLower(source.rel), "koikatu_m"):
				kind = "male"
			default:
				kind = shareGenderFromCard(source, browserMetadata(card))
			}
		}
	}
	dir := a.repository.configuredPath(game + "_" + kind)
	if !filepath.IsAbs(dir) || filepath.Dir(dir) == dir {
		return "", game, fmt.Errorf("请在软件设置中配置 %s 的卡片目录", strings.ToUpper(game))
	}
	return filepath.Join(dir, source.rel), game, nil
}

func (a *App) PreviewCardBrowserOperation(request CardBrowserOperationRequest) (CardBrowserOperationView, error) {
	if request.Action == "copy" || request.Action == "move" {
		paths, err := a.browserPathsForCards(request.IDs)
		if err != nil {
			return CardBrowserOperationView{}, err
		}
		return a.previewBrowserTransfer(browserTransferRequest{sources: paths, destination: request.Destination, move: request.Action == "move"}, nil, "")
	}
	if !slices.Contains([]string{"import", "rename", "delete"}, request.Action) {
		return CardBrowserOperationView{}, errors.New("卡片操作无效")
	}
	cards, _, err := a.library.selectedBrowserCards(request.IDs)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	if request.Batch != nil && (request.Action != "rename" || len(cards) < 2) {
		return CardBrowserOperationView{}, errors.New("请选择至少两张卡片进行批量重命名")
	}
	ctx, finish, err := a.repository.beginJob("卡片浏览器", "预览文件操作", &err)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	defer func() {
		if finish != nil {
			finish()
		}
	}()
	// Only the decision survives preview. Dependency checks reuse the existing Mod catalog.
	var checks []CompletionCard
	plan := cardBrowserOperation{request: request, CardBrowserOperationView: CardBrowserOperationView{ID: shareID(), Action: request.Action, Items: []CardBrowserOperationItem{}}}
	reserved := map[string]bool{}
	for index, card := range cards {
		if err = ctx.Err(); err != nil {
			return CardBrowserOperationView{}, err
		}
		item := CardBrowserOperationItem{Source: cardBrowserFullPath(card), card: card}
		file, fileErr := browserCardSource(card)
		if fileErr == nil {
			switch request.Action {
			case "import":
				var game string
				item.Target, game, fileErr = a.browserImportTarget(file, card, request.Game)
				if fileErr == nil && request.CheckMods {
					checks = append(checks, CompletionCard{Path: item.Source, Name: card.Name, Game: game, Kind: card.Kind})
				}
			case "rename":
				if request.Batch != nil {
					item.Target, fileErr = browserBatchRenameTarget(item.Source, index, *request.Batch, reserved)
				} else {
					requested, provided := request.Names[card.ID]
					if !provided {
						requested = shareCharacterDisplayName(file, browserMetadata(card))
					}
					var name string
					name, fileErr = browserRenameFilename(item.Source, requested)
					if fileErr == nil {
						item.Target, fileErr = browserRenameTarget(item.Source, name, reserved)
					}
				}
				if item.Target == item.Source {
					item.Skip = "名称已经相同"
				}
			}
		}
		if fileErr != nil {
			if request.Action == "rename" {
				return CardBrowserOperationView{}, fmt.Errorf("%s · %w", filepath.Base(item.Source), fileErr)
			}
			item.Skip = fileErr.Error()
		}
		if request.Action == "import" && item.Skip == "" {
			if _, statErr := os.Lstat(item.Target); statErr == nil {
				item.Skip = "已有同名文件"
			} else if !errors.Is(statErr, os.ErrNotExist) {
				item.Skip = statErr.Error()
			}
		}
		plan.Items = append(plan.Items, item)
	}
	finish()
	finish = nil
	if len(checks) > 0 {
		// Import needs every row and must not replace the active completion report.
		result, checkErr := a.checkCompletion(checks, false)
		if checkErr != nil {
			return CardBrowserOperationView{}, checkErr
		}
		if len(result.Warnings) > 0 {
			return CardBrowserOperationView{}, fmt.Errorf("依赖检查有未完成项：%s", result.Warnings[0])
		}
		missing := map[string]bool{}
		for _, row := range result.Rows {
			if row.Local != "installed" && row.Local != "shader_installed" && row.Local != "shader_builtin" {
				missing[cardBrowserPathKey(row.CardPath)] = true
			}
		}
		for i := range plan.Items {
			if item := &plan.Items[i]; item.Skip == "" && missing[cardBrowserPathKey(item.Source)] {
				item.Skip = "存在缺失 Mod"
			}
		}
	}
	a.cardBrowserOps.mu.Lock()
	a.cardBrowserOps.plan = &plan
	a.cardBrowserOps.mu.Unlock()
	return plan.CardBrowserOperationView, nil
}

func (a *App) ExecuteCardBrowserOperation(id string) (_ CardBrowserOperationResult, logErr error) {
	state := &a.cardBrowserOps
	state.mu.Lock()
	defer state.mu.Unlock()
	plan := state.plan
	if plan == nil || plan.ID != id {
		return CardBrowserOperationResult{}, errors.New("预览已失效，请重新预览")
	}
	if slices.ContainsFunc(plan.Items, func(item CardBrowserOperationItem) bool { return item.Conflict }) {
		return CardBrowserOperationResult{}, errors.New("请先选择同名项目的处理方式")
	}
	ctx, finish, err := a.repository.beginJob("卡片浏览器", browserExecuteAction, &logErr)
	if err != nil {
		return CardBrowserOperationResult{}, err
	}
	state.plan = nil
	defer finish()
	result := CardBrowserOperationResult{ID: shareID(), Action: plan.Action, Date: modTimestamp(), Issues: []string{}}
	var undo []browserUndoItem
	var affected []string
	var failed []CardBrowserOperationItem
	for i, item := range plan.Items {
		if err := ctx.Err(); err != nil {
			result.Issues = append(result.Issues, "操作已取消")
			if plan.retryOf != "" {
				failed = append(failed, plan.Items[i:]...)
			}
			break
		}
		if item.Skip != "" {
			result.Skipped++
			continue
		}
		a.repository.report("正在处理", i, len(plan.Items), filepath.Base(item.Source))
		var applied bool
		var err error
		var digest [32]byte
		if item.transfer != nil {
			applied, digest, err = a.applyBrowserTransfer(ctx, plan, item)
		} else {
			applied, err = a.applyCardBrowserItem(ctx, plan, item)
			if applied && item.Target != "" {
				digest, _ = browserFileDigest(ctx, item.Target)
			}
		}
		if err != nil {
			result.Issues = append(result.Issues, filepath.Base(item.Source)+" · "+err.Error())
			if !applied {
				failed = append(failed, item)
			}
		}
		if applied {
			result.Count++
			affected = append(affected, item.Source, item.Target)
			if digest != ([32]byte{}) {
				undo = append(undo, browserUndoItem{
					action: plan.Action, original: item.Source, published: item.Target, sha256: digest, directory: item.IsDir,
				})
			}
			if err := a.syncBrowserOperationTags(plan.Action, item.Source, item.Target, item.IsDir); err != nil {
				result.Issues = append(result.Issues, "标签同步失败 · "+filepath.Base(item.Source))
			}
		} else if err == nil {
			result.Skipped++
		}
	}
	if plan.transfer != nil && plan.transfer.move && plan.transfer.clipboard != 0 && result.Count == len(plan.Items) && len(result.Issues) == 0 {
		if err := state.clipboard.clear(plan.transfer.clipboard); err != nil {
			result.Issues = append(result.Issues, err.Error())
		}
	}
	delete(state.retry, plan.retryOf)
	if len(failed) > 0 {
		if state.retry == nil {
			state.retry = map[string]*cardBrowserOperation{}
		}
		retry := *plan
		retry.Items = failed
		state.retry[result.ID] = &retry
		result.Retryable = true
	}
	if len(affected) > 0 {
		a.library.refreshBrowserPaths(affected)
	}
	if len(undo) > 0 {
		if state.undo == nil {
			state.undo = map[string][]browserUndoItem{}
		}
		state.undo[result.ID] = undo
		result.Undoable = true
	}
	a.logs.add("卡片浏览器", "文件操作完成 %d 项，跳过 %d 项，问题 %d 项", result.Count, result.Skipped, len(result.Issues))
	if err := a.saveCardBrowserHistory(result); err != nil {
		a.logs.add("卡片浏览器", "无法保存操作记录：%v", err)
	}
	return result, nil
}

func (a *App) applyCardBrowserItem(ctx context.Context, plan *cardBrowserOperation, item CardBrowserOperationItem) (bool, error) {
	visible, _ := a.library.browserCardSnapshot()
	if _, ok := visible.cardByID(item.card.ID); !ok {
		return false, errors.New("卡片已退出当前资源库")
	}
	source, err := browserCardSource(item.card)
	if err != nil {
		return false, err
	}
	switch plan.Action {
	case "delete":
		if item.kept != nil {
			for _, card := range []Card{*item.kept, item.card} {
				got, err := cardBrowserSHA(ctx, card)
				if err != nil || got != item.digest {
					return false, errors.New("保留卡片或副本已变化，请重新查重")
				}
			}
		}
		recycle := a.cardBrowserOps.recycle
		if recycle == nil {
			recycle = recycleModFile
		}
		err = recycle(item.Source)
		return err == nil, err
	case "import":
		target, _, err := a.browserImportTarget(source, item.card, plan.request.Game)
		if err != nil || !sameModPath(target, item.Target) {
			return false, errors.New("游戏目录设置已变化，请重新预览")
		}
		if err := ensureBrowserImportDirectory(filepath.Dir(target)); err != nil {
			return false, err
		}
		_, created, err := shareCopy(ctx, source, target, "import", false, nil)
		return created, err
	}
	if item.Source == item.Target {
		return false, nil
	}
	if sameModPath(item.Source, item.Target) {
		info, err := os.Stat(item.Target)
		if err != nil || !os.SameFile(info, source.info) {
			return false, errors.New("目标名称已被占用")
		}
		err = os.Rename(item.Source, item.Target)
	} else {
		err = moveModNoReplace(item.Source, item.Target)
	}
	return err == nil, err
}

func ensureBrowserImportDirectory(directory string) error {
	for current := directory; ; current = filepath.Dir(current) {
		resolved, err := filepath.EvalSymlinks(current)
		if err == nil {
			if !sameModPath(current, resolved) {
				return errors.New("目标目录包含链接")
			}
			break
		}
		if !errors.Is(err, os.ErrNotExist) || filepath.Dir(current) == current {
			return err
		}
	}
	return os.MkdirAll(directory, 0o700)
}

func (a *App) syncCardBrowserTags(action, source, target string) error {
	_, store := a.library.browserCardSnapshot()
	db, err := openBrowserTagDatabase(store.legacyResourceDatabase(), false)
	if err != nil {
		return err
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	oldKey, newKey := cardBrowserPathKey(source), cardBrowserPathKey(target)
	if target != "" && oldKey != newKey {
		if _, err := tx.Exec(`INSERT OR REPLACE INTO resource_card_ratings(path_key,path,rating)
			SELECT ?,?,rating FROM resource_card_ratings WHERE path_key=?`, newKey, target, oldKey); err != nil {
			return err
		}
		if _, err := tx.Exec(`INSERT OR IGNORE INTO resource_user_tags(path_key,path,tag,updated_at)
			SELECT ?,?,tag,? FROM resource_user_tags WHERE path_key=?`, newKey, target, modTimestamp(), oldKey); err != nil {
			return err
		}
	}
	if action == "delete" || (action == "move" || action == "rename") && oldKey != newKey {
		if _, err := tx.Exec(`DELETE FROM resource_card_ratings WHERE path_key=?`, oldKey); err != nil {
			return err
		}
		if _, err := tx.Exec(`DELETE FROM resource_user_tags WHERE path_key=?`, oldKey); err != nil {
			return err
		}
	}
	return tx.Commit()
}

func (a *App) CardBrowserHistory() []CardBrowserOperationResult {
	_, store := a.library.browserCardSnapshot()
	history := readCardBrowserHistory(store)
	state := &a.cardBrowserOps
	state.mu.Lock()
	defer state.mu.Unlock()
	for i := range history {
		history[i].Undoable = len(state.undo[history[i].ID]) > 0
		history[i].Retryable = state.retry[history[i].ID] != nil
	}
	return history
}

func readCardBrowserHistory(store indexStore) []CardBrowserOperationResult {
	var history []CardBrowserOperationResult
	_ = readJSON(filepath.Join(store.dir, "operation-history.json"), &history)
	return history
}

func (a *App) saveCardBrowserHistory(item CardBrowserOperationResult) error {
	_, store := a.library.browserCardSnapshot()
	if store.dir == "" {
		return nil
	}
	history := append([]CardBrowserOperationResult{item}, readCardBrowserHistory(store)...)
	for _, old := range history[min(len(history), 50):] {
		delete(a.cardBrowserOps.undo, old.ID)
		delete(a.cardBrowserOps.retry, old.ID)
	}
	return replaceJSON(filepath.Join(store.dir, "operation-history.json"), history[:min(len(history), 50)])
}

func (a *App) PreviewCardBrowserRetry(id string) (CardBrowserOperationView, error) {
	state := &a.cardBrowserOps
	state.mu.Lock()
	retry := state.retry[id]
	state.mu.Unlock()
	if retry == nil {
		return CardBrowserOperationView{}, errors.New("此操作没有可重试的失败项")
	}
	if retry.transfer != nil {
		request := *retry.transfer
		request.clipboard = 0
		request.sources = make([]string, 0, len(retry.Items))
		for _, item := range retry.Items {
			request.sources = append(request.sources, item.Source)
		}
		return a.previewBrowserTransfer(request, nil, id)
	}
	plan := *retry
	plan.ID, plan.retryOf = shareID(), id
	state.mu.Lock()
	state.plan = &plan
	state.mu.Unlock()
	return plan.CardBrowserOperationView, nil
}

func (a *App) syncBrowserOperationTags(action, source, target string, directory bool) error {
	if directory {
		err := a.updateCardBrowserFolderTags(source, target, action == "copy")
		if action != "copy" {
			return errors.Join(err, a.updateBrowserFolderPreferences(source, target))
		}
		return err
	}
	return a.syncCardBrowserTags(action, source, target)
}

func browserFileDigest(ctx context.Context, path string) ([32]byte, error) {
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil || !sameModPath(resolved, path) {
		return [32]byte{}, errors.New("文件已移动或包含链接")
	}
	file, err := shareSingleFile(path)
	if err != nil {
		return [32]byte{}, err
	}
	handle, err := file.open()
	if err != nil {
		return [32]byte{}, err
	}
	defer handle.Close()
	return shareFileHash(shareReader{ctx, handle})
}

func (a *App) UndoCardBrowserOperation(id string) (_ CardBrowserOperationResult, logErr error) {
	state := &a.cardBrowserOps
	state.mu.Lock()
	defer state.mu.Unlock()
	items := state.undo[id]
	if len(items) == 0 {
		return CardBrowserOperationResult{}, errors.New("此操作没有可撤销的文件")
	}
	ctx, finish, err := a.repository.beginJob("卡片浏览器", "撤销文件操作", &logErr)
	if err != nil {
		return CardBrowserOperationResult{}, err
	}
	defer finish()
	result := CardBrowserOperationResult{Action: "undo", Date: modTimestamp(), Issues: []string{}}
	var pending []browserUndoItem
	var affected []string
	for _, item := range items {
		if err := a.undoBrowserItem(ctx, item); err != nil {
			result.Issues = append(result.Issues, filepath.Base(item.published)+" · "+err.Error())
			pending = append(pending, item)
			continue
		}
		result.Count++
		affected = append(affected, item.original, item.published)
		action, target := "move", item.original
		if item.action == "copy" || item.action == "import" {
			action, target = "delete", ""
		}
		if err := a.syncBrowserOperationTags(action, item.published, target, item.directory); err != nil {
			result.Issues = append(result.Issues, "撤销完成，标签同步失败")
		}
	}
	if len(pending) == 0 {
		delete(state.undo, id)
	} else {
		state.undo[id] = pending
	}
	if len(affected) > 0 {
		a.library.refreshBrowserPaths(affected)
	}
	_ = a.saveCardBrowserHistory(result)
	return result, nil
}

func (a *App) undoBrowserItem(ctx context.Context, item browserUndoItem) error {
	digest, err := browserTransferDigest(ctx, item.published)
	if err != nil || digest != item.sha256 {
		return errors.New("目标文件已经变化，请检查后再处理")
	}
	if item.directory && a.library.protectedBrowserFolder(item.published) {
		return errors.New("目标文件夹现在是已登记的根目录或其上级")
	}
	if item.action == "copy" || item.action == "import" {
		recycle := a.cardBrowserOps.recycle
		if recycle == nil {
			recycle = recycleModFile
		}
		return recycle(item.published)
	}
	parent := filepath.Dir(item.original)
	resolved, err := filepath.EvalSymlinks(parent)
	if err != nil || !sameModPath(resolved, parent) {
		return errors.New("原目录已变化或包含链接")
	}
	if sameModPath(item.published, item.original) {
		original, err := os.Stat(item.original)
		published, publishedErr := os.Stat(item.published)
		if err != nil || publishedErr != nil || !os.SameFile(original, published) {
			return errors.New("原路径已被占用")
		}
		return os.Rename(item.published, item.original)
	}
	if item.action == "move" {
		info, err := browserTransferInfo(item.published)
		if err != nil {
			return err
		}
		_, _, err = a.publishBrowserTransfer(ctx, CardBrowserOperationItem{
			Source: item.published, Target: item.original, transfer: &browserTransferItem{info: info},
		}, true)
		return err
	}
	return moveModNoReplace(item.published, item.original)
}
