package desktop

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/rpc"
	"os"
	"os/exec"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	wr "github.com/wailsapp/wails/v2/pkg/runtime"
	win "golang.org/x/sys/windows"
)

// Each auxiliary Wails window renders just the card UI. Its only connection
// to the owning App is a private pair of inherited, anonymous pipes.
type browserPipes struct {
	io.ReadCloser
	io.WriteCloser
}

func (p browserPipes) Close() error { return errors.Join(p.ReadCloser.Close(), p.WriteCloser.Close()) }

type browserWindowHub struct {
	mu     sync.Mutex
	closed bool
	peers  map[int]*browserPeer
}
type browserPeer struct {
	intake   cardIntakeState
	imports  cardModSession
	deep     atomic.Pointer[modDeepSession]
	owner    *App
	pid      int
	initial  string
	ready    chan struct{}
	once     sync.Once
	done     chan struct{}
	incoming chan string
}

// A worker may still be streaming bundles when another window starts a comparison.
func (p *browserPeer) setDeepSession(next *modDeepSession) {
	if previous := p.deep.Swap(next); previous != nil {
		previous.close()
	}
}

func (h *browserWindowHub) close() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.closed = true
	for id, p := range h.peers {
		close(p.done)
		delete(h.peers, id)
	}
}

func (a *App) CardWindowRoute(mode, state string) error {
	return a.routeBrowserTab(os.Getpid(), mode, state)
}

func browserWindowAtPointer() int {
	var pt browserPoint
	if ok, _, _ := browserGetCursorPos.Call(uintptr(unsafe.Pointer(&pt))); ok == 0 {
		return 0
	}
	hwnd, _, _ := browserWindowAt.Call(uintptr(uint64(uint32(pt.X)) | uint64(uint32(pt.Y))<<32))
	root, _, _ := browserClipboardUser.NewProc("GetAncestor").Call(hwnd, 2)
	var pid uint32
	_, _ = win.GetWindowThreadProcessId(win.HWND(root), &pid)
	return int(pid)
}
func (a *App) routeBrowserTab(source int, mode, state string) error {
	if !json.Valid([]byte(state)) {
		return errors.New("无法读取标签页")
	}
	h := &a.cardWindows
	if mode == "attach" || mode == "drag" {
		target := os.Getpid()
		if mode == "drag" {
			target = browserWindowAtPointer()
		}
		if target == os.Getpid() && target != source {
			a.showBrowserMain("tab", state)
			return nil
		}
		h.mu.Lock()
		peer := h.peers[target]
		h.mu.Unlock()
		if peer != nil && target != source {
			select {
			case peer.incoming <- state:
				return nil
			case <-peer.done:
				return errors.New("目标窗口已关闭")
			case <-time.After(3 * time.Second):
				return errors.New("目标窗口未响应")
			}
		}
		if mode == "attach" {
			return errors.New("当前已在主窗口")
		}
	} else if mode != "new" {
		return errors.New("未知窗口操作")
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := exec.Command(exe, "-card-window")
	input, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		input.Close()
		return err
	}
	pipes := browserPipes{output, input}
	h.mu.Lock()
	if h.closed {
		h.mu.Unlock()
		pipes.Close()
		return errors.New("主窗口正在关闭")
	}
	if err = cmd.Start(); err != nil {
		h.mu.Unlock()
		pipes.Close()
		return err
	}
	peer := &browserPeer{owner: a, pid: cmd.Process.Pid, initial: state, ready: make(chan struct{}), done: make(chan struct{}), incoming: make(chan string)}
	if h.peers == nil {
		h.peers = map[int]*browserPeer{}
	}
	h.peers[peer.pid] = peer
	h.mu.Unlock()
	go func() {
		server := rpc.NewServer()
		if server.RegisterName("Browser", peer) == nil {
			server.ServeConn(pipes)
		}
		pipes.Close()
		_ = cmd.Wait()
		h.mu.Lock()
		if h.peers[peer.pid] == peer {
			delete(h.peers, peer.pid)
			close(peer.done)
		}
		h.mu.Unlock()
		a.library.cancelBrowserFocus(peer.pid, -1)
		peer.imports.cancel("")
		peer.intake.close()
		peer.setDeepSession(nil)
	}()
	select {
	case <-peer.ready:
		return nil
	case <-peer.done:
		return errors.New("独立窗口启动失败，原标签页已保留")
	case <-time.After(20 * time.Second):
		return errors.New("独立窗口启动较慢，原标签页已保留")
	}
}

