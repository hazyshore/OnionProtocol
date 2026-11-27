(() => {
  const get = id => document.getElementById(id);
  const page = get("logs-page");
  const card = page.querySelector(".logs-card");
  const taskDialog = get("logs-task-dialog");
  const console = get("logs-console");
  const search = get("logs-search");
  const status = get("logs-status");
  const dialog = get("logs-dialog");
  const clear = get("logs-clear");
  const exportButton = get("logs-export");
  const api = window.onionDesktopApp;
  const native = Boolean(api?.RuntimeLogRead);
  let cursor = 0;
  let received = 0;
  let revision = 0;
  let reading = false;
  let clearing = false;
  let timer;
  const visible = () => !page.hidden || taskDialog.open;

  function showStatus(message = "") {
    status.textContent = message;
    status.hidden = !message;
  }

  function textRange(start, end) {
    const node = console.firstChild;
    if (!node) return;
    const range = document.createRange();
    range.setStart(node, start);
    range.setEnd(node, end);
    return range;
  }

  function clearSelection() {
    window.CSS?.highlights?.delete("runtime-log-match");
    const selection = window.getSelection();
    if (selection.anchorNode === console.firstChild && selection.focusNode === console.firstChild) {
      selection.removeAllRanges();
    }
  }

  function scrollToRange(range) {
    const match = range.getBoundingClientRect();
    const viewport = console.getBoundingClientRect();
    if (match.top < viewport.top || match.bottom > viewport.bottom) {
      const inset = parseFloat(getComputedStyle(console).paddingTop) + console.clientTop;
      console.scrollTop += match.top < viewport.top ? match.top - viewport.top - inset : match.bottom - viewport.bottom + inset;
    }
  }

  function findNext() {
    const keyword = search.value.trim();
    if (!keyword) return;
    const literal = keyword.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const pattern = new RegExp(literal, "giu");
    const selection = window.getSelection();
    if (selection.focusNode && selection.anchorNode === console.firstChild && selection.focusNode === console.firstChild) {
      cursor = Math.max(selection.anchorOffset, selection.focusOffset);
    }
    const text = console.textContent;
    pattern.lastIndex = cursor;
    let match = pattern.exec(text);
    if (!match && cursor > 0) {
      pattern.lastIndex = 0;
      match = pattern.exec(text);
    }
    if (!match) {
      cursor = 0;
      clearSelection();
      console.scrollTop = 0;
      return;
    }
    cursor = match.index + match[0].length;
    const range = textRange(match.index, cursor);
    if (!range) return;
    clearSelection();
    if (window.CSS?.highlights && typeof Highlight === "function") {
      window.CSS.highlights.set("runtime-log-match", new Highlight(range));
    } else {
      const focus = document.activeElement;
      selection.removeAllRanges();
      selection.addRange(range);
      focus?.focus({preventScroll: true});
    }
    scrollToRange(range);
  }

  function restoreLog(chunk) {
    received = chunk.next;
    if (!chunk.reset && !chunk.text) return;
    clearSelection();
    const node = console.firstChild;
    if (chunk.reset || !node) {
      console.textContent = chunk.text;
    } else {
      node.appendData("\n" + chunk.text);
    }
    cursor = console.textContent.length;
    console.scrollTop = console.scrollHeight;
  }

  async function updateLog() {
    if (!visible() || reading || clearing) return;
    const version = revision;
    reading = true;
    try {
      const chunk = await api.RuntimeLogRead(received);
      if (version === revision) {
        restoreLog(chunk);
        showStatus();
      }
    } catch (error) {
      if (version === revision) showStatus(error?.message || "无法读取运行日志。");
    } finally {
      reading = false;
    }
  }

  function showDialog(title, note) {
    if (!visible() || dialog.open) return;
    get("logs-dialog-title").textContent = title;
    get("logs-dialog-note").textContent = note;
    dialog.showModal();
  }

  get("logs-search-form").addEventListener("submit", event => {
    event.preventDefault();
    findNext();
  });
  console.addEventListener("pointerdown", () => window.CSS?.highlights?.delete("runtime-log-match"));
  console.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
      event.preventDefault();
      const range = textRange(0, console.textContent.length);
      if (!range) return;
      clearSelection();
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
  });
  clear.addEventListener("click", async () => {
    if (!native) {
      restoreLog({next: 0, reset: true, text: ""});
      showStatus();
      return;
    }
    clearing = true;
    clear.disabled = true;
    revision++;
    try {
      restoreLog(await api.RuntimeLogClear());
      showStatus();
    } catch (error) {
      showDialog("清理失败", error?.message || String(error));
    } finally {
      clearing = false;
      clear.disabled = false;
    }
  });
  exportButton.addEventListener("click", async () => {
    if (!native) {
      const hasContent = Boolean(console.textContent.trim());
      showDialog(
        hasContent ? "导出运行日志" : "提示",
        hasContent ? "默认文件名 OnionProtocol_log.txt。文件保存将在接入后端后可用。" : "当前没有可导出的日志。"
      );
      return;
    }
    exportButton.disabled = true;
    try {
      const path = await api.RuntimeLogExport();
      if (path) showDialog("完成", "日志已导出：\n" + path);
    } catch (error) {
      const text = error?.message || String(error);
      showDialog(text === "当前没有可导出的日志。" ? "提示" : "导出失败", text);
    } finally {
      exportButton.disabled = false;
    }
  });

  if (native) {
    function followVisibleLog() {
      clearInterval(timer);
      if (visible()) {
        void updateLog();
        timer = setInterval(updateLog, 350);
      }
    }
    window.addEventListener("onion:page", followVisibleLog);
    for (const button of document.querySelectorAll("[data-task-logs]")) {
      button.addEventListener("click", () => {
        if (taskDialog.open) return;
        get("logs-task-body").append(card);
        taskDialog.showModal();
        followVisibleLog();
      });
    }
    taskDialog.addEventListener("close", () => {
      page.append(card);
      followVisibleLog();
    });
  } else {
    for (const button of document.querySelectorAll("[data-task-logs]")) button.hidden = true;
  }
})();
