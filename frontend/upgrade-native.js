(() => {
  const api = window.onionDesktopApp;
  if (!api?.UpgradeCheck) return;

  const get = id => document.getElementById(id);
  const game = get("upgrade-game");
  const node = get("upgrade-node");
  const status = get("upgrade-status");
  const history = get("upgrade-history");
  const historyList = get("upgrade-history-items");
  const taskRows = get("upgrade-task-rows");
  const fileRows = get("upgrade-file-rows");
  const progress = get("upgrade-progress");
  const checkChanged = get("upgrade-only-changed");
  const extraToggle = get("upgrade-backup-extra");
  const pause = get("upgrade-pause");
  const retry = get("upgrade-retry");
  let options;
  let plan;
  let activeTask;
  let selected = new Set();
  let batches = [];
  let busy = false;

  get("upgrade-game-settings").hidden = false;
  const p2p = get("upgrade-p2p");
  p2p.disabled = true;
  const labels = {completed:"已完成", partial:"部分完成", failed:"失败", cancelled:"已取消", restored:"已恢复", pending:"待处理"};
  const actionLabels = {new:"需要下载", update:"需要更新", extra:"本地多出"};
  const stamp = seconds => seconds > 0 ? new Date(seconds * 1000).toLocaleString("sv-SE").slice(0, 16) : "—";
  const isPressed = control => control.getAttribute("aria-pressed") === "true";
  const currentGame = () => options?.games?.find(value => value.game === game.value);
  const items = () => plan?.tasks?.flatMap(task => task.items || []) || [];

  function size(bytes) {
    if (bytes < 0) return "未知";
    const unit = bytes > 0 ? Math.min(3, Math.floor(Math.log(bytes) / Math.log(1024))) : 0;
    return (unit ? (bytes / 1024 ** unit).toFixed(1) : bytes) + " " + ["B", "KB", "MB", "GB"][unit];
  }
  function note(message, error = false) {
    status.textContent = message;
    status.classList.toggle("is-error", error);
  }
  function run(callback) {
    return async () => {
      try { await callback(); }
      catch (error) { note(String(error?.message || error), true); }
    };
  }
  function clearPlan() {
    plan = undefined;
    activeTask = undefined;
    selected.clear();
    extraToggle.setAttribute("aria-pressed", "false");
    paint();
  }
  function renderPaths() {
    const config = currentGame();
    for (const [field, id] of [["root", "upgrade-game-root"], ["mods", "upgrade-mods-root"]]) {
      const control = get(id);
      control.textContent = config?.[field] || "未配置";
      control.title = config?.[field] || "";
    }
    if (!api.SettingsRead) {
      for (const root of options?.games || []) get("upgrade-" + root.game + "-root").value = root.root || "";
    }
  }
  async function readSettings(showReady) {
    const previous = currentGame()?.root;
    options = await api.UpgradeSettings();
    node.value = options.downloadNode;
    p2p.setAttribute("aria-pressed", String(Boolean(options.p2p)));
    p2p.title = options.torrentReady ? "通过 MonoTorrent 下载可用的 Torrent。失败时尝试直连。" : "找不到 MonoTorrent 运行组件。";
    renderPaths();
    controls();
    if (previous && previous !== currentGame()?.root) clearPlan();
    if (showReady && !plan && !busy) {
      note(currentGame()?.ready ? "点击「检查 Mod 更新」查看可更新内容。" : "请先在软件设置中配置 " + game.value.toUpperCase() + " 游戏目录。");
    }
  }
  function controls() {
    for (const id of ["upgrade-game", "upgrade-node", "upgrade-check", "upgrade-refresh", "upgrade-history-open", "upgrade-sources-open", "upgrade-only-changed", "upgrade-backup-extra"]) {
      get(id).disabled = busy;
    }
    node.disabled = busy || !options;
    p2p.disabled = busy || !options?.torrentReady;
    get("upgrade-select-safe").disabled = busy || !items().some(item => item.safe && item.action !== "extra");
    get("upgrade-clear-selection").disabled = busy || !selected.size;
    get("upgrade-apply").disabled = busy || !selected.size;
    for (const checkbox of taskRows.querySelectorAll("input")) checkbox.disabled = busy || checkbox.dataset.selectable === "false";
    for (const checkbox of fileRows.querySelectorAll("input")) checkbox.disabled = busy || checkbox.dataset.selectable === "false";
  }
  async function working(message, mode, callback) {
    if (busy) return;
    busy = true;
    controls();
    const cancel = get("upgrade-cancel");
    progress.hidden = false;
    progress.removeAttribute("value");
    cancel.hidden = false;
    cancel.disabled = false;
    pause.hidden = mode !== "apply";
    pause.textContent = "暂停";
    pause.setAttribute("aria-pressed", "false");
    note(message);
    let polling = false;
    const tick = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const state = await api.ModRepositoryProgress();
        if (cancel.disabled || isPressed(pause) || !busy) return;
        if (state.total > 0) {
          progress.max = state.total;
          progress.value = state.current;
        } else {
          progress.removeAttribute("value");
        }
        if (state.phase) note([state.phase, state.file].filter(Boolean).join(" · "));
      } catch { /* A task result also reports any error. */ }
      finally { polling = false; }
    }, 220);
    try { return await callback(); }
    finally {
      clearInterval(tick);
      busy = false;
      progress.hidden = cancel.hidden = pause.hidden = true;
      controls();
    }
  }
  function changeSelection(ids, checked) {
    for (const id of ids) {
      if (checked) selected.add(id);
      else selected.delete(id);
    }
    paint();
  }
  function cell(row, text) {
    row.insertCell().textContent = String(text ?? "");
  }
  function addCheckbox(row, label, checked, permitted, onChange) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = checked;
    box.dataset.selectable = String(permitted);
    box.setAttribute("aria-label", label);
    box.addEventListener("click", event => event.stopPropagation());
    box.addEventListener("change", () => onChange(box.checked));
    row.insertCell().append(box);
  }
  function paint() {
    const tasks = (plan?.tasks || []).filter(task => !isPressed(checkChanged) || task.items?.length);
    if (activeTask && !tasks.some(task => task.id === activeTask)) activeTask = undefined;
    const body = document.createDocumentFragment();
    for (const task of tasks) {
      const files = task.items || [];
      const eligible = files.filter(item => item.safe && item.action !== "extra");
      const row = document.createElement("tr");
      row.tabIndex = 0;
      row.title = [task.name, task.path, task.error].filter(Boolean).join("\n");
      row.setAttribute("aria-selected", String(task.id === activeTask));
      row.onclick = () => { activeTask = task.id; paint(); };
      row.onkeydown = event => {
        if (event.target === row && (event.key === " " || event.key === "Enter")) {
          event.preventDefault();
          activeTask = task.id;
          paint();
          taskRows.querySelector('[aria-selected="true"]')?.focus();
        }
      };
      addCheckbox(row, "选择 " + task.name, files.some(item => selected.has(item.id)), eligible.length > 0, checked => {
        activeTask = task.id;
        changeSelection(eligible.map(item => item.id), checked);
      });
      const count = action => files.filter(item => item.action === action).length;
      cell(row, task.name);
      cell(row, task.path || "游戏目录");
      cell(row, task.source);
      cell(row, count("new"));
      cell(row, count("update"));
      cell(row, count("extra"));
      cell(row, size(files.filter(item => item.action !== "extra" && selected.has(item.id)).reduce((sum, item) => sum + Math.max(0, item.remoteSize), 0)));
      cell(row, task.error ? "清单异常" : files.length ? "有可更新内容" : "无需更新");
      body.append(row);
    }
    taskRows.replaceChildren(body);
    const task = tasks.find(task => task.id === activeTask);
    const detail = document.createDocumentFragment();
    get("upgrade-file-hint").textContent = task ? task.error || task.name : "选择 Modpack 后查看文件差异。";
    for (const file of task?.items || []) {
      const row = document.createElement("tr");
      row.title = [file.target, file.reason].filter(Boolean).join("\n");
      row.oncontextmenu = event => {
        if (busy || !api.UpgradeRevealFile) return;
        event.preventDefault();
        void run(() => api.UpgradeRevealFile(plan.id, file.id))();
      };
      addCheckbox(row, "选择 " + file.path, selected.has(file.id), file.safe, checked => changeSelection([file.id], checked));
      for (const value of [file.path, size(file.localSize), file.action === "extra" ? "—" : size(file.remoteSize),
        stamp(file.localTime), stamp(file.remoteTime), actionLabels[file.action] || file.action, file.method || "—"]) cell(row, value);
      detail.append(row);
    }
    fileRows.replaceChildren(detail);
    controls();
  }
  function confirm(title, message) {
    const dialog = get("upgrade-confirm");
    get("upgrade-confirm-title").textContent = title;
    get("upgrade-confirm-text").textContent = message;
    dialog.returnValue = "cancel";
    return new Promise(resolve => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "apply"), {once:true});
      dialog.showModal();
    });
  }
  async function check(force, after = "") {
    if (!currentGame()?.ready) {
      note("请先在软件设置中配置游戏安装目录。", true);
      return;
    }
    clearPlan();
    retry.hidden = true;
    const next = await working("正在读取更新清单…", "check", () => api.UpgradeCheck(game.value, force));
    if (!next) return;
    plan = next;
    for (const item of items()) if (item.safe && item.selected) selected.add(item.id);
    const changed = (plan.tasks || []).filter(task => task.items?.length).length;
    const failed = (plan.tasks || []).filter(task => task.error).length;
    note([after, plan.source, changed ? "检查完成 · " + changed + " 个 Modpack 有文件变化。" : failed ? "部分 Modpack 的清单不可用。" : "没有发现需要更新的内容。",
      ...(plan.warnings || []).slice(0, 3)].filter(Boolean).join("\n"), failed > 0);
    paint();
  }
  function batchMessage(batch, prefix) {
    const state = labels[batch.status] || batch.status;
    const details = [...(batch.errors || []), ...(batch.warnings || [])].slice(0, 5);
    note([prefix + " · " + state, ...details].join("\n"), details.length > 0 || batch.status === "failed");
  }
  async function apply() {
    if (!plan || !selected.size) return;
    const chosen = items().filter(item => selected.has(item.id));
    const downloads = chosen.filter(item => item.action !== "extra");
    const extras = chosen.length - downloads.length;
    const bytes = downloads.reduce((total, item) => total + Math.max(0, item.remoteSize), 0);
    const details = ["将下载 " + downloads.length + " 个文件，共 " + size(bytes) + (downloads.some(item => item.remoteSize < 0) ? "（部分文件大小未知）" : "") + "。",
      extras ? "另有 " + extras + " 个未列入清单的文件将移入本批次备份。" : ""].filter(Boolean).join("\n");
    if (!(await confirm("确认升级", details))) return;
    const result = await working("正在准备升级…", "apply", () => api.UpgradeApply(plan.id, [...selected], Boolean(extras)));
    if (!result) return;
    clearPlan();
    retry.hidden = result.status === "completed";
    batchMessage(result, "升级结果");
    if (result.status === "completed") {
      const finalText = status.textContent;
      try { await check(false, finalText); }
      catch (error) { note(finalText + "\n复查失败 · " + String(error?.message || error), true); }
    }
  }
  function renderHistory() {
    historyList.replaceChildren(...batches.map(batch => new Option([
      batch.batch_id, batch.game.toUpperCase(), labels[batch.status] || batch.status, (batch.items || []).length + " 个文件"
    ].join("  |  "), batch.batch_id)));
    historyList.hidden = !batches.length;
    get("upgrade-history-list").hidden = Boolean(batches.length);
    get("upgrade-history-list").textContent = "暂无更新记录。";
    historyList.selectedIndex = -1;
    historySelection();
  }
  function historySelection() {
    const batch = batches.find(entry => entry.batch_id === historyList.value);
    const detail = get("upgrade-history-detail");
    get("upgrade-history-restore").disabled = !batch?.items?.length;
    get("upgrade-history-resume").disabled = !batch?.recoverable;
    get("upgrade-history-cleanup").disabled = !batch;
    if (batch) {
      const bytes = (batch.items || []).reduce((sum, item) => sum + (item.backup_path ? item.old_size : 0), 0);
      detail.textContent = ["批次 " + batch.batch_id, "备份 " + size(bytes), ...(batch.errors || []).slice(-3)].join("\n");
    } else detail.textContent = "批次详情";
  }
  async function manage(action) {
    const batch = batches.find(entry => entry.batch_id === historyList.value);
    if (!batch) return;
    const titles = {restore:"恢复此批次", resume:"继续提交", cleanup:"清理备份"};
    const message = action === "cleanup" ? "将永久删除批次 " + batch.batch_id + " 的升级备份和记录。"
      : "批次 " + batch.batch_id + " 将在游戏关闭时" + (action === "restore" ? "恢复备份。" : "继续提交已校验的文件。");
    history.close();
    if (!(await confirm(titles[action], message))) { history.showModal(); return; }
    const result = await working(titles[action] + "…", action, () => api.UpgradeManageBatch(game.value, batch.batch_id, action));
    if (!result) return;
    if (action === "cleanup") note("已清理批次 " + batch.batch_id + " 的备份。");
    else { clearPlan(); batchMessage(result, titles[action]); }
  }
  get("upgrade-check").onclick = run(() => check(false));
  get("upgrade-refresh").onclick = run(() => check(true));
  get("upgrade-apply").onclick = run(apply);
  retry.onclick = run(async () => {
    const pending = await api.UpgradeRetryPlan(game.value);
    clearPlan();
    plan = pending;
    for (const item of items()) if (item.safe && item.selected) selected.add(item.id);
    activeTask = plan.tasks?.[0]?.id;
    retry.hidden = true;
    paint();
    note("已选中失败或未提交的文件，可确认重试。");
    await apply();
  });
  get("upgrade-cancel").onclick = run(async () => {
    get("upgrade-cancel").disabled = true;
    note("正在取消…");
    if (api.UpgradeCancel) await api.UpgradeCancel();
    else await api.ModRepositoryCancel();
  });
  pause.onclick = run(async () => {
    const paused = !isPressed(pause);
    await api.UpgradePause(paused);
    pause.setAttribute("aria-pressed", String(paused));
    pause.textContent = paused ? "继续" : "暂停";
    if (paused) note("下载已暂停。");
  });
  checkChanged.addEventListener("click", paint);
  extraToggle.addEventListener("click", () => changeSelection(items().filter(item => item.safe && item.action === "extra").map(item => item.id), isPressed(extraToggle)));
  get("upgrade-select-safe").onclick = () => changeSelection(items().filter(item => item.safe && item.action !== "extra").map(item => item.id), true);
  get("upgrade-clear-selection").onclick = () => {
    extraToggle.setAttribute("aria-pressed", "false");
    selected.clear();
    paint();
  };
  game.addEventListener("change", () => {
    clearPlan();
    retry.hidden = true;
    renderPaths();
    note(currentGame()?.ready ? "点击「检查 Mod 更新」查看可更新内容。" : "请先在软件设置中配置游戏安装目录。");
  });
  node.addEventListener("change", run(async () => {
    const value = node.value;
    try {
      await api.UpgradeSaveOptions(value, options?.sources || []);
      options.downloadNode = value;
      clearPlan();
      note("下载节点已保存。");
    } catch (error) {
      node.value = options?.downloadNode || "auto";
      throw error;
    }
  }));
  p2p.onclick = run(async () => {
    const enabled = !isPressed(p2p);
    await api.UpgradeSetP2P(enabled);
    options.p2p = enabled;
    p2p.setAttribute("aria-pressed", String(enabled));
    clearPlan();
    note(enabled ? "已启用 P2P（MonoTorrent）。" : "已关闭 P2P 与后台做种。");
  });
  get("upgrade-history-open").onclick = run(async () => {
    batches = (await api.UpgradeHistory(game.value)) || [];
    renderHistory();
    history.showModal();
  });
  historyList.onchange = historySelection;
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
    clearPlan();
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
  controls();
})();