func (a *App) showBrowserMain(action, data string) {
	wr.WindowUnminimise(a.ctx)
	wr.WindowShow(a.ctx)
	wr.EventsEmit(a.ctx, "card-window-action", action, data)
}

func (p *browserPeer) Initial(_ int, state *string) error {
	p.owner.cardWindows.mu.Lock()
	defer p.owner.cardWindows.mu.Unlock()
	*state = p.initial
	return nil
}
func (p *browserPeer) Ready(_ int, _ *int) error {
	p.once.Do(func() {
		p.owner.cardWindows.mu.Lock()
		p.initial = ""
		p.owner.cardWindows.mu.Unlock()
		close(p.ready)
	})
	return nil
}

// Use the existing long poll for changes, without waking or activating the window.
type BrowserWindowUpdate struct {
	Tab        string
	Appearance AppearancePreset
}

func (p *browserPeer) Appearance(_ int, preset *AppearancePreset) error {
	*preset, _ = p.owner.appearance.watch()
	return nil
}

func (p *browserPeer) Wait(current AppearancePreset, update *BrowserWindowUpdate) error {
	preset, changed := p.owner.appearance.watch()
	if current != preset {
		update.Appearance = preset
		return nil
	}
	select {
	case <-p.done:
		return io.EOF
	case update.Tab = <-p.incoming:
	case <-changed:
		update.Appearance, _ = p.owner.appearance.watch()
	case <-time.After(2 * time.Second):
	}
	return nil
}

type BrowserWindowCall struct {
	Method string
	Args   []json.RawMessage
}

