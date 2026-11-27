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
  const thumbs = el("mod-thumbnails");
  const findButton = (name) => page.querySelector(`[data-mod-action="${name}"]`);
  const words = fetch("repository-text.json").then((response) => response.json());
  const columns = [["", 46], ["预览", 64], ["来源", 110, "source"], ["GUID", 150, "guid"],
    ["Mod 名称", 180, "name"], ["版本", 110, "version"], ["作者", 120, "author"],
    ["状态", 90, "enabled"], ["文件名", 220, "file"], ["相对路径", 420, "relative"]];
  let selected;
  let rows = [];
  let loaded = false;
  let showDefault = false;
  let request = 0;
  let queryTimer;
  let sortKey = "";
  let order = 1;
  let busy = false;
  let activeAbort;
  const unityPreviews = new Map();
  let unityQueue = Promise.resolve();
  const thumbImages = new WeakMap();
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const img = thumbImages.get(entry.target);
      img.src = img.dataset.src;
      observer.unobserve(entry.target);
    }
  }, { root: frame });

  function button(label, callback, primary = false) {
    const node = dom("button", label, `mod-button${primary ? " mod-primary" : ""}`);
    node.type = "button";
    node.addEventListener("click", callback);
    return node;
  }

  function dialog(id, title, children, buttons, variant = "") {
    const target = el(id);
    target.classList.toggle("mod-dialog-help", variant === "help");
    target.classList.toggle("mod-dialog-review", variant === "review");
    target.classList.toggle("mod-dialog-small", id === "mod-notice" && variant !== "wide");
    el(`${id}-title`).textContent = title;
    el(`${id}-body`).replaceChildren(...children);
    el(`${id}-footer`).replaceChildren(...buttons);
    if (!target.open) target.showModal();
  }
  const closeButton = (id, label = "关闭") => button(label, () => el(id).close());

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
    handle.setPointerCapture(event.pointerId);
    const original = columns[index][1];
    const start = event.clientX;
    const adjust = (move) => {
      const width = Math.max(70, original + move.clientX - start);
      columns[index][1] = width;
      table.querySelector("colgroup").children[index].style.width = `${width}px`;
    };
    handle.addEventListener("pointermove", adjust);
    handle.addEventListener("lostpointercapture", () => handle.removeEventListener("pointermove", adjust), { once: true });
  }

  function renderHeaders() {
    const header = table.tHead.rows[0];
    const group = table.querySelector("colgroup");
    header.replaceChildren();
    group.replaceChildren();
    for (const [index, [name, width, key]] of columns.entries()) {
      const col = dom("col");
      col.style.width = `${width}px`;
      col.hidden = (index === 0 && !rows.length) || (index === 1 && !thumbs.checked);
      group.append(col);
      const cell = dom("th", key ? undefined : name);
      cell.scope = "col";
      cell.hidden = col.hidden;
      if (key) {
        if (sortKey === key) cell.setAttribute("aria-sort", order === 1 ? "ascending" : "descending");
        const sort = dom("button", name);
        sort.type = "button";
        sort.addEventListener("click", () => { order = sortKey === key ? -order : 1; sortKey = key; renderTable(); });
        const resize = dom("span", undefined, "mod-resize");
        resize.addEventListener("pointerdown", (event) => resizeColumn(index, resize, event));
        cell.append(sort, resize);
      }
      header.append(cell);
    }
  }

  function select(item) {
    selected = item;
    for (const row of table.tBodies[0].rows) row.setAttribute("aria-selected", String(row.dataset.id === item?.id));
    findButton("reveal").disabled = !item;
  }

  function thumbnailCell(item) {
    const cell = dom("td", undefined, "mod-thumb");
    const fallback = dom("span", undefined, "mod-thumb-fallback");
    fallback.setAttribute("aria-hidden", "true");
    const img = dom("img");
    img.alt = "";
    img.decoding = "async";
    img.hidden = true;
    img.dataset.src = `/mods/thumb/${encodeURIComponent(item.id)}`;
    img.addEventListener("load", () => { img.hidden = false; fallback.hidden = true; });
    img.addEventListener("error", () => {
      if (!unityPreviews.has(item.id)) {
        const task = unityQueue.then(() => img.isConnected && thumbs.checked ? unityThumbnail(item.id) : null);
        unityPreviews.set(item.id, task);
        unityQueue = task.catch(() => {});
        if (unityPreviews.size > 128) unityPreviews.delete(unityPreviews.keys().next().value);
      }
      unityPreviews.get(item.id).then((blob) => {
        if (!blob || !img.isConnected) return;
        const url = URL.createObjectURL(blob);
        img.addEventListener("load", () => URL.revokeObjectURL(url), { once: true });
        img.src = url;
      }).catch(() => {});
    }, { once:true });
    cell.append(fallback, img);
    thumbImages.set(cell, img);
    observer.observe(cell);
    return cell;
  }

  async function unityThumbnail(id) {
    const route = `/mods/unity/${encodeURIComponent(id)}`;
    const listing = await fetch(route);
    if (!listing.ok) return null;
    const parts = await listing.json();
    if (!parts.length) return null;
    const worker = new Worker("vendor/modthumb/worker.js", { type:"module" });
    try {
      for (const [index, part] of parts.entries()) {
        const response = await fetch(`${route}?part=${index}`);
        if (!response.ok) continue;
        const bytes = await response.arrayBuffer();
        const decoded = await askWorker(worker, {bytes,names:part.textures}, 6000);
        if (!decoded) continue;
        const content = new Uint8Array(await decoded.arrayBuffer());
        const encoded = btoa(Array.from(content, (byte) => String.fromCharCode(byte)).join(""));
        api.ModRepositoryCacheUnityThumb?.(id, encoded)?.catch(() => {});
        return decoded;
      }
      return null;
    } finally { worker.terminate(); }
  }

  function askWorker(worker, data, seconds, signal) {
    return new Promise((resolve, reject) => {
      if (signal?.aborted) { reject(signal.reason); return; }
      const abort = () => finish(reject, signal.reason);
      const finish = (callback, value) => {
        clearTimeout(timer);
        signal?.removeEventListener("abort",abort);
        callback(value);
      };
      const timer = setTimeout(() => finish(reject,new Error("Unity 处理超时")), seconds);
      signal?.addEventListener("abort",abort,{ once:true });
      worker.onmessage = ({data}) => finish(resolve,data);
      worker.onerror = () => finish(reject,new Error("Unity 处理失败"));
      worker.postMessage(data,data.bytes ? [data.bytes] : []);
    });
  }

  function renderTable() {
    observer.disconnect();
    table.classList.toggle("hides-thumbnails", !thumbs.checked);
    renderHeaders();
    const ordered = rows.slice();
    if (sortKey) ordered.sort((a, b) => order * String(a[sortKey]).localeCompare(String(b[sortKey]), "zh-CN", { numeric: true }));
    table.tBodies[0].replaceChildren(...ordered.map((item, index) => {
      const row = dom("tr");
      row.dataset.id = item.id;
      row.tabIndex = 0;
      row.addEventListener("click", () => select(item));
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(item); }
        if (event.key === "ArrowDown") row.nextElementSibling?.focus();
        if (event.key === "ArrowUp") row.previousElementSibling?.focus();
      });
      row.append(dom("td", String(index + 1), "mod-row-number"));
      if (thumbs.checked) row.append(thumbnailCell(item));
      for (const [, , key] of columns.slice(2)) {
        const value = key === "enabled" ? (item.enabled ? "启用" : "禁用") : item[key] || "-";
        const cell = dom("td", value);
        cell.title = key === "guid" && item.primary !== item.guid ? `${value}\n主 GUID：${item.primary}` : value;
        row.append(cell);
      }
      return row;
    }));
    select(ordered.find((item) => item.id === selected?.id));
  }

  async function browse() {
    const id = ++request;
    const query = search.value.trim();
    const data = await api.ModRepositoryBrowse(query, showDefault);
    if (id !== request) return;
    loaded = true;
    rows = data.rows || [];
    thumbs.checked = data.thumbnails;
    el("mod-index-status").textContent = query
      ? `搜索：${data.total} 条${data.total > rows.length ? `，显示前 ${rows.length} 条` : ""}`
      : data.total ? `索引：${data.total} 条` : "尚未建立全局索引。";
    findButton("author").disabled = data.total === 0;
    frame.scrollTop = 0;
    renderTable();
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

  function paged(parent, items, buildTable) {
    let offset = 0;
    const size = 160;
    const paint = () => {
      const visible = items.slice(offset, offset + size);
      parent.replaceChildren(buildTable(visible));
      if (items.length <= size) return;
      const toolbar = dom("div", undefined, "mod-dialog-toolbar");
      const previous = button("上一页", () => { offset -= size; paint(); });
      const next = button("下一页", () => { offset += size; paint(); });
      previous.disabled = !offset;
      next.disabled = offset + size >= items.length;
      toolbar.append(previous, dom("span", `${offset + 1}–${offset + visible.length} / ${items.length}`), next);
      parent.append(toolbar);
    };
    paint();
  }

  const actions = {
    build: async () => { const total = await during("建立全局索引", () => api.ModRepositoryBuild()); unityPreviews.clear(); showDefault = true; await browse(); if (total !== undefined) info("建立全局索引", `已建立索引，共 ${total} 条。`); },
    help: async () => {
      const t = await words;
      dialog("mod-dialog", t["help.title"], [dom("p", t["help.intro"]), dom("p", t["help.flow"], "mod-help-flow"),
        dom("pre", ["tutorial", "actions", "preview_guide", "body"].map((key) => t[`help.${key}`]).join("\n\n"), "mod-help-text"),
      ], [closeButton("mod-dialog", t["help.close"])], "help");
    },
    clear: () => confirm("清空索引数据", "清空本地 Mod 索引、Manifest、兼容性分析与缩略图缓存？", async () => {
      const total = await during("清空索引数据", () => api.ModRepositoryClear());
      unityPreviews.clear();
      showDefault = false;
      await browse();
      info("清空索引数据", `已清理 ${total} 条缓存记录。`);
    }, "清空"),
    export: async () => {
      const result = await during("按清单导出压缩包", () => api.ModRepositoryExport());
      if (result?.count || result?.missing || result?.warnings?.length) resultNotice("按清单导出压缩包", result, (v) => `已打包 ${v.count} 个 Mod，仍缺失 ${v.missing} 个。`);
    },
    reveal: () => selected && api.ModRepositoryReveal(selected.id),
  };
  window.modRepositoryUI = { el, dom, api, words, button, dialog, closeButton, info, confirm, run, during, resultNotice, dataTable, paged, browse, actions, askWorker };

  for (const control of page.querySelectorAll("[data-mod-action]")) control.addEventListener("click", () => run(actions[control.dataset.modAction]));
  for (const control of document.querySelectorAll("[data-close]")) control.addEventListener("click", () => el(control.dataset.close).close());
  search.addEventListener("input", () => { clearTimeout(queryTimer); queryTimer = setTimeout(() => run(browse), 260); });
  thumbs.addEventListener("change", () => run(async () => { await api.ModRepositorySetThumbnails(thumbs.checked); renderTable(); }));
  function cancelOperation() {
    el("mod-cancel").disabled = true;
    activeAbort?.abort(new Error("context canceled"));
    api.ModRepositoryCancel();
  }
  el("mod-cancel").addEventListener("click", cancelOperation);
  el("mod-progress").addEventListener("cancel", (event) => { event.preventDefault(); cancelOperation(); });
  window.addEventListener("onion:page", ({ detail }) => {
    if (window.runtime) window.runtime.WindowSetMinSize(detail === "repository" ? 1340 : 700, detail === "repository" ? 840 : 540);
    if (detail === "repository" && !loaded) run(browse);
    if (detail === "settings" && api?.ModRepositorySources && !api.SettingsRead) run(actions.settings);
  });
  window.addEventListener("onion:mod-index-changed", () => {
    loaded = false;
    selected = null;
  });
})();
