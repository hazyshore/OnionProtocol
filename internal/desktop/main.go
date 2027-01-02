package desktop

import (
	"context"
	"flag"
	"log"
	"net/http"
	"os"
	"path/filepath"
	goruntime "runtime"
	"sync"
	"sync/atomic"

	webassets "onionprotocol-desktop/frontend"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/runtime"
)

var frontend = webassets.Files

type App struct {
	library          *library
	repository       *modRepository
	share            shareState
	completion       completionState
	upgrade          upgradeState
	plugins          pluginState
	scene            sceneState
	archive          archiveState
	software         softwareState
	appearance       windowAppearance
	gameSearch       gameSearchState
	storage          storageState
	about            aboutState
	cardWindows      browserWindowHub
	cardBrowserOps   cardBrowserOperationState
	cardModImports   cardModSession
	intake           cardIntakeState
	browserFoldersMu sync.Mutex
	logs             runtimeLog
	editorMu         sync.Mutex
	pendingEdits     atomic.Bool
	confirmedExit    atomic.Bool
	editorMediaMu    sync.Mutex
	editorMedia      *editorMediaCache
	editorBatch      editorBatchState
	model            modelPreview
	cover            atomic.Pointer[outfitStudio]
	coverMu          sync.Mutex
	unity            unityHost
	ctx              context.Context
	ready            chan struct{}
}

func Run() {
	folder := flag.String("folder", "", "打开指定的卡片文件夹")
	cardWindow := flag.Bool("card-window", false, "内部卡片浏览器窗口")
	cardDrag := flag.Bool("card-file-drag", false, "内部 Windows 文件拖放")
	flag.Parse()
	if *cardDrag {
		runBrowserDragWorker()
		return
	}
	if *cardWindow {
		runCardWindow()
		return
	}
	cacheDir, err := os.UserCacheDir()
	if err != nil {
		log.Fatal(err)
	}
	profile := filepath.Join(cacheDir, "OnionProtocol")
	app := &App{
		library:    newLibrary(filepath.Join(profile, "CardBrowser")),
		repository: newModRepository(filepath.Join(profile, "V3"), filepath.Join(profile, "cache"), legacyModConfig(profile)),
		archive:    archiveState{file: filepath.Join(profile, "V3", "archive.json"), legacy: legacyConfigFiles(profile)},
		software:   softwareState{file: filepath.Join(profile, "V3", "software-settings.json"), legacy: legacyConfigFiles(profile)},
		about:      aboutState{file: filepath.Join(profile, "V3", "update-check.json"), manualOnly: updateProgramDir() == ""},
		ready:      make(chan struct{}),
	}
	app.library.logs, app.repository.logs, app.share.logs = &app.logs, &app.logs, &app.logs
	preferences, _ := app.software.preferences()
	app.appearance.init(preferences.preset())
	app.software.startLanguage = resolveLanguage(preferences.Language, systemLanguage())
	app.library.configureScan(preferences.BrowserCache, preferences.ScanWorkers)
	mux := http.NewServeMux()
	mux.Handle("/media/", app.library)
	mux.Handle("/card-intake/", &app.intake)
	mux.HandleFunc("/launcher/banner/", app.serveGameBanner)
	mux.Handle("/mods/thumb/", app.repository)
	mux.HandleFunc("/mods/unity/", app.repository.unityThumbnail)
	mux.HandleFunc("/mods/deep/", app.repository.deepBundle)
	mux.HandleFunc(upgradeHashPrefix, app.upgradeContent)
	mux.HandleFunc(scenePreviewPrefix, app.scenePreview)
	mux.HandleFunc("/model/data", app.modelData)
	mux.HandleFunc("/model/mmd", app.modelMMDMedia)
	mux.HandleFunc("/model/unity", app.unityFrame)
	mux.HandleFunc("/model/cover", app.coverFrame)
	err = wails.Run(&options.App{
		ErrorFormatter: func(err error) any {
			if issue, ok := err.(*previewDirectoryError); ok {
				return map[string]any{"code": "preview_game_root", "message": issue.Error(), "source": issue.source, "roots": issue.roots}
			}
			return err.Error()
		},
		Title:            app.uiText("洋葱协议 V3"),
		Width:            1380,
		Height:           880,
		MinWidth:         700,
		MinHeight:        540,
		Frameless:        true,
		DragAndDrop:      &options.DragAndDrop{EnableFileDrop: true},
		BackgroundColour: &options.RGBA{},
		AssetServer:      &assetserver.Options{Assets: frontend, Handler: mux, Middleware: app.appearance.middleware(mainWindowHTML())},
		OnStartup: func(ctx context.Context) {
			app.ctx = ctx
			app.logs.add("系统", "洋葱协议 V3 已启动（%s/%s，%s）", goruntime.GOOS, goruntime.GOARCH, goruntime.Version())
			app.library.restore(*folder)
			app.library.watchBrowser(ctx)
			close(app.ready)
		},
		OnDomReady: func(ctx context.Context) {
			app.appearance.ready(ctx)
			go app.checkStartupGamePaths()
			app.startModWatch(ctx)
			app.startPluginScans(ctx)
			app.scheduleStorageCleanup(ctx)
			app.cleanUpdateCache()
			go app.checkAboutUpdate(true)
		},
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId: "onionprotocol-v3-native",
			OnSecondInstanceLaunch: func(options.SecondInstanceData) {
				<-app.ready
				runtime.WindowUnminimise(app.ctx)
				runtime.WindowShow(app.ctx)
			},
		},
		OnBeforeClose: func(context.Context) (blocked bool) {
			defer func() {
				if blocked {
					app.about.mu.Lock()
					app.about.restart = false
					app.about.mu.Unlock()
				}
			}()
			// System close requests (including Alt+F4) bypass the title bar.
			// Check drafts before cancelling any running background tasks.
			if !app.confirmedExit.Swap(false) && app.pendingEdits.Load() {
				runtime.EventsEmit(app.ctx, "onion:confirm-window-close")
				return true
			}
			if app.requestUpgradeClose() || app.requestArchiveClose() {
				return true
			}
			if !app.editorMu.TryLock() {
				return true
			}
			app.editorMu.Unlock()
			if !app.share.mu.TryLock() {
				return true
			}
			app.share.mu.Unlock()
			return !app.CanLeaveModRepository()
		},
		OnShutdown: func(context.Context) {
			app.repository.stopModWatch()
			app.cardWindows.close()
			app.intake.close()
			app.cardModImports.cancel("")
			app.ModelUnityStop("")
			app.ModelStop()
			app.ArchiveCancel()
			app.CancelGameSearch("")
			app.stopPluginStartupScans()
			app.stopUpgradeSeeds()
			app.closePluginDrafts()
			app.library.stopBrowserWatches()
			app.library.cancelScan()
			app.repository.setDeepSession(nil)
			if app.share.mu.TryLock() {
				app.share.clearPlans()
				app.share.mu.Unlock()
			}
			if err := app.finishAboutUpdate(); err != nil {
				app.logs.add("关于", "启动更新安装包失败 · %v", err)
			}
		},
		Windows: app.appearance.options(),
		Bind:    []interface{}{app},
	})
	if err != nil {
		log.Fatal(err)
	}
}