func (p *browserPeer) Call(req BrowserWindowCall, reply *string) (err error) {
	// Only the explicitly listed card operations are reachable from a child.
	a := p.owner
	methods := map[string]any{
		"Status": a.Status, "Browse": a.Browse, "BrowseCardFolder": a.BrowseCardFolder, "CardBrowserList": a.CardBrowserList, "ResolveBrowserCards": a.ResolveBrowserCards,
		"CardBrowserFolders": a.CardBrowserFolders, "CardBrowserGameFolders": a.CardBrowserGameFolders,
		"RememberCardBrowserFolder": a.RememberCardBrowserFolder, "AddCardFolders": a.AddCardFolders,
		"RefreshCardBrowserRoot": a.RefreshCardBrowserRoot, "Cancel": a.Cancel, "RemoveCardBrowserRoot": a.RemoveCardBrowserRoot,
		"ReorderCardBrowserRoots": a.ReorderCardBrowserRoots, "PlaceCardBrowserRoot": a.PlaceCardBrowserRoot,
		"CreateCardBrowserFolder": a.CreateCardBrowserFolder, "EditCardBrowserFolder": a.EditCardBrowserFolder,
		"SetCardBrowserFolderMark": a.SetCardBrowserFolderMark, "CardBrowserHistory": a.CardBrowserHistory,
		"SetCardBrowserClipboard": a.SetCardBrowserClipboard, "CardBrowserHasClipboardFiles": a.CardBrowserHasClipboardFiles,
		"PreviewCardBrowserPaste": a.PreviewCardBrowserPaste, "PreviewCardBrowserDrop": a.PreviewCardBrowserDrop,
		"PreviewCardBrowserFolderTransfer": a.PreviewCardBrowserFolderTransfer, "PreviewCardBrowserOperation": a.PreviewCardBrowserOperation,
		"ResolveCardBrowserTransferConflicts": a.ResolveCardBrowserTransferConflicts, "ExecuteCardBrowserOperation": a.ExecuteCardBrowserOperation,
		"CardBrowserOperationProgress": a.CardBrowserOperationProgress, "CancelCardBrowserOperation": a.CancelCardBrowserOperation,
		"UndoCardBrowserOperation": a.UndoCardBrowserOperation, "PreviewCardBrowserRetry": a.PreviewCardBrowserRetry,
		"DragCardBrowserFiles": a.DragCardBrowserFiles, "RevealCardBrowserFile": a.RevealCardBrowserFile,
		"CardBrowserTagTargets":     a.CardBrowserTagTargets,
		"SetCardBrowserRating":      a.SetCardBrowserRating,
		"SetCardBrowserTagShortcut": a.SetCardBrowserTagShortcut,
		"ChangeCardBrowserTags":     a.ChangeCardBrowserTags, "UndoCardBrowserTags": a.UndoCardBrowserTags, "SaveCardBrowserTagFilter": a.SaveCardBrowserTagFilter,
		"CardBrowserTags": a.CardBrowserTags, "SetCardBrowserTag": a.SetCardBrowserTag, "EditCardBrowserTag": a.EditCardBrowserTag,
		"SetCardBrowserFavoriteTag": a.SetCardBrowserFavoriteTag, "SetCardBrowserTagGroup": a.SetCardBrowserTagGroup,
		"FindCardBrowserDuplicates": a.FindCardBrowserDuplicates, "SetCardBrowserDuplicateKeep": a.SetCardBrowserDuplicateKeep,
		"PreviewCardBrowserDuplicateRemoval": a.PreviewCardBrowserDuplicateRemoval,
		"ShareOpenFolder":                    a.ShareOpenFolder, "CompletionCheck": a.CompletionCheck, "CompletionReportPage": a.CompletionReportPage, "SettingsActiveLanguage": a.SettingsActiveLanguage,
		"CardBrowserNetwork":     a.CardBrowserNetwork,
		"CardBrowserNetworkMods": a.CardBrowserNetworkMods,
		"CardBrowserFocus":       func(id string, token int) (CardFocusInfo, error) { return a.browserFocus(p.pid, id, token, &p.imports) },
		"PreviewCardModImport": func(key string, paths []string, nearby bool) (CardModPreview, error) {
			return a.previewCardMods(&p.imports, key, paths, nearby)
		},
		"CancelCardModImport": p.imports.cancel,
		"PreviewCardIntake": func(paths []string, password string) (CardIntakePreview, error) {
			return a.previewIntake(&p.intake, paths, password)
		},
		"ApplyCardIntake": func(id string, ids []string, target, mode string, mods bool) (CardIntakeResult, error) {
			return a.applyIntake(&p.intake, id, ids, target, mode, mods)
		},
		"CancelCardIntake":       p.intake.close,
		"CardIntakeProgress":     p.intake.progress,
		"CompareCardModImport":   p.imports.compare,
		"ApplyCardModImport":     func(plan string, ids []string) (CardModResult, error) { return a.applyCardMods(&p.imports, plan, ids) },
		"CancelCardBrowserFocus": func(token int) { a.library.cancelBrowserFocus(p.pid, token) },
		"ModRepositoryRecommend": a.ModRepositoryRecommend,
		"ModRepositoryFingerprints": func(files []ModDuplicateFile) ([]ModFingerprint, error) {
			return a.modFingerprintsFor(files, p.setDeepSession)
		},
		"ModRepositoryFinishDeepComparison": func() { p.setDeepSession(nil) },
		"ModRepositorySaveDeepComparison":   a.ModRepositorySaveDeepComparison,
		"ModRepositoryArchiveDuplicate":     a.ModRepositoryArchiveDuplicate,
		"ModRepositoryArchiveRecommended":   a.ModRepositoryArchiveRecommended,
		"ModRepositoryArchiveDeepMatch":     a.ModRepositoryArchiveDeepMatch,
		"ModRepositoryRevealFromSource":     a.ModRepositoryRevealFromSource,
		"CardWindowRoute":                   func(mode, state string) error { return a.routeBrowserTab(p.pid, mode, state) },
		"CardWindowAction":                  func(action, state string) { a.showBrowserMain(action, state) },
	}
	fn := reflect.ValueOf(methods[req.Method])
	if !fn.IsValid() || len(req.Args) != fn.Type().NumIn() {
		return errors.New("不支持该卡片窗口操作")
	}
	args := make([]reflect.Value, len(req.Args))
	for i, raw := range req.Args {
		ptr := reflect.New(fn.Type().In(i))
		if err = json.Unmarshal(raw, ptr.Interface()); err != nil {
			return err
		}
		args[i] = ptr.Elem()
	}
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("卡片操作失败: %v", r)
		}
	}()
	result := fn.Call(args)
	if n := len(result); n > 0 && result[n-1].Type() == reflect.TypeFor[error]() {
		if !result[n-1].IsNil() {
			return result[n-1].Interface().(error)
		}
		result = result[:n-1]
	}
	*reply = "null"
	if len(result) > 0 {
		raw, err := json.Marshal(result[0].Interface())
		if err != nil {
			return err
		}
		*reply = string(raw)
	}
	return nil
}

