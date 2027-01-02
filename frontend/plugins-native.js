(() => {
  const api = window.onionDesktopApp;
  if (!api?.PluginScan) return;
  const get = id => document.getElementById(id);
  const page = get("plugins-page");
  const game = get("plugin-game");
  const status = get("plugin-workspace-status");
  const dialog = get("plugin-confirm");
  const progressDialog = get("plugin-working");
  const installDialog = get("plugin-install-preview");
  const reportDialog = get("plugin-report");
  const localRows = get("plugin-local-rows");
  const cloudRows = get("plugin-cloud-rows");
  const requirementRows = get("plugin-requirement-rows");
  const queue = window.onionPluginUI;
  const collator = new Intl.Collator("zh-CN", {numeric:true,sensitivity:"base"});
  const kinds = {plugin:"有效插件",patcher:"补丁器",managed_unknown:"其他托管程序集",native:"原生 DLL",error:"解析失败"};
  const compatibility = {compatible:"兼容",risk:"存在风险",incompatible:"不兼容",unknown:"无法确认"};
  const loaded = {loaded:"已加载",failed:"加载失败",not_seen:"日志中未确认",unavailable:"无可用日志",disabled:"当前已禁用",outdated:"日志早于插件版本",process_filtered:"进程过滤"};
  const installStatus = {new:"新文件",unsupported:"不支持写入",path_conflict:"同路径冲突",same_hash:"内容相同，跳过",upgrade:"升级",downgrade:"降级",same_version:"同版本冲突",guid_conflict:"同 GUID 冲突",missing_dependency:"缺少硬依赖",parse_error:"解析失败",preserved:"保留已有文档"};
  const cloudActions = {install:"安装",upgrade:"升级",downgrade:"降级",reinstall:"重新安装",switch:"切换版本"};
  const cloudChannels = {stable:"稳定版",beta:"测试版",legacy:"旧版"};
  const releaseStatuses = {active:"可用",deprecated:"已弃用",withdrawn:"已撤回",security_blocked:"安全封禁",hidden:"隐藏"};
  let inventory, catalog, pickedLocal, pickedCloud, pickedRequirement, plan, draft;
  let cloudChoices = {}, cloudSequence = 0;
  let cloudQueryGuid;
  let cloudLoading = false;
  let cloudChoicesReady = false;
  let environment;
  let requirements = [];
  let requirementWarnings = [];
  let checkedRequirements = false;
  let selected = new Set();
  let localAnchor;
  let localMode = "all";
  let visibleLocal = [];
  let uploadEnabled = false;
  let uploadChecked = false;
  let busy = false;
  let generation = 0;
  let runningToggle = false;
  const pendingToggles = new Map();

  const report = (text, target = status) => { target.textContent = text; };
  const failure = error => String(error?.message || error);
  const on = (id, fn, target = status) => get(id).addEventListener("click", () => {
    void Promise.resolve().then(fn).catch(error => report(failure(error), target));
  });
  const packages = () => catalog?.packages || [];
  const records = () => inventory?.records || [];
  const bytes = n => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : (n / 1024).toFixed(1) + " KB";
  const cell = (row, value) => { const td = row.insertCell(); td.textContent = value ?? ""; return td; };
  const fileName = path => path.split(/[\\/]/).pop();
  const node = (tag, text = "", className = "") => {
    const el = document.createElement(tag);
    el.className = className;
    el.textContent = text;
    return el;
  };
  const literal = (tag, text, className) => {
    const el = node(tag, text, className);
    el.dataset.onionLiteral = "";
    return el;
  };
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "plugin-icon");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#plugin-icon-" + name);
    svg.append(use);
    return svg;
  }
  function marker(label, tone = "", glyph = "") {
    const badge = node("span", label, "plugin-state");
    badge.dataset.tone = tone;
    if (glyph) badge.prepend(icon(glyph));
    return badge;
  }
  function objectTitle(name, subtitle, glyph) {
    const header = node("div", "", "plugin-object");
    const picture = node("span", "", "plugin-object-icon");
    picture.append(icon(glyph));
    const text = node("div");
    text.append(literal("h4", name), literal("p", subtitle, "plugin-note"));
    header.append(picture, text);
    return [header, text];
  }
  function rowTitle(name, id, glyph, version, protection) {
    const title = node("div", "", "plugin-row-object");
    const text = node("span");
    const meta = literal("span", id, "plugin-row-id plugin-mono");
    if (version) meta.prepend(node("span", version + " · ", "plugin-inline-version"));
    const label = literal("strong", name, "plugin-row-name");
    if (protection && protection.level !== "normal") {
      const line = node("span", "", "plugin-tier-line");
      const badge = marker("", protection.unlocked ? "warning" : protection.level === "core" ? "info" : "");
      window.onionI18n.bind(badge, "plugins.guard." + (protection.unlocked ? "unlocked" : protection.level));
      line.append(label, badge);
      text.append(line);
    } else text.append(label);
    text.append(meta);
    title.append(icon(glyph), text);
    return title;
  }
  function facts(entries) {
    const list = node("dl", "", "plugin-facts");
    for (const [label, value, code] of entries) {
      if (!value) continue;
      const row = node("div");
      row.append(node("dt", label), literal("dd", value, code ? "plugin-mono" : ""));
      list.append(row);
    }
    return list;
  }
  function section(title, glyph, ...content) {
    const group = node("section", "", "plugin-detail-section");
    const heading = node("h4", title, "plugin-section-title");
    heading.prepend(icon(glyph));
    group.append(heading, ...content);
    return group;
  }
  function emptyState(title, note, glyph) {
    const empty = node("div", "", "plugin-empty");
    empty.append(icon(glyph), node("strong", title), node("p", note, "plugin-note"));
    return empty;
  }
  function detail(id, text) {
    const pre = document.createElement("pre");
    pre.className = "plugin-native-detail";
    pre.textContent = text;
    get(id).replaceChildren(pre);
  }
  function showReport(title, message, copy = "") {
    get("plugin-report-title").textContent = title;
    detail("plugin-report-detail", message);
    get("plugin-report-copy").hidden = !copy;
    get("plugin-report-copy").onclick = () => window.runtime?.ClipboardSetText?.(copy);
    reportDialog.showModal();
  }
  function interactiveRow(active, click) {
    const row = document.createElement("tr");
    row.tabIndex = 0;
    row.setAttribute("aria-selected", String(active));
    row.onclick = click;
    row.onkeydown = event => {
      if (event.target === row && (event.key === "Enter" || event.key === " ")) {event.preventDefault(); click(event);}
    };
    return row;
  }
  function confirm(title, text, configs = false) {
    get("plugin-confirm-title").textContent = title;
    get("plugin-confirm-note").textContent = text;
    get("plugin-config-backup-row").hidden = !configs;
    get("plugin-config-backup").checked = false;
    dialog.returnValue = "cancel";
    return new Promise(resolve => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "apply" ?
        {configs:configs && get("plugin-config-backup").checked} : null), {once:true});
      dialog.showModal();
    });
  }
  async function working(title, work) {
    if (busy || runningToggle) throw new Error("请等待当前插件任务结束。");
    busy = true;
    game.disabled = true;
    get("plugin-working-title").textContent = title;
    report("", get("plugin-working-status"));
    const progress = get("plugin-working-progress");
    progress.removeAttribute("value");
    get("plugin-working-cancel").disabled = false;
    progressDialog.showModal();
    let polling = false, active = true;
    const timer = setInterval(async () => {
      if (polling || !api.ModRepositoryProgress) return;
      polling = true;
      try {
        const data = await api.ModRepositoryProgress();
        if (!active || !data?.phase) return;
        report([data.phase,data.file].filter(Boolean).join(" · "), get("plugin-working-status"));
        if (data.total > 0) {progress.max = data.total; progress.value = data.current;}
        else progress.removeAttribute("value");
      } catch {} finally {polling = false;}
    }, 210);
    try {return await work();}
    finally {active = false;clearInterval(timer);progressDialog.close();game.disabled = false;busy = false;}
  }
  on("plugin-working-cancel", async () => {
    get("plugin-working-cancel").disabled = true;
    report("正在取消…", get("plugin-working-status"));
    await api.ModRepositoryCancel();
  });
  progressDialog.addEventListener("cancel", event => {event.preventDefault();get("plugin-working-cancel").click();});

  function inventoryStatus() {
    report(inventory?.bepinex || "BepInEx", get("plugin-path"));
    get("plugin-path").title = inventory?.bepinex || "";
    if (!inventory?.ready) report(inventory?.problem || "请先配置游戏目录。");
    else if (!inventory.scanned) report("插件目录未扫描。");
    else report("已扫描 " + records().length + " 个 DLL，其中 " + records().filter(problem).length + " 个存在问题。");
  }
  function problem(p) {return p.enabled && p.kind !== "native" &&
    (p.compatibility==="risk" || p.compatibility==="incompatible" || p.load==="failed");}
  function installPaths() {
    const ids = new Set();
    for (const p of records()) {
      for (const guid of [p.guid,...(p.extDataGuids || []),...(p.declarations || []).map(d=>d.guid)]) if (guid) ids.add(guid.toLowerCase());
    }
    return ids;
  }
  async function readInventory(show = true) {
    const seq = ++generation;
    const current = await api.PluginInventory(game.value);
    if (seq !== generation) return;
    inventory = current;
    selected.clear();localAnchor = undefined;
    if (show) inventoryStatus();
    paintLocal();paintRequirements();refreshCloudChoices();
  }
  const logicalPlugin = p => p.relativePath.toLowerCase().replace(/\.dll\.disabled$|\.dl_$/, ".dll");
  function useResult(result, label, retainSelection = false) {
    const oldRecords = records();
    const selection = retainSelection ? new Set(oldRecords.filter(p=>selected.has(p.id)).map(logicalPlugin)) : new Set();
    const oldPicked = oldRecords.find(p=>p.id===pickedLocal);
    generation++;
    inventory = result.inventory;
    selected = new Set(records().filter(p=>selection.has(logicalPlugin(p))).map(p=>p.id));
    if (oldPicked && !records().some(p=>p.id===pickedLocal)) {
      pickedLocal = records().find(p=>logicalPlugin(p)===logicalPlugin(oldPicked))?.id;
    }
    localAnchor = undefined;
    paintLocal();paintRequirements();refreshCloudChoices();
    const batch = result.batch;
    const state = {completed:"已完成",restored:"已恢复",rolled_back:"已回滚",partial:"部分完成"}[batch.status] || batch.status;
    report([label + " · " + state,...(batch.errors || []).slice(0,4)].join("\n"));
  }

  const localKind = p => p.kind === "managed_unknown" && p.usedBy?.length ? "插件依赖库" : kinds[p.kind] || p.kind;
  const hasLogErrors = p => p.logs?.some(log => log.runtime?.length || log.reports?.length);
  const guardText = (key, args) => window.onionI18n.t(`plugins.guard.${key}`, args);
  const guarded = p => ["core","important"].includes(p.protection?.level) && !p.protection.redundant;
  const locked = p => guarded(p) && !p.protection.unlocked;
  const filters = {all:()=>true, enabled:p=>p.enabled, disabled:p=>!p.enabled, problem, runtime:hasLogErrors, guarded};
  const sortValue = {
    enabled: p => Number(p.enabled),
    name: p => p.name,
    kind: localKind,
    version: p => p.version,
    status: p => localStatus(p)[0],
  };
  function localStatus(p) {
    if (!p.enabled) return ["已禁用"];
    if (p.kind === "native") return ["原生 DLL", "info"];
    if (p.load === "failed") return ["加载失败", "danger", "warn"];
    if (p.error) return ["解析失败", "danger", "warn"];
    if (p.missing?.length) return ["缺少依赖", "warning", "warn"];
    if (p.processMismatch) return ["进程不匹配", "warning", "warn"];
    if (p.duplicates?.length) return ["重复 GUID", "warning", "warn"];
    if (problem(p)) return [compatibility[p.compatibility] || "有问题", "warning", "warn"];
    if (p.logs?.some(log => log.runtime?.length)) return ["运行异常", "warning", "warn"];
    if (hasLogErrors(p)) return ["错误日志", "info"];
    if (p.load === "loaded") return ["已加载", "good", "check"];
    return p.compatibility === "compatible" ? ["兼容", "good", "check"] : ["待确认"];
  }

  function paintLocal() {
    const all = records();
    const query = get("plugin-local-search").value.trim().toLowerCase();
    const kind = get("plugin-local-filter").value;
    visibleLocal = all.filter(p => (kind === "all" || kind === p.kind) && filters[localMode](p) &&
      [p.name,p.guid,p.fileName,p.relativePath,p.path,...(p.declarations || []).map(d=>d.guid)].some(value => (value || "").toLowerCase().includes(query)));
    const sorted = get("plugin-local-table").querySelector("th[aria-sort]");
    if (sorted) {
      const value = sortValue[sorted.querySelector("button").dataset.sort];
      const order = sorted.getAttribute("aria-sort") === "ascending" ? 1 : -1;
      visibleLocal.sort((a,b) => collator.compare(value(a) ?? "", value(b) ?? "") * order);
    }
    if (!visibleLocal.some(p=>p.id===pickedLocal)) pickedLocal = (visibleLocal.find(problem) || visibleLocal[0])?.id;
    if (inventory?.scanned) window.onionI18n.bind(get("plugin-local-total"),"plugins.total",{count:all.length},"共 {count} 项");
    else get("plugin-local-total").textContent = "";
    for (const button of get("plugin-local-filters").querySelectorAll("[data-filter]")) {
      const key = button.dataset.filter;
      button.setAttribute("aria-pressed", String(key === localMode));
      button.querySelector(".plugin-filter-count").textContent = all.filter(filters[key]).length;
    }

    const focus = document.activeElement;
    const oldRow = localRows.contains(focus) ? focus.closest("tr") : null;
    const rows = document.createDocumentFragment();
    let restoreFocus;
    visibleLocal.forEach((p, index) => {
      const row = interactiveRow(pickedLocal===p.id, event => {
        pickedLocal = p.id;
        if (event.shiftKey || event.ctrlKey || event.metaKey) {
          batchSelect(p, !selected.has(p.id), index, event.shiftKey);
        } else localAnchor = p.id;
        for (const item of localRows.rows) item.setAttribute("aria-selected", String(item===row));
        paintLocalDetail();
      });
      row.dataset.pluginId = p.id;
      row.title = p.path;
      const pick = cell(row, "").appendChild(document.createElement("input"));
      pick.type = "checkbox";
      pick.checked = selected.has(p.id);
      pick.setAttribute("aria-label", "批量选择 " + p.name);
      pick.onclick = event => {
        event.stopPropagation();
        batchSelect(p, pick.checked, index, event.shiftKey);
      };
      const wrap = node("span", "", "plugin-toggle");
      cell(row, "").append(wrap);
      const box = wrap.appendChild(document.createElement("input"));
      box.type = "checkbox";
      box.className = "plugin-switch";
      const pending = pendingToggles.get(logicalPlugin(p));
      box.checked = pending?.enabled ?? p.enabled;
      const secured = locked(p) && p.enabled;
      box.disabled = Boolean(pending) || secured;
      if (secured) {
        wrap.classList.add("is-locked");
        wrap.title = guardText("lockedHint");
        wrap.append(icon("lock"));
      }
      box.setAttribute("role","switch");
      box.setAttribute("aria-label","启用状态 " + p.name);
      box.onclick = event => {
        event.stopPropagation();
        void toggle(p, box).catch(e => report(failure(e)));
      };
      cell(row, "").append(rowTitle(p.name, p.guid || p.fileName, p.kind === "patcher" ? "file" : "puzzle", p.version,p.protection));
      cell(row, localKind(p)).className = "plugin-type-column";
      const version = cell(row, p.version || "—");
      version.className = "plugin-version-column plugin-mono";
      version.dataset.onionLiteral = "";
      const statusCell = cell(row, "");
      statusCell.append(marker(...localStatus(p)));
      statusCell.title = p.kind === "native" ? kinds.native : [compatibility[p.compatibility], loaded[p.load]].filter(Boolean).join(" · ");
      if (oldRow?.dataset.pluginId === p.id) restoreFocus = focus === oldRow ? row : focus.classList.contains("plugin-switch") ? box : pick;
      rows.append(row);
    });
    localRows.replaceChildren(rows);
    restoreFocus?.focus({preventScroll:true});
    const empty = !visibleLocal.length;
    get("plugin-local-empty").hidden = !empty;
    if (empty) {
      const filtered = (query || kind !== "all" || localMode !== "all") && all.length;
      get("plugin-local-empty-title").textContent = filtered ? "没有符合条件的插件" :
        inventory?.scanned ? "没有扫描到 DLL" : "等待扫描插件";
      get("plugin-local-empty-note").textContent = filtered ? "调整关键词、类型或启用状态。" : inventory?.scanned ?
        "确认当前游戏的 BepInEx 目录后重新扫描。" : inventory?.problem || "扫描后可查看版本、依赖和最近一次加载状态。";
      get("plugin-local-reset").hidden = !filtered;
    }
    paintLocalSelection();
    paintLocalDetail();
  }

  function batchSelect(record, checked, index, range) {
    const anchor = range ? visibleLocal.findIndex(p=>p.id===localAnchor) : -1;
    const group = anchor < 0 ? [record] : visibleLocal.slice(Math.min(anchor,index), Math.max(anchor,index)+1);
    for (const p of group) {
      if (checked) selected.add(p.id);
      else selected.delete(p.id);
    }
    localAnchor = record.id;
    paintLocalSelection();
  }

  function paintLocalSelection() {
    const visibleSelected = visibleLocal.filter(p=>selected.has(p.id)).length;
    const all = get("plugin-local-select-all");
    all.disabled = !visibleLocal.length;
    all.checked = visibleSelected > 0 && visibleSelected === visibleLocal.length;
    all.indeterminate = visibleSelected > 0 && !all.checked;
    for (const row of localRows.rows) row.cells[0].firstElementChild.checked = selected.has(row.dataset.pluginId);
    const chosen = records().filter(p=>selected.has(p.id));
    const hidden = chosen.length - visibleSelected;
    report("显示 "+visibleLocal.length+" / "+records().length+" 项" +
      (chosen.length ? " · 已选 "+chosen.length+" 项" : "") + (hidden ? "（"+hidden+" 项在当前筛选外）" : ""), get("plugin-local-count"));
    get("plugin-local-bulk").hidden = !chosen.length;
    get("plugin-enable").disabled = !chosen.some(p=>!p.enabled);
    get("plugin-disable").disabled = !chosen.some(p=>p.enabled && !locked(p));
    get("plugin-archive").disabled = !chosen.some(p=>!locked(p));
    const skip = chosen.filter(locked).length;
    if (skip) get("plugin-local-count").append(" · " + guardText("skipCount", {count:skip}));
  }

  function cloudLookup(guid) {
    const button = node("button", "在云端查找依赖", "plugin-button plugin-quiet plugin-compact");
    button.type = "button";
    button.prepend(icon("cloud"));
    button.title = guid;
    button.onclick = () => {
      cloudQueryGuid = guid.toLowerCase();
      pickedCloud = undefined;
      get("plugin-cloud-search").value = guid;
      queue.openCloud();
      paintCloud();
      get("plugin-cloud-search").focus();
    };
    return button;
  }

  function loadDetails(p) {
    const group = section("加载状态", "scan");
    if (p.kind === "native") {
      group.append(node("p", "原生 DLL 不含托管插件声明，无法据此判断加载状态。", "plugin-note"));
      return group;
    }
    if (!p.logs?.length) {
      group.append(node("p", loaded[p.load] || p.load, "plugin-note"));
      if (p.loadMessage) group.append(literal("p", p.loadMessage, "plugin-note"));
      if (p.logPath) group.append(literal("code", p.logPath, "plugin-mono plugin-note"));
      return group;
    }
    for (const log of p.logs) {
      const block = node("div", "", "plugin-log-entry");
      const heading = node("div", "", "plugin-row");
      const context = log.process === "charastudio" ? "工作室" : log.process ? "主游戏" : "未识别进程";
      heading.append(node("strong", context), marker(loaded[log.load] || log.load,
        log.load === "failed" ? "danger" : log.load === "loaded" ? "good" : ""));
      block.append(heading, literal("code", log.path, "plugin-mono plugin-note"));
      if (log.message) block.append(literal("p", log.message, "plugin-note"));
      for (const [label, samples] of [["运行异常",log.runtime], ["插件报告的错误",log.reports]]) {
        if (!samples?.length) continue;
        const detail = node("details");
        detail.append(node("summary", label));
        for (const sample of samples) detail.append(literal("p", sample, "plugin-note"));
        block.append(detail);
      }
      group.append(block);
    }
    return group;
  }
  function protectionDetails(p) {
    const info = p.protection;
    const group = node("section","","plugin-protection");
    group.dataset.level = info.unlocked ? "unlocked" : info.level;
    const heading = node("div","","plugin-row");
    const name = node("strong");
    window.onionI18n.bind(name, "plugins.guard." + info.level);
    heading.append(icon("shield"), name);
    if (guarded(p)) {
      const button = node("button","","plugin-button plugin-compact");
      button.id = "plugin-protection-toggle";
      button.type = "button";
      window.onionI18n.bind(button, "plugins.guard." + (info.unlocked ? "relock" : "unlock"));
      button.onclick = () => setProtection(p).catch(e=>report(failure(e)));
      heading.append(button);
    }
    const counts = node("p","","plugin-impact");
    window.onionI18n.bind(counts,"plugins.guard.counts",info);
    group.append(heading,counts);
    if (guarded(p) || info.redundant) {
      const note = node("p","","plugin-note");
      window.onionI18n.bind(note,"plugins.guard." + (info.redundant ? "redundant" : info.unlocked ? "session" :
        info.level === "core" ? "coreReason" : "importantReason"));
      group.append(note);
    }
    return group;
  }
  async function setProtection(p) {
    if (busy || runningToggle || !guarded(p)) return;
    const unlock = !p.protection.unlocked;
    if (unlock && !(await confirm(guardText("unlock"), [p.relativePath,
      guardText("counts",p.protection),guardText("warning")].join("\n\n")))) return;
    if (p !== currentRecord() || runningToggle || busy) return;
    const updated = await working(guardText(unlock ? "unlock" : "relock"),
      ()=>api.PluginSetUnlocked(game.value,p.id,unlock));
    generation++;
    inventory = updated;
    paintLocal();
    window.onionI18n.bind(status, unlock ? "plugins.guard.session" : "plugins.guard.relocked");
  }
  function paintLocalDetail() {
    const p = currentRecord();
    const panel = get("plugin-local-detail");
    get("plugin-local-actions").hidden = !p;
    if (!p) {
      panel.replaceChildren(emptyState("选择一个插件","查看依赖、版本、日志和文件信息。","panel"));
      return;
    }
    const sameRecord = panel.dataset.pluginId === p.id;
    const detailsOpen = sameRecord && panel.querySelector("details.plugin-detail-section")?.open;
    panel.dataset.pluginId = p.id;
    const [header, title] = objectTitle(p.name, p.fileName, p.kind === "patcher" ? "file" : "puzzle");
    const state = node("div", "", "plugin-row");
    const kind = node("span", "", "plugin-note");
    window.onionI18n.present(kind, () => window.onionI18n.status((p.enabled ? "已启用" : "已禁用") + " · " + localKind(p)));
    state.append(marker(...localStatus(p)), kind);
    title.append(state);

    const missing = new Set((p.missing || []).map(guid=>guid.toLowerCase()));
    const deps = node("ul", "", "plugin-list plugin-dependencies");
    const seen = new Set();
    for (const decl of p.declarations || []) {
      for (const dep of decl.dependencies || []) {
        const key = [dep.guid.toLowerCase(),dep.kind,dep.minimumVersion].join("|");
        if (seen.has(key)) continue;
        seen.add(key);
        const li = node("li");
        li.append(literal("span", dep.guid + (dep.minimumVersion ? " ≥ "+dep.minimumVersion : ""), "plugin-mono"),
          missing.has(dep.guid.toLowerCase()) ? marker("缺失", "danger", "warn") : marker(dep.kind === "soft" ? "可选" : "必需"));
        deps.append(li);
      }
    }
    const missingLabels = new Set((p.missing || []).map(guid=>"缺少硬依赖："+guid));
    const issues = node("ul", "", "plugin-issues");
    issues.replaceChildren(...(p.issues || []).filter(issue=>!missingLabels.has(issue)).map(issue=>node("li",issue)));
    const dependency = section("依赖检查","link", deps.children.length ? deps : node("p","没有声明插件依赖。","plugin-note"));
    if (issues.children.length) dependency.firstElementChild.after(issues);
    for (const notice of p.notices || []) dependency.append(node("p",notice,"plugin-note"));
    if (p.missing?.length) dependency.append(cloudLookup(p.missing[0]));
    const impact = facts([
      ["硬依赖",p.hardUsedBy?.join("、")],["软依赖",p.softUsedBy?.join("、")],
      ["使用此文件",p.usedBy?.filter(name=>!p.hardUsedBy?.includes(name) && !p.softUsedBy?.includes(name)).join("、")],
    ]);
    if (impact.children.length) dependency.append(impact);

    const files = node("details", "", "plugin-detail-section");
    files.open = Boolean(detailsOpen);
    files.append(node("summary","文件信息"), facts([
      ["完整路径",p.path,true],["相对路径",p.relativePath,true],["SHA256",p.sha256,true],
      ["程序集",p.assemblyName],["文件版本",p.fileVersion,true],["配置",p.configs?.join("\n"),true],
      ["扩展 GUID",p.extDataGuids?.join("\n"),true],["程序集引用",p.assemblyReferences?.join("\n")],
      ["插件声明",(p.declarations || []).map(d=>[d.name,d.guid,d.version,d.processes?.join("、"),d.website].filter(Boolean).join(" · ")).join("\n")],
    ]));
    const load = loadDetails(p);
    const meta = facts([["版本",p.version || "—",true],["GUID",p.guid || "—",true],["作者",p.author]]);
    panel.replaceChildren(header);
    if (p.protection && p.declarations?.length) panel.append(protectionDetails(p));
    panel.append(meta);
    if (p.description) panel.append(literal("p",p.description,"plugin-note"));
    if (p.kind !== "native" && p.error && !p.issues?.length) panel.append(literal("p",p.error,"plugin-note"));
    if (hasLogErrors(p) || p.load === "failed") panel.append(load, dependency, files);
    else panel.append(dependency, load, files);
    if (!sameRecord) panel.scrollTop = 0;
    get("plugin-open-config").disabled = !p.configs?.length;
    get("plugin-reveal-file").disabled = false;
    get("plugin-open-website").disabled = !p.declarations?.some(decl=>decl.website);
    get("plugin-copy-guid").disabled = !p.guid;
    get("plugin-archive-current").disabled = locked(p);
  }
  function browseLink(raw) {
    if (!raw) return;
    const link = new URL(raw);
    if (!["https:","http:"].includes(link.protocol) || link.username || link.password) throw new Error("外部地址无效。");
    window.runtime?.BrowserOpenURL?.(link.href);
  }
  const currentRecord = () => records().find(p=>p.id===pickedLocal);
  async function toggle(p, box) {
    if (busy || (p.enabled && locked(p)) || pendingToggles.has(logicalPlugin(p))) {box.checked = p.enabled;return;}
    const enabled = !p.enabled;
    const depends = !enabled && Boolean(p.usedBy?.length || p.protection?.unlocked);
    if (depends) {
      box.checked = p.enabled;
      if (!(await confirm("禁用插件", [p.relativePath,p.protection && guardText("counts",p.protection),
        p.usedBy?.length && "使用该文件的插件："+p.usedBy.join("、")].filter(Boolean).join("\n")))) return;
    }
    box.checked = enabled;
    box.disabled = true;
    pendingToggles.set(logicalPlugin(p), {enabled, depends});
    if (runningToggle) return;
    runningToggle = true;
    game.disabled = true;
    try {
      for (const [key, choice] of pendingToggles) {
        const record = records().find(item=>logicalPlugin(item)===key);
        const label = choice.enabled ? "启用插件" : "禁用插件";
        report(label+" · "+(record?.name || p.name));
        try {
          const result = record && record.enabled !== choice.enabled && await api.PluginChange(game.value,choice.enabled?"enable":"disable",[record.id],false,choice.depends);
          pendingToggles.delete(key);
          if (result) useResult(result,label,true);
          else paintLocal();
        } catch (error) {
          pendingToggles.delete(key);
          paintLocal();
          report(failure(error));
        }
      }
    } finally {runningToggle=false;game.disabled=false;}
    if (!get("plugin-cloud").hidden && !catalog) await loadCloud(false);
  }
  async function change(action, chosen = records().filter(p=>selected.has(p.id))) {
    if (action !== "archive") chosen = chosen.filter(p=>p.enabled !== (action === "enable"));
    if (!chosen.length) return;
    const title = {enable:"启用插件",disable:"禁用插件",archive:"归档移除"}[action];
    const skipped = action === "enable" ? [] : chosen.filter(locked);
    const eligible = chosen.filter(p=>!skipped.includes(p));
    if (!eligible.length) return;
    const dependents = action === "enable" ? [] : [...new Set(eligible.flatMap(p=>p.usedBy || []))];
    let options = {configs:false};
    if (action === "archive" || dependents.length || skipped.length || action==="disable" && eligible.some(p=>p.protection?.unlocked)) {
      options = await confirm(title, ["所选 DLL 数量 "+eligible.length,
        skipped.length && guardText("skipCount",{count:skipped.length})+"\n"+skipped.map(p=>p.relativePath).join("\n"),
        action === "archive" && "文件将移入游戏目录的插件备份区。",
        dependents.length && "使用该文件的插件："+dependents.join("、")].filter(Boolean).join("\n"), action === "archive");
      if (!options) return;
    }
    const result = await working(title, ()=>api.PluginChange(game.value,action,chosen.map(p=>p.id),options.configs,Boolean(dependents.length)));
    useResult(result,title);
    if (result.skipped?.length) showReport(guardText("skipped",{count:result.skipped.length}),result.skipped.join("\n"));
  }

  function showPlan(next) {
    plan = next;
    const action = cloudActions[next.action] || "切换版本";
    const blocked = Boolean(next.blockers?.length);
    const apply = get("plugin-install-apply");
    get("plugin-install-source").textContent = next.cloud ? next.game.toUpperCase()+" · "+action+" · "+next.targetVersion : next.game.toUpperCase()+" · "+next.source;
    get("plugin-install-hint").textContent = [blocked && "无法安装，必须先解决",...(next.blockers || []),...(next.warnings || [])].filter(Boolean).join("\n");
    apply.textContent = next.cloud ? "确认"+action : "执行安装";
    const updateApply = () => {apply.disabled = blocked || !next.cloud && !installDialog.querySelector("tbody input:checked");};
    const rows = document.createDocumentFragment();
    for (const item of next.items) {
      const row = document.createElement("tr");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = item.id;
      checkbox.checked = item.selected;
      checkbox.disabled = next.cloud || !item.supported;
      checkbox.setAttribute("aria-label","安装 "+item.relative);
      checkbox.onchange = updateApply;
      cell(row,"").append(checkbox);
      for (const value of [item.relative,installStatus[item.status] || item.status,item.guid || "—",item.version || "—",item.target || "—"]) cell(row,value);
      row.title = item.message || item.target;
      rows.append(row);
    }
    get("plugin-install-rows").replaceChildren(rows);
    updateApply();
    installDialog.returnValue = "cancel";
    installDialog.showModal();
  }
  async function prepare(path) {
    if (!path) return;
    if (!inventory?.scanned) throw new Error("请先扫描本地插件。");
    showPlan(await working("准备插件安装预览",()=>api.PluginPrepareInstall(game.value,path)));
  }
  installDialog.addEventListener("close", () => {
    if (plan && installDialog.returnValue !== "apply") {
      void api.PluginDiscardInstall(plan.id);
      plan = undefined;
    }
  });
  on("plugin-install-apply", async () => {
    if (!plan || plan.blockers?.length) return;
    const ids = Array.from(installDialog.querySelectorAll("tbody input:checked"), box => box.value);
    const risk = plan.items.filter(row=>ids.includes(row.id) && row.status !== "new");
    if (plan.cloud) {
      const message = ["目标版本 "+plan.targetVersion,...(plan.warnings || []),"继续会先备份被替换的文件和安装记录。"].join("\n");
      if (!(await confirm("确认插件版本切换", message))) return;
    } else if (risk.length && !(await confirm("确认插件安装", risk.map(row=>row.relative+" · "+(installStatus[row.status] || row.status)).slice(0,8).join("\n")))) return;
    const id = plan.id;
    const confirmed = Boolean(plan.cloud || risk.length);
    plan = undefined;
    installDialog.close("apply");
    try {useResult(await working("正在安装插件",()=>api.PluginApplyInstall(id,ids,confirmed)),"安装插件");}
    catch (error) {await api.PluginDiscardInstall(id); throw error;}
  });

  const cloudTarget = get("plugin-cloud-version");
  const chosenTargets = new Map();
  const downloadable = release => release?.status==="active" || release?.status==="deprecated";
  const stable = item => item.release.channel==="stable" && downloadable(item.release);
  const cloudText = raw => String(raw || "").replace(/[(（]?(?:朋友提供(?:版本)?|friend[- ]provided (?:build|version))[)）]?/gi,"").trim().replace(/\s+/g," ").replace(/^[\s·,，;-]+|[\s·,，;-]+$/g,"");
  const cloudNotes = raw => raw && !/重建为经过完整性审核|从官方 GitHub Release|完整性审核的组件包|审核包/.test(raw) ? raw : "插件作者未提供更新说明。";
  function cloudSize(size) {
    for (const unit of ["B","KiB","MiB","GiB"]) {
      if (size < 1024 || unit==="GiB") return (unit==="B" ? size : size.toFixed(1))+" "+unit;
      size /= 1024;
    }
  }
  function cloudEntries(pkg) {
    const byID = new Map((pkg.releases || []).map(release=>[release.release_id,release]));
    return (cloudChoices[pkg.package_id]?.versions || [])
      .map(choice=>({...choice,release:byID.get(choice.id)}))
      .filter(item=>item.release && (item.release.channel!=="beta" || item.installed || get("plugin-cloud-beta").checked));
  }
  function cloudBadge(release, action) {
    if (release.status !== "active") return marker(releaseStatuses[release.status] || release.status, downloadable(release) ? "warning" : "danger");
    if (!inventory?.scanned) return marker("待扫描");
    if (action === "reinstall") return marker("当前版本", "good", "check");
    if (action === "upgrade") return marker("可升级", "info");
    return marker(action === "install" ? "未安装" : "可切换", action === "install" ? "" : "info");
  }

  function paintCloud() {
    const query = get("plugin-cloud-search").value.toLowerCase().trim();
    const matches = [];
    for (const pkg of packages().slice().sort((a,b)=>collator.compare(a.name,b.name))) {
      const searchFields = [pkg.package_id,pkg.primary_guid,pkg.name,pkg.author,pkg.description,pkg.website,pkg.source_url,
        ...(pkg.releases || []).flatMap(r=>[...(r.guids || []),...(r.owned_paths || [])])];
      if (query && !searchFields.some(value=>(value || "").toLowerCase().includes(query))) continue;
      const entries = cloudEntries(pkg);
      if (!entries.length) continue;
      const latestStable = entries.find(stable);
      const target = entries.find(item=>item.id===chosenTargets.get(pkg.package_id)) || latestStable ||
        entries.find(item=>downloadable(item.release)) || entries.find(item=>item.release.status!=="hidden") || entries[0];
      matches.push({pkg, local:cloudChoices[pkg.package_id], entries, target, latestStable});
    }
    const exact = cloudQueryGuid && matches.find(({pkg})=>[pkg.primary_guid,
      ...(pkg.releases || []).flatMap(release=>release.guids || [])].some(guid=>guid?.toLowerCase()===cloudQueryGuid));
    const picked = exact || matches.find(({pkg})=>pkg.package_id===pickedCloud) || matches[0];
    if (cloudChoicesReady) pickedCloud = picked?.pkg.package_id;
    const focused = cloudRows.contains(document.activeElement) ? document.activeElement.dataset.pluginId : "";
    cloudRows.replaceChildren(...matches.map(item=>{
      const {pkg, local, target} = item;
      const {release} = target;
      const row = interactiveRow(item===picked,()=>{
        cloudQueryGuid = undefined;
        pickedCloud = pkg.package_id;
        paintCloud();
      });
      row.dataset.pluginId = pkg.package_id;
      cell(row,"").append(rowTitle(pkg.name, pkg.primary_guid || pkg.package_id, "cloud"));
      for (const value of [local.version || (inventory?.scanned ? "未安装" : "未扫描"),release.version]) {
        cell(row,value).className = "plugin-mono";
      }
      cell(row,"").append(cloudBadge(release, target.action));
      return row;
    }));
    if (focused) Array.from(cloudRows.rows).find(row=>row.dataset.pluginId===focused)?.focus({preventScroll:true});
    get("plugin-cloud-empty").hidden = Boolean(matches.length);
    if (!matches.length) {
      get("plugin-cloud-empty-title").textContent = cloudLoading || catalog && !cloudChoicesReady ? "正在读取云端版本" :
        !catalog ? "等待加载云端索引" : query ? "没有匹配的云端插件" : "当前游戏没有可列出的版本";
      get("plugin-cloud-empty-note").textContent = cloudLoading || catalog && !cloudChoicesReady ? "正在核对索引与本地版本。" :
        !catalog ? "可通过「刷新索引」重新加载。" : query ? "尝试其他插件名称、GUID 或文件名。" : "可切换游戏或查看测试版。";
    }
    paintCloudDetail(picked);
    if (catalog && cloudChoicesReady) {
      report(["显示 "+matches.length+" 个插件",catalog.cached?"已验签缓存":"在线索引",catalog.announcement].filter(Boolean).join(" · "),get("plugin-cloud-status"));
    }
    updateEnvironment();
  }

  function paintCloudDetail(picked) {
    get("plugin-cloud-selection").hidden = !picked;
    get("plugin-cloud-detail-empty").hidden = Boolean(picked);
    get("plugin-cloud-actions").hidden = !picked;
    cloudTarget.disabled = !picked;
    if (!picked) {
      cloudTarget.replaceChildren();
      return;
    }
    const {pkg, local, entries, target, latestStable} = picked;
    const release = target.release;
    const action = cloudActions[target.action];
    const [header] = objectTitle(pkg.name, pkg.primary_guid || pkg.package_id, "cloud");
    get("plugin-cloud-object").replaceChildren(header, facts([
      ["本地版本",local.version || (inventory?.scanned ? "未安装" : "未扫描")],["作者", cloudText(pkg.author)],["许可证",pkg.license],
    ]));
    cloudTarget.replaceChildren(...entries.map(({release,installed,id})=>{
      const marks = [id===latestStable?.id && "最新稳定版",installed && "当前已安装"].filter(Boolean);
      const option = new Option([release.version,cloudChannels[release.channel],releaseStatuses[release.status],...marks].filter(Boolean).join(" · "),id);
      option.disabled = !downloadable(release);
      return option;
    }));
    cloudTarget.value = target.id;
    report([action,cloudSize(release.artifact.size)].filter(Boolean).join(" · "),get("plugin-cloud-version-summary"));
    const dependencies = node("ul", "", "plugin-list plugin-dependencies");
    for (const d of release.dependencies || []) {
      const li = node("li");
      li.append(literal("span",d.guid+(d.minimum_version?" ≥ "+d.minimum_version:""),"plugin-mono"),marker(d.kind==="soft"?"可选":"必需"));
      dependencies.append(li);
    }
    const details = get("plugin-cloud-detail");
    details.replaceChildren(section("版本说明", "file", literal("p", cloudNotes(release.changelog), "plugin-note")));
    const description = cloudText(pkg.description);
    if (description) details.append(section("插件说明", "puzzle", literal("p", description, "plugin-note")));
    if (dependencies.children.length) details.append(section("版本依赖", "link", dependencies));
    if (release.guids?.length) details.append(section("包内 GUID", "layers", facts([["GUID",release.guids.join("\n"),true]])));
    if (!inventory?.scanned) details.append(node("p","扫描本地插件后可以准备安装。","plugin-note"));
    const install = get("plugin-cloud-install");
    install.textContent = action ? action+"所选版本" : "安装所选版本";
    install.disabled = !downloadable(release) || !inventory?.scanned || !catalog?.serviceEnabled;
    install.title = catalog && !catalog.serviceEnabled ? catalog.announcement || "云端下载服务暂不可用" : "";
    get("plugin-cloud-restore").disabled = !local.version || !inventory?.ready;
    get("plugin-cloud-homepage").disabled = !/^https?:\/\//i.test(pkg.website || "");
    get("plugin-cloud-source").disabled = !/^https?:\/\//i.test(pkg.source_url || "");
  }

  function refreshCloudChoices() {
    if (!catalog) {paintCloud();return;}
    const sequence = ++cloudSequence;
    void api.PluginCloudChoices(game.value).then(choices=>{
      if (sequence !== cloudSequence) return;
      cloudChoices = choices || {};
      cloudChoicesReady = true;
      paintCloud();
    }).catch(error=>{
      if (sequence !== cloudSequence) return;
      cloudChoicesReady = true;
      paintCloud();
      report(failure(error),get("plugin-cloud-status"));
    });
  }
  async function loadCloud(force) {
    if (cloudLoading) return;
    cloudLoading = true;
    paintCloud();
    try {
      catalog = await working("正在刷新云端插件库",()=>api.PluginCloudRefresh(force));
      cloudChoicesReady = false;
      refreshCloudChoices();
    } finally {
      cloudLoading = false;
      paintCloud();
    }
  }
  on("plugin-cloud-refresh",()=>loadCloud(true),get("plugin-cloud-status"));
  on("plugin-cloud-install",async()=>{
    const pkg = packages().find(item=>item.package_id===pickedCloud);
    const chosen = pkg?.releases?.find(release=>release.release_id===cloudTarget.value);
    if (!downloadable(chosen)) return;
    if (!(await confirm("下载插件版本","下载 "+pkg.name+" "+chosen.version+"（"+cloudSize(chosen.artifact.size)+"）？"))) return;
    showPlan(await working("下载并校验云端插件",()=>api.PluginCloudPrepare(game.value,pkg.package_id,chosen.release_id)));
  },get("plugin-cloud-status"));
  on("plugin-cloud-restore",async()=>{
    const pkg = packages().find(item=>item.package_id===pickedCloud);
    if (!pkg) return;
    const history = await api.PluginHistory(game.value);
    if (!history.some(batch=>batch.operation==="version_switch" && batch.status==="completed" && batch.package_id?.toLowerCase()===pkg.package_id.toLowerCase())) {
      showReport("恢复上一版本","没有可恢复的云端版本切换批次。");
      return;
    }
    if (!(await confirm("恢复上一版本","恢复 "+pkg.name+" 最近一次切换前的文件和安装记录？"))) return;
    useResult(await working("恢复插件版本",()=>api.PluginCloudRestore(game.value,pkg.package_id)),"恢复版本");
  },get("plugin-cloud-status"));
  on("plugin-cloud-homepage",()=>browseLink(packages().find(item=>item.package_id===pickedCloud)?.website),get("plugin-cloud-status"));
  on("plugin-cloud-source",()=>browseLink(packages().find(item=>item.package_id===pickedCloud)?.source_url),get("plugin-cloud-status"));
  cloudTarget.onchange = () => {chosenTargets.set(pickedCloud,cloudTarget.value);paintCloud();cloudTarget.focus();};
  get("plugin-cloud-beta").onchange = paintCloud;
  get("plugin-cloud-search").oninput = () => {cloudQueryGuid=undefined;paintCloud();};

  const envStatus = get("plugin-environment-status");
  function updateEnvironment() {
    const profile = catalog?.environment_profiles?.find(item=>item.game===game.value);
    const scanned = inventory?.scanned && inventory.game===game.value;
    get("plugin-environment").disabled = !profile || !scanned;
    if (!profile || !scanned) {
      environment = undefined;
      report(!catalog ? "推荐环境尚未检查。" : profile ? "请先扫描本地插件。" : "当前索引未提供推荐环境。",envStatus);
      return;
    }
    if (environment?.inventory!==inventory || environment?.catalog!==catalog) environment = {inventory,catalog};
    if (!get("plugin-cloud").hidden && !page.hidden && !environment.pending && !environment.health && !environment.error) {
      void checkEnvironment(environment);
    }
  }
  function checkEnvironment(state) {
    if (state.pending) return state.pending;
    report("正在后台校验插件版本和文件完整性……",envStatus);
    state.pending = api.PluginEnvironment(game.value).then(result=>{
      state.health = result;
      state.error = undefined;
      if (state === environment) {
        const items = result.items || [];
        const issues = items.filter(item=>item.status!=="healthy");
        report((items.length-issues.length)+"/"+items.length+" 个组件正常 · 核心异常 "+issues.filter(item=>item.importance==="core").length+" · 全部异常 "+issues.length,envStatus);
      }
      return result;
    }).catch(error=>{
      state.error = error;
      if (state === environment) report(failure(error),envStatus);
    }).finally(()=>{state.pending=undefined;});
    return state.pending;
  }
  on("plugin-environment",async()=>{
    const state = environment;
    if (!state) return;
    const results = state.health || await checkEnvironment(state);
    if (!results || state!==environment || get("plugin-cloud").hidden || page.hidden) return;
    const statuses = {duplicate_guid:"重复 GUID",missing:"缺少插件",partial:"插件文件不完整",version_mismatch:"版本不一致",files_missing:"缺少文件",damaged:"文件已修改或损坏"};
    const issues = (results.items || []).filter(item=>item.status!=="healthy");
    const lines = issues.map(item=>[
      item.name+" · "+(statuses[item.status] || item.status),
      ...(item.duplicate || []).map(file=>"  "+file.guid+" · "+file.path+" · "+(file.versions || []).join("、")+" · "+(file.enabled?"启用":"禁用")),
      ...(item.missingGUIDs || []),...(item.versions || []),...(item.missingFiles || []),...(item.damagedFiles || [])
    ].join("\n"));
    if (!reportDialog.open) showReport("插件环境检查",["参考环境版本 "+results.version,...(lines.length?lines:["未发现缺失、错误版本或损坏文件。"]),"附加文件检查 "+results.optionalPresent+"/"+results.optionalTotal+" 项匹配。"].join("\n\n"));
  },envStatus);

  function paintRequirements() {
    const present = installPaths();
    const batch = document.createDocumentFragment();
    requirements.forEach((r,i)=>{
      const row = interactiveRow(pickedRequirement===i,()=>{
        pickedRequirement=i;
        requirementRows.querySelector('tr[aria-selected="true"]')?.setAttribute("aria-selected","false");
        row.setAttribute("aria-selected","true");
        paintRequirementActions(present);
      });
      row.title = r.cards.join("\n");
      row.ondblclick = () => {if (!reportDialog.open) showReport("引用卡片 · "+r.guid,r.cards.join("\n"));};
      const guid = cell(row,r.guid);
      guid.className = "plugin-mono";
      guid.dataset.onionLiteral = "";
      cell(row,r.kind==="explicit"?"明确":"推测");
      cell(row,"").append(!inventory?.scanned ? marker("未扫描") : present.has(r.guid.toLowerCase()) ?
        marker("已安装","good","check") : marker("缺失","danger","warn"));
      cell(row,r.cards.length+" 张");
      batch.append(row);
    });
    requirementRows.replaceChildren(batch);
    get("plugin-requirements-empty").hidden = Boolean(requirements.length);
    if (!requirements.length) {
      const queued = queue.paths().length;
      report(checkedRequirements ? "未找到插件依赖" : queued ? "等待检查卡片依赖" : "卡片队列为空",get("plugin-requirements-empty-title"));
      report(checkedRequirements ? "可加入其他卡片后重新检查。" : queued ? "开始检查后会列出明确和推测的依赖。" :
        "从卡片浏览器发送卡片后可以开始检查。",get("plugin-requirements-empty-note"));
    }
    paintRequirementActions(present);
    if (checkedRequirements) {
      const missing = requirements.filter(r=>r.kind==="explicit"&&!present.has(r.guid.toLowerCase())).length;
      report(["检查完成 · "+requirements.length+" 个依赖项",inventory?.scanned && "明确缺失 "+missing+" 项",
        ...requirementWarnings.slice(0,3)].filter(Boolean).join(" · "),reqStatus);
    }
  }
  function paintRequirementActions(present) {
    const current = requirements[pickedRequirement];
    const detail = get("plugin-requirements-detail");
    detail.hidden = !current;
    get("plugin-requirements-reference-actions").hidden = !current;
    for (const id of ["plugin-requirements-remove","plugin-requirements-reveal","plugin-requirements-copy"]) get(id).disabled=!current;
    get("plugin-requirements-export").disabled = !inventory?.scanned || !requirements.some(r=>r.kind==="explicit"&&!present.has(r.guid.toLowerCase()));
    if (!current) {
      detail.replaceChildren();
      return;
    }
    const cards = node("ul", "", "plugin-list");
    cards.replaceChildren(...current.cards.map(path=>{
      const item = literal("li", fileName(path));
      item.title = path;
      item.prepend(icon("file"));
      return item;
    }));
    const reference = section("引用此插件的卡片","link", facts([["GUID",current.guid,true]]), cards);
    if (inventory?.scanned && !present.has(current.guid.toLowerCase())) reference.append(cloudLookup(current.guid));
    detail.replaceChildren(reference);
  }
  const reqStatus = get("plugin-requirements-status");
  function resetRequirements() {
    requirements = [];
    requirementWarnings = [];
    pickedRequirement = undefined;
    checkedRequirements = false;
    paintRequirements();
  }
  page.addEventListener("onion:plugin-queue",resetRequirements);
  async function checkCards() {
    const paths = queue.paths();
    if (!paths.length) {report("请先从卡片浏览器添加卡片。",reqStatus);return;}
    const result = await working("检查卡片插件依赖",()=>api.PluginCheckCards(game.value,paths));
    if (paths.join("\n") !== queue.paths().join("\n")) return;
    requirements = result.rows || [];
    requirementWarnings = result.warnings || [];
    checkedRequirements = true;
    const present = installPaths();
    const missing = inventory?.scanned ? requirements.filter(r=>r.kind==="explicit"&&!present.has(r.guid.toLowerCase())) : [];
    pickedRequirement = requirements.length ? (missing.length ? requirements.indexOf(missing[0]) : 0) : undefined;
    paintRequirements();
  }
  on("plugin-requirements-check",checkCards,reqStatus);
  on("plugin-requirements-remove",async()=>{
    const row = requirements[pickedRequirement];
    if (!row) return;
    queue.removeCards(row.cards);
    if (queue.paths().length) await checkCards();
    else report("已移除引用卡片。",reqStatus);
  },reqStatus);
  on("plugin-requirements-reveal",()=>api.PluginRevealCard(requirements[pickedRequirement]?.cards[0]),reqStatus);
  on("plugin-requirements-copy",()=>window.runtime?.ClipboardSetText?.(requirements[pickedRequirement]?.guid),reqStatus);
  on("plugin-requirements-export",async()=>{
    const n = await working("导出缺失插件 GUID",()=>api.PluginExportMissing(game.value,queue.paths()));
    if(n)report("已导出 "+n+" 个 GUID。",reqStatus);
  },reqStatus);

  const uploadStatus = get("plugin-submission-status");
  function submissionState() {
    get("plugin-submission-agreement").disabled = !draft || !uploadEnabled;
    get("plugin-submission-submit").disabled = !draft || !uploadEnabled || !get("plugin-submission-agreement").checked;
  }
  function paintSubmission(result) {
    const list = get("plugin-submission-files");
    const detail = get("plugin-submission-detail");
    if (result) {
      const ids = result.ids || [];
      const receipt = node("ul", "", "plugin-list");
      receipt.replaceChildren(...ids.map(id=>literal("li",id,"plugin-mono")));
      detail.replaceChildren(section("提交结果","check",
        node("p","已提交 "+ids.length+" 个版本，跳过 "+result.skipped+" 个。","plugin-note"),receipt));
      if (result.warnings?.length) detail.append(section("待处理项目","warn",
        literal("p",result.warnings.join("\n"),"plugin-note")));
      return;
    }
    get("plugin-submission-directory").value = draft?.directory || "";
    list.replaceChildren(...(draft?.items || []).map(item=>{
      const li = node("li");
      const name = literal("strong",item.name,"plugin-grow");
      name.title = item.file || item.name;
      li.append(icon("file"),name,literal("span",bytes(item.size),"plugin-mono plugin-note"));
      return li;
    }));
    if (!draft) {
      detail.replaceChildren(emptyState("等待选择插件目录","扫描后可核对插件的 GUID、版本和目标游戏。","upload"));
      return;
    }
    detail.replaceChildren(facts([["目标游戏",draft.game.toUpperCase()],["审核包",draft.items.length+" 项"]]),
      ...draft.items.map(item=>section(item.name,"puzzle", facts([
        ["游戏",(item.game || draft.game).toUpperCase()],["GUID",item.guids.join("\n"),true],["版本",item.versions.join("、"),true],
      ]))));
    if (draft.ignored?.length) detail.append(section("已跳过","file",literal("p",draft.ignored.join("\n"),"plugin-note")));
  }
  async function capability() {
    uploadEnabled = await api.PluginSubmissionReady();
    uploadChecked = true;
    report(uploadEnabled ? "上传服务已开放。插件提交后进入人工审核。" : "插件上传服务尚未开放。可先预览审核包。",uploadStatus);
    submissionState();
  }
  on("plugin-submission-recheck",capability,uploadStatus);
  async function prepareSubmission(folder) {
    if (!folder) return;
    draft = await working("扫描插件投稿目录",()=>api.PluginPrepareUpload(game.value,folder));
    paintSubmission();
    get("plugin-submission-agreement").checked = false;
    submissionState();
  }
  on("plugin-submission-choose",async()=>prepareSubmission(await api.PluginChooseSource(true)),uploadStatus);
  const submissionSource = get("plugin-submission-source");
  submissionSource.addEventListener("dragover",event=>{
    if (Array.from(event.dataTransfer?.types || []).includes("Files")) submissionSource.classList.add("is-dragging");
  });
  submissionSource.addEventListener("dragleave",event=>{
    if (!submissionSource.contains(event.relatedTarget)) submissionSource.classList.remove("is-dragging");
  });
  submissionSource.addEventListener("drop",()=>submissionSource.classList.remove("is-dragging"));
  page.addEventListener("onion:plugin-submission-drop",({detail:paths})=>{
    submissionSource.classList.remove("is-dragging");
    if (paths.length !== 1) {report("请一次拖入一个插件目录。",uploadStatus);return;}
    void prepareSubmission(paths[0]).catch(error=>report(failure(error),uploadStatus));
  });
  get("plugin-submission-agreement").onchange = submissionState;
  on("plugin-submission-submit", async()=>{
    if (!draft || !uploadEnabled || !get("plugin-submission-agreement").checked) return;
    if (!(await confirm("确认提交审核","将提交 "+draft.items.length+" 个插件审核包。云端已有的版本会自动跳过。"))) return;
    const result = await working("上传插件审核包",()=>api.PluginUpload(draft.id,true));
    const ids = result.ids || [];
    const summary = ["已提交 "+ids.length+" 个版本，跳过 "+result.skipped+" 个。",...ids,...(result.warnings || [])].join("\n");
    report(summary,uploadStatus);
    if (ids.length || result.warnings?.length) showReport("插件投稿结果",summary,ids.join("\n"));
    paintSubmission(result);
    if (!result.warnings?.length) {
      draft=undefined;
      get("plugin-submission-agreement").checked=false;
      submissionState();
    }
  },uploadStatus);

  on("plugin-scan",async()=>{
    generation++;
    inventory=await working("扫描本地插件",()=>api.PluginScan(game.value));
    selected.clear();localAnchor=undefined;
    inventoryStatus();paintLocal();paintRequirements();refreshCloudChoices();
  });
  on("plugin-open-dir",()=>api.PluginOpen(game.value,"","directory"));
  on("plugin-install",async()=>prepare(await api.PluginChooseSource(false)));
  page.addEventListener("onion:plugin-package-drop",({detail:paths})=>{void prepare(paths[0]).catch(error=>report(failure(error)));});
  on("plugin-enable",()=>change("enable"));
  on("plugin-disable",()=>change("disable"));
  on("plugin-archive",()=>change("archive"));
  on("plugin-archive-current",()=>change("archive",currentRecord() ? [currentRecord()] : []));
  on("plugin-reveal-file",()=>api.PluginOpen(game.value,currentRecord()?.id,"file"));
  on("plugin-open-config",()=>api.PluginOpen(game.value,currentRecord()?.id,"config"));
  on("plugin-copy-guid",()=>window.runtime?.ClipboardSetText?.(currentRecord()?.guid));
  on("plugin-open-website",()=>browseLink(currentRecord()?.declarations?.find(d=>d.website)?.website));
  get("plugin-local-search").oninput=paintLocal;
  get("plugin-local-filter").onchange=paintLocal;
  get("plugin-local-filters").addEventListener("click",event=>{
    const button=event.target.closest("[data-filter]");
    if (!button) return;
    localMode=button.dataset.filter;
    paintLocal();
  });
  get("plugin-local-select-all").addEventListener("change",event=>{
    for (const p of visibleLocal) {
      if (event.target.checked) selected.add(p.id);
      else selected.delete(p.id);
    }
    localAnchor=undefined;
    paintLocalSelection();
  });
  on("plugin-local-reset",()=>{
    localMode="all";
    get("plugin-local-search").value="";
    get("plugin-local-filter").value="all";
    paintLocal();
    get("plugin-local-search").focus();
  });
  get("plugin-local-table").querySelectorAll("th button[data-sort]").forEach(button=>button.addEventListener("click",paintLocal));
  on("plugin-history-open",async()=>{
    const batches=await api.PluginHistory(game.value);
    const list=get("plugin-history-list");
    const restore=get("plugin-history-restore");
    const modal=get("plugin-history");
    const pick=document.createElement("select");
    pick.className="plugin-history-select";
    pick.setAttribute("aria-label","插件操作批次");
    pick.size=8;
    pick.replaceChildren(...batches.map(batch=>new Option([batch.batch_id,batch.operation,batch.status,(batch.items || []).length+" 项"].join(" · "),batch.batch_id)));
    const canRestore = () => batches.find(b=>b.batch_id===pick.value && ["archive","install","version_switch"].includes(b.operation) && b.status!=="restored");
    pick.onchange=()=>{restore.disabled=!canRestore();};
    if (batches.length) {list.replaceChildren(pick);pick.selectedIndex=0;} else list.textContent="暂无操作历史。";
    restore.disabled=!canRestore();
    restore.onclick=async()=>{
      const batch=canRestore();
      if (!batch || !(await confirm("恢复所选批次","恢复批次 "+batch.batch_id+" 中的插件文件？"))) return;
      modal.close();
      try {useResult(await working("正在恢复插件批次",()=>api.PluginRestore(game.value,batch.batch_id)),"恢复插件");}
      catch(error) {report(failure(error));}
    };
    modal.showModal();
  });
  game.onchange=()=>{
    if(draft)void api.PluginDiscardUpload(draft.id);
    draft=undefined;
    get("plugin-submission-agreement").checked=false;
    paintSubmission();submissionState();
    cloudSequence++;
    cloudChoices={};cloudChoicesReady=false;chosenTargets.clear();inventory=undefined;
    pickedLocal=undefined;selected.clear();localAnchor=undefined;
    resetRequirements();
    if (queue.paths().length) report("游戏已切换，请重新检查卡片依赖。",reqStatus);
    paintLocal();paintCloud();
    void readInventory().catch(error=>report(failure(error)));
  };
  page.addEventListener("onion:launcher-review", ({detail}) => {
    // Switching game normally discards a prepared upload. Preserve that draft.
    if (busy || runningToggle || draft || !["kk","kks"].includes(detail.game)) return;
    if (game.value !== detail.game) {
      game.value = detail.game;
      game.dispatchEvent(new Event("change"));
    }
    get("plugin-tab-local").click();
    localMode = detail.issues ? "problem" : "all";
    get("plugin-local-search").value = "";
    get("plugin-local-filter").value = "all";
    paintLocal();
  });
  page.addEventListener("onion:plugin-tab",({detail:tab})=>{
    if(tab==="plugin-tab-cloud") {
      if (!catalog && !busy && !runningToggle) void loadCloud(false).catch(error=>report(failure(error),get("plugin-cloud-status")));
      else updateEnvironment();
    }
    if(tab==="plugin-tab-submission"&&!uploadChecked)void capability().catch(error=>report(failure(error),uploadStatus));
  });
  window.addEventListener("onion:page",({detail})=>{if(detail==="plugins"&&!busy&&!runningToggle)void readInventory().catch(error=>report(failure(error)));});
  window.runtime?.EventsOn?.("onion:plugin-startup-scan",which=>{
    if (which===game.value && !page.hidden && !busy && !runningToggle) void readInventory().catch(error=>report(failure(error)));
  });
})();
