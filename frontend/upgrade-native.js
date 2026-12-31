(() => {
  const api = window.onionDesktopApp;
  if (!api?.UpgradeCheck) return;

  const get = id => document.getElementById(id);
  const page = get("upgrade-page");
  const game = get("upgrade-game");
  const node = get("upgrade-node");
  const destination = get("upgrade-destination");
  const p2p = get("upgrade-p2p");
  const status = get("upgrade-status");
  const diagnostics = get("upgrade-diagnostics");
  const search = get("upgrade-search");
  const taskRows = get("upgrade-task-rows");
  const fileRows = get("upgrade-file-rows");
  const fileScroll = get("upgrade-file-scroll");
  const fileFilters = Array.from(page.querySelectorAll("[data-upgrade-filter]"));
  const selectVisible = get("upgrade-select-visible");
  const backupExtras = get("upgrade-backup-extra");
  const progress = get("upgrade-progress");
  const progressLabel = get("upgrade-progress-label");
  const pause = get("upgrade-pause");
  const cancel = get("upgrade-cancel");
  const retry = get("upgrade-retry");
  const history = get("upgrade-history");
  const historyList = get("upgrade-history-list");
  const labels = {completed:"已完成", partial:"部分完成", failed:"失败", cancelled:"已取消", restored:"已恢复", pending:"待处理"};
  const actionLabels = {new:"新增", update:"更新", extra:"清单外"};
  const selected = new Set();
  const packViews = new Map();
  const fileViews = new Map();
  let options;
  let plan;
  let activeTask;
  let fileFilter = "all";
  let changedOnly = false;
  let checkFailed = false;
  let revision = 0;
  let settingsRequest = 0;
  let lockedOptions = false;
  let job;
  let openFile;
  let visibleFiles = [];
  let batches = [];
  let selectedBatch;

  get("upgrade-game-settings").hidden = false;
  const gameValue = () => game.querySelector("input:checked").value;
  const currentGame = () => options?.games?.find(config => config.game === gameValue());
  const destinationName = () => options?.destination==="repository" ? "Mod 仓库" : "游戏 Mods";
  const tasks = () => plan?.tasks || [];
  const filesOf = task => task.items || [];
  const items = () => tasks().flatMap(filesOf);
  const isExtra = file => file.action === "extra";
  const downloadable = file => file.safe && !file.review && !isExtra(file);
  const stamp = seconds => seconds > 0 ? new Date(seconds * 1000).toLocaleString("sv-SE").slice(0, 16) : "—";
  const totalBytes = files => files.reduce((sum, file) => sum + Math.max(0, file.remoteSize), 0);

  function element(tag, className, text) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text != null) result.textContent = text;
    return result;
  }
  function literal(node) {
    node.setAttribute("data-onion-literal", "");
    return node;
  }
  function icon(name, className = "") {
    const result = element("i", ("upgrade-icon " + className).trim());
    result.dataset.icon = name;
    result.setAttribute("aria-hidden", "true");
    return result;
  }
  function button(className, text, onClick) {
    const result = element("button", className, text);
    result.type = "button";
    result.onclick = onClick;
    return result;
  }
  function badge(label, style) {
    return element("span", style ? "upgrade-badge is-" + style : "upgrade-badge", label);
  }
  function checkbox(label, onChange) {
    const result = element("input");
    result.type = "checkbox";
    result.setAttribute("aria-label", label);
    result.onchange = () => onChange(result.checked);
    return result;
  }
  function facts(entries) {
    const list = element("dl", "upgrade-facts");
    for (const [label, value, full = false] of entries) {
      const entry = element("div", full ? "upgrade-full" : "");
      const detail = element("dd", full ? "upgrade-mono" : "", value);
      if (full) literal(detail);
      entry.append(element("dt", "", label), detail);
      list.append(entry);
    }
    return list;
  }
  function empty(container, heading, detail, symbol = "info", action) {
    const contents = [icon(symbol), element("strong", "", heading)];
    if (detail) contents.push(element("p", "", detail));
    if (action) contents.push(action);
    container.replaceChildren(...contents);
  }
  function size(bytes) {
    if (bytes < 0) return "未知";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const unit = bytes > 0 ? Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024))) : 0;
    return (unit ? (bytes / 1024 ** unit).toFixed(1) : bytes) + " " + units[unit];
  }

  function note(message, error = false, symbol = error ? "warning" : "info") {
    const lines = (Array.isArray(message) ? message : [message]).filter(Boolean);
    status.replaceChildren(...lines.flatMap((line, index) => {
      const span = element("span", "", line);
      return index ? [document.createElement("br"), span] : [span];
    }));
    diagnostics.hidden = true;
    status.classList.toggle("is-error", error);
    get("upgrade-status-icon").dataset.icon = symbol;
  }
  function run(callback) {
    return async () => {
      try { await callback(); }
      catch (error) { note(String(error?.message || error), true); }
    };
  }

  function renderPaths() {
    const config = currentGame();
    const gameOption=destination.querySelector('[value="game"]');
    gameOption.disabled=config?.gameReady===false;
    gameOption.textContent=gameOption.disabled ? "游戏 Mods（未配置）" : "游戏 Mods";
    for (const [field, id] of [["root", "upgrade-game-root"], ["mods", "upgrade-mods-root"]]) {
      const control = get(id);
      const value = field==="root" ? (config?.installRoot ?? config?.root) : config?.mods;
      control.toggleAttribute("data-onion-literal", Boolean(value));
      control.textContent = value || "未配置";
      control.title = value || "";
    }
    if (!api.SettingsRead) {
      for (const root of options?.games || []) {
        const input = get("upgrade-" + root.game + "-root");
        if (input) input.value = root.installRoot ?? root.root ?? "";
      }
    }
  }
  function readyNote() {
    note(currentGame()?.ready ? "点击「检查 Mod 更新」查看可更新内容。" : "请先在软件设置中配置可用的" + destinationName() + "目录。");
  }
  async function readSettings(showReady) {
    const request = ++settingsRequest;
    const next = await api.UpgradeSettings();
    if (request !== settingsRequest) return;
    const previous = currentGame();
    options = next;
    destination.value = options.destination || "game";
    const repositoryOption = destination.querySelector('[value="repository"]');
    repositoryOption.disabled = !options.repository;
    repositoryOption.textContent = options.repository ? "Mod 仓库" : "Mod 仓库（未配置）";
    repositoryOption.title = options.repository || "请先在软件设置中配置 Mod 仓库";
    node.value = options.downloadNode;
    p2p.setAttribute("aria-checked", String(Boolean(options.p2p)));
    p2p.title = options.torrentReady ? "通过 MonoTorrent 下载可用的 Torrent。失败时尝试直连。" : "找不到 MonoTorrent 运行组件。";
    renderPaths();
    if (previous && (previous.root !== currentGame()?.root || previous.mods !== currentGame()?.mods || previous.sourceKey !== currentGame()?.sourceKey || previous.ready !== currentGame()?.ready)) {
      resetPreview();
    }
    controls();
    if (showReady && !plan && !job && !checkFailed) readyNote();
  }

  function resetPreview() {
    revision += 1;
    plan = undefined;
    activeTask = undefined;
    fileFilter = "all";
    checkFailed = false;
    search.value = "";
    selected.clear();
    retry.hidden = true;
    renderPacks();
  }

  function controls() {
    const disabled = Boolean(job) || lockedOptions;
    for (const id of ["upgrade-game", "upgrade-check", "upgrade-refresh", "upgrade-history-open", "upgrade-sources-open"]) get(id).disabled = disabled;
    retry.disabled = disabled;
    const recent = get("upgrade-recent-files");
    recent.disabled = disabled;
    recent.hidden = !recentBatch || recentBatch.game !== gameValue() || recentBatch.root !== currentGame()?.root;
    node.disabled = disabled || !options;
    destination.disabled = disabled || !options || !api.UpgradeSetDestination;
    p2p.disabled = disabled || !options?.torrentReady;
    search.disabled = get("upgrade-all-packs").disabled = get("upgrade-only-changed").disabled = !plan;
    for (const control of fileFilters) control.disabled = !activeTask;
    syncSelection();
  }

  function syncSelection() {
    const disabled = Boolean(job) || lockedOptions;
    const chosen = [];
    let safeUpdates = 0;
    let availableExtras = 0;
    for (const task of tasks()) {
      const view = packViews.get(task.id);
      let eligible = 0;
      let checked = 0;
      const downloads = [];
      for (const file of filesOf(task)) {
        if (downloadable(file)) {
          eligible += 1;
          if (selected.has(file.id)) checked += 1;
        }
        if (file.safe && isExtra(file)) availableExtras += 1;
        if (!selected.has(file.id)) continue;
        chosen.push(file);
        if (!isExtra(file) && !file.cached) downloads.push(file);
      }
      safeUpdates += eligible;
      if (!view) continue;
      view.checkbox.disabled = disabled || !eligible;
      view.checkbox.checked = eligible > 0 && checked === eligible;
      view.checkbox.indeterminate = checked > 0 && checked < eligible;
      view.size.textContent = downloads.length ? (downloads.some(file => file.remoteSize < 0) ? "未知" : size(totalBytes(downloads))) : "";
    }
    for (const [file, checkbox] of fileViews) {
      checkbox.checked = selected.has(file.id);
      checkbox.disabled = disabled || !file.safe;
    }
    const eligible = bulkFiles();
    const visibleChecked = eligible.filter(file => selected.has(file.id)).length;
    selectVisible.disabled = disabled || !eligible.length;
    selectVisible.checked = eligible.length > 0 && visibleChecked === eligible.length;
    selectVisible.indeterminate = visibleChecked > 0 && visibleChecked < eligible.length;
    const downloads = chosen.filter(file => !isExtra(file) && !file.cached);
    const extras = chosen.filter(isExtra).length;
    const cached = chosen.length - downloads.length - extras;
    backupExtras.disabled = disabled || !availableExtras;
    backupExtras.checked = availableExtras > 0 && extras === availableExtras;
    backupExtras.indeterminate = extras > 0 && extras < availableExtras;
    get("upgrade-select-safe").disabled = disabled || !safeUpdates;
    get("upgrade-clear-selection").disabled = disabled || !chosen.length;
    get("upgrade-apply").disabled = disabled || !chosen.length;
    get("upgrade-chosen").textContent = "已选 " + chosen.length + " 个文件";
    const downloadText = downloads.some(file => file.remoteSize < 0)
      ? "已知下载量 " + size(totalBytes(downloads))
      : "预计下载 " + size(totalBytes(downloads));
    const extraText = extras ? "备份 " + extras + " 个清单外文件" : "";
    const summary = get("upgrade-download-size");
    summary.replaceChildren(...(chosen.length ? [element("span", "", downloadText)] : [element("span", "", "勾选文件后可开始更新。")]));
    if (cached) summary.append(" · ", element("span", "", "待复核 " + cached + " 个"));
    if (extraText) summary.append(" · ", element("span", "", extraText));
    const reveal = get("upgrade-reveal-file");
    if (reveal) reveal.disabled = disabled;
  }
  function bulkFiles() {
    if (fileFilter === "extra") return visibleFiles.filter(file => file.safe);
    return visibleFiles.filter(file => downloadable(file) || file.safe && selected.has(file.id));
  }
  function updateSelection(files, checked) {
    for (const file of files) {
      if (!file.safe) continue;
      if (checked) selected.add(file.id);
      else selected.delete(file.id);
    }
    syncSelection();
  }


  function renderPacks() {
    const query = search.value.trim().toLowerCase();
    const visible = tasks().filter(task =>
      (!changedOnly || filesOf(task).length) &&
      [task.name, task.path, task.id].some(value => value?.toLowerCase().includes(query)));
    if (!visible.some(task => task.id === activeTask?.id)) {
      activeTask = visible.find(task => filesOf(task).length) || visible[0];
      fileFilter = "all";
      fileScroll.scrollTop = 0;
    }
    get("upgrade-all-packs").setAttribute("aria-pressed", String(!changedOnly));
    get("upgrade-only-changed").setAttribute("aria-pressed", String(changedOnly));
    const count = get("upgrade-task-count");
    count.hidden = !plan;
    count.textContent = visible.length + " 个";
    packViews.clear();
    if (!visible.length) {
      const panel = element("div", "upgrade-empty");
      if (job?.mode === "check") {
        const loading = element("div", "upgrade-skeleton");
        loading.setAttribute("aria-hidden", "true");
        loading.append(element("span"), element("span"), element("span"));
        taskRows.replaceChildren(loading);
      } else {
        if (checkFailed) {
          empty(panel, "清单读取失败", "检查清单来源或重新获取最新清单。", "warning",
            button("upgrade-button upgrade-small", "重新获取最新清单", run(() => check(true))));
        } else if (!plan) {
          empty(panel, "还没有检查结果", "点击「检查 Mod 更新」生成文件差异。", "search");
        } else if (!tasks().length) {
          empty(panel, "没有发现需要更新的内容。", "", "check");
        } else {
          empty(panel, "没有匹配的 Modpack", "调整筛选或清除搜索条件。", "search",
            button("upgrade-button upgrade-small", "清除筛选", () => {
              changedOnly = false;
              search.value = "";
              renderPacks();
              search.focus();
            }));
        }
        taskRows.replaceChildren(panel);
      }
    } else {
      const list = document.createDocumentFragment();
      for (const task of visible) list.append(renderPack(task));
      taskRows.replaceChildren(list);
    }
    renderFiles();
  }
  function renderPack(task) {
    const files = filesOf(task);
    const row = element("div", "upgrade-pack-row");
    row.dataset.active = String(task === activeTask);
    const open = button("upgrade-pack-open", "", () => {
      openPack(task);
      if (getComputedStyle(get("upgrade-workspace")).display === "flex") {
        const heading = get("upgrade-files-title");
        heading.scrollIntoView({block:"start"});
        heading.focus({preventScroll:true});
      }
    });
    open.setAttribute("aria-pressed", row.dataset.active);
    const box = checkbox("选择 " + task.name, checked => {
      openPack(task);
      updateSelection(files.filter(downloadable), checked);
    });
    const name = element("span", "upgrade-pack-name");
    const nameText = literal(element("span", "upgrade-ellipsis", task.name));
    nameText.title = task.name;
    name.append(icon("package"), nameText);
    const caption = files.length ? badge("有变化", "update") : badge("无需更新");
    const path = element("span", "upgrade-pack-path upgrade-mono upgrade-ellipsis", task.path || destinationName());
    if (task.path) literal(path).title = task.path;
    const download = element("span", "upgrade-pack-size");
    const stats = element("span", "upgrade-pack-stats");
    for (const [action, label] of Object.entries(actionLabels)) {
      const count = files.filter(file => file.action === action).length;
      if (count) stats.append(element("span", "", count + " " + label));
    }
    if (task.source) stats.append(element("span", "", task.source));
    open.append(name, task.error ? badge("清单异常", "error") : caption, path, download, stats);
    row.append(box, open);
    packViews.set(task.id, {row, open, checkbox:box, size:download});
    return row;
  }
  function openPack(task) {
    if (activeTask === task) return;
    const previous = packViews.get(activeTask?.id);
    if (previous) {
      previous.row.dataset.active = "false";
      previous.open.setAttribute("aria-pressed", "false");
    }
    activeTask = task;
    const view = packViews.get(task.id);
    view.row.dataset.active = "true";
    view.open.setAttribute("aria-pressed", "true");
    fileFilter = "all";
    renderFiles();
    fileScroll.scrollTop = 0;
  }

  function renderFiles() {
    const files = activeTask ? filesOf(activeTask) : [];
    visibleFiles = fileFilter === "all" ? files : files.filter(file => file.action === fileFilter);
    openFile = undefined;
    fileViews.clear();
    const emptyPanel = get("upgrade-file-empty");
    const hasFiles = visibleFiles.length > 0;
    get("upgrade-files").hidden = !hasFiles;
    emptyPanel.hidden = hasFiles;
    get("upgrade-file-count").hidden = get("upgrade-active-pack").hidden = !activeTask;
    get("upgrade-file-count").textContent = visibleFiles.length + " 项";
    const manifest = get("upgrade-manifest");
    manifest.hidden = !(activeTask?.source || plan?.source);
    manifest.lastElementChild.textContent = activeTask?.source || plan?.source || "";
    get("upgrade-active-name").textContent = activeTask?.name || "";
    const path = get("upgrade-active-path");
    path.toggleAttribute("data-onion-literal", Boolean(activeTask?.path));
    path.textContent = activeTask?.path || destinationName();
    for (const control of fileFilters) control.setAttribute("aria-pressed", String(control.dataset.upgradeFilter === fileFilter));
    if (!hasFiles) {
      if (job?.mode === "check") {
        empty(emptyPanel, "正在读取更新清单…", "检查完成后，这里会显示文件差异。", "refresh");
      } else if (!activeTask) {
        empty(emptyPanel, "选择 Modpack 后查看文件差异。", "", "file");
      } else if (activeTask.error) {
        empty(emptyPanel, "无法生成文件差异", activeTask.error, "warning");
      } else if (files.length) {
        empty(emptyPanel, "此筛选下没有文件", "", "file",
          button("upgrade-button upgrade-small", "查看全部差异", () => {
            fileFilter = "all";
            renderFiles();
            fileFilters[0].focus();
          }));
      } else {
        empty(emptyPanel, "无需更新", "此 Modpack 的文件已同步。", "check");
      }
    }
    const content = document.createDocumentFragment();
    for (const file of visibleFiles) content.append(renderFile(file));
    fileRows.replaceChildren(content);
    controls();
  }
  function renderFile(file) {
    const row = element("tr");
    const path = file.path.replaceAll("\\", "/");
    const separator = path.lastIndexOf("/");
    const name = path.slice(separator + 1);
    const folder = separator >= 0 ? path.slice(0, separator) : "";
    const box = checkbox("选择 " + file.path, checked => updateSelection([file], checked));
    row.insertCell().append(box);
    fileViews.set(file, box);
    const open = button("upgrade-file-open", "", () => toggleFile(file, row, open));
    open.setAttribute("aria-expanded", "false");
    const nameCopy = literal(element("span", "upgrade-ellipsis"));
    nameCopy.title = file.path;
    nameCopy.append(element("span", "upgrade-ellipsis", name));
    if (folder) nameCopy.append(element("small", "upgrade-ellipsis", folder));
    open.append(icon("file"), nameCopy, icon("chevron", "upgrade-disclosure"));
    row.insertCell().append(open);
    const action = file.cached ? "已暂存" : actionLabels[file.action] || file.action;
    const change = file.review ? badge("待核对","warning") : badge(file.safe ? action : "已忽略", file.safe ? file.action : "");
    if (file.reason) change.title = file.reason;
    row.insertCell().append(change);
    const compare = element("div", "upgrade-compare");
    compare.append(element("span", "", file.action === "new" ? "—" : size(file.localSize)), icon("arrow"),
      element("span", "", isExtra(file) ? "—" : size(file.remoteSize)));
    row.insertCell().append(compare);
    const method = row.insertCell();
    method.className = "upgrade-method";
    method.textContent = file.method || "—";
    if (api.UpgradeRevealFile && file.action !== "new") {
      row.oncontextmenu = event => {
        if (job || lockedOptions) return;
        event.preventDefault();
        void revealFile(file)();
      };
    }
    return row;
  }
  function revealFile(file) {
    return run(() => api.UpgradeRevealFile(plan.id, file.id));
  }
  function toggleFile(file, row, open) {
    if (openFile) {
      openFile.detail.remove();
      openFile.row.dataset.expanded = "false";
      openFile.open.setAttribute("aria-expanded", "false");
      const sameFile = openFile.open === open;
      openFile = undefined;
      if (sameFile) return;
    }
    const detail = element("tr", "upgrade-file-detail");
    const cell = detail.insertCell();
    cell.colSpan = 5;
    cell.append(facts([
      ["完整路径", file.target || file.path, true],
      ...(file.modGuid ? [["Mod GUID",file.modGuid,true]] : []),
      ...(file.localVersion || file.remoteVersion ? [["本地版本",file.localVersion || "未知"],["清单版本",file.remoteVersion || "待验证"]] : []),
      ["本地时间", stamp(file.localTime)], ["远端时间", isExtra(file) ? "—" : stamp(file.remoteTime)],
      ["处理方式", actionLabels[file.action] || file.action], ["判断依据", file.method || "—"],
      ["原因", file.reason || "—"]
    ]));
    if (api.UpgradeRevealFile && file.action !== "new") {
      const reveal = button("upgrade-button upgrade-small", "显示文件位置", revealFile(file));
      reveal.id = "upgrade-reveal-file";
      reveal.disabled = Boolean(job) || lockedOptions;
      cell.append(reveal);
    }
    row.after(detail);
    row.dataset.expanded = "true";
    open.setAttribute("aria-expanded", "true");
    openFile = {row, open, detail};
  }

  async function working(message, mode, callback) {
    if (job || lockedOptions) return;
    const current = {mode, polling:false};
    job = current;
    progress.hidden = cancel.hidden = false;
    progressLabel.hidden = true;
    cancel.disabled = false;
    progress.removeAttribute("value");
    pause.hidden = mode !== "apply";
    pause.disabled = false;
    pause.textContent = "暂停";
    pause.setAttribute("aria-pressed", "false");
    note(message, false, mode === "check" ? "refresh" : "download");
    if (mode === "check") renderPacks();
    else controls();
    const timer = setInterval(async () => {
      if (current.polling || cancel.disabled || pause.getAttribute("aria-pressed") === "true") return;
      current.polling = true;
      try {
        const state = await api.ModRepositoryProgress();
        if (job !== current || cancel.disabled || pause.getAttribute("aria-pressed") === "true") return;
        if (state.total > 0) {
          progress.max = state.total;
          progress.value = state.current;
          progressLabel.hidden = false;
          progressLabel.textContent = Math.round(progress.position * 100) + "%";
        } else {
          progressLabel.hidden = true;
          progress.removeAttribute("value");
        }
        if (state.phase) note([state.phase, state.file].filter(Boolean).join(" · "), false, mode === "check" ? "refresh" : "download");
      } catch { /* The job result reports operation errors. */ }
      finally { current.polling = false; }
    }, 220);
    try { return await callback(); }
    finally {
      clearInterval(timer);
      job = undefined;
      progress.hidden = progressLabel.hidden = cancel.hidden = pause.hidden = true;
      controls();
    }
  }

  async function check(force, after = []) {
    if (job || lockedOptions) return;
    if (!currentGame()?.ready) {
      note("请先在软件设置中配置可用的" + destinationName() + "目录。", true);
      return;
    }
    resetPreview();
    const checkRevision = revision;
    let next;
    try {
      next = await working("正在读取更新清单…", "check", () => api.UpgradeCheck(gameValue(), force));
    } catch (error) {
      if (checkRevision === revision) {
        checkFailed = !cancel.disabled;
        renderPacks();
      }
      throw error;
    }
    if (!next || checkRevision !== revision) {
      renderPacks();
      return;
    }
    plan = next;
    for (const item of items()) if (item.safe && item.selected) selected.add(item.id);
    const changed = tasks().filter(task => filesOf(task).length).length;
    const failed = tasks().filter(task => task.error).length;
    const summary = changed ? "检查完成 · " + changed + " 个 Modpack 有文件变化。" : failed ? "部分 Modpack 的清单不可用。" : "没有发现需要更新的内容。";
    const reminders = [...after.slice(1), ...(plan.warnings || [])];
    if (changed && failed) reminders.unshift("部分 Modpack 的清单不可用。");
    const idx=plan.index;
    const linked=idx && idx.files ? [
      "全局索引核对 "+idx.files+" 个 Mod",
      idx.identical && "跳过相同文件 "+idx.identical+" 个",
      idx.nameSize && "同名同大小默认跳过 "+idx.nameSize+" 个",
      idx.newer && "保留本地新版 "+idx.newer+" 个",
      idx.inPlace && "原位更新 "+idx.inPlace+" 个",
      idx.review && "待核对或冲突 "+idx.review+" 个"
    ].filter(Boolean).join(" · ") : "";
    note([...after.slice(0, 1), summary, linked], failed > 0 && !changed, failed || reminders.length ? "warning" : "check");
    diagnostics.open = false;
    diagnostics.querySelector("summary").textContent = "查看清单提醒";
    diagnostics.hidden = !reminders.length;
    diagnostics.querySelector("ul").replaceChildren(...reminders.map(text => element("li", "", text)));
    renderPacks();
  }


  function confirm(title, message, summary, action = "确认") {
    const dialog = get("upgrade-confirm");
    get("upgrade-confirm-title").textContent = title;
    get("upgrade-confirm-text").textContent = message;
    get("upgrade-confirm-apply").textContent = action;
    const details = get("upgrade-confirm-summary");
    details.hidden = !summary;
    details.replaceChildren(...(summary ? [summary] : []));
    dialog.returnValue = "cancel";
    return new Promise(resolve => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "apply"), {once:true});
      dialog.showModal();
    });
  }
  function batchMessage(batch, prefix) {
    const details = [...(batch.errors || []), ...(batch.warnings || [])];
    const entries = batch.items || [];
    const applied = entries.filter(item => item.status === "applied").length;
    const cached = entries.filter(item => item.status === "cached").length;
    const failed = entries.filter(item => item.status === "failed").length;
    const skipped = entries.filter(item => item.status === "skipped").length;
    const heading = [prefix, labels[batch.status] || batch.status];
    if (prefix === "升级结果" && entries.length) {
      if (applied) heading.push("已更新 " + applied + " 个");
      if (cached) heading.push("已暂存 " + cached + " 个");
      if (failed) heading.push("失败 " + failed + " 个");
      if (skipped) heading.push("已跳过 " + skipped + " 个，详见更新记录");
    }
    const lines = [heading.join(" · ")];
    if (applied && failed && !retry.hidden) lines.push("已安装的 Mod 会保留，重试时不会重复下载。");
    if (cached && !retry.hidden) lines.push("重试会复核并移动可用的暂存文件。可在「更新记录」中清理暂存。");
    lines.push(...details.slice(0, 2));
    const problem = details.length > 0 || batch.status === "failed";
    note(lines, problem, problem ? "warning" : "check");
    if (details.length > 2) {
      diagnostics.querySelector("summary").textContent = "查看全部错误和提醒（" + details.length + "）";
      diagnostics.querySelector("ul").replaceChildren(...details.map(text => element("li", "", text)));
      diagnostics.open = false;
      diagnostics.hidden = false;
    }
    return lines;
  }
  async function apply() {
    if (!plan || !selected.size || job || lockedOptions) return;
    const current = plan;
    const chosen = items().filter(item => selected.has(item.id));
    const downloads = chosen.filter(item => !isExtra(item) && !item.cached);
    const extras = chosen.filter(isExtra).length;
    const cached = chosen.length - downloads.length - extras;
    const bytes = size(totalBytes(downloads));
    const download = downloads.some(item => item.remoteSize < 0) ? bytes + "（部分文件大小未知）" : bytes;
    const summary = facts([
      ["下载到 · "+destinationName(), current.mods || currentGame()?.mods, true],
      ...(cached ? [["复核已暂存文件", String(cached)]] : []),
      ["下载文件", String(downloads.length)], ["预计下载量", download],
      ["备份未列入清单的文件", String(extras)]
    ]);
    const prompt = (cached ? "暂存文件缺失或校验失败时会重新下载。" : "") +
      "部分下载失败时，仍会安装通过校验和索引核对的 ZipMod，保留清单外文件。替换前会备份原文件。"+
      (current.index?.files ? "下载后若确认已有唯一同 GUID 的旧版，将在原路径更新。版本不明、相同或本地更新时保留本地文件。" : "")+
      (options.destination==="repository" ? "本次不会安装到游戏。" : "");
    if (!(await confirm("确认升级", prompt, summary, "确认并开始更新"))) return;
    if (current !== plan) {
      note("更新计划已失效，请重新检查", true);
      return;
    }
    const result = await working("正在准备升级…", "apply", () => api.UpgradeApply(current.id, chosen.map(item => item.id), Boolean(extras)));
    if (!result) return;
    if (result.batch_id && result.items?.some(f=>f.status==="applied")) recentBatch={id:result.batch_id,game:current.game,root:current.root};
    const sameTarget = current.game === gameValue() && currentGame()?.root === current.root;
    resetPreview();
    retry.hidden = result.status === "completed" || !sameTarget;
    const lines = batchMessage(result, "升级结果");
    if (result.status === "completed" && sameTarget) {
      try { await check(false, lines); }
      catch (error) { note([...lines, "复查失败 · " + String(error?.message || error)], true); }
    }
  }

  const queryHistory = get("upgrade-history-query");
  const filterHistory = get("upgrade-history-filter");
  const rowsHistory = get("upgrade-history-rows");
  const selectPage = get("upgrade-history-select");
  const fileMenu = get("upgrade-history-menu");
  const fileSelection = new Set();
  const pageSize = 50;
  const fileLabels = {applied:"已安装", skipped:"已跳过", backed_up:"已备份", restored:"已恢复", recycled:"已移入回收站",
    cached:"已暂存", failed:"失败", staged:"待提交", pending:"待处理", rolled_back:"已回滚",
    restore_conflict:"恢复冲突", rollback_conflict:"回滚冲突"};
  let historyFiles = [], filePage = 0, historyTicket = 0, currentRows = [], recentBatch;
  const installed = f => f.status === "applied" && f.action !== "extra";
  function historyFeedback(text = "", error = false) {
    const field = get("upgrade-history-feedback");
    field.textContent = text;
    field.hidden = !text;
    field.classList.toggle("is-error", error);
  }
  function syncHistorySelection() {
    const available = currentRows.filter(f => f.recycle);
    const marked = available.filter(f => fileSelection.has(f.id)).length;
    selectPage.disabled = !available.length;
    selectPage.checked = marked > 0 && marked === available.length;
    selectPage.indeterminate = marked > 0 && marked < available.length;
    for (const box of rowsHistory.querySelectorAll("input[type=checkbox]")) {
      box.checked = fileSelection.has(box.value);
      box.parentElement.classList.toggle("is-checked", box.checked);
    }
    get("upgrade-history-selected").textContent = "已选 " + fileSelection.size + " 个 Mod";
    get("upgrade-history-clear").hidden = !fileSelection.size;
    get("upgrade-history-recycle").disabled = !fileSelection.size;
  }
  async function locateHistoryFile(f) {
    fileMenu.hidden = true;
    const batch = selectedBatch;
    try {
      await api.UpgradeRevealHistoryFile(gameValue(),batch.batch_id,f.id);
      if (selectedBatch === batch) historyFeedback();
    } catch (err) {
      if (selectedBatch === batch) historyFeedback(String(err?.message || err),true);
    }
  }
  function fileContext(event, f, row) {
    event.preventDefault();
    if (!f.reveal) return;
    const locate = get("upgrade-history-locate");
    locate.onclick = () => locateHistoryFile(f);
    fileMenu.hidden = false;
    const box = row.getBoundingClientRect();
    const x = event.clientX || box.left + 40, y = event.clientY || box.top;
    fileMenu.style.left = Math.max(4,Math.min(x,innerWidth-fileMenu.offsetWidth-6))+"px";
    fileMenu.style.top = Math.max(4,Math.min(y,innerHeight-fileMenu.offsetHeight-6))+"px";
    locate.focus();
  }
  function renderHistoryRow(f) {
    const row = element("div","upgrade-history-file");
    const path = (f.path || f.relative).replaceAll("\\","/");
    const name = path.slice(path.lastIndexOf("/")+1);
    const box = checkbox("选择 " + name,checked => {
      if (checked) fileSelection.add(f.id); else fileSelection.delete(f.id);
      syncHistorySelection();
    });
    box.value = f.id;
    box.disabled = !f.recycle;
    if (!f.recycle) box.title = "仅可选择本批次已安装且仍在原位置的 Mod";
    const info = literal(element("div","upgrade-history-info"));
    const title = element("strong","upgrade-ellipsis",name);
    const meta = [f.author,f.guid].filter(Boolean).join(" · ");
    info.title = [path,meta].filter(Boolean).join("\n");
    info.append(title);
    if (meta) info.append(element("small","upgrade-ellipsis",meta));
    const relative = (f.relative || "").replaceAll("\\","/");
    const folder = relative.includes("/") ? relative : path;
    if (folder.includes("/")) info.append(element("small","upgrade-ellipsis",folder.slice(0,folder.lastIndexOf("/"))));
    if (f.message) info.append(element("small","upgrade-history-problem",f.message));
    const kind = f.action === "update" ? "覆盖更新" : actionLabels[f.action] || f.action;
    const change = element("div","upgrade-history-change");
    change.append(badge(kind,f.action),element("small","",f.status==="applied" ? size(f.size) : fileLabels[f.status] || f.status));
    const actions = element("div","upgrade-history-actions");
    const locate = button("upgrade-button upgrade-small","定位",()=>locateHistoryFile(f));
    locate.title = "在资源管理器中选中文件";
    locate.disabled = !f.reveal;
    if (f.reveal) actions.append(locate);
    if (f.restore) actions.append(button("upgrade-button upgrade-small",f.action==="extra" ? "恢复" : "恢复旧版",()=>changeHistoryFiles("restore",[f])));
    if (!actions.childElementCount) actions.append(element("span","upgrade-note","—"));
    row.oncontextmenu = e => fileContext(e,f,row);
    row.append(box,info,change,actions);
    return row;
  }
  function renderHistoryFiles(reset = false) {
    if (reset) { filePage = 0; fileSelection.clear(); }
    fileMenu.hidden = true;
    const term = queryHistory.value.trim().toLowerCase();
    const filter = filterHistory.value;
    const found = historyFiles.filter(f => {
      if (filter === "downloads" ? !installed(f) : filter !== "all" && f.action !== filter) return false;
      return !term || [f.path,f.relative,f.author,f.guid].some(v=>v?.toLowerCase().includes(term));
    });
    const pages = Math.max(1,Math.ceil(found.length/pageSize));
    filePage = Math.min(Math.max(0,filePage),pages-1);
    currentRows = found.slice(filePage*pageSize,(filePage+1)*pageSize);
    rowsHistory.replaceChildren(...currentRows.map(renderHistoryRow));
    if (!found.length) rowsHistory.append(element("p","upgrade-history-empty upgrade-note",
      !selectedBatch ? "暂无更新记录。" : !historyFiles.length ? "此批次没有文件记录。" : "没有匹配的文件，请更换关键词或筛选条件。"));
    rowsHistory.scrollTop = 0;
    get("upgrade-history-matches").textContent = "共 " + found.length + " 个文件";
    get("upgrade-history-page").textContent = (filePage+1)+" / "+pages;
    get("upgrade-history-prev").disabled = filePage===0;
    get("upgrade-history-next").disabled = filePage+1===pages;
    syncHistorySelection();
  }
  queryHistory.oninput = filterHistory.onchange = () => renderHistoryFiles(true);
  selectPage.onchange = () => {
    for (const f of currentRows) if (f.recycle) {
      if (selectPage.checked) fileSelection.add(f.id); else fileSelection.delete(f.id);
    }
    syncHistorySelection();
  };
  get("upgrade-history-clear").onclick = () => {fileSelection.clear();syncHistorySelection();};
  get("upgrade-history-prev").onclick = () => {filePage--;renderHistoryFiles();};
  get("upgrade-history-next").onclick = () => {filePage++;renderHistoryFiles();};
  get("upgrade-history-recycle").onclick = () => changeHistoryFiles("recycle",historyFiles.filter(f=>fileSelection.has(f.id)));
  history.addEventListener("pointerdown",e=>{if(!fileMenu.contains(e.target)) fileMenu.hidden=true;});
  history.addEventListener("keydown",e=>{
    if(e.key==="Escape" && !fileMenu.hidden){e.preventDefault();fileMenu.hidden=true;rowsHistory.focus();}
  });
  rowsHistory.onscroll = () => {fileMenu.hidden=true;};
  history.addEventListener("close",()=>{fileMenu.hidden=true;});
  async function changeHistoryFiles(action,files) {
    const batch = selectedBatch;
    if (!batch || !files.length || job) return;
    const restore = action==="restore";
    const title = restore ? (files[0].action==="extra" ? "恢复备份文件" : "恢复旧版") : "将 " + files.length + " 个 Mod 移入回收站";
    const details = element("div","upgrade-file-confirm");
    for (const f of files) details.append(literal(element("p","",f.path || f.relative)));
    const message = restore ? "将从本批次备份恢复这一个文件。内容已变更时会保留当前文件。" :
      "仅移走所选的已安装 Mod。覆盖更新的旧版仍保存在批次备份中，新增文件可从 Windows 回收站还原。";
    if (!(await confirm(title,message,details,restore ? "确认恢复" : "移入回收站"))) return;
    if (batch!==selectedBatch || !history.open) return;
    const gameID=gameValue();
    history.close();
    let feedback,issue=false;
    try {
      const result = await working(title+"…",action,()=>api.UpgradeManageFiles(gameID,batch.batch_id,action,files.map(f=>f.id)));
      if(!result)return;
      resetPreview();
      feedback = [(result.cancelled ? "操作已停止 · " : "")+(restore?"已恢复 ":"已移入回收站 ")+result.count+" 个文件",...(result.issues||[])].join("\n");
      issue=Boolean(result.issues?.length || result.cancelled);
    } catch(err){feedback=String(err?.message||err);issue=true;}
    note(feedback,issue);
    if(gameValue()!==gameID || page.hidden)return;
    try {await openHistory(batch.batch_id,true);historyFeedback(feedback,issue);}
    catch(err){note([feedback,String(err?.message||err)],true);}
  }
  async function historySelection(keep = false) {
    const ticket=++historyTicket, batch=selectedBatch;
    historyFeedback();
    fileSelection.clear();
    const previousPage = keep ? filePage : 0;
    if(!keep){queryHistory.value="";filterHistory.value="all";}
    for (const row of historyList.querySelectorAll("button")) {
      row.setAttribute("aria-pressed", String(row.value === batch?.batch_id));
    }
    const detail = get("upgrade-history-detail");
    const entries=batch?.items || [];
    get("upgrade-history-restore").disabled = !entries.some(f=>!["restored","rolled_back","cached","failed","skipped"].includes(f.status) && !(f.status==="recycled" && f.action==="new"));
    get("upgrade-history-resume").disabled = !batch?.recoverable;
    get("upgrade-history-cleanup").disabled = !batch;
    queryHistory.disabled=filterHistory.disabled=true;
    historyFiles=[];
    renderHistoryFiles();
    if (!batch) {detail.replaceChildren();return;}
    const messages = [...(batch.errors || []), ...(batch.warnings || [])];
    const bytes = entries.reduce((sum,f)=>sum+(f.backup_path?f.old_size:0),0);
    const info=element("details","upgrade-batch-summary");
    info.append(element("summary","", "批次详情" + (messages.length ? " · "+messages.length+" 条提醒" : "")),
      facts([["批次",batch.batch_id,true],["开始时间",stamp(batch.started_at)],["结束时间",stamp(batch.finished_at)],["备份大小",size(bytes)],["文件数",String(entries.length)]]),
      ...messages.map(text=>element("p","upgrade-note",text)));
    const counts=element("strong","", "新增 "+entries.filter(f=>f.action==="new").length+"  ·  覆盖更新 "+entries.filter(f=>f.action==="update").length+"  ·  清单外 "+entries.filter(isExtra).length);
    detail.replaceChildren(counts,info);
    rowsHistory.replaceChildren(element("p","upgrade-history-empty upgrade-note","正在读取文件记录…"));
    try {
      const rows=await api.UpgradeHistoryFiles(gameValue(),batch.batch_id);
      if(ticket!==historyTicket)return;
      historyFiles=rows||[];
      queryHistory.disabled=filterHistory.disabled=false;
      filePage=previousPage;
      renderHistoryFiles();
    } catch(err) {
      if(ticket!==historyTicket)return;
      rowsHistory.replaceChildren();
      historyFeedback(String(err?.message||err),true);
    }
  }
  async function openHistory(id,keep=false) {
    const target=gameValue();
    const entries=await api.UpgradeHistory(target);
    if(page.hidden || job || target!==gameValue() || history.open)return;
    batches=entries||[];
    get("upgrade-history-staging").disabled = !batches.some(b=>b.has_staging);
    const caption = get("upgrade-history-caption");
    caption.textContent = target.toUpperCase() + " · " + destinationName() + " · " + batches.length + " 个批次";
    const root = currentGame()?.root;
    if (root) {
      const folder = literal(element("span","upgrade-ellipsis",root));
      folder.title = root;
      caption.append(folder);
    }
    selectedBatch=batches.find(b=>b.batch_id===id)||batches[0];
    historyList.replaceChildren(...batches.map(batch=>{
      const row=button("upgrade-batch","",()=>{selectedBatch=batch;void historySelection();});
      row.value=batch.batch_id;
      row.title=batch.batch_id;
      const entries=batch.items||[];
      const adjusted=entries.some(f=>["restored","recycled"].includes(f.status)) && batch.status==="completed";
      row.append(literal(element("strong","",stamp(batch.started_at))),
        badge(adjusted?"已调整":labels[batch.status]||batch.status,batch.status==="completed" || batch.status==="restored" ? "success" : batch.status==="failed" ? "error" : "warning"),
        element("small","",entries.length+" 个文件 · 已安装 "+entries.filter(installed).length+" 个"));
      return row;
    }));
    if(!batches.length)historyList.append(element("p","upgrade-note","暂无更新记录。"));
    history.showModal();
    const reading=historySelection(keep);
    historyList.querySelector('[aria-pressed="true"]')?.scrollIntoView({block:"nearest"});
    await reading;
  }
  async function clearStaging() {
    const ids = batches.filter(b=>b.has_staging).map(b=>b.batch_id);
    if (!ids.length) return;
    const game = gameValue();
    const summary = facts([["下载到 · "+destinationName(), currentGame()?.mods, true], ["批次数", String(ids.length)]]);
    history.close();
    if (!(await confirm("清理下载暂存", "将删除当前目标下所有已结束批次的下载暂存。已安装文件、回滚备份和更新记录会保留。尚未安装的暂存文件需要重新下载，建议先完成更新。", summary, "清理暂存"))) {
      history.showModal();
      return;
    }
    const count = await working("正在清理下载暂存", "staging", () => api.UpgradeClearStaging(game, ids));
    if (items().some(item=>item.cached)) resetPreview();
    note("已清理下载暂存 · " + count + " 个批次", false, "check");
    await openHistory(selectedBatch?.batch_id);
    historyFeedback("已清理下载暂存 · " + count + " 个批次");
  }
  async function manage(action) {
    const batch = selectedBatch;
    if (!batch) return;
    const titles = {restore:"恢复此批次", resume:"继续提交", cleanup:"清理备份"};
    const message = action === "cleanup" ? "将永久删除批次 " + batch.batch_id + " 的升级备份和记录。已安装的文件会保留，之后无法再从此批次恢复旧版。"
      : action === "restore" ? "将撤销整个批次 " + batch.batch_id + " 的更新，移除本批次新增文件并恢复旧版。此操作不受搜索结果或勾选范围限制。"
      : "批次 " + batch.batch_id + " 将在游戏关闭时继续提交已校验的文件。";
    history.close();
    if (!(await confirm(titles[action], message, null, titles[action]))) { history.showModal(); return; }
    const result = await working(titles[action] + "…", action, () => api.UpgradeManageBatch(gameValue(), batch.batch_id, action));
    if (!result) return;
    if (action === "cleanup") {
      if (recentBatch?.id===batch.batch_id) recentBatch=undefined;
      controls();
      note("已清理批次 " + batch.batch_id + " 的备份。", false, "check");
    }
    else { resetPreview(); batchMessage(result, titles[action]); }
  }

  async function updateOptions(save, message, onError) {
    if (job || lockedOptions) return;
    lockedOptions = true;
    controls();
    try {
      await save();
      resetPreview();
      note(message, false, "check");
    } catch (error) {
      if (onError) onError();
      throw error;
    } finally {
      lockedOptions = false;
      controls();
    }
  }

  get("upgrade-check").onclick = run(() => check(false));
  get("upgrade-refresh").onclick = run(() => check(true));
  get("upgrade-apply").onclick = run(apply);
  retry.onclick = run(async () => {
    if (job || lockedOptions) return;
    const retryRevision = revision;
    let pending;
    lockedOptions = true;
    controls();
    try { pending = await api.UpgradeRetryPlan(gameValue()); }
    finally {
      lockedOptions = false;
      controls();
    }
    if (retryRevision !== revision) return;
    resetPreview();
    plan = pending;
    for (const item of items()) if (item.safe && item.selected) selected.add(item.id);
    renderPacks();
    note("已选中失败或未提交的文件，可确认重试。");
    await apply();
  });
  cancel.onclick = run(async () => {
    cancel.disabled = pause.disabled = true;
    note("正在取消…");
    try {
      if (api.UpgradeCancel) await api.UpgradeCancel();
      else await api.ModRepositoryCancel();
    } catch (error) {
      cancel.disabled = pause.disabled = false;
      throw error;
    }
  });
  pause.onclick = run(async () => {
    const current = job;
    const paused = pause.getAttribute("aria-pressed") !== "true";
    pause.disabled = true;
    try {
      await api.UpgradePause(paused);
      if (job !== current) return;
      pause.setAttribute("aria-pressed", String(paused));
      pause.textContent = paused ? "继续" : "暂停";
      if (paused) note("下载已暂停。");
    } finally {
      if (job === current && !cancel.disabled) pause.disabled = false;
    }
  });
  search.oninput = renderPacks;
  get("upgrade-all-packs").onclick = () => { changedOnly = false; renderPacks(); };
  get("upgrade-only-changed").onclick = () => { changedOnly = !changedOnly; renderPacks(); };
  for (const filter of fileFilters) {
    filter.onclick = () => {
      fileFilter = filter.dataset.upgradeFilter;
      renderFiles();
      fileScroll.scrollTop = 0;
    };
  }
  selectVisible.onchange = () => updateSelection(bulkFiles(), selectVisible.checked);
  backupExtras.onchange = () => updateSelection(items().filter(isExtra), backupExtras.checked);
  get("upgrade-select-safe").onclick = () => updateSelection(items().filter(downloadable), true);
  get("upgrade-clear-selection").onclick = () => { selected.clear(); syncSelection(); };

  game.addEventListener("change", () => {
    resetPreview();
    renderPaths();
    readyNote();
  });
  destination.onchange = run(() => {
    const mode=destination.value;
    return updateOptions(async()=>{
      await api.UpgradeSetDestination(mode);
      recentBatch=undefined;
      await readSettings(false);
    }, mode==="repository" ? "已切换到 Mod 仓库，请重新检查更新。文件仅保存到仓库。" : "已切换到游戏 Mods，请重新检查更新。",
    ()=>{ destination.value=options?.destination || "game"; });
  });
  node.addEventListener("change", run(() => {
    const value = node.value;
    return updateOptions(async () => {
      await api.UpgradeSaveOptions(value, options?.sources || []);
      options.downloadNode = value;
    }, "下载节点已保存。", () => { node.value = options?.downloadNode || "auto"; });
  }));
  p2p.onclick = run(() => {
    const enabled = p2p.getAttribute("aria-checked") !== "true";
    return updateOptions(async () => {
      await api.UpgradeSetP2P(enabled);
      options.p2p = enabled;
      p2p.setAttribute("aria-checked", String(enabled));
    }, enabled ? "已启用 P2P（MonoTorrent）。" : "已关闭 P2P 与后台做种。");
  });
  get("upgrade-history-staging").onclick = run(clearStaging);
  get("upgrade-history-open").onclick = run(() => openHistory());
  get("upgrade-recent-files").onclick = run(() => openHistory(recentBatch?.id));
  for (const action of ["restore", "resume", "cleanup"]) get("upgrade-history-" + action).onclick = run(() => manage(action));
  for (const button of document.querySelectorAll("[data-upgrade-root]")) {
    button.onclick = async () => {
      const field = get("upgrade-game-settings-status");
      try {
        await api.UpgradeChooseGameRoot(button.dataset.upgradeRoot);
        await readSettings(false);
        field.textContent = "游戏目录已读取。";
      } catch (error) { field.textContent = String(error?.message || error); }
    };
  }
  window.addEventListener("onion:page", ({detail}) => {
    if (detail === "upgrade" || detail === "settings") void run(() => readSettings(detail === "upgrade"))();
  });
  window.addEventListener("onion:upgrade-options-changed", () => {
    resetPreview();
    void run(() => readSettings(false))();
  });

  const bundleWorkers = new Map();
  window.runtime?.EventsOn?.("upgrade:sb3u", (token, size) => {
    const worker = new Worker("vendor/modthumb/worker.js", {type:"module"});
    bundleWorkers.set(token, worker);
    const finish = hash => {
      if (!bundleWorkers.delete(token)) return;
      worker.terminate();
      void api.UpgradeContentHashResult(token, hash >>> 0);
    };
    worker.onmessage = ({data}) => finish(data?.hash || 0);
    worker.onerror = () => finish(0);
    worker.postMessage({mode:"sb3u",url:"/mods/upgrade-content/" + encodeURIComponent(token),size});
  });
  window.runtime?.EventsOn?.("upgrade:sb3u-cancel", token => {
    bundleWorkers.get(token)?.terminate();
    bundleWorkers.delete(token);
  });
  note("正在读取游戏路径…");
  renderPacks();
})();
