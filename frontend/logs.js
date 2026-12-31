(() => {
  const get = id => document.getElementById("logs-" + id);
  const page = get("page");
  const card = page.querySelector(".logs-card");
  const taskDialog = get("task-dialog");
  const clearDialog = get("clear-dialog");
  const notice = get("dialog");
  const search = get("search");
  const source = get("source");
  const viewport = get("viewport");
  const table = get("table");
  const rows = get("rows");
  const raw = get("console");
  const detail = get("detail");
  const detailMessage = get("detail-message");
  const clear = get("clear");
  const exportButton = get("export");
  const previousRow = get("previous-row");
  const nextRow = get("next-row");
  const previousMatch = get("previous-match");
  const nextMatch = get("next-match");
  const api = window.onionDesktopApp;
  const native = Boolean(api?.RuntimeLogRead);
  const visible = () => !page.hidden || taskDialog.open;

  let records = [];
  let shown = [];
  let hits = [];
  let activeHit = -1;
  let selected = null;
  let tabRecord = null;
  let pattern = null;
  let rawView = false;
  let follow = true;
  let lastScroll = 0;
  let sources = new Set();
  let received = 0;
  let revision = 0;
  let timer;
  let statusTimer;
  let reading = false;
  let loaded = false;
  let readError = "";
  let clearing = false;
  let exporting = false;
  let taskScroll = 0;
  let taskOpener;

  function setText(element, text) {
    if (element.textContent !== text) element.textContent = text;
  }

  function announce(message) {
    const status = get("status");
    clearTimeout(statusTimer);
    setText(status, message);
    statusTimer = setTimeout(() => setText(status, ""), 4500);
  }

  function scrollTo(top) {
    viewport.scrollTop = top;
    lastScroll = viewport.scrollTop;
    if (taskDialog.open) taskScroll = lastScroll;
  }

  function scrollToTarget(target) {
    if (!target || viewport.hidden) return;
    const frame = viewport.getBoundingClientRect();
    const bounds = target.getBoundingClientRect();
    const top = frame.top + (rawView ? 0 : table.tHead.offsetHeight);
    if (bounds.top < top) scrollTo(viewport.scrollTop + bounds.top - top - 4);
    else if (bounds.bottom > frame.bottom) scrollTo(viewport.scrollTop + bounds.bottom - frame.bottom + 4);
  }

  function setFollow(enabled) {
    follow = enabled;
    get("follow").setAttribute("aria-pressed", String(enabled));
    get("follow-label").textContent = enabled ? "跟随最新" : "跟随已暂停";
  }

  function parseChunk({text, entryLines}) {
    if (!text) return [];
    if (!entryLines?.length) return text.split(/\n(?=\[\d{2}:\d{2}:\d{2}\] \[[^\]\n]+\] )/u);
    const lines = text.split("\n");
    let start = 0;
    return entryLines.map(count => {
      const end = start + count;
      const entry = lines.slice(start, end).join("\n");
      start = end;
      return entry;
    });
  }

  function makeRecord(text) {
    const prefix = /^\[(\d{2}:\d{2}:\d{2})\] \[([^\]\n]+)\] /u.exec(text);
    return {
      text,
      time: prefix?.[1] ?? "",
      source: prefix?.[2] ?? "其他",
      messageOffset: prefix?.[0].length ?? 0,
      position: -1,
      matches: [],
      row: null,
    };
  }

  function includeRecord(record) {
    record.position = -1;
    record.matches = [];
    if (source.value && record.source !== source.value) return false;
    if (pattern) {
      for (const match of record.text.matchAll(pattern)) {
        const hit = {index: hits.length, start: match.index, end: match.index + match[0].length, record};
        record.matches.push(hit);
        hits.push(hit);
      }
      if (!record.matches.length) return false;
    }
    record.position = shown.length;
    shown.push(record);
    return true;
  }

  function appendText(target, text, start, matches) {
    let cursor = 0;
    for (const match of matches) {
      const left = Math.max(0, match.start - start);
      const right = Math.min(text.length, match.end - start);
      if (left >= right) continue;
      target.append(text.slice(cursor, left));
      const mark = document.createElement("mark");
      mark.textContent = text.slice(left, right);
      mark.dataset.hit = match.index;
      mark.classList.toggle("logs-active-match", match.index === activeHit);
      target.append(mark);
      cursor = right;
    }
    target.append(text.slice(cursor));
  }

  function appendMessage(target, record) {
    const message = record.text.slice(record.messageOffset);
    const path = /[A-Z]:\\[^\r\n]+/i.exec(message);
    if (!path) {
      appendText(target, message, record.messageOffset, record.matches);
      return;
    }
    const prefix = message.slice(0, path.index);
    appendText(target, prefix, record.messageOffset, record.matches);
    const pathSpan = document.createElement("span");
    pathSpan.className = "logs-path";
    appendText(pathSpan, path[0], record.messageOffset + path.index, record.matches);
    target.append(pathSpan);
    const end = path.index + path[0].length;
    appendText(target, message.slice(end), record.messageOffset + end, record.matches);
  }

  function appendRow(target, record) {
    const row = document.createElement("tr");
    row.dataset.position = record.position;
    row.classList.toggle("logs-current", record === selected);
    row.classList.toggle("logs-lookup", record === hits[activeHit]?.record);
    const time = row.insertCell();
    time.className = "logs-timestamp";
    appendText(time, record.time || "—", 1, record.time ? record.matches : []);
    appendText(row.insertCell(), record.source, record.time.length + 4, record.time ? record.matches : []);
    const action = document.createElement("button");
    action.type = "button";
    action.className = "logs-row-action";
    action.tabIndex = record === tabRecord ? 0 : -1;
    action.setAttribute("aria-pressed", String(record === selected));
    action.setAttribute("aria-controls", "logs-detail");
    const label = document.createElement("span");
    appendMessage(label, record);
    action.append(label);
    action.insertAdjacentHTML("beforeend", '<svg class="logs-arrow" aria-hidden="true"><use href="#logs-i-right"/></svg>');
    row.insertCell().append(action);
    record.row = row;
    target.append(row);
  }

  function appendRecords(target, entries, afterExisting = false) {
    for (const [i, record] of entries.entries()) {
      if (rawView) {
        if (afterExisting || i > 0) target.append("\n");
        appendText(target, record.text, 0, record.matches);
      } else appendRow(target, record);
    }
  }

  function renderDetail() {
    detail.hidden = rawView || !selected;
    if (detail.hidden) return;
    setText(get("detail-time"), selected.time || "—");
    get("detail-time").dateTime = selected.time;
    setText(get("detail-source"), selected.source);
    detailMessage.replaceChildren();
    appendMessage(detailMessage, selected);
    previousRow.disabled = selected.position === 0;
    nextRow.disabled = selected.position === shown.length - 1;
  }

  function renderStatus() {
    const hasQuery = Boolean(pattern);
    const empty = !shown.length;
    get("matches").hidden = previousMatch.hidden = nextMatch.hidden = !hasQuery;
    setText(get("matches"), hits.length ? (activeHit + 1) + " / " + hits.length : "0 处");
    previousMatch.disabled = nextMatch.disabled = !hits.length;
    get("clear-query").hidden = !search.value;
    get("follow").disabled = hasQuery;
    get("follow").title = hasQuery ? "清除搜索后可继续跟随最新日志" : "跟随新增日志";
    get("latest").disabled = empty;
    clear.disabled = exportButton.disabled = !records.length || clearing || exporting;
    source.disabled = !sources.size;
    setText(get("count"), hasQuery || source.value ?
      window.onionI18n.t("logs.filtered",{shown:shown.length,count:records.length},"显示 {shown} 条，共 {count} 条") :
      window.onionI18n.t("logs.total",{count:records.length},"共 {count} 条日志"));
    const error = get("read-error");
    error.hidden = !records.length || !readError;
    setText(error, error.hidden ? "" : readError);
    viewport.hidden = !native || empty;
    get("empty").hidden = !viewport.hidden;
    if (!viewport.hidden) return;

    let title = "暂无运行日志";
    let note = "新的任务记录会显示在这里。";
    if (!native) {
      title = "日志服务未连接";
      note = "在洋葱协议 V3 桌面应用中查看本次运行的日志。";
    } else if (!records.length && readError) {
      title = "无法读取运行日志";
      note = readError + " 将自动重试。";
    } else if (!loaded) {
      title = "正在读取运行日志";
      note = "";
    } else if (records.length) {
      title = "没有匹配的日志";
      note = "试试其他关键词，或切换日志来源。";
    }
    get("empty-icon").setAttribute("href", records.length ? "#logs-i-search" : "#logs-i-list");
    setText(get("empty-title"), title);
    setText(get("empty-note"), note);
    get("empty-reset").hidden = !hasQuery && !source.value;
  }

  function renderRecords() {
    const fragment = document.createDocumentFragment();
    appendRecords(fragment, shown);
    rows.replaceChildren();
    raw.replaceChildren();
    (rawView ? raw : rows).append(fragment);
    table.hidden = rawView;
    raw.hidden = !rawView;
    renderDetail();
    renderStatus();
  }

  function updateTab(record, focus = false) {
    const button = record?.row?.querySelector("button");
    if (tabRecord?.row) tabRecord.row.querySelector("button").tabIndex = -1;
    tabRecord = record;
    if (button) {
      button.tabIndex = 0;
      if (focus) button.focus({preventScroll: true});
    }
  }

  function selectRecord(record, focus = false) {
    if (selected?.row) {
      selected.row.classList.remove("logs-current");
      selected.row.querySelector("button").setAttribute("aria-pressed", "false");
    }
    selected = record;
    if (selected?.row) {
      selected.row.classList.add("logs-current");
      selected.row.querySelector("button").setAttribute("aria-pressed", "true");
    }
    if (selected) updateTab(selected, focus);
    renderDetail();
    scrollToTarget(selected?.row);
  }

  function showMatch() {
    const hit = hits[activeHit];
    if (rawView) scrollToTarget(raw.querySelector(".logs-active-match"));
    else scrollToTarget(hit?.record.row);
  }

  function filterRecords() {
    const term = search.value.trim();
    pattern = term ? new RegExp(term.replace(/[.*+?^{}()|[\]\\$]/g, "\\$&"), "giu") : null;
    if (term || source.value) setFollow(false);
    shown = [];
    hits = [];
    for (const record of records) {
      record.row = null;
      includeRecord(record);
    }
    activeHit = hits.length ? 0 : -1;
    selected = hits[activeHit]?.record ?? null;
    tabRecord = selected ?? shown[0] ?? null;
    renderRecords();
    scrollTo(follow ? viewport.scrollHeight : 0);
    showMatch();
  }

  function moveMatch(step) {
    if (!hits.length) return;
    hits[activeHit]?.record.row?.classList.remove("logs-lookup");
    for (const mark of card.querySelectorAll(".logs-active-match")) mark.classList.remove("logs-active-match");
    activeHit = (activeHit + step + hits.length) % hits.length;
    const next = hits[activeHit].record;
    next.row?.classList.add("logs-lookup");
    for (const mark of card.querySelectorAll('mark[data-hit="' + activeHit + '"]')) mark.classList.add("logs-active-match");
    selectRecord(next);
    renderStatus();
    showMatch();
  }

  function setView(nextRaw) {
    if (rawView === nextRaw) return;
    rawView = nextRaw;
    get("structured").setAttribute("aria-pressed", String(!rawView));
    get("raw").setAttribute("aria-pressed", String(rawView));
    for (const record of shown) record.row = null;
    renderRecords();
    scrollTo(follow ? viewport.scrollHeight : 0);
    if (hits.length) showMatch();
    else if (!rawView) scrollToTarget(selected?.row);
  }

  function receiveChunk(chunk) {
    received = chunk.next;
    if (chunk.reset) {
      records = [];
      sources = new Set();
      source.value = "";
      source.length = 1;
      selected = null;
      tabRecord = null;
    }

    const additions = parseChunk(chunk).map(makeRecord);
    for (const record of additions) {
      if (!sources.has(record.source)) {
        sources.add(record.source);
        source.add(new Option(record.source, record.source));
      }
      records.push(record);
    }
    if (chunk.reset) {
      filterRecords();
      return;
    }
    if (!additions.length) {
      renderStatus();
      return;
    }

    const hadRecords = shown.length > 0;
    const displayed = additions.filter(includeRecord);
    if (activeHit < 0 && hits.length) {
      activeHit = 0;
      selected = hits[0].record;
    }
    if (!tabRecord) tabRecord = selected ?? shown[0] ?? null;
    const fragment = document.createDocumentFragment();
    appendRecords(fragment, displayed, hadRecords);
    (rawView ? raw : rows).append(fragment);
    if (!rawView && selected) nextRow.disabled = selected.position === shown.length - 1;
    if (!hadRecords) renderDetail();
    renderStatus();
    if (follow && displayed.length) scrollTo(viewport.scrollHeight);
  }

  async function updateLog() {
    if (!visible() || reading || clearing) return;
    const version = revision;
    reading = true;
    try {
      const chunk = await api.RuntimeLogRead(received);
      if (version === revision) {
        loaded = true;
        readError = "";
        receiveChunk(chunk);
      }
    } catch (error) {
      if (version === revision) {
        readError = error?.message || "读取日志时出错。";
        renderStatus();
      }
    } finally {
      reading = false;
    }
  }

  function showNotice(title, message) {
    if (!visible() || notice.open) return;
    get("dialog-title").textContent = title;
    get("dialog-note").textContent = message;
    notice.showModal();
  }

  function resetFilters() {
    search.value = "";
    source.value = "";
    filterRecords();
    search.focus();
  }

  search.addEventListener("input", event => { if (!event.isComposing) filterRecords(); });
  search.addEventListener("compositionend", () => filterRecords());
  source.addEventListener("change", () => filterRecords());
  search.addEventListener("keydown", event => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      moveMatch(event.shiftKey ? -1 : 1);
    }
    if (event.key === "Escape" && search.value) {
      event.preventDefault();
      get("clear-query").click();
    }
  });
  previousMatch.addEventListener("click", () => moveMatch(-1));
  nextMatch.addEventListener("click", () => moveMatch(1));
  get("clear-query").addEventListener("click", () => {
    search.value = "";
    filterRecords();
    search.focus();
  });
  get("empty-reset").addEventListener("click", resetFilters);

  get("structured").addEventListener("click", () => setView(false));
  get("raw").addEventListener("click", () => setView(true));
  rows.addEventListener("click", event => {
    const row = event.target.closest("tr[data-position]");
    if (!row) return;
    const record = shown[Number(row.dataset.position)];
    if (record !== shown.at(-1)) setFollow(false);
    selectRecord(record, true);
  });
  rows.addEventListener("keydown", event => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    const position = Number(event.target.closest("tr")?.dataset.position);
    if (!Number.isInteger(position)) return;
    event.preventDefault();
    const targets = {Home: 0, End: shown.length - 1, ArrowUp: position - 1, ArrowDown: position + 1};
    const record = shown[targets[event.key]];
    if (record) {
      if (record !== shown.at(-1)) setFollow(false);
      selectRecord(record, true);
    }
  });

  previousRow.addEventListener("click", () => {
    setFollow(false);
    selectRecord(shown[selected.position - 1]);
    if (previousRow.disabled) nextRow.focus();
  });
  nextRow.addEventListener("click", () => {
    selectRecord(shown[selected.position + 1]);
    if (nextRow.disabled) previousRow.focus();
  });
  get("close-detail").addEventListener("click", () => {
    const record = selected;
    selectRecord(null);
    updateTab(record, true);
  });
  get("copy").addEventListener("click", async () => {
    const text = selected?.text;
    if (!text) return;
    let copied = false;
    try {
      if (window.runtime?.ClipboardSetText) {
        copied = (await window.runtime.ClipboardSetText(text)) !== false;
      } else if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (copied) announce("已复制这条日志");
    else showNotice("复制失败", "无法访问剪贴板，可切换到原文后选中文本复制。");
  });

  get("follow").addEventListener("click", () => {
    setFollow(!follow);
    if (follow) scrollTo(viewport.scrollHeight);
  });
  get("latest").addEventListener("click", () => scrollTo(viewport.scrollHeight));
  viewport.addEventListener("scroll", () => {
    if (!visible() || viewport.hidden) return;
    const top = viewport.scrollTop;
    if (follow && top < lastScroll - 1 && top + viewport.clientHeight < viewport.scrollHeight - 1) setFollow(false);
    lastScroll = top;
    if (taskDialog.open) taskScroll = top;
  });

  window.addEventListener("keydown", event => {
    if (!visible() || clearDialog.open || notice.open) return;
    const focusedDialog = document.activeElement?.closest("dialog");
    if (focusedDialog && focusedDialog !== taskDialog) return;
    const action = window.onionKeys.action(event,"logs");
    if (action === "logFind") {
      event.preventDefault();
      search.focus();
      search.select();
    }
    if (action === "logAll" && rawView && viewport.contains(document.activeElement)) {
      event.preventDefault();
      window.getSelection().selectAllChildren(raw);
    }
  });

  clear.addEventListener("click", () => {
    get("clear-note").textContent = "将清理当前 " + records.length + " 条记录。新日志会继续显示。";
    clearDialog.returnValue = "";
    clearDialog.showModal();
  });
  clearDialog.addEventListener("close", async () => {
    if (clearDialog.returnValue !== "clear") return;
    clearing = true;
    revision++;
    renderStatus();
    try {
      receiveChunk(await api.RuntimeLogClear());
      readError = "";
      announce("已清理本次运行日志");
      if (visible()) search.focus();
    } catch (error) {
      showNotice("清理失败", error?.message || String(error));
    } finally {
      clearing = false;
      renderStatus();
      void updateLog();
    }
  });

  exportButton.addEventListener("click", async () => {
    exporting = true;
    renderStatus();
    try {
      const path = await api.RuntimeLogExport();
      if (path) showNotice("导出完成", "日志已导出：\n" + path);
    } catch (error) {
      const message = error?.message || String(error);
      showNotice(message === "当前没有可导出的日志。" ? "提示" : "导出失败", message);
    } finally {
      exporting = false;
      renderStatus();
    }
  });

  function followVisibleLog() {
    clearInterval(timer);
    if (!visible()) return;
    void updateLog();
    timer = setInterval(updateLog, 350);
  }

  window.addEventListener("onion:locale", renderStatus);
  renderStatus();
  for (const button of document.querySelectorAll("[data-task-logs]")) {
    button.hidden = !native;
    if (!native) continue;
    button.addEventListener("click", () => {
      if (taskDialog.open) return;
      taskOpener = button;
      taskScroll = lastScroll;
      get("task-body").append(card);
      taskDialog.showModal();
      scrollTo(follow ? viewport.scrollHeight : taskScroll);
      followVisibleLog();
    });
  }
  if (native) {
    window.addEventListener("onion:page", followVisibleLog);
    taskDialog.addEventListener("close", () => {
      page.append(card);
      if (!page.hidden) scrollTo(follow ? viewport.scrollHeight : taskScroll);
      taskOpener?.focus();
      followVisibleLog();
    });
    followVisibleLog();
  }
})();
