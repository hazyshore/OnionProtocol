// Wails binds the Go App under the desktop package. The main fallback is used
// by the browser-based UI tests and standalone previews.
Object.defineProperty(window, "onionDesktopApp", {
  get: () => window.go?.desktop?.App ?? window.go?.main?.App,
});
