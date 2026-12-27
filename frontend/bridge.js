// Wails binds the Go App under the desktop package. The main fallback is used
// by the browser-based UI tests and standalone previews.
const cardWindow = window.go?.desktop?.CardWindow;
if (cardWindow) {
  document.documentElement.classList.add("rb-independent");
  window.onionCardWindow = cardWindow;
  const api = new Proxy({ChooseFolder: () => cardWindow.ChooseFolder()}, {
    get: (target, name) => target[name] ?? ((...args) => cardWindow.Call(name, JSON.stringify(args)))
  });
  window.onionSettingsLocaleReady = api.SettingsActiveLanguage().then(lang => {
    document.documentElement.lang = lang;
  }).catch(() => {});
  Object.defineProperty(window, "onionDesktopApp", {value:api});
} else Object.defineProperty(window, "onionDesktopApp", {
  get: () => window.go?.desktop?.App ?? window.go?.main?.App,
});
