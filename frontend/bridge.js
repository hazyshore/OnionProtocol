// Wails binds the Go App under the desktop package. The main fallback is used
// by the browser-based UI tests and standalone previews.
const cardWindow = window.go?.desktop?.CardWindow;
if (cardWindow) {
  document.documentElement.classList.add("rb-independent");
  window.onionCardWindow = cardWindow;
  const api = new Proxy({ChooseFolder: () => cardWindow.ChooseFolder(),
    ChooseCardIntakeFiles:()=>cardWindow.ChooseCardIntakeFiles(),
    ChooseCardIntakeFolder:()=>cardWindow.ChooseCardIntakeFolder()}, {
    get: (target, name) => target[name] ?? ((...args) => cardWindow.Call(name, JSON.stringify(args)))
  });
  window.onionSettingsLocaleReady = api.SettingsActiveLanguage().then(lang => {
    document.documentElement.lang = lang;
  }).catch(() => {});
  Object.defineProperty(window, "onionDesktopApp", {value:api});
} else Object.defineProperty(window, "onionDesktopApp", {
  get: () => window.go?.desktop?.App ?? window.go?.main?.App,
});

// Shared by the main window and the independent card browser. Read one
// WebView callback at a time and only return complete dependency reports.
window.onionReadCompletionReport = async (result, onProgress) => {
  const {id, revision, total, rows} = result;
  if (rows.length < total) onProgress?.(rows.length, total);
  while (rows.length < total) {
    const batch = await window.onionDesktopApp.CompletionReportPage(id, revision, rows.length);
    if (!batch?.length || rows.length + batch.length > total) throw new Error("依赖记录不完整，请重新检查卡片。");
    for (const row of batch) rows.push(row);
    onProgress?.(rows.length, total);
  }
  return result;
};
