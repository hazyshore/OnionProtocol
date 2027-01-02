(() => {
  const {get, api, run, setFeedback, setBaseline, buildTable, organizeTables, ledgerTotalColumns,
    ledgerDiffColumns, showThumbnail, updateFolderField, rules, setRules, paths,currentPath} = window.onionShareUI;
  const work = get("share-work-dialog");
  const confirmDialog = get("share-confirm-dialog");
  const number = new Intl.NumberFormat("zh-CN");
  const tableLimit = 2000;
  let importPlan;
  let organizePlan;
  let ledger;
  let analyzed = false;
  let identity;
  let lastOutput;

  const on = (id, action) => get(id).addEventListener("click", () => run(action));
  const value = (id) => get(id).value.trim();
  const checked = (id) => get(id).checked;
  const parentPath=(path = "")=>path.slice(0,Math.max(path.lastIndexOf("\\"),path.lastIndexOf("/"))+1);
  function updateOutputButtons(output) {
    if (output) lastOutput=output;
    const exists=Boolean(lastOutput || currentPath());
    get("share-package-open").disabled=!exists;
    get("share-import-open").disabled=!exists;
  }
  get("share-page").addEventListener("onion:share-queue",()=>updateOutputButtons());
  const openRecentOutput=()=>api.ShareOpenFolder(lastOutput || parentPath(currentPath()));

  work.addEventListener("cancel", (event) => event.preventDefault());
  const cancelWork = get("share-work-cancel");
  const transfer = get("share-work-transfer");
  const sizeFormat = new Intl.NumberFormat(undefined, {maximumFractionDigits:2});
  function formatBytes(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let unit = 0;
    while (bytes >= 1024 && unit < units.length - 1) { bytes /= 1024; unit++; }
    return sizeFormat.format(bytes) + " " + units[unit];
  }
  function renderWorkProgress(current) {
    const progress = get("share-work-progress");
    const file = get("share-work-file");
    const data = current.transfer;
    const count = current.total ? number.format(current.current)+" / "+number.format(current.total)
      : current.current ? number.format(current.current)+" 项" : "";
    const phase = data?.stage ? window.onionI18n.t("share.transfer."+data.stage, {}, current.phase) : current.phase;
    if (phase) get("share-work-title").textContent = phase + (count ? " · " + count : "");
    file.textContent = [current.file, data?.member !== current.file && data?.member].filter(Boolean).join(" / ");
    file.title = file.textContent;
    file.hidden = !file.textContent;
    const max = data ? data.size : current.total;
    if (max > 0) {
      progress.max = max;
      progress.value = data ? data.read : current.current;
    } else progress.removeAttribute("value");
    transfer.hidden = !data;
    if (!data) return;
    get("share-work-size").textContent = formatBytes(data.read)+" / "+formatBytes(data.size);
    get("share-work-rate").textContent = data.rate > 0 ? formatBytes(data.rate)+"/s" : "—";
    get("share-work-bytes").textContent = formatBytes(data.processed)+" / "+formatBytes(data.total);
    const total = get("share-work-total");
    total.max = data.total || current.total || 1;
    total.value = data.total ? data.processed : Math.max(0, current.current - 1);
  }
  cancelWork.addEventListener("click", () => {
    cancelWork.disabled = true;
    get("share-work-title").textContent = "正在取消…";
    void api.ShareCancel();
  });
  async function working(title, callback, cancellable = false) {
    get("share-work-title").textContent = title;
    get("share-work-footer").hidden = !cancellable;
    cancelWork.disabled = false;
    const progress=get("share-work-progress");
    const file=get("share-work-file");
    progress.removeAttribute("value");
    file.hidden=true;
    transfer.hidden=true;
    work.showModal();
    let polling=false;
    let done=false;
    const timer=api.ShareProgress ? setInterval(async()=>{
      if (polling) return;
      polling=true;
      try {
        const current=await api.ShareProgress();
        if (done || cancelWork.disabled) return;
        renderWorkProgress(current);
      } catch {} finally { polling=false; }
    },180):undefined;
    try { return await callback(); }
    finally { done=true;clearInterval(timer);work.close(); }
  }

  function confirmOperation(title, message) {
    get("share-confirm-title").textContent = title;
    get("share-confirm-message").textContent = message;
    confirmDialog.returnValue = "cancel";
    return new Promise((resolve) => {
      confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "apply"), {once: true});
      confirmDialog.showModal();
    });
  }

  function summarize(result, title) {
    const counts = [];
    for (const [key, label] of [["cards","卡片"],["mods","Mod"],["copied","写入"],["moved","移动或回收"],["skipped","跳过"],["errors","失败"]]) {
      if (result[key]) counts.push(label + " " + number.format(result[key]));
    }
    if (result.missing?.length) counts.push("缺失 Mod " + number.format(result.missing.length));
    const heading = result.cancelled ? "已取消，保留下列处理结果" : result.errors ? "部分项目处理失败" : title;
    const sections = [counts.length ? heading + " · " + counts.join(" · ") : heading];
    if (result.output) sections.push(result.output);
    if (result.normalized) sections.push("已处理 Mod " + result.normalized + " 个 · 打包 " + result.mod_packed +
      " · 重整 " + result.mod_restructured + " · 标准化 " + result.mod_standardized);
    if (result.ignored || result.awaiting_review) sections.push("已忽略 " + (result.ignored || 0) + " 项 · 待确认 " + (result.awaiting_review || 0) + " 项");
    if (result.manifest) sections.push("整理清单：" + result.manifest);
    if (result.report) sections.push("整理报告：" + result.report);
    if (result.warnings?.length) sections.push(...result.warnings.slice(0, 5));
    setFeedback(sections.join("\n"));
  }

  function packageOptions(prefix = "package") {
    const packaging = prefix === "package";
    return {layout: document.querySelector(`[name="share-${prefix}-layout"]:checked`).value,
      installed: checked(packaging ? "share-package-installed" : "share-repository-fill"),
      repository: checked(packaging ? "share-package-repository" : "share-repository-fill"),
      excludeBaseline: checked(`share-${prefix}-exclusion`), excludeHF: checked(`share-${prefix}-exclude-hf`),
      baseline: value(`share-${prefix}-baseline`), owner: packaging ? value("share-package-owner") : ""};
  }
  for (const input of document.querySelectorAll('[name="share-package-layout"]')) {
    input.addEventListener("change", () => {
      get("share-package-structure").textContent = input.value === "grouped" ? "角色名/card/　·　角色名/mods/" : "cards/　·　mods/";
    });
  }

  on("share-package-generate", async () => {
    const options = packageOptions();
    if (!options.installed && !options.repository &&
        !await confirmOperation("仅打包卡片", "分享包将只包含卡片和报告。")) return;
    const out = await api.ShareChooseOutput("package");
    if (!out) return;
    const result = await working("正在生成分享包…", () => api.ShareBuildPackage(paths(), out, options), true);
    updateOutputButtons(parentPath(result.output));
    summarize(result, "已生成分享包");
  });
  on("share-package-open",openRecentOutput);

  function renderImport(plan) {
    const details = get("share-import-info");
    const summary = get("share-import-summary");
    const thumbs = get("share-import-thumbs");
    const preview = get("share-import-preview");
    thumbs.replaceChildren();
    summary.hidden = !plan;
    get("share-import-details").hidden = !plan?.entries.length;
    if (!plan) {
      preview.textContent = "选择分享包或分类文件夹后，卡片会显示在这里。";
      get("share-import-status").textContent = "请选择或拖入分享包。";
      preview.hidden = false;
      thumbs.hidden = true;
      return;
    }
    const kinds = new Set(["character","coordinate","scene"]);
    const counts = [["卡片", plan.cards, 0, 0], ["Mod", plan.mods, 0, 0]];
    for (const item of plan.entries) {
      const count = kinds.has(item.kind) ? counts[0] : item.kind === "mod" ? counts[1] : null;
      if (!count) continue;
      if (item.target_exists) count[3]++;
      else if (item.status === "pending") count[2]++;
    }
    buildTable(summary, [["内容",100],["包内",85],["将导入",85],["已存在",85]], false, counts);
    const rows = plan.entries.slice(0, tableLimit).map(item => [item.name, item.reason || item.target || "不可导入", importEntryStatus(item)]);
    buildTable(details, [["文件",170],["目标或跳过原因",330],["状态",110]], false, rows);
    const suffix = plan.entries.length > tableLimit ? " · 表格显示前 " + tableLimit + " 项" : "";
    const existing = counts[0][3] + counts[1][3];
    get("share-import-status").textContent = "可导入 " + (plan.ready - existing) + " 项" +
      (existing ? " · 已存在 " + existing + " 项" : "") + suffix;
    const cards = plan.entries.filter((item) => kinds.has(item.kind)).slice(0, 40);
    thumbs.hidden = !cards.length;
    preview.hidden = Boolean(cards.length);
    if (!cards.length) preview.textContent = "没有可预览的 KK / KKS 卡片。";
    for (const item of cards) {
      const row = document.createElement("li");
      row.className = "share-import-thumb";
      const thumb = document.createElement("span");
      thumb.className = "share-queue-thumb";
      thumb.textContent = item.category;
      const name = document.createElement("span");
      name.className = "share-queue-name";
      name.setAttribute("data-onion-literal", "");
      name.textContent = item.name;
      name.title = item.name;
      row.append(thumb, name);
      thumbs.append(row);
    }
    // Render the first screen progressively and leave the report complete.
    void (async () => {
      for (const [index, node] of Array.from(thumbs.children).entries()) {
        if (!node.isConnected) break;
        await showThumbnail(node.firstElementChild, cards[index].source).catch(() => {});
      }
    })();
  }

  function importEntryStatus(item) {
    if (item.target_exists) return "已存在";
    return {pending:"待导入", skipped:"已存在", ignored:"已忽略", unavailable:"目标不可用"}[item.status] || item.status;
  }

  async function refreshImport() {
    importPlan = undefined;
    get("share-import-run").disabled = true;
    renderImport();
    const options = {source: value("share-import-source"), target: value("share-import-target"),
      gameMode: value("share-import-mode") === "game", cards: checked("share-import-cards"), mods: checked("share-import-mods")};
    if (!options.source) return;
    importPlan = await working("正在扫描分享包…", () => api.SharePreviewImport(options), true);
    renderImport(importPlan);
    get("share-import-run").disabled = importPlan.ready < 1;
  }
  for (const id of ["share-import-target","share-import-mode","share-import-cards","share-import-mods"]) {
    get(id).addEventListener("change", () => run(refreshImport));
  }
  on("share-import-run", async () => {
    if (!importPlan) return;
    const expected = importPlan.ready - importPlan.entries.filter(item => item.target_exists).length;
    if (!await confirmOperation("执行导入", "预计导入 " + expected + " 项。已有文件会跳过。")) return;
    const result = await working("正在导入…", () => api.ShareApplyPlan(importPlan.id), true);
    importPlan = undefined;
    get("share-import-run").disabled = true;
    if (result.output && value("share-import-mode")==="folder") updateOutputButtons(result.output);
    get("share-import-status").textContent = result.cancelled ? "已取消" : result.errors ? "部分项目处理失败" : "导入完成";
    summarize(result, "导入完成");
  });
  on("share-import-open",openRecentOutput);

  const mode = () => value("share-organize-mode");
  function organizationOptions() {
    if (mode() === "repository") {
      return {mode: mode(), source_root: value("share-repository-source"), output_parent: value("share-repository-output"),
        recursive: checked("share-repository-recursive"), skipScene: checked("share-repository-skip-scene"),
        move_source_files: checked("share-repository-move"), strict_duplicate_check: checked("share-repository-strict"),
        package: packageOptions("organize")};
    }
    return {mode: mode(), source_root: value("share-cleanup-source"), output_parent: value("share-cleanup-output"),
      recursive: true, move_source_files: checked("share-cleanup-move"), strict_duplicate_check: checked("share-cleanup-strict"),
      normalize_mods: checked("share-cleanup-normalize"), split_scene_timeline: checked("share-cleanup-scene"),
      skip_unrelated_archives: checked("share-cleanup-archives"), skip_unrelated_resources: checked("share-cleanup-resources"),
      author_grouping: value("share-author-grouping"), author_rules: rules(),
      split_generations: checked("share-cleanup-generations"), remove_invalid_layers: checked("share-cleanup-layers"),
      flatten_generations: checked("share-cleanup-flatten"), clean_garbage: checked("share-cleanup-recycle")};
  }

  const statuses = {pending:"待处理", ignored:"已忽略", unavailable:"目标不可用", stale:"来源已改变", copied:"已复制", moved:"已移动", normalized:"已规范化",review:"待确认",skipped:"已跳过", error:"失败"};
  const filename = (path) => path?.split(/[\\/]/).at(-1) || "";
  const organizeDetails = get("share-organize-details");
  const pageInput = get("share-organize-page");
  const previousPage = get("share-organize-prev");
  const nextPage = get("share-organize-next");
  async function showOrganizationPage(page) {
    const plan = organizePlan;
    if (!plan?.pageSize || pageInput.disabled) return;
    page = Math.max(1, Math.min(Number(pageInput.max), Math.trunc(page) || 1));
    pageInput.value = plan.page;
    if (page === plan.page) return;
    previousPage.disabled = nextPage.disabled = pageInput.disabled = true;
    try {
      const entries = await api.ShareOrganizationPage(plan.id, (page - 1) * plan.pageSize);
      if (organizePlan !== plan) return;
      updateOrganization({...plan, page, entries});
      get("share-organize-preview").scrollTop = get("share-organize-results").scrollTop = 0;
    } catch (error) {
      if (organizePlan === plan) {
        updateOrganization(plan);
        setFeedback(String(error?.message || error));
      }
    }
  }
  previousPage.addEventListener("click", () => showOrganizationPage(organizePlan.page - 1));
  nextPage.addEventListener("click", () => showOrganizationPage(organizePlan.page + 1));
  pageInput.addEventListener("change", event => {
    event.stopPropagation();
    showOrganizationPage(pageInput.valueAsNumber);
  });
  pageInput.addEventListener("keydown", event => {
    if (event.key === "Enter") pageInput.blur();
  });
  function renderOrganizationDetails() {
    if (!organizeDetails.open || !organizePlan?.entries) return;
    const rows = organizePlan.entries.map((item) => mode() === "cleanup"
      ? [filename(item.source),item.category,item.game || "共享",item.generation === "shared" ? "共享" : item.generation,item.author || item.name,item.reason,item.target,number.format(item.size_bytes),statuses[item.status] || item.status,item.error]
      : [filename(item.source),item.category,item.name,item.target ? (organizePlan.move ? "整理" : "复制") : item.reason,number.format(item.size_bytes),statuses[item.status] || item.status,item.source]);
    buildTable(get("share-organize-results"), organizeTables[mode()], true, rows);
  }
  organizeDetails.addEventListener("toggle", renderOrganizationDetails);
  function updateOrganization(plan) {
    organizePlan = plan;
    const options = organizationOptions();
    get("share-repository-scan").disabled = !options.source_root;
    get("share-cleanup-scan").disabled = !options.source_root;
    get("share-repository-run").disabled = !(plan?.kind === "repository" && plan.ready);
    get("share-cleanup-run").disabled = !(plan?.kind === "cleanup" && plan.ready);
    const entries = plan?.entries || [];
    const total = plan?.total ?? entries.length;
    const pageSize = plan?.pageSize || entries.length || 1;
    const pages = Math.ceil(total / pageSize);
    const page = plan?.page || 1;
    if (plan) Object.assign(plan, {pageSize, page});
    get("share-organize-pages").hidden = pages <= 1;
    pageInput.disabled = false;
    pageInput.max = Math.max(1, pages);
    pageInput.value = page;
    previousPage.disabled = page <= 1;
    nextPage.disabled = page >= pages;
    window.onionI18n.bind(get("share-organize-page-total"), "share.pages", {count:number.format(pages)}, "共 {count} 页");
    const move = plan?.kind === "cleanup" ? options.move_source_files : plan?.move;
    const rows = entries.map(item => {
      let operation = statuses[item.status] || item.status;
      if (item.status === "pending") {
        if (item.kind === "garbage" && options.clean_garbage) operation = "移入回收站";
        else if (item.kind === "mod_dir" && options.normalize_mods) operation = "修复并打包 Mod";
        else if (item.target) operation = move ? "移动" : "复制";
      }
      return [filename(item.source), item.target || item.reason || "—", operation];
    });
    const preview = get("share-organize-preview");
    preview.hidden = !rows.length;
    if (rows.length) buildTable(preview, [["文件",155],["拟输出到",255],["处理",95]], true, rows);
    organizeDetails.hidden = !rows.length;
    renderOrganizationDetails();
    get("share-organize-empty").hidden = !!rows.length;
    get("share-organize-empty").textContent = plan ? "没有可整理的文件。" : "尚未扫描";
    get("share-organize-source-path").textContent = options.source_root;
    get("share-organize-count").textContent = number.format(total) + " 项";
    get("share-cleanup-status").textContent = plan ? "可整理 " + plan.ready + " 项" + reviewNotice(plan) : "尚未扫描";
  }
  function reviewNotice(plan) {
    if (!plan.awaiting_review) return "";
    const count = number.format(plan.awaiting_review);
    return " · " + window.onionI18n.t("share.cleanup_review", {count}, "{count} 项待确认，保留原件");
  }
  get("share-organize").addEventListener("change", (event) => {
    if (event.target.id === "share-cleanup-move") {
      updateOrganization(organizePlan);
      return;
    }
    if (event.target.id === "share-repository-output" && event.target.value && organizePlan?.kind==="repository" && organizePlan.ready) {
      const current=organizePlan;
      organizePlan=undefined;
      get("share-repository-run").disabled=true;
      run(async()=>updateOrganization(await api.ShareSetOrganizationOutput(current.id,event.target.value)));
      return;
    }
    updateOrganization();
  });
  for (const id of ["share-cleanup-source","share-cleanup-output"]) get(id).addEventListener("input", () => updateOrganization());
  for (const id of ["share-package-baseline","share-organize-baseline"]) get(id).addEventListener("change", () => updateOrganization());
  get("share-organize").addEventListener("onion:share-rules", () => updateOrganization());
  renderImport();
  updateOrganization();

  async function scanOrganization() {
    if (mode()==="cleanup" && !value("share-cleanup-output")) {
      const path=await api.ShareChooseFolder("选择固定整理输出目录，以后可在整理页面更改");
      if (!path) return;
      updateFolderField(get("share-cleanup-output"),path);
    }
    const options = organizationOptions();
    updateOrganization();
    const plan = await working("正在扫描整理来源…", () => api.SharePreviewOrganization(options), true);
    updateOrganization(plan);
    setFeedback([plan.output ? "输出目录：" + plan.output : "可在执行前选择输出目录。", "可整理 " + plan.ready + " 项", ...(plan.warnings || [])].join("\n"));
  }
  on("share-repository-scan", scanOrganization);
  on("share-cleanup-scan", scanOrganization);
  on("share-cleanup-restore", async () => {
    const files = await api.ShareChooseFiles("cleanup");
    if (!files?.length) return;
    const plan = await working("正在读取整理清单…", () => api.ShareRestoreCleanup(files[0]));
    if (plan.restored_options) {
      const opts=plan.restored_options;
      updateFolderField(get("share-cleanup-source"), plan.source);
      // Restoring an old run must not replace the preferred output directory.
      for (const [key, id] of Object.entries(cleanupPrefs)) {
        if (key in opts) get("share-cleanup-" + id).checked = Boolean(opts[key]);
      }
      get("share-cleanup-move").checked = false;
      get("share-cleanup-recycle").checked = false;
      get("share-author-grouping").value=opts.author_grouping || "none";
      get("share-edit-author-rules").hidden=get("share-author-grouping").value!=="rules";
      setRules(opts.author_rules || "");
    }
    updateOrganization(plan);
    setFeedback("已恢复清单，待处理 " + plan.ready + " 项。\n输出目录：" + plan.output);
  });

  async function executeOrganization() {
    if (!organizePlan) return;
    let plan = organizePlan;
    if (plan.kind === "repository" && !plan.output) {
      const destination = await api.ShareChooseFolder("选择整理输出文件夹");
      if (!destination) return;
      plan = await api.ShareSetOrganizationOutput(plan.id,destination);
      organizePlan=undefined;
      updateFolderField(get("share-repository-output"),destination);
      updateOrganization(plan);
    }
    const mayMove = plan.kind==="cleanup" ? checked("share-cleanup-move") || checked("share-cleanup-recycle") : plan.move;
    const effect = mayMove ? "\n当前选项会移动源文件或将垃圾文件送入回收站。" : "";
    if (!await confirmOperation("执行整理", "将整理 " + plan.ready + " 项" + reviewNotice(plan) + "。\n输出目录：" + plan.output + effect)) return;
    if (plan.kind==="cleanup") plan=await api.ShareSetCleanupMove(plan.id,checked("share-cleanup-move"));
    const result = await working("正在执行整理…", () => api.ShareApplyPlan(plan.id), true);
    updateOrganization({...plan, page: 1, entries: result.entries || plan.entries, ready: 0});
    get("share-cleanup-status").textContent = "已写入 " + result.copied + " 项";
    if (plan.kind === "cleanup" && result.output) {
      const open = document.querySelector('[data-share-open="share-cleanup-output"]');
      open.dataset.recentOutput = result.output;
      open.disabled = false;
    }
    if (result.output) updateOutputButtons(result.output);
    summarize(result, "整理完成");
  }
  on("share-repository-run", executeOrganization);
  on("share-cleanup-run", executeOrganization);

  const repoPrefs = {recursive:"recursive", move_sources:"move", skip_scene_cards:"skip-scene",
    strict_duplicate_check:"strict", fill_mods:"fill"};
  const cleanupPrefs = {normalize_mods:"normalize", split_scene_timeline:"scene", skip_unrelated_archives:"archives",
    skip_unrelated_resources:"resources",split_generations:"generations",remove_invalid_layers:"layers",
    flatten_generations:"flatten",clean_garbage:"recycle",strict_duplicate_check:"strict",move_source_files:"move"};
  let prefsLoaded=false;
  let saveTimer;
  function selectedRecent(id) {
    const select=get(id);
    const items=Array.from(select.options,option=>option.value).filter(Boolean);
    return select.value ? [select.value,...items.filter(path=>path!==select.value)].slice(0,10) : items;
  }
  function exclusionPreferences(prefix) {
    return {exclude_g_pack:checked(`share-${prefix}-exclusion`), exclude_hf_pack:checked(`share-${prefix}-exclude-hf`)};
  }
  function restoreExclusions(prefix, prefs, baseline) {
    const excludeG = prefs?.exclude_g_pack ?? true;
    get(`share-${prefix}-exclusion`).checked=excludeG;
    get(`share-${prefix}-exclude-hf`).checked=prefs?.exclude_hf_pack ?? (excludeG && !baseline);
  }
  function savePreferences() {
    if (!prefsLoaded || !api?.ShareSavePreferences) return;
    clearTimeout(saveTimer);
    saveTimer=setTimeout(()=>{
      const queue={layout:packageOptions("organize").layout,...exclusionPreferences("organize")};
      const cleanup={source:value("share-cleanup-source"),fixed_output:value("share-cleanup-output"),author_grouping:value("share-author-grouping"),author_rules:rules()};
      for (const [key,id] of Object.entries(repoPrefs)) queue[key]=checked("share-repository-"+id);
      for (const [key,id] of Object.entries(cleanupPrefs)) cleanup[key]=checked("share-cleanup-"+id);
      api.ShareSavePreferences({baseline:value("share-package-baseline"),package:exclusionPreferences("package"),organize:{mode:mode()==="cleanup" ? "cleanup" : "queue",queue,cleanup},
        recent:{queue_source:selectedRecent("share-repository-source"),queue_output:selectedRecent("share-repository-output")}})
        .catch((error)=>setFeedback(String(error?.message || error)));
    },150);
  }
  async function loadPreferences() {
    const data=await api.ShareGetPreferences();
    const queue=data.organize?.queue || {};
    const cleanup=data.organize?.cleanup || {};
    for (const [key,id] of Object.entries(repoPrefs)) if (key in queue) get("share-repository-"+id).checked=Boolean(queue[key]);
    for (const [key,id] of Object.entries(cleanupPrefs)) if (key in cleanup) get("share-cleanup-"+id).checked=Boolean(cleanup[key]);
    restoreExclusions("organize",queue,data.baseline);
    restoreExclusions("package",data.package,data.baseline);
    if (queue.layout==="centralized") document.querySelector('[name="share-organize-layout"][value="centralized"]').checked=true;
    if (cleanup.source) get("share-cleanup-source").value=cleanup.source;
    if (cleanup.fixed_output) updateFolderField(get("share-cleanup-output"),cleanup.fixed_output);
    get("share-author-grouping").value=cleanup.author_grouping || (cleanup.preserve_top_level_folders?"preserve":"none");
    get("share-edit-author-rules").hidden=get("share-author-grouping").value!=="rules";
    if (typeof cleanup.author_rules==="string") setRules(cleanup.author_rules);
    for (const [key,id] of [["queue_source","share-repository-source"],["queue_output","share-repository-output"]]) {
      for (const path of data.recent?.[key] || []) get(id).add(new Option(path,path));
    }
    setBaseline(data.baseline || "");
    get("share-organize-mode").value=data.organize?.mode==="cleanup"?"cleanup":"repository";
    get("share-organize-mode").dispatchEvent(new Event("change",{bubbles:true}));
    prefsLoaded=true;
  }
  get("share-organize").addEventListener("change",savePreferences);
  get("share-organize").addEventListener("onion:share-rules",savePreferences);
  for (const id of ["share-package-baseline","share-package-exclusion","share-package-exclude-hf"]) get(id).addEventListener("change",savePreferences);

  function renderLedgerDifference(rows, recipient, toRecipient = []) {
    const frame=get("share-diff-results");
    buildTable(frame,ledgerDiffColumns,false);
    const body=frame.querySelector("tbody");
    const groups=new Map();
    const local=[];
    for (const item of rows) {
      if (item.status!=="我缺") { if (!recipient) local.push(item); continue; }
      const owners=item.otherOwners?.length ? item.otherOwners : [{holderId:item.owners,name:item.owners}];
      const seen=new Set();
      for (const owner of owners) {
        if (recipient && recipient.value !== owner.key) continue;
        if (seen.has(owner.holderId)) continue;
        seen.add(owner.holderId);
        if (!groups.has(owner.holderId)) groups.set(owner.holderId,{label:owner.name+"（我缺）",rows:[]});
        groups.get(owner.holderId).rows.push(item);
      }
    }
    const ordered=[...groups.values()].sort((a,b)=>b.rows.length-a.rows.length || a.label.localeCompare(b.label,"zh-CN"));
    if (local.length) ordered.push({label:"我（我有）",rows:local,collapsed:ordered.length>0});
    if (toRecipient.length) ordered.push({label:recipient.text + "（对方缺少）",rows:toRecipient});
    let rendered=0;
    for (const group of ordered) {
      if (rendered>=tableLimit) break;
      const groupRow=body.insertRow();
      groupRow.className="share-ledger-group";
      const cell=groupRow.insertCell();
      cell.colSpan=ledgerDiffColumns.length;
      const toggle=document.createElement("button");
      toggle.type="button";
      const items=[];
      function setExpanded(value) {
        toggle.setAttribute("aria-expanded",String(value));
        toggle.textContent=(value ? "▾ " : "▸ ")+group.label+" · "+group.rows.length+" 项";
        for (const child of items) child.hidden=!value;
      }
      toggle.addEventListener("click",()=>setExpanded(toggle.getAttribute("aria-expanded")!=="true"));
      cell.append(toggle);
      for (const file of group.rows) {
        if (rendered++>=tableLimit) break;
        const row=body.insertRow();
        for (const value of [file.name || file.guid,file.status,file.owners,file.guid,file.version,file.file]) {
          const td=row.insertCell();
          td.textContent=value || "";
          td.title=td.textContent;
        }
        items.push(row);
      }
      setExpanded(!group.collapsed);
    }
  }

  function renderLedger(result, compare) {
    ledger = result;
    analyzed = compare;
    const total = result.rows.slice(0, tableLimit).map((item) => [item.name || item.guid,item.owners,item.status,item.guid,item.version,item.author,item.game,item.file]);
    buildTable(get("share-total-results"), ledgerTotalColumns, true, total);
    renderLedgerDifference(result.diff);
    const suffix = result.rows.length > tableLimit || result.diff.length > tableLimit ? " · 表格显示前 " + tableLimit + " 项" : "";
    get("share-ledger-summary").textContent = "总账本 " + result.total + " 项" +
      (compare ? " · 我的 Mod " + result.local + " 项 · 我缺 " + result.missing + " 项 · 我有 " + result.have + " 项" : " · 尚未分析") + suffix;
    get("share-ledger-analyze").disabled = false;
    get("share-ledger-export").textContent = "导出账本";
    get("share-ledger-report").disabled = !compare;
    const owners = result.owners;
    const recipients=result.recipients || owners.filter((owner)=>owner.holderId!==identity?.holder_id);
    const recipientFilter = get("share-ledger-recipient");
    recipientFilter.replaceChildren(new Option("全部持有人", ""), ...recipients.map(owner => new Option(owner.name, owner.key)));
    get("share-ledger-recipient-field").hidden = !compare || !recipients.length;
    get("share-ledger-missing").disabled = !compare || !recipients.some(owner=>owner.missing===undefined || owner.missing>0);
    const ownerSelect = get("share-package-owner");
    const current = ownerSelect.value;
    ownerSelect.replaceChildren(new Option("不按对账账本排除", ""));
    for (const owner of owners) ownerSelect.add(new Option(owner.label || owner.name + " / " + owner.library, owner.key));
    ownerSelect.value = owners.some((owner) => owner.key === current) ? current : "";
    ownerSelect.disabled = !owners.length;
  }

  let recipientRevision = 0;
  get("share-ledger-recipient").addEventListener("change", () => run(async () => {
    if (!ledger || !analyzed) return;
    const current = ledger;
    const recipient = get("share-ledger-recipient").selectedOptions[0];
    const key = recipient.value;
    const revision = ++recipientRevision;
    if (!key) {
      renderLedgerDifference(current.diff);
      return;
    }
    renderLedgerDifference(current.diff, recipient);
    const preview = await api.SharePreviewMissing(value("share-ledger-owner"), {owners:[key], mode:"manifest", minimum:1, top:0});
    if (current !== ledger || revision !== recipientRevision) return;
    const rows = preview.rows.map(item => ({name:item.name, guid:item.guid, version:item.version, file:item.file_name,
      owners:item.missing_people.join("、"), status:"对方缺少"}));
    renderLedgerDifference(current.diff, recipient, rows);
  }));

  function displayIdentity(result) {
    identity = result;
    get("share-ledger-owner").value = result.display_name;
    get("share-ledger-identity").textContent = "识别码 " + result.holder_id.slice(4, 12).toUpperCase();
  }
  window.addEventListener("onion:page", ({detail}) => {
    if (detail === "share" && !identity && api?.ShareGetIdentity) run(async () => {
      displayIdentity(await api.ShareGetIdentity(""));
      if (!prefsLoaded && api.ShareGetPreferences) await loadPreferences();
    });
  });
  get("share-ledger-owner").addEventListener("change", () => run(async () => {
    displayIdentity(await api.ShareGetIdentity(value("share-ledger-owner")));
  }));

  async function loadLedgers(paths) {
    const view = await working("正在读取 Mod 账本…", () => api.ShareLoadLedgers(paths));
    renderLedger(view, false);
  }
  on("share-ledger-analyze", async () => {
    const view = await working("正在对账…", () => api.ShareAnalyzeLedger(value("share-ledger-owner")));
    renderLedger(view, true);
  });
  for (const [id, kind, method, label] of [
    ["share-ledger-export","ledger","ShareExportLedger","已保存 Mod 账本"],
    ["share-ledger-report","report","ShareExportLedgerReport","已导出对账报告"]
  ]) {
    on(id, async () => {
      const out = await api.ShareChooseOutput(kind);
      if (!out) return;
      const result = await working("正在导出…", () => api[method](out, value("share-ledger-owner")));
      summarize(result,label);
    });
  }

  const missingDialog = get("share-missing-dialog");
  const people = get("share-missing-people");
  const selection = () => Array.from(people.querySelectorAll("input:checked"), (input) => input.value);
  function missingOptions() {
    const owners=selection();
    const mode=value("share-missing-mode");
    const range=value("share-missing-range");
    const limit=Math.max(1,Math.floor(Number(value("share-missing-limit"))) || 1);
    return {owners,mode,minimum:range==="common"?owners.length:range==="minimum"?limit:1,top:range==="top"?limit:0};
  }
  const missingColumns=[["Mod",200],["版本",75],["缺失人数",82],["缺失的人",230],["大小",90],["状态",106]];
  let missingTimer;
  let missingRevision=0;
  function refreshMissingPreview() {
    clearTimeout(missingTimer);
    const revision=++missingRevision;
    const options=missingOptions();
    const status=get("share-missing-summary");
    const button=get("share-missing-continue");
    button.disabled=true;
    status.textContent=options.owners.length ? "正在计算…" : "请选择接收人。";
    if (!options.owners.length) {
      buildTable(get("share-missing-preview"),missingColumns,false);
      return;
    }
    missingTimer=setTimeout(async()=>{
      try {
        const data=await api.SharePreviewMissing(value("share-ledger-owner"),options);
        if (revision!==missingRevision || !missingDialog.open) return;
        const bytes = options.mode === "person" && data.rows.length === data.total
          ? data.rows.reduce((sum, item) => sum + item.size * item.missing_people.length, 0) : data.bytes;
        const size = number.format(bytes/(1024*1024))+" MB";
        const manifest = options.mode === "manifest";
        const rows=data.rows.map(item=>[item.name || item.file_name || item.guid,item.version,item.missing_people.length,
          item.missing_people.join("、"),number.format(item.size),manifest ? "列入清单" : item.file_exists ? "可导出" : "本机文件未找到"]);
        buildTable(get("share-missing-preview"),missingColumns,false,rows);
        status.textContent = manifest ? "清单包含 " + data.total + " 个 Mod" : "将导出 " + data.available + "/" + data.total + " 个文件，约 " + size;
        button.disabled=data.total===0;
      } catch (error) {
        if (revision===missingRevision) status.textContent=String(error?.message || error);
      }
    },140);
  }
  on("share-ledger-missing", () => {
    if (!ledger || !analyzed) return;
    people.replaceChildren();
    const recipients=ledger.recipients || ledger.owners.filter((item) => item.holderId !== identity?.holder_id);
    for (const owner of recipients) {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = owner.key;
      box.checked = owner.missing === undefined || owner.missing>0;
      box.disabled = !box.checked;
      label.append(box, document.createTextNode(" " + owner.name + (owner.missing===undefined?"":" 缺 "+owner.missing+" 个")));
      people.append(label);
    }
    missingDialog.showModal();
    refreshMissingPreview();
  });
  for (const [id, state] of [["share-missing-all",true],["share-missing-none",false]]) {
    get(id).addEventListener("click", () => {
      people.querySelectorAll("input:enabled").forEach((input) => {input.checked = state;});
      refreshMissingPreview();
    });
  }
  people.addEventListener("change",refreshMissingPreview);
  get("share-missing-range").addEventListener("change", () => {
    const range = value("share-missing-range");
    get("share-missing-limit-field").hidden = !["minimum","top"].includes(range);
    get("share-missing-limit-label").textContent = range === "minimum" ? "最少缺失人数" : "最多导出的 Mod 数量";
    refreshMissingPreview();
  });
  get("share-missing-limit").addEventListener("input",refreshMissingPreview);
  get("share-missing-mode").addEventListener("change",refreshMissingPreview);
  get("share-missing-cancel").addEventListener("click", () => missingDialog.close());
  get("share-missing-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const options = missingOptions();
    if (!options.owners.length) {
      people.querySelector("input")?.focus();
      return;
    }
    missingDialog.close();
    run(async () => {
      const {mode}=options;
      const out = mode === "person" ? await api.ShareChooseFolder("选择按人打包导出目录")
        : await api.ShareChooseOutput(mode === "manifest" ? "missing-manifest" : "missing");
      if (!out) return;
      const result = await working("正在导出补齐文件…", () => api.ShareExportMissing(out,value("share-ledger-owner"),options), true);
      summarize(result,"已导出补齐文件");
    });
  });

  window.onionShareWorkflows = {refreshImport, loadLedgers};
})();

