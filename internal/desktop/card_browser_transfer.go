package desktop

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"golang.org/x/sys/windows"
)

type browserTransferRequest struct {
	sources     []string
	destination string
	move        bool
	clipboard   uintptr
}

type browserTransferItem struct {
	info        os.FileInfo
	replacement *browserTransferReplacement
}

type browserTransferReplacement struct {
	info   os.FileInfo
	digest [32]byte
}

func (l *library) protectedBrowserFolder(path string) bool {
	state := l.status()
	roots := state.Roots
	if len(roots) == 0 && state.Root != "" {
		roots = []string{state.Root}
	}
	for _, root := range roots {
		if _, err := modRelative(path, root); sameModPath(path, root) || err == nil {
			return true
		}
	}
	return false
}

func (a *App) browserPathsForCards(ids []string) ([]string, error) {
	cards, _, err := a.library.selectedBrowserCards(ids)
	if err != nil {
		return nil, err
	}
	paths := make([]string, 0, len(cards))
	for _, card := range cards {
		source, err := browserCardSource(card)
		if err != nil {
			return nil, fmt.Errorf("%s · %w", card.Name, err)
		}
		paths = append(paths, source.path())
	}
	return paths, nil
}

func (a *App) PreviewCardBrowserFolderTransfer(source, destination string, move bool) (CardBrowserOperationView, error) {
	path, err := a.library.browserDestination(source)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	return a.previewBrowserTransfer(browserTransferRequest{sources: []string{path}, destination: destination, move: move}, nil, "")
}

func (a *App) PreviewCardBrowserDrop(paths []string, destination string, move bool) (CardBrowserOperationView, error) {
	return a.previewBrowserTransfer(browserTransferRequest{sources: paths, destination: destination, move: move}, nil, "")
}

func (a *App) ResolveCardBrowserTransferConflicts(id string, choices map[string]string) (CardBrowserOperationView, error) {
	state := &a.cardBrowserOps
	state.mu.Lock()
	plan := state.plan
	state.mu.Unlock()
	if plan == nil || plan.ID != id || plan.transfer == nil {
		return CardBrowserOperationView{}, errors.New("预览已失效，请重新预览")
	}
	for _, item := range plan.Items {
		if !item.Conflict {
			continue
		}
		switch choices[item.Source] {
		case "rename", "skip":
		case "overwrite":
			if !item.CanReplace {
				return CardBrowserOperationView{}, errors.New("无法替换此目标")
			}
		default:
			return CardBrowserOperationView{}, errors.New("请选择每个同名项目的处理方式")
		}
	}
	return a.previewBrowserTransfer(*plan.transfer, choices, plan.retryOf)
}