func (a *App) StartupModule() string { return "cards" }

func (a *App) SetPendingEdits(pending bool) { a.pendingEdits.Store(pending) }

// Authorize only this attempt. If an existing job vetoes the close the
// editor is still intact and the next close must check it again.
func (a *App) QuitAfterEditConfirmation() {
	a.confirmedExit.Store(true)
	runtime.Quit(a.ctx)
}

func (a *App) ChooseFolder() (bool, error) {
	<-a.ready
	path, err := a.openDirectoryDialog(runtime.OpenDialogOptions{Title: "选择卡片文件夹"})
	if err != nil || path == "" {
		return false, err
	}
	err = a.library.addBrowserRoots([]string{path})
	return err == nil, err
}

func (a *App) Refresh() { a.library.refresh() }

func (a *App) Cancel() { a.library.cancelScan() }

func (a *App) Status() ScanStatus {
	<-a.ready
	return a.library.status()
}

func (a *App) Browse(query string, filter string, sortBy string, page int) BrowsePage {
	return a.library.browse(query, filter, sortBy, page)
}

func (a *App) BrowseCardFolder(query, filter, sortBy string, page int, folder string, recursive bool) BrowsePage {
	return a.library.browseFolder(query, filter, sortBy, page, filepath.ToSlash(folder), recursive)
}

func (a *App) OpenCardFolder(folder string) error {
	_, err := a.AddCardFolders([]string{folder})
	return err
}