type browserMediaWriter struct{ reply *BrowserWindowMedia }

func (w browserMediaWriter) Header() http.Header    { return w.reply.Header }
func (w browserMediaWriter) WriteHeader(status int) { w.reply.Code = status }
func (w browserMediaWriter) Write(b []byte) (int, error) {
	w.reply.Data = append(w.reply.Data, b...)
	return len(b), nil
}

type BrowserWindowMedia struct {
	Code   int
	Header http.Header
	Data   []byte
}

func (p *browserPeer) Media(path string, reply *BrowserWindowMedia) error {
	var handler http.Handler
	switch {
	case strings.HasPrefix(path, "/media/"):
		handler = p.owner.library
	case strings.HasPrefix(path, "/card-intake/"):
		handler = &p.intake
	case strings.HasPrefix(path, "/mods/thumb/"):
		handler = p.owner.repository
	case strings.HasPrefix(path, "/mods/deep/"):
		handler = http.HandlerFunc(p.deep.Load().serveBundle)
	default:
		return errors.New("未知卡片资源")
	}
	req, err := http.NewRequest("GET", path, nil)
	if err != nil {
		return err
	}
	reply.Code, reply.Header = http.StatusOK, make(http.Header)
	handler.ServeHTTP(browserMediaWriter{reply}, req)
	return nil
}

type CardWindow struct {
	appearance windowAppearance
	client     *rpc.Client
	ctx        context.Context
	start      sync.Once
}

func (w *CardWindow) Call(method, raw string) (json.RawMessage, error) {
	var req BrowserWindowCall
	req.Method = method
	if err := json.Unmarshal([]byte(raw), &req.Args); err != nil {
		return nil, err
	}
	var result string
	err := w.client.Call("Browser.Call", req, &result)
	return json.RawMessage(result), err
}

func (w *CardWindow) language() string {
	raw, err := w.Call("SettingsActiveLanguage", "[]")
	var locale string
	if err != nil || json.Unmarshal(raw, &locale) != nil || !softwareLanguages[locale] {
		return "zh-CN"
	}
	return locale
}

