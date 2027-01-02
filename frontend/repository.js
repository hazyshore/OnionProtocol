(() => {
  const el = (id) => document.getElementById(id);
  const dom = (tag, content, cls) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    if (cls) node.className = cls;
    return node;
  };
  const api = window.onionDesktopApp;
  const page = el("repository-page");
  const frame = el("mod-table-frame");
  const table = el("mod-table");
  const search = el("mod-search");
  const source = el("mod-source");
  const sort = el("mod-sort");
  const thumbs = el("mod-thumbnails");
  const findButton = (name) => page.querySelector(`[data-mod-action="${name}"]`);
  const words = fetch("repository-text.json").then((response) => response.json());
  const columns = [["Mod 名称 / GUID", "name"], ["来源", "source"], ["版本", "version"], ["状态", "status"]];
  const glyphs = {
    database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
    shield: '<path d="M12 22s7-3 7-10V6l-7-3-7 3v6c0 7 7 10 7 10Z"/><path d="m9 12 2 2 4-4"/>',
    clear: '<path d="M4 7h16m-10 0V4h4v3M6 7l1 13h10l1-13m-8 4v5m4-5v5"/>',
    folder: '<path d="M3 7V5h7l3 3h8v11H3V7Z"/>',
    search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
    download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 0 1 5 0c0 2-2.5 2-2.5 4m0 3h.01"/>',
    list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>',
    grid: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
    left: '<path d="m14 6-6 6 6 6"/>', right: '<path d="m10 6 6 6-6 6"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    check: '<path d="m5 12 4 4 10-10"/>', disabled: '<circle cx="12" cy="12" r="8"/><path d="m6 18 12-12"/>',
    alert: '<path d="M10.3 4.5 3 18a1.3 1.3 0 0 0 1.1 2h15.8A1.3 1.3 0 0 0 21 18L13.7 4.5a2 2 0 0 0-3.4 0ZM12 9v4m0 3h.01"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6c0-1-1-2-2-2H6C5 4 4 5 4 6v8c0 1 1 2 2 2h2"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.66 0l4-4a4 4 0 0 0-5.66-5.66l-2 2"/><path d="M14 10a4 4 0 0 0-5.66 0l-4 4a4 4 0 0 0 5.66 5.66l2-2"/>',
  };
  const countText = new Intl.NumberFormat("zh-CN");
  const dateText = new Intl.DateTimeFormat("zh-CN", { dateStyle:"short", timeStyle:"short" });
  let selected;
  let result = { rows: [], total: 0, indexed: 0, sources: [], page: 0, limit: 1, updated: 0 };
  let status = "";
  let layout = "table";
  let detailVisible = true;
  let loaded = false;
  let browseError = "";
  let request = 0;
  let queryTimer;
  let thumbnailRevision = 0;
  let sortKey = "";
  let descending = false;
  let workspaceRequest = 0;
  let workspaceTrigger;
  let busy = false;
  let activeAbort;
  const unityPreviews = new Map();
  let unityQueue = Promise.resolve();
  let unityRevision = 0;
  const thumbImages = new WeakMap();
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const img = thumbImages.get(entry.target);
      if (img?.isConnected) img.src = img.dataset.src;
      observer.unobserve(entry.target);
    }
  }, { root: frame });

  function icon(node, name) {
    node.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${glyphs[name]}</svg>`);
    return node;
  }

  function humanModBytes(value) {
    if (!Number.isFinite(value) || value <= 0) return "0 B";
    const unit = Math.min(3, Math.floor(Math.log(value) / Math.log(1024)));
    return `${(value / 1024 ** unit).toFixed(unit ? 2 : 0)} ${["B", "KB", "MB", "GB"][unit]}`;
  }

  function factList(fields) {
    const list = dom("dl", undefined, "mod-detail-data");
    for (const [label, value] of fields) {
      const field = dom("div");
      field.append(dom("dt", label), dom("dd", value || "—"));
      list.append(field);
    }
    return list;
  }

  function button(label, callback, primary = false) {
    const node = dom("button", label, `mod-button${primary ? " mod-primary" : ""}`);
    node.type = "button";
    node.addEventListener("click", callback);
    return node;
  }

  function dialog(id, title, children, buttons, variant = "") {
    const target = el(id);
    target.classList.toggle("mod-dialog-help", variant === "help");
    target.classList.toggle("mod-dialog-small", id === "mod-notice" && variant !== "wide");
    el(`${id}-title`).textContent = title;
    el(`${id}-body`).replaceChildren(...children);
    el(`${id}-footer`).replaceChildren(...buttons);
    if (!target.open) target.showModal();
  }
  const closeButton = (id, label = "关闭") => button(label, () => el(id).close());

  function startWorkspace() {
    if (el("mod-workspace").hidden) workspaceTrigger = document.activeElement;
    return ++workspaceRequest;
  }

  function workspace(ticket, title, content, buttons = []) {
    if (ticket !== workspaceRequest) return false;
    const heading = el("mod-workspace-title");
    const footer = el("mod-workspace-footer");
    heading.textContent = title;
    el("mod-workspace-body").replaceChildren(...content);
    footer.replaceChildren(...buttons);
    footer.hidden = buttons.length === 0;
    el("mod-browser").hidden = true;
    el("mod-workspace").hidden = false;
    if (!page.hidden) {
      page.scrollTop = 0;
      heading.focus({preventScroll: true});
    }
    return true;
  }

  function backToBrowser() {
    ++workspaceRequest;
    el("mod-workspace").hidden = true;
    el("mod-workspace-body").replaceChildren();
    el("mod-workspace-footer").replaceChildren();
    page.dispatchEvent(new Event("onion:mod-workspace-closed"));
    el("mod-browser").hidden = false;
    page.scrollTop = 0;
    (workspaceTrigger?.isConnected && !workspaceTrigger.disabled ? workspaceTrigger : search).focus({preventScroll: true});
  }

  function info(title, message) {
    dialog("mod-notice", title, [dom("p", message, "mod-dialog-footer-text")], [closeButton("mod-notice", "确定")]);
  }

  function confirm(title, message, callback, label = "确定") {
    dialog("mod-notice", title, [dom("p", message, "mod-dialog-footer-text")], [
      closeButton("mod-notice", "取消"), button(label, () => { el("mod-notice").close(); run(callback); }, true),
    ]);
  }

  async function run(callback) {
    try {
      if (!api) throw new Error("请从洋葱协议 V3 打开 Mod 仓库");
      await callback();
    } catch (error) {
      const message = String(error?.message || error);
      if (!message.includes("context canceled")) info("Mod 仓库", message);
    }
  }

  function resizeColumn(index, handle, event) {
    if (event.button !== 0) return;
    event.preventDefault();
    const headers = [...table.tHead.rows[0].cells];
    const widths = headers.map((cell) => cell.getBoundingClientRect().width);
    const cols = table.querySelector("colgroup").children;
    const original = widths[index];
    const start = event.clientX;
    handle.setPointerCapture(event.pointerId);
    const adjust = (move) => {
      widths[index] = Math.max(index === 0 ? 160 : 78, original + move.clientX - start);
      widths.forEach((width, column) => { cols[column].style.width = `${width}px`; });
      table.style.minWidth = `${widths.reduce((sum, width) => sum + width, 0)}px`;
    };
    handle.addEventListener("pointermove", adjust);
    handle.addEventListener("lostpointercapture", () => handle.removeEventListener("pointermove", adjust), { once: true });
  }

  function renderHeaders() {
    const header = table.tHead.rows[0];
    const group = table.querySelector("colgroup");
    header.replaceChildren();
    group.replaceChildren();
    for (const [index, [name, key]] of columns.entries()) {
      group.append(dom("col"));
      const cell = dom("th");
      cell.scope = "col";
      cell.dataset.sort = key;
      const control = button(name, () => run(() => changeSort(key, true)));
      control.className = "";
      control.setAttribute("aria-label", name);
      const resize = dom("span", undefined, "mod-resize");
      resize.addEventListener("pointerdown", (event) => resizeColumn(index, resize, event));
      cell.append(control, resize);
      header.append(cell);
    }
  }

  function clearUnityPreviews() {
    ++unityRevision;
    unityPreviews.clear();
  }

  function thumbnail(item, lazy = false) {
    const cell = dom("span", undefined, "mod-art");
    const fallback = dom("span", undefined, "mod-thumb-fallback");
    fallback.setAttribute("aria-hidden", "true");
    const img = dom("img");
    img.alt = "";
    img.decoding = "async";
    img.hidden = true;
    img.dataset.src = `/mods/thumb/${encodeURIComponent(item.id)}?v=${unityRevision}`;
    img.addEventListener("load", () => { img.hidden = false; fallback.hidden = true; });
    img.addEventListener("error", () => {
      if (!unityPreviews.has(item.id)) {
        const revision = unityRevision;
        const task = unityQueue.then(() => revision === unityRevision ? unityThumbnail(item.id, revision) : null);
        unityPreviews.set(item.id, task);
        unityQueue = task.catch(() => {});
        if (unityPreviews.size > 128) unityPreviews.delete(unityPreviews.keys().next().value);
      }
      unityPreviews.get(item.id).then((blob) => {
        if (!blob || !img.isConnected) return;
        const url = URL.createObjectURL(blob);
        img.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
        img.addEventListener("error", () => URL.revokeObjectURL(url), { once: true });
        img.src = url;
      }).catch(() => {});
    }, { once:true });
    cell.append(fallback, img);
    if (lazy) {
      thumbImages.set(cell, img);
      observer.observe(cell);
    } else {
      img.src = img.dataset.src;
    }
    return cell;
  }

  function thumbnailPreview(item, title) {
    if (!thumbs.checked || !item.id) return null;
    const preview = button("", () => {
      const image = thumbnail(item);
      image.classList.add("mod-enlarged-preview");
      dialog("mod-notice", title, [image], [closeButton("mod-notice")], "wide");
    });
    preview.className = "mod-detail-preview";
    preview.setAttribute("aria-label", "打开 Mod 预览图");
    preview.append(thumbnail(item));
    return preview;
  }

  const cardKinds = { character: "角色卡", coordinate: "服装卡", scene: "场景卡" };

  const refDialog = el("mod-refcards");
  const refBody = el("mod-refcards-body");
  const refFooter = el("mod-refcards-footer");
  const pendingRefs = new Map();
  const refURLs = new Set();
  let refLoading = 0;
  const refObserver = new IntersectionObserver((entries) => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting && target.isConnected && refDialog.open) {
        pendingRefs.set(target, target.dataset.path);
      } else {
        pendingRefs.delete(target);
      }
    }
    drainReferences();
  }, {root: refBody});

  function clearReferencePage() {
    refObserver.disconnect();
    pendingRefs.clear();
    for (const url of refURLs) URL.revokeObjectURL(url);
    refURLs.clear();
    refBody.scrollTop = 0;
  }

  refDialog.addEventListener("close", () => {
    if (refDialog.open) return;
    clearReferencePage();
    refBody.replaceChildren();
    refFooter.replaceChildren();
  });

  function drainReferences() {
    while (refDialog.open && refLoading < 3 && pendingRefs.size) {
      const [art, path] = pendingRefs.entries().next().value;
      pendingRefs.delete(art);
      refObserver.unobserve(art);
      refLoading++;
      loadReferencingThumb(art, path).finally(() => {
        refLoading--;
        drainReferences();
      });
    }
  }

  async function loadReferencingThumb(holder, path) {
    try {
      const encoded = await api.ShareCardThumbnail(path);
      if (!encoded || !refDialog.open || !holder.isConnected) return;
      const bytes = Uint8Array.from(atob(encoded), (value) => value.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
      refURLs.add(url);
      const img = dom("img");
      img.alt = "";
      img.decoding = "async";
      img.addEventListener("error", () => img.remove(), {once:true});
      img.src = url;
      holder.replaceChildren(img);
    } catch {
      // A missing preview must not prevent other cards from loading.
    }
  }

  function referenceGrid(cards) {
    clearReferencePage();
    const grid = dom("div", undefined, "mod-refcards-grid");
    for (const card of cards) {
      const cell = dom("div", undefined, "mod-refcard");
      cell.title = card.path;
      const art = dom("div", undefined, "mod-refcard-art");
      art.dataset.path = card.path;
      cell.append(art, dom("span", card.name, "mod-refcard-name"));
      if (cardKinds[card.kind]) cell.append(dom("span", cardKinds[card.kind], "mod-refcard-kind"));
      grid.append(cell);
      refObserver.observe(art);
    }
    return grid;
  }

  async function showReferencingCards(item) {
    const title = `引用「${item.name || item.file || item.guid}」的卡片`;
    const summary = dom("p", "正在查询已检查的卡片…", "mod-hint");
    summary.setAttribute("role", "status");
    const results = dom("div");
    const pagination = dom("div", undefined, "mod-plan-pagination");
    clearReferencePage();
    dialog("mod-refcards", title, [summary, results], [pagination, closeButton("mod-refcards")]);
    let cards;
    try {
      cards = await api.ModRepositoryReferencingCards(item.guid);
    } catch (error) {
      summary.textContent = "查询失败，" + String(error?.message || error);
      return;
    }
    if (!refDialog.open || !summary.isConnected) return;
    if (!cards?.length) {
      summary.textContent = "已检查的卡片中未找到引用。可在「Mod 缺失补全」中检查卡片，或在「Mod 仓库」中扫描未引用 Mod，再回来反查。";
      return;
    }
    summary.textContent = `已检查的卡片中有 ${countText.format(cards.length)} 张引用此 Mod`;
    paged(results, pagination, cards, referenceGrid, 40);
  }

  async function unityThumbnail(id, revision) {
    const route = `/mods/unity/${encodeURIComponent(id)}`;
    const listing = await fetch(route);
    if (!listing.ok) return null;
    const parts = await listing.json();
    if (!parts.length) return null;
    const worker = new Worker("vendor/modthumb/worker.js", { type:"module" });
    try {
      for (const [index, part] of parts.entries()) {
        if (revision !== unityRevision) return null;
        const response = await fetch(`${route}?part=${index}`);
        if (!response.ok) continue;
        const bytes = await response.arrayBuffer();
        const decoded = await window.modComparison.askWorker(worker, {bytes,names:part.textures}, 6000);
        if (revision !== unityRevision) return null;
        if (!decoded) continue;
        const content = new Uint8Array(await decoded.arrayBuffer());
        const encoded = btoa(Array.from(content, (byte) => String.fromCharCode(byte)).join(""));
        api.ModRepositoryCacheUnityThumb?.(id, encoded)?.catch(() => {});
        return decoded;
      }
      return null;
    } finally { worker.terminate(); }
  }

  function fileStatus(item) {
    const badge = icon(dom("span", item.enabled ? "已启用" : "已禁用", "mod-file-state"), item.enabled ? "check" : "disabled");
    badge.toggleAttribute("data-enabled", item.enabled);
    badge.title = "按文件后缀判断。选中 Mod 可在详情里切换，外部仓库文件不会被游戏直接加载。";
    return badge;
  }

  function changeEnabled(item, gameSource) {
    const action = item.enabled ? "禁用" : "启用";
    const note = gameSource ? "请先关闭游戏和工作室。下次启动时，游戏会按新后缀扫描文件。"
      : "文件仍在外部仓库，游戏不会直接加载。";
    confirm(`${action} Mod`, `仅修改这一份文件的后缀，不会删除文件。\n\n原文件\n${item.path}\n\n新文件名\n${item.toggleFile}\n\n${note}`, async () => {
      const game = await during(`${action} Mod`, () => api.ModRepositorySetEnabled(item.id, item.path, !item.enabled));
      if (game === undefined) return;
      window.dispatchEvent(new CustomEvent("onion:mods-indexed", {detail:{game, replaced:1}}));
      info(`已${action} Mod`, `文件名已改为 ${item.toggleFile}。${gameSource ? "" : "\n文件仍在外部仓库，未安装到游戏。"}`);
    }, `确认${action}`);
  }

  function issueStatus(item) {
    const critical = item.issue === "critical";
    const badge = icon(dom("span", undefined, "mod-issue-state"), "alert");
    badge.toggleAttribute("data-critical", critical);
    badge.title = critical ? "存在严重兼容性问题" : "存在兼容性警告";
    badge.setAttribute("aria-label", badge.title);
    return badge;
  }

  function select(item, revealOnNarrow = false) {
    selected = item;
    for (const row of frame.querySelectorAll("[data-mod-id]")) {
      if (row.dataset.modId === item?.id) row.setAttribute("aria-current", "true");
      else row.removeAttribute("aria-current");
    }
    renderDetail();
    if (item && revealOnNarrow && page.clientWidth <= 930) el("mod-detail").scrollIntoView({block: "nearest"});
  }

  function openItem(item) {
    detailVisible = true;
    select(item, true);
  }

  function renderTable() {
    table.tBodies[0].replaceChildren(...result.rows.map((item) => {
      const row = dom("tr");
      row.dataset.modId = item.id;
      row.tabIndex = 0;
      row.addEventListener("click", () => openItem(item));
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); openItem(item); }
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          (event.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling)?.focus();
        }
      });
      const name = row.insertCell();
      const identity = dom("div", undefined, "mod-name");
      const text = dom("div", undefined, "mod-name-text");
      const nameText = dom("strong", item.name || item.file || item.guid);
      const guid = dom("code", item.guid);
      nameText.title = nameText.textContent;
      guid.title = item.primary && item.primary !== item.guid ? `${item.guid}\n主 GUID：${item.primary}` : item.guid;
      text.append(nameText, guid);
      if (thumbs.checked) identity.append(thumbnail(item, true));
      identity.append(text);
      name.append(identity);
      for (const value of [item.source, item.version]) {
        const cell = row.insertCell();
        cell.textContent = value || "—";
        cell.title = cell.textContent;
      }
      const statusCell = row.insertCell();
      statusCell.append(fileStatus(item));
      if (item.issue) statusCell.append(issueStatus(item));
      return row;
    }));
  }

  function renderGrid() {
    el("mod-cover-grid").replaceChildren(...result.rows.map((item) => {
      const entry = dom("li");
      const card = button("", () => openItem(item));
      card.className = "mod-cover-card";
      card.dataset.modId = item.id;
      if (thumbs.checked) card.append(thumbnail(item, true));
      card.append(dom("strong", item.name || item.file || item.guid), dom("span", item.guid), dom("span", item.source), fileStatus(item));
      if (item.issue) card.append(issueStatus(item));
      entry.append(card);
      return entry;
    }));
  }

  function renderDetail() {
    const detail = el("mod-detail");
    const body = el("mod-detail-body");
    detail.hidden = !detailVisible;
    el("mod-browse-layout").classList.toggle("mod-detail-hidden", !detailVisible);
    findButton("showDetail").hidden = detailVisible;
    body.replaceChildren();
    if (!detailVisible) return;
    const item = selected;
    if (!item) {
      body.append(dom("p", "选择一个 Mod 查看文件信息。", "mod-hint mod-detail-empty"));
      return;
    }
    const title = item.name || item.file || item.guid;
    const preview = thumbnailPreview(item, title);
    if (preview) body.append(preview);
    const heading = dom("div", undefined, "mod-detail-meta");
    heading.append(dom("h3", title), fileStatus(item));
    const fields = [
      ["GUID", item.guid], ["版本", item.version], ["来源", item.source],
      ["大小", humanModBytes(item.size)], ["文件名", item.file], ["相对路径", item.relative],
    ];
    if (item.primary && item.primary !== item.guid) fields.splice(1, 0, ["主 GUID", item.primary]);
    const controls = dom("div", undefined, "mod-detail-actions");
    const reference = icon(button("反查引用卡片", () => run(() => showReferencingCards(item))), "link");
    reference.title = "反查引用该 Mod 的卡片";
    controls.append(icon(button("文件位置", () => run(() => api.ModRepositoryReveal(item.id))), "folder"),
      icon(button("复制 GUID", () => run(async () => {
        if (window.runtime?.ClipboardSetText) await window.runtime.ClipboardSetText(item.guid);
        else await navigator.clipboard.writeText(item.guid);
        if (selected?.id === item.id && el("mod-copy-status")) el("mod-copy-status").textContent = "已复制 GUID";
      })), "copy"), reference);
    body.append(heading, dom("p", item.author || "作者未填写", "mod-hint"));
    const gameSource = item.sourceKey === "kk_mods" || item.sourceKey === "kks_mods";
    const state = dom("div", undefined, "mod-status-action");
    state.append(dom("span", gameSource ? "状态由文件后缀决定，重启游戏后生效。" : "状态由文件后缀决定，外部仓库文件不会被游戏直接加载。", "mod-hint"));
    if (item.toggleFile) {
      state.append(button(item.enabled ? "禁用" : "启用", () => changeEnabled(item, gameSource)));
    } else {
      state.append(dom("span", "归档文件或不支持的后缀无法切换。", "mod-hint"));
    }
    body.append(state);
    if (item.issue) body.append(dom("p", issueStatus(item).title, "mod-hint"));
    const feedback = dom("p", "", "mod-copy-status");
    feedback.id = "mod-copy-status";
    feedback.setAttribute("role", "status");
    body.append(factList(fields), controls, feedback);
  }

  function renderResults() {
    observer.disconnect();
    const empty = el("mod-empty");
    const grid = el("mod-cover-grid");
    const rows = browseError ? [] : result.rows;
    frame.hidden = rows.length === 0;
    empty.hidden = !frame.hidden;
    table.hidden = layout !== "table";
    grid.hidden = layout !== "grid";
    if (frame.hidden) {
      table.tBodies[0].replaceChildren();
      grid.replaceChildren();
      const title = browseError ? "无法读取 Mod 索引" : result.indexed ? "没有符合条件的 Mod" : result.updated ? "索引中没有 Mod" : "尚未建立全局索引";
      const message = browseError || (result.indexed ? "更换关键词，或清除来源与状态筛选。" : "建立全局索引后可浏览已配置来源中的 Mod。");
      const action = browseError ? "retry" : result.indexed ? "reset" : "build";
      const label = browseError ? "重试" : result.indexed ? "清除筛选" : "建立全局索引";
      empty.replaceChildren(dom("h3", title), dom("p", message, "mod-hint"), button(label, () => run(actions[action])));
    } else if (layout === "table") {
      grid.replaceChildren();
      renderTable();
    } else {
      table.tBodies[0].replaceChildren();
      renderGrid();
    }
    select(rows.find((row) => row.id === selected?.id) || rows[0]);
  }

  function renderPagination(loading = false) {
    const fmt = (value) => countText.format(value);
    const total = browseError ? 0 : result.total;
    const last = Math.max(1, Math.ceil(total / result.limit));
    const current = total ? result.page + 1 : 1;
    const first = result.page * result.limit;
    el("mod-result-count").textContent = `${fmt(total)} 个`;
    el("mod-page-range").textContent = total
      ? `显示 ${fmt(first + 1)}–${fmt(first + result.rows.length)}，共 ${fmt(total)} 个`
      : browseError ? "" : "0 个结果";
    el("mod-page-number").textContent = `${fmt(current)} / ${fmt(last)}`;
    findButton("previous").disabled = loading || current === 1;
    findButton("next").disabled = loading || current >= last;
  }

  async function browse(pageNumber = result.page) {
    clearTimeout(queryTimer);
    const id = ++request;
    const sourceKey = source.value;
    const readThumbnailRevision = thumbnailRevision;
    frame.setAttribute("aria-busy", "true");
    renderPagination(true);
    try {
      const data = await api.ModRepositoryBrowsePage({ search: search.value, source: sourceKey, status, sort: sortKey, descending, page: pageNumber });
      if (id !== request) return;
      result = data;
      loaded = true;
      browseError = "";
      if (readThumbnailRevision === thumbnailRevision && !thumbs.disabled) thumbs.checked = data.thumbnails;
      else data.thumbnails = thumbs.checked;
      const sources = data.sources.map((item) => new Option(`${item.label} · ${countText.format(item.count)}`, item.key));
      if (sourceKey && !sources.some((option) => option.value === sourceKey)) {
        const previousLabel = source.selectedOptions[0]?.textContent || sourceKey;
        sources.push(new Option(previousLabel.replace(/ · [\d,]+$/, "") + " · 0", sourceKey));
      }
      source.replaceChildren(new Option(`全部来源 · ${countText.format(data.indexed)}`, ""), ...sources);
      source.value = sourceKey;
      el("mod-index-status").textContent = data.updated || data.indexed
        ? `索引就绪，${countText.format(data.indexed)} 个 Mod` : "尚未建立全局索引";
      el("mod-index-dot").toggleAttribute("data-ready", Boolean(data.updated || data.indexed));
      el("mod-index-time").textContent = data.updated ? `更新于 ${dateText.format(new Date(data.updated * 1000))}` : "";
      frame.scrollTop = 0;
      renderResults();
    } catch (error) {
      if (id !== request) return;
      browseError = String(error?.message || error);
      loaded = false;
      el("mod-index-status").textContent = "读取索引失败";
      el("mod-index-dot").removeAttribute("data-ready");
      el("mod-index-time").textContent = "";
      renderResults();
    } finally {
      if (id === request) {
        frame.removeAttribute("aria-busy");
        renderPagination();
      }
    }
  }

  function changeSort(key, toggle = false) {
    descending = Boolean(toggle && sortKey === key && !descending);
    sortKey = key;
    sort.value = key;
    for (const cell of table.tHead.rows[0].cells) {
      if (cell.dataset.sort === key) cell.setAttribute("aria-sort", descending ? "descending" : "ascending");
      else cell.removeAttribute("aria-sort");
    }
    return browse(0);
  }

  async function during(title, callback) {
    if (busy) return undefined;
    busy = true;
    activeAbort = new AbortController();
    const progress = el("mod-progress");
    const cancel = el("mod-cancel");
    const bar = el("mod-progress-bar");
    el("mod-progress-title").textContent = title;
    el("mod-progress-label").textContent = title;
    el("mod-progress-file").textContent = "";
    cancel.disabled = false;
    bar.removeAttribute("value");
    progress.showModal();
    const timer = setInterval(async () => {
      try {
        const state = await api.ModRepositoryProgress();
        if (!busy) return;
        el("mod-progress-label").textContent = state.phase || title;
        el("mod-progress-file").textContent = state.file || "";
        if (state.total) { bar.max = state.total; bar.value = state.current; }
        else bar.removeAttribute("value");
      } catch { /* The operation will report any bridge failure. */ }
    }, 210);
    try { return await callback(activeAbort.signal); }
    finally { clearInterval(timer); activeAbort = undefined; busy = false; progress.close(); }
  }

  function resultNotice(title, result, copy) {
    if (!result) return;
    const lines = result.warnings || [];
    const cleared = result.sideloader?.sideloader_cache_deleted || [];
    const cacheMessage = cleared.length ? `\n已清理 ${cleared.length} 个 BepInEx 缓存目录。` : "";
    info(title, `${copy(result)}${cacheMessage}${lines.length ? `\n\n${lines.slice(0, 20).join("\n")}` : ""}`);
  }

  function dataTable(labels, values, onSelect) {
    const holder = dom("div", undefined, "mod-table-frame");
    const grid = dom("table", undefined, "mod-table");
    const heading = grid.createTHead().insertRow();
    for (const label of labels) { const th = dom("th", label); th.scope = "col"; heading.append(th); }
    const body = grid.createTBody();
    for (const [index, cells] of values.entries()) {
      const row = body.insertRow();
      for (const value of cells) {
        const td = row.insertCell();
        if (value instanceof Node) td.append(value); else td.textContent = String(value ?? "");
      }
      if (onSelect) {
        row.tabIndex = 0;
        const choose = () => {
          for (const other of body.rows) other.setAttribute("aria-selected", String(row === other));
          onSelect(index);
        };
        row.addEventListener("click", choose);
        row.addEventListener("keydown", (event) => { if (event.key === "Enter") choose(); });
      }
    }
    holder.append(grid);
    return holder;
  }

  function paged(parent, pagination, items, buildTable, size = 160) {
    let offset = 0;
    const range = dom("span", "", "mod-hint");
    range.setAttribute("role", "status");
    const previous = button("上一页", () => { offset -= size; paint(); });
    const next = button("下一页", () => { offset += size; paint(); });
    pagination.replaceChildren(...(items.length > size ? [previous, range, next] : [range]));
    pagination.hidden = !items.length;
    const paint = () => {
      const visible = items.slice(offset, offset + size);
      parent.replaceChildren(buildTable(visible));
      previous.disabled = !offset;
      next.disabled = offset + size >= items.length;
      range.textContent = items.length ? `${countText.format(offset + 1)}–${countText.format(offset + visible.length)} / ${countText.format(items.length)}` : "";
    };
    paint();
  }

  const actions = {
    build: async () => {
      const total = await during("建立全局索引", () => api.ModRepositoryBuild());
      if (total === undefined) return;
      clearUnityPreviews();
      await browse(0);
      info("建立全局索引", `已建立索引，共 ${total} 条。`);
    },
    help: async () => {
      const t = await words;
      const questions = t["help.questions"].map(([question, answer], index) => {
        const entry = dom("details", undefined, "mod-help-question");
        entry.name = "mod-repository-help";
        entry.open = index === 0;
        entry.append(dom("summary", question), dom("p", answer));
        return entry;
      });
      dialog("mod-dialog", t["help.title"], [dom("p", t["help.intro"], "mod-help-intro"), ...questions],
        [closeButton("mod-dialog", t["help.close"])], "help");
      el("mod-dialog-body").scrollTop = 0;
    },
    clear: () => confirm("清空索引数据", "清空本地 Mod 索引、Manifest、兼容性分析与缩略图缓存？V2 与 V3 共用索引时，两个版本都会受到影响。", async () => {
      const total = await during("清空索引数据", () => api.ModRepositoryClear());
      if (total === undefined) return;
      clearUnityPreviews();
      await browse(0);
      info("清空索引数据", `已清理 ${total} 条缓存记录。`);
    }, "清空"),
    export: async () => {
      const result = await during("按清单导出压缩包", () => api.ModRepositoryExport());
      if (result?.count || result?.missing || result?.warnings?.length) resultNotice("按清单导出压缩包", result, (v) => `已打包 ${v.count} 个 Mod，仍缺失 ${v.missing} 个。`);
    },
    back: backToBrowser,
    search: () => {
      if (!el("mod-workspace").hidden) backToBrowser();
      search.focus();
    },
    retry: () => browse(),
    reset: () => {
      search.value = source.value = status = "";
      updateStatus();
      return browse(0);
    },
    previous: async () => {
      await browse(result.page - 1);
      (findButton("previous").disabled ? findButton("next") : findButton("previous")).focus();
    },
    next: async () => {
      await browse(result.page + 1);
      (findButton("next").disabled ? findButton("previous") : findButton("next")).focus();
    },
    hideDetail: () => {
      detailVisible = false;
      renderDetail();
      findButton("showDetail").focus();
    },
    showDetail: () => {
      detailVisible = true;
      renderDetail();
      findButton("hideDetail").focus();
    },
  };
  window.modRepositoryUI = { el, dom, api, words, button, dialog, closeButton, info, confirm, run, during, resultNotice, dataTable, paged, browse, actions, workspace, startWorkspace, humanModBytes, factList, thumbnailPreview };

  for (const target of page.querySelectorAll("[data-mod-icon]")) icon(target, target.dataset.modIcon);
  for (const control of page.querySelectorAll("[data-mod-action]")) control.addEventListener("click", () => run(actions[control.dataset.modAction]));
  for (const control of document.querySelectorAll("[data-close]")) control.addEventListener("click", () => el(control.dataset.close).close());
  const statusButtons = page.querySelectorAll("[data-mod-status]");
  function updateStatus() {
    for (const control of statusButtons) control.setAttribute("aria-pressed", String(control.dataset.modStatus === status));
  }
  for (const control of statusButtons) control.addEventListener("click", () => {
    status = control.dataset.modStatus;
    updateStatus();
    run(() => browse(0));
  });
  const views = page.querySelectorAll("[data-mod-layout]");
  for (const control of views) control.addEventListener("click", () => {
    layout = control.dataset.modLayout;
    for (const view of views) view.setAttribute("aria-pressed", String(control === view));
    frame.scrollTop = 0;
    renderResults();
  });
  renderHeaders();
  search.addEventListener("input", () => {
    clearTimeout(queryTimer);
    ++request;
    renderPagination(true);
    queryTimer = setTimeout(() => run(() => browse(0)), 260);
  });
  el("mod-search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run(() => browse(0));
  });
  source.addEventListener("change", () => run(() => browse(0)));
  sort.addEventListener("change", () => run(() => changeSort(sort.value)));
  thumbs.addEventListener("change", () => run(async () => {
    const previous = !thumbs.checked;
    ++thumbnailRevision;
    thumbs.disabled = true;
    try {
      await api.ModRepositorySetThumbnails(thumbs.checked);
      result.thumbnails = thumbs.checked;
    } catch (error) {
      thumbs.checked = result.thumbnails = previous;
      throw error;
    } finally {
      ++thumbnailRevision;
      thumbs.disabled = false;
      renderResults();
    }
  }));
  document.addEventListener("keydown", (event) => {
    if (page.hidden || document.querySelector("dialog[open]") || window.onionKeys.action(event,"repository") !== "modFind") return;
    event.preventDefault();
    actions.search();
  });
  function cancelOperation() {
    el("mod-cancel").disabled = true;
    activeAbort?.abort(new Error("context canceled"));
    api.ModRepositoryCancel();
  }
  el("mod-cancel").addEventListener("click", cancelOperation);
  el("mod-progress").addEventListener("cancel", (event) => { event.preventDefault(); cancelOperation(); });
  window.addEventListener("onion:page", ({ detail }) => {
    if (detail === "repository" && !loaded) run(() => browse());
    if (detail === "settings" && api?.ModRepositorySources && !api.SettingsRead) run(actions.settings);
  });
  page.addEventListener("onion:launcher-review", ({detail}) => {
    if (!el("mod-workspace").hidden || !["kk","kks"].includes(detail.game)) return;
    const key = detail.game + "_mods";
    if (![...source.options].some(o => o.value === key)) source.add(new Option(detail.game.toUpperCase()+" Mods", key));
    source.value = key;
    search.value = status = "";
    updateStatus();
    run(() => browse(0));
  });
  window.addEventListener("onion:mod-index-changed", () => {
    loaded = false;
    selected = undefined;
    clearUnityPreviews();
    if (!page.hidden) run(() => browse(0));
  });
  window.addEventListener("onion:mods-indexed", () => {
    loaded = false;
    clearUnityPreviews();
    if (!page.hidden) run(() => browse(result.page));
  });
})();
