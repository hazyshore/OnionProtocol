(() => {
  const targets = [
    ".app-sidebar", ".module-page", ".rb-sidebar", ".rb-inspector", ".rb-results", ".rb-popover", "#rb-input-content",
    ".archive-page", ".archive-queue", ".about-page", ".about-dialog .share-dialog-body",
    ".completion-page", ".completion-queue", ".completion-table-frame", "#completion-candidate-list",
    ".editor-page", ".editor-fields", ".editor-tabs", ".editor-inspector-pane", ".editor-table-frame",
    ".editor-action-message", ".editor-viewer-scroll", ".checkin-page", ".checkin-panel",
    ".logs-page", ".plugins-page", ".plugin-table-frame", ".repository-page", ".mod-table-frame", ".mod-dialog-body",
    ".scene-page", ".settings-page", ".share-page", ".share-table-frame", ".share-report", ".share-missing-people",
    ".upgrade-page", "textarea"
  ].join(",");
  const timers = new WeakMap();
  function prepare(node) {
    if (node.matches(targets)) node.classList.add("motion-scrollbar");
  }
  document.querySelectorAll(targets).forEach(prepare);
  document.addEventListener("pointerover", event => {
    for (let node = event.target; node instanceof HTMLElement && node !== document.body; node = node.parentElement) {
      if (!node.classList.contains("motion-scrollbar") && (node.scrollHeight > node.clientHeight + 1 || node.scrollWidth > node.clientWidth + 1)) {
        const style = getComputedStyle(node);
        if (/^(auto|scroll|overlay)$/.test(style.overflowX) || /^(auto|scroll|overlay)$/.test(style.overflowY)) {
          node.classList.add("motion-scrollbar");
        }
      }
    }
  }, {passive:true});
  document.addEventListener("scroll", ({target}) => {
    if (!(target instanceof HTMLElement)) return;
    target.classList.add("motion-scrollbar");
    target.classList.add("has-scroll-activity");
    clearTimeout(timers.get(target));
    timers.set(target, setTimeout(() => {
      target.classList.remove("has-scroll-activity");
      timers.delete(target);
    }, 900));
  }, {capture:true, passive:true});
})();