func (w *CardWindow) ChooseCardIntakeFiles() ([]string, error) {
	locale := w.language()
	return wr.OpenMultipleFilesDialog(w.ctx, wr.OpenDialogOptions{Title: nativeText(locale, "选择卡片或压缩包"), Filters: nativeFilters(locale, cardIntakeFilters())})
}
func (w *CardWindow) ChooseCardIntakeFolder() (string, error) {
	return wr.OpenDirectoryDialog(w.ctx, wr.OpenDialogOptions{Title: nativeText(w.language(), "选择文件夹")})
}
func (w *CardWindow) ChooseFolder() (bool, error) {
	path, err := wr.OpenDirectoryDialog(w.ctx, wr.OpenDialogOptions{Title: nativeText(w.language(), "选择卡片文件夹")})
	if err != nil || path == "" {
		return false, err
	}
	args, _ := json.Marshal([][]string{{path}})
	_, err = w.Call("AddCardFolders", string(args))
	return err == nil, err
}
func (w *CardWindow) Initial() (string, error) {
	var state string
	err := w.client.Call("Browser.Initial", 0, &state)
	return state, err
}
func (w *CardWindow) Ready() error {
	var n int
	return w.client.Call("Browser.Ready", 0, &n)
}
func (w *CardWindow) listen() {
	for {
		var update BrowserWindowUpdate
		preset, _ := w.appearance.watch()
		if err := w.client.Call("Browser.Wait", preset, &update); err != nil {
			wr.Quit(w.ctx)
			return
		}
		if update.Appearance.Name != "" {
			effective := w.appearance.apply(w.ctx, update.Appearance)
			wr.EventsEmit(w.ctx, "onion:appearance", update.Appearance.Name, effective, update.Appearance.Palette, update.Appearance.Custom)
		}
		if state := update.Tab; state != "" {
			wr.WindowUnminimise(w.ctx)
			wr.WindowShow(w.ctx)
			wr.EventsEmit(w.ctx, "card-window-action", "tab", state)
		}
	}
}
func (w *CardWindow) media(res http.ResponseWriter, r *http.Request) {
	var reply BrowserWindowMedia
	if r.Method != "GET" || w.client.Call("Browser.Media", r.URL.RequestURI(), &reply) != nil {
		http.NotFound(res, r)
		return
	}
	for k, v := range reply.Header {
		res.Header()[k] = v
	}
	res.WriteHeader(reply.Code)
	_, _ = res.Write(reply.Data)
}

func browserWindowHTML() string {
	lines := strings.Split(mainWindowHTML(), "\n")
	for i, line := range lines {
		if !strings.Contains(line, "<script src=") {
			continue
		}
		switch strings.Split(line, "\"")[1] {
		case "palette.js", "bridge.js", "theme-motion.js", "theme.js", "shortcuts.js", "shell.js", "motion.js", "i18n.js", "card-interaction.js", "card-depth.js", "card-ratings.js", "mod-comparison.js", "card-mod-comparison.js", "card-mod-import.js", "card-intake.js", "card-network.js", "card-focus.js", "card-tabs.js", "card-tags.js", "app.js":
		default:
			lines[i] = ""
		}
	}
	return strings.Join(lines, "\n")
}
func runCardWindow() {
	input, output := os.Stdin, os.Stdout
	for _, f := range []*os.File{input, output} {
		if typ, err := win.GetFileType(win.Handle(f.Fd())); err != nil || typ != win.FILE_TYPE_PIPE {
			return
		}
	}
	os.Stdout = os.Stderr // reserve stdout for the RPC transport
	client := rpc.NewClient(browserPipes{input, output})
	defer client.Close()
	w := &CardWindow{client: client}
	var preset AppearancePreset
	if err := client.Call("Browser.Appearance", 0, &preset); err != nil {
		return
	}
	w.appearance.init(preset)
	_ = wails.Run(&options.App{
		Title: "卡片浏览器 · 洋葱协议", Width: 1100, Height: 780, MinWidth: 580, MinHeight: 440, Frameless: true,
		DragAndDrop:      &options.DragAndDrop{EnableFileDrop: true},
		BackgroundColour: &options.RGBA{},
		AssetServer: &assetserver.Options{Assets: frontend, Handler: http.HandlerFunc(w.media),
			Middleware: w.appearance.middleware(browserWindowHTML())},
		OnStartup: func(ctx context.Context) { w.ctx = ctx },
		OnDomReady: func(ctx context.Context) {
			w.appearance.ready(ctx)
			w.start.Do(func() { go w.listen() })
		},
		Windows: w.appearance.options(), Bind: []interface{}{w},
	})
}