func browserTransferInfo(path string) (os.FileInfo, error) {
	if !filepath.IsAbs(path) || filepath.Dir(path) == path || strings.HasPrefix(path, `\\?\`) || strings.HasPrefix(path, `\\.\`) ||
		strings.Contains(path[len(filepath.VolumeName(path)):], ":") {
		return nil, errors.New("文件路径无效")
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		return nil, err
	}
	if !sameModPath(resolved, path) {
		return nil, errors.New("文件路径包含链接")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if browserTransferIsReparsePoint(info) || !info.IsDir() && !info.Mode().IsRegular() {
		return nil, errors.New("仅支持普通文件和文件夹")
	}
	return info, nil
}

func browserTransferIsReparsePoint(info os.FileInfo) bool {
	data, ok := info.Sys().(*syscall.Win32FileAttributeData)
	return ok && data.FileAttributes&windows.FILE_ATTRIBUTE_REPARSE_POINT != 0
}

func (a *App) previewBrowserTransfer(request browserTransferRequest, choices map[string]string, retryOf string) (_ CardBrowserOperationView, logErr error) {
	destination, err := a.library.browserDestination(request.destination)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	destinationInfo, err := os.Stat(destination)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	if len(request.sources) == 0 || len(request.sources) > browserTransferLimit {
		return CardBrowserOperationView{}, errors.New("请选择要处理的文件或文件夹")
	}
	ctx, finish, err := a.repository.beginJob("卡片浏览器", "预览文件操作", &logErr)
	if err != nil {
		return CardBrowserOperationView{}, err
	}
	defer finish()
	action := "copy"
	if request.move {
		action = "move"
	}
	plan := &cardBrowserOperation{
		CardBrowserOperationView: CardBrowserOperationView{ID: shareID(), Action: action, Items: []CardBrowserOperationItem{}},
		transfer:                 &request, destinationInfo: destinationInfo, retryOf: retryOf,
	}
	reserved, seen, sources := map[string]bool{}, map[string]bool{}, map[string]bool{}
	for _, path := range request.sources {
		sources[cardBrowserPathKey(path)] = true
	}
	for _, raw := range request.sources {
		if err := ctx.Err(); err != nil {
			return CardBrowserOperationView{}, err
		}
		path := filepath.Clean(raw)
		key := cardBrowserPathKey(path)
		if seen[key] {
			continue
		}
		seen[key] = true
		item := a.planBrowserTransferItem(ctx, path, destination, request.move, choices[path], reserved, sources)
		plan.Items = append(plan.Items, item)
	}
	a.cardBrowserOps.mu.Lock()
	a.cardBrowserOps.plan = plan
	a.cardBrowserOps.mu.Unlock()
	return plan.CardBrowserOperationView, nil
}

func (a *App) planBrowserTransferItem(ctx context.Context, source, destination string, move bool, choice string, reserved, sources map[string]bool) CardBrowserOperationItem {
	item := CardBrowserOperationItem{Source: source}
	info, err := browserTransferInfo(source)
	if err != nil {
		item.Skip = err.Error()
		return item
	}
	item.IsDir = info.IsDir()
	if info.IsDir() {
		if a.library.protectedBrowserFolder(source) {
			item.Skip = "已登记的浏览器根目录及其上级不能复制或移动"
			return item
		}
		if _, err := modRelative(source, destination); sameModPath(source, destination) || err == nil {
			item.Skip = "不能复制或移动到自身或子目录"
			return item
		}
	}
	if move && sameModPath(filepath.Dir(source), destination) {
		item.Skip = "已在此文件夹中，请选择其他目标文件夹"
		return item
	}
	item.Target = filepath.Join(destination, filepath.Base(source))
	item.transfer = &browserTransferItem{info: info}
	key := cardBrowserPathKey(item.Target)
	existing, err := os.Lstat(item.Target)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		item.Skip = err.Error()
		return item
	}
	if existing != nil || reserved[key] {
		item.CanReplace = existing != nil && !browserTransferIsReparsePoint(existing) &&
			!reserved[key] && !sources[key] && !a.library.protectedBrowserFolder(item.Target)
		if item.CanReplace {
			for path := range sources {
				if _, err := modRelative(key, path); err == nil {
					item.CanReplace = false
					break
				}
			}
		}
		switch choice {
		case "skip":
			item.Skip = "目标已存在，已选择跳过"
			return item
		case "rename":
			item.Target, err = browserTransferUniqueTarget(item.Target, info.IsDir(), reserved)
		case "overwrite":
			if !item.CanReplace {
				item.Conflict = true
				return item
			}
			var digest [32]byte
			digest, err = browserTransferDigest(ctx, item.Target)
			if err == nil {
				item.transfer.replacement = &browserTransferReplacement{info: existing, digest: digest}
				item.Overwrite = true
			}
		default:
			item.Conflict = true
			reserved[key] = true
			return item
		}
		if err != nil {
			item.Skip = err.Error()
			return item
		}
		item.CanReplace = false
	}
	reserved[cardBrowserPathKey(item.Target)] = true
	return item
}

func browserTransferUniqueTarget(target string, directory bool, reserved map[string]bool) (string, error) {
	var extension string
	if !directory && filepath.Ext(filepath.Base(target)) != filepath.Base(target) {
		extension = filepath.Ext(target)
	}
	stem := strings.TrimSuffix(target, extension)
	for i := 1; i < 10000; i++ {
		candidate := fmt.Sprintf("%s (%d)%s", stem, i, extension)
		if reserved[cardBrowserPathKey(candidate)] {
			continue
		}
		if _, err := os.Lstat(candidate); errors.Is(err, os.ErrNotExist) {
			return candidate, nil
		} else if err != nil {
			return "", err
		}
	}
	return "", errors.New("没有可用的文件名")
}

func browserMoveLocal(source, target string) error {
	extended := func(path string) string {
		if strings.HasPrefix(path, `\\`) {
			return `\\?\UNC\` + path[2:]
		}
		return `\\?\` + path
	}
	from, err := windows.UTF16PtrFromString(extended(source))
	if err != nil {
		return err
	}
	to, err := windows.UTF16PtrFromString(extended(target))
	if err != nil {
		return err
	}
	return windows.MoveFileEx(from, to, windows.MOVEFILE_WRITE_THROUGH)
}

func browserTransferDigest(ctx context.Context, source string) ([32]byte, error) {
	info, err := browserTransferInfo(source)
	if err != nil {
		return [32]byte{}, err
	}
	if !info.IsDir() {
		return browserFileDigest(ctx, source)
	}
	return browserTransferTree(ctx, source, "")
}

// With a staging path, the same walk both copies the directory and records its contents.
func browserTransferTree(ctx context.Context, source, staging string) ([32]byte, error) {
	root, err := os.OpenRoot(source)
	if err != nil {
		return [32]byte{}, err
	}
	defer root.Close()
	hash := sha256.New()
	err = fs.WalkDir(root.FS(), ".", func(rel string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		before, err := entry.Info()
		if err != nil {
			return err
		}
		if browserTransferIsReparsePoint(before) {
			return fmt.Errorf("目录包含链接：%s", rel)
		}
		_, _ = fmt.Fprintf(hash, "%d:%s\x00", len(rel), rel)
		var target string
		if staging != "" {
			target = filepath.Join(staging, filepath.FromSlash(rel))
		}
		if entry.IsDir() {
			_, _ = hash.Write([]byte{'d'})
			if target != "" {
				return os.Mkdir(target, 0o700)
			}
			return nil
		}
		if !before.Mode().IsRegular() {
			return fmt.Errorf("目录包含无法读取的普通文件：%s", rel)
		}
		_, _ = hash.Write([]byte{'f'})
		input, err := root.Open(filepath.FromSlash(rel))
		if err != nil {
			return err
		}
		defer input.Close()
		fileHash := sha256.New()
		err = browserTransferFile(ctx, input, before, target, fileHash)
		if err != nil {
			return fmt.Errorf("%s · %w", rel, err)
		}
		_, _ = hash.Write(fileHash.Sum(nil))
		return nil
	})
	var digest [32]byte
	copy(digest[:], hash.Sum(nil))
	return digest, err
}

func browserTransferFile(ctx context.Context, source *os.File, before os.FileInfo, staging string, hash io.Writer) error {
	current, err := source.Stat()
	if err != nil || !browserTransferUnchanged(before, current) {
		return errors.New("源文件已经变化")
	}
	dest := hash
	var out *os.File
	if staging != "" {
		out, err = os.OpenFile(staging, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
		if err != nil {
			return err
		}
		dest = io.MultiWriter(out, hash)
	}
	count, err := io.Copy(dest, shareReader{ctx, source})
	if out != nil {
		err = errors.Join(err, out.Close())
	}
	if err != nil {
		return err
	}
	current, err = source.Stat()
	if err != nil || count != before.Size() || !browserTransferUnchanged(before, current) {
		return errors.New("源文件在复制期间变化")
	}
	if staging != "" {
		return os.Chtimes(staging, before.ModTime(), before.ModTime())
	}
	return nil
}

func browserTransferUnchanged(before, current os.FileInfo) bool {
	return before != nil && current != nil && os.SameFile(before, current) && before.IsDir() == current.IsDir() &&
		(before.IsDir() || before.Size() == current.Size() && before.ModTime().Equal(current.ModTime()))
}

func browserStageTransfer(ctx context.Context, source, staging string, info os.FileInfo) ([32]byte, error) {
	if info.IsDir() {
		return browserTransferTree(ctx, source, staging)
	}
	file, err := shareSingleFile(source)
	if err != nil {
		return [32]byte{}, err
	}
	handle, err := file.open()
	if err != nil {
		return [32]byte{}, err
	}
	defer handle.Close()
	hash := sha256.New()
	err = browserTransferFile(ctx, handle, info, staging, hash)
	var digest [32]byte
	copy(digest[:], hash.Sum(nil))
	return digest, err
}

// Neither the original nor a replaced target is removed until the new target is published.
func (a *App) publishBrowserTransfer(ctx context.Context, item CardBrowserOperationItem, move bool) (bool, [32]byte, error) {
	var digest [32]byte
	recycle := a.cardBrowserOps.recycle
	if recycle == nil {
		recycle = recycleModFile
	}
	transfer := item.transfer
	var scratch string
	defer func() {
		if scratch != "" {
			_ = os.RemoveAll(scratch)
		}
	}()
	makeScratch := func() error {
		if scratch != "" {
			return nil
		}
		var err error
		scratch, err = os.MkdirTemp(filepath.Dir(item.Target), ".onion-transfer-")
		return err
	}
	var backup string
	if replacement := transfer.replacement; replacement != nil {
		info, err := browserTransferInfo(item.Target)
		if err != nil || !browserTransferUnchanged(replacement.info, info) {
			return false, digest, errors.New("同名目标已经变化，请重新预览")
		}
		if err := makeScratch(); err != nil {
			return false, digest, err
		}
		backup = filepath.Join(scratch, "previous")
		if err := browserMoveLocal(item.Target, backup); err != nil {
			return false, digest, err
		}
	}
	restore := func(problem error) error {
		if backup != "" {
			if err := browserMoveLocal(backup, item.Target); err != nil {
				scratch = "" // Keep the original target at its recovery path.
				return fmt.Errorf("%w；原目标保留于 %s，自动还原失败：%v", problem, backup, err)
			}
		}
		return problem
	}
	if transfer.replacement != nil {
		current, err := browserTransferDigest(ctx, backup)
		if err != nil || current != transfer.replacement.digest {
			return false, digest, restore(errors.New("同名目标已经变化或操作已取消，请重新预览"))
		}
	}
	finish := func() (bool, [32]byte, error) {
		if backup != "" {
			if err := recycle(backup); err != nil {
				scratch = ""
				return true, digest, fmt.Errorf("文件已处理；原目标保留于 %s：%w", backup, err)
			}
		}
		return true, digest, nil
	}
	if move {
		var err error
		digest, err = browserTransferDigest(ctx, item.Source)
		if err != nil {
			return false, digest, restore(err)
		}
		if err = ctx.Err(); err != nil {
			return false, digest, restore(err)
		}
		if err = browserMoveLocal(item.Source, item.Target); err == nil {
			return finish()
		} else if !errors.Is(err, windows.ERROR_NOT_SAME_DEVICE) {
			return false, digest, restore(err)
		}
	}
	if err := makeScratch(); err != nil {
		return false, digest, restore(err)
	}
	staging := filepath.Join(scratch, "incoming")
	copied, err := browserStageTransfer(ctx, item.Source, staging, transfer.info)
	if err != nil {
		return false, digest, restore(err)
	}
	if err := ctx.Err(); err != nil {
		return false, digest, restore(err)
	}
	var sourceScratch, detached string
	restoreMove := func(problem error) error {
		if detached != "" {
			if err := browserMoveLocal(detached, item.Source); err != nil {
				problem = fmt.Errorf("%w；源文件保留于 %s，自动还原失败：%v", problem, detached, err)
			} else {
				_ = os.Remove(sourceScratch)
			}
		}
		return restore(problem)
	}
	if move {
		if copied != digest {
			return false, digest, restore(errors.New("源文件在移动期间变化"))
		}
		sourceScratch, err = os.MkdirTemp(filepath.Dir(item.Source), ".onion-transfer-")
		if err != nil {
			return false, digest, restore(err)
		}
		detached = filepath.Join(sourceScratch, "original")
		if err := browserMoveLocal(item.Source, detached); err != nil {
			_ = os.Remove(sourceScratch)
			return false, digest, restore(err)
		}
		verified, err := browserTransferDigest(ctx, detached)
		if err != nil || verified != digest {
			return false, digest, restoreMove(errors.New("源文件在移动期间变化或操作已取消"))
		}
	}
	if err := ctx.Err(); err != nil {
		return false, digest, restoreMove(err)
	}
	digest = copied
	if err := browserMoveLocal(staging, item.Target); err != nil {
		return false, digest, restoreMove(err)
	}
	var cleanupErr error
	if sourceScratch != "" {
		if err := os.RemoveAll(sourceScratch); err != nil {
			cleanupErr = fmt.Errorf("文件已移动；无法清理原卷的临时目录 %s：%w", sourceScratch, err)
		}
	}
	applied, published, backupErr := finish()
	return applied, published, errors.Join(cleanupErr, backupErr)
}

func (a *App) applyBrowserTransfer(ctx context.Context, plan *cardBrowserOperation, item CardBrowserOperationItem) (bool, [32]byte, error) {
	info, err := browserTransferInfo(item.Source)
	if err != nil || !browserTransferUnchanged(item.transfer.info, info) {
		return false, [32]byte{}, errors.New("源文件已经变化，请重新预览")
	}
	if info.IsDir() && a.library.protectedBrowserFolder(item.Source) {
		return false, [32]byte{}, errors.New("源文件夹已登记为浏览器根目录或其上级")
	}
	destination, err := a.library.browserDestination(plan.transfer.destination)
	if err != nil || !sameModPath(destination, filepath.Dir(item.Target)) {
		return false, [32]byte{}, errors.New("目标文件夹已经变化，请重新预览")
	}
	current, err := os.Stat(destination)
	if err != nil || !os.SameFile(plan.destinationInfo, current) {
		return false, [32]byte{}, errors.New("目标文件夹已经替换，请重新预览")
	}
	if item.Overwrite && a.library.protectedBrowserFolder(item.Target) {
		return false, [32]byte{}, errors.New("不能替换已登记的浏览器根目录及其上级")
	}
	return a.publishBrowserTransfer(ctx, item, plan.transfer.move)
}
