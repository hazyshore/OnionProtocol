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
  let inventory, catalog, pickedCloud, pickedRequirement, plan, draft;
  let cloudChoices = {}, cloudSequence = 0;
  let environment;
  let requirements = [];
  let selected = new Set();
  let localAnchor;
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
    if (!inventory?.ready) report(inventory?.problem || "请先配置游戏目录。");
    else if (!inventory.scanned) report("插件目录未扫描。");
    else report("已扫描 " + records().length + " 个 DLL，其中 " + records().filter(problem).length + " 个存在问题。");
  }
  function problem(p) {return p.compatibility==="risk" || p.compatibility==="incompatible" || p.load==="failed";}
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
    const selection = retainSelection ? new Set(records().filter(p=>selected.has(p.id)).map(logicalPlugin)) : new Set();
    inventory = result.inventory;
    selected = new Set(records().filter(p=>selection.has(logicalPlugin(p))).map(p=>p.id));
    localAnchor = undefined;
    paintLocal();paintRequirements();refreshCloudChoices();
    const batch = result.batch;
    const state = {completed:"已完成",restored:"已恢复",rolled_back:"已回滚",partial:"部分完成"}[batch.status] || batch.status;
    report([label + " · " + state,...(batch.errors || []).slice(0,4)].join("\n"));
  }

  function localValues(p) {
    const deps = p.processMismatch ? "进程不匹配" : p.missing?.length ? "缺失 " + p.missing.length + " 项" : p.duplicates?.length ? "重复 GUID " + p.duplicates.length + " 项" : p.usedBy?.length ? p.usedBy.slice(0,3).join("、") + (p.usedBy.length > 3 ? " 等 " + p.usedBy.length + " 个" : "") : "正常";
    const kind = p.kind === "managed_unknown" && p.usedBy?.length ? "插件依赖库" : kinds[p.kind] || p.kind;
    return [p.enabled ? "启用" : "禁用",kind,p.name,p.guid || "—",p.version || "—",compatibility[p.compatibility] || "无法确认",loaded[p.load] || p.load,p.fileName,deps,p.relativePath];
  }
  function paintLocal() {
    const query = get("plugin-local-search").value.trim().toLowerCase();
    const mode = get("plugin-local-filter").value;
    const visible = records().filter(p => [p.name,p.guid,p.fileName,p.relativePath].some(value => (value || "").toLowerCase().includes(query)) &&
      (mode === "all" || mode === "enabled" && p.enabled || mode === "disabled" && !p.enabled || mode === "problem" && problem(p) || mode === p.kind));
    const sorted = get("plugin-local-table").querySelector("th[aria-sort]");
    if (sorted) {
      const column = sorted.cellIndex, order = sorted.getAttribute("aria-sort") === "ascending" ? 1 : -1;
      visible.sort((a,b) => collator.compare(localValues(a)[column],localValues(b)[column])*order);
    }
    selected = new Set([...selected].filter(id=>visible.some(p=>p.id===id)));
    const rows = document.createDocumentFragment();
    visible.forEach((p,i) => {
      const row = interactiveRow(selected.has(p.id), event => {
        if (event.shiftKey && localAnchor) {
          const start = visible.findIndex(item => item.id === localAnchor);
          if (start >= 0) for (const item of visible.slice(Math.min(start,i), Math.max(start,i)+1)) selected.add(item.id);
        } else if (event.ctrlKey || event.metaKey) {
          if (selected.has(p.id)) selected.delete(p.id); else selected.add(p.id);
        } else selected = new Set([p.id]);
        localAnchor = p.id;
        paintLocal();
      });
      row.title = p.path;
      const box = document.createElement("input");
      box.type = "checkbox";
      box.className = "plugin-switch";
      const pending = pendingToggles.get(logicalPlugin(p));
      box.checked = pending?.enabled ?? p.enabled;
      box.disabled = Boolean(pending);
      box.setAttribute("role","switch");
      box.setAttribute("aria-label","启用状态 " + p.name);
      box.onclick = event => {
        event.stopPropagation();
        void toggle(p, box).catch(e => report(failure(e)));
      };
      cell(row,"").append(box);
      for (const value of localValues(p).slice(1)) cell(row,value);
      rows.append(row);
    });
    localRows.replaceChildren(rows);
    const chosen = records().filter(p=>selected.has(p.id));
    const p = visible.find(item=>item.id===localAnchor && selected.has(item.id)) || chosen.at(-1);
    get("plugin-local-detail-title").textContent = p?.name || "选择一个物理 DLL 查看详情";
    detail("plugin-local-detail", p ? [
      "文件 "+p.path,p.sha256 && "SHA256 "+p.sha256,"类型 "+localValues(p)[1],p.author && "作者 " + p.author,p.description,p.error,
      p.extDataGuids?.length && "扩展数据 GUID "+p.extDataGuids.join("、"),p.configs?.length && "配置 "+p.configs.join("、"),
      ...(p.declarations || []).map(s=>["["+s.name+"]",s.guid,s.version,s.processes?.length && "  进程 "+s.processes.join("、"),s.website && "  主页 "+s.website,...(s.dependencies || []).map(d=>"  "+(d.kind==="soft"?"可选依赖":"硬依赖")+" "+d.guid+(d.minimumVersion?" ≥ "+d.minimumVersion:""))].filter(Boolean).join("\n")),
      p.missing?.length && "缺少硬依赖 "+p.missing.join("、"),p.duplicates?.length && "重复 GUID "+p.duplicates.join("、"),
      p.hardUsedBy?.length && "硬依赖此 DLL 的插件 "+p.hardUsedBy.join("、"),p.softUsedBy?.length && "软依赖此 DLL 的插件 "+p.softUsedBy.join("、"),
      p.assemblyReferences?.length && "程序集引用 "+p.assemblyReferences.join("、"),"兼容性 "+(compatibility[p.compatibility] || "无法确认"),...(p.issues || []),
      "最近加载 "+(loaded[p.load] || p.load),p.logPath && "加载日志 "+p.logPath,p.loadMessage
    ].filter(Boolean).join("\n") : "");
    get("plugin-enable").disabled = !chosen.some(p=>!p.enabled);
    get("plugin-disable").disabled = !chosen.some(p=>p.enabled);
    get("plugin-archive").disabled = !p;
    get("plugin-open-config").disabled = !p?.configs?.length;
    get("plugin-reveal-file").disabled = !p;
    get("plugin-open-website").disabled = !p?.declarations?.some(decl=>decl.website);
    get("plugin-copy-guid").disabled = !p?.guid;
  }
  function browseLink(raw) {
    if (!raw) return;
    const link = new URL(raw);
    if (!["https:","http:"].includes(link.protocol) || link.username || link.password) throw new Error("外部地址无效。");
    window.runtime?.BrowserOpenURL?.(link.href);
  }
  const currentRecord = () => records().find(p=>selected.has(p.id) && p.id===localAnchor) || records().filter(p=>selected.has(p.id)).at(-1);
  async function toggle(p, box) {
    if (busy || pendingToggles.has(logicalPlugin(p))) {box.checked = p.enabled;return;}
    const enabled = !p.enabled;
    const depends = !enabled && Boolean(p.usedBy?.length);
    if (depends) {
      box.checked = p.enabled;
      if (!(await confirm("禁用插件", "使用该文件的插件："+p.usedBy.join("、")))) return;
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
    if (!chosen.length) return;
    const title = {enable:"启用插件",disable:"禁用插件",archive:"归档移除"}[action];
    const dependents = action === "enable" ? [] : [...new Set(chosen.flatMap(p=>p.usedBy || []))];
    let options = {configs:false};
    if (action === "archive" || dependents.length) {
      options = await confirm(title, ["所选 DLL 数量 "+chosen.length,
        action === "archive" && "文件将移入游戏目录的插件备份区。",
        dependents.length && "使用该文件的插件："+dependents.join("、")].filter(Boolean).join("\n"), action === "archive");
      if (!options) return;
    }
    const result = await working(title, ()=>api.PluginChange(game.value,action,chosen.map(p=>p.id),options.configs,Boolean(dependents.length)));
    useResult(result,title);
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
  function paintCloud() {
    const query = get("plugin-cloud-search").value.toLowerCase().trim();
    const rows = document.createDocumentFragment();
    let picked, count = 0;
    for (const pkg of packages().slice().sort((a,b)=>collator.compare(a.name,b.name))) {
      const searchFields = [pkg.package_id,pkg.primary_guid,pkg.name,pkg.author,pkg.description,pkg.website,pkg.source_url,
        ...(pkg.releases || []).flatMap(r=>[...(r.guids || []),...(r.owned_paths || [])])];
      if (query && !searchFields.some(value=>(value || "").toLowerCase().includes(query))) continue;
      const entries = cloudEntries(pkg);
      if (!entries.length) continue;
      count++;
      const local = cloudChoices[pkg.package_id];
      const latestStable = entries.find(stable);
      const target = entries.find(item=>item.id===chosenTargets.get(pkg.package_id)) || latestStable ||
        entries.find(item=>downloadable(item.release)) || entries.find(item=>item.release.status!=="hidden") || entries[0];
      const {release} = target;
      const active = pkg.package_id===pickedCloud;
      const row = interactiveRow(active,()=>{pickedCloud=pkg.package_id;paintCloud();});
      for (const value of [pkg.name,local.version || "未安装",release.version,cloudChannels[release.channel],cloudSize(release.artifact.size),releaseStatuses[release.status]]) cell(row,value);
      rows.append(row);
      if (active) picked = {pkg,local,entries,target,latestStable};
    }
    cloudRows.replaceChildren(rows);
    if (!picked) pickedCloud = undefined;
    report(picked?.pkg.name || "选择一个云端插件查看版本详情",get("plugin-cloud-detail-title"));
    cloudTarget.replaceChildren(...(picked?.entries || []).map(({release,installed,id})=>{
      const marks = [id===picked.latestStable?.id && "最新稳定版",installed && "当前已安装"].filter(Boolean);
      const option = new Option([release.version,cloudChannels[release.channel],releaseStatuses[release.status],...marks].join(" · "),id);
      option.disabled = !downloadable(release);
      return option;
    }));
    cloudTarget.value = picked?.target.id || "";
    cloudTarget.disabled = !picked;
    const release = picked?.target.release;
    const action = cloudActions[picked?.target.action];
    const pkg = picked?.pkg;
    report(picked ? "本地版本 "+(picked.local.version || "未安装")+" · 目标版本 "+release.version+" · "+action : "",get("plugin-cloud-version-summary"));
    detail("plugin-cloud-detail",picked ? [
      "作者 "+(cloudText(pkg.author) || "—"),"许可证 "+(pkg.license || "—"),"GUID "+(release.guids || []).join("、"),
      "依赖",...(release.dependencies || []).map(d=>"  "+d.guid+" · "+(d.kind==="soft"?"软依赖":"硬依赖")+(d.minimum_version?" ≥ "+d.minimum_version:"")),
      "",cloudText(pkg.description),"",cloudNotes(release.changelog)
    ].join("\n").trim() : "");
    const install = get("plugin-cloud-install");
    install.textContent = action || "安装所选版本";
    install.disabled = !downloadable(release) || !inventory?.scanned || !catalog?.serviceEnabled;
    install.title = catalog && !catalog.serviceEnabled ? catalog.announcement || "云端下载服务暂不可用" : "";
    get("plugin-cloud-restore").disabled = !picked?.local.version || !inventory?.ready;
    get("plugin-cloud-homepage").disabled = !/^https?:\/\//i.test(pkg?.website || "");
    get("plugin-cloud-source").disabled = !/^https?:\/\//i.test(pkg?.source_url || "");
    if (catalog) report(["显示 "+count+" 个插件",catalog.cached?"已验签缓存":"在线索引",catalog.announcement].filter(Boolean).join(" · "),get("plugin-cloud-status"));
    updateEnvironment();
  }
  function refreshCloudChoices() {
    if (!catalog) {paintCloud();return;}
    const sequence = ++cloudSequence;
    void api.PluginCloudChoices(game.value).then(choices=>{
      if (sequence !== cloudSequence) return;
      cloudChoices = choices || {};
      paintCloud();
    }).catch(error=>report(failure(error),get("plugin-cloud-status")));
  }
  async function loadCloud(force) {
    catalog = await working("正在刷新云端插件库",()=>api.PluginCloudRefresh(force));
    refreshCloudChoices();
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
  get("plugin-cloud-search").oninput = paintCloud;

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
        report("推荐环境："+(items.length-issues.length)+"/"+items.length+" 个组件正常 · 核心异常 "+issues.filter(item=>item.importance==="core").length+" · 全部异常 "+issues.length,envStatus);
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
      const state = !inventory?.scanned ? "插件目录未扫描" : present.has(r.guid.toLowerCase()) ? "已安装" : "缺失";
      const row = interactiveRow(pickedRequirement===i,()=>{
        pickedRequirement=i;
        requirementRows.querySelector('tr[aria-selected="true"]')?.setAttribute("aria-selected","false");
        row.setAttribute("aria-selected","true");
        paintRequirementActions(present);
      });
      row.title = r.cards.join("\n");
      row.ondblclick = () => {if (!reportDialog.open) showReport("引用卡片 · "+r.guid,r.cards.join("\n"));};
      for (const value of [r.guid,r.kind==="explicit"?"明确":"推测",state,r.cards.length]) cell(row,value);
      batch.append(row);
    });
    requirementRows.replaceChildren(batch);
    paintRequirementActions(present);
  }
  function paintRequirementActions(present) {
    for (const id of ["plugin-requirements-remove","plugin-requirements-reveal","plugin-requirements-copy"]) get(id).disabled=!requirements[pickedRequirement];
    get("plugin-requirements-export").disabled = !inventory?.scanned || !requirements.some(r=>r.kind==="explicit"&&!present.has(r.guid.toLowerCase()));
  }
  const reqStatus = get("plugin-requirements-status");
  page.addEventListener("onion:plugin-queue",()=>{requirements=[];pickedRequirement=undefined;paintRequirements();});
  async function checkCards() {
    if (!queue.paths().length) {report("请先从卡片浏览器添加卡片。",reqStatus);return;}
    const result = await working("检查卡片插件依赖",()=>api.PluginCheckCards(game.value,queue.paths()));
    requirements = result.rows || [];pickedRequirement=undefined;paintRequirements();
    report(["检查完成 · "+requirements.length+" 个依赖项",...(result.warnings || []).slice(0,3)].join(" · "),reqStatus);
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
  async function capability() {
    uploadEnabled = await api.PluginSubmissionReady();
    uploadChecked = true;
    report(uploadEnabled ? "上传服务已开放。插件提交后进入人工审核。" : "插件上传服务尚未开放。可先预览审核包。",uploadStatus);
    submissionState();
  }
  on("plugin-submission-recheck",capability,uploadStatus);
  on("plugin-submission-choose",async()=>{
    const folder=await api.PluginChooseSource(true);
    if (!folder) return;
    draft = await working("扫描插件投稿目录",()=>api.PluginPrepareUpload(game.value,folder));
    get("plugin-submission-directory").value = draft.directory;
    detail("plugin-submission-detail", [...draft.items.map(p=>p.name+" · "+(p.game || draft.game).toUpperCase()+" · "+p.guids.join("、")+" · "+p.versions.join("、")+" · "+bytes(p.size)),
      ...(draft.ignored || []).map(name=>"跳过 "+name)].join("\n"));
    get("plugin-submission-agreement").checked = false;
    submissionState();
  },uploadStatus);
  get("plugin-submission-agreement").onchange = submissionState;
  on("plugin-submission-submit", async()=>{
    if (!draft || !uploadEnabled || !get("plugin-submission-agreement").checked) return;
    if (!(await confirm("确认提交审核","将提交 "+draft.items.length+" 个插件审核包。云端已有的版本会自动跳过。"))) return;
    const result = await working("上传插件审核包",()=>api.PluginUpload(draft.id,true));
    const ids = result.ids || [];
    const summary = ["已提交 "+ids.length+" 个版本，跳过 "+result.skipped+" 个。",...ids,...(result.warnings || [])].join("\n");
    report(summary,uploadStatus);
    if (ids.length || result.warnings?.length) showReport("插件投稿结果",summary,ids.join("\n"));
    if (!result.warnings?.length) {draft=undefined;submissionState();}
  },uploadStatus);

  on("plugin-scan",async()=>{inventory=await working("扫描本地插件",()=>api.PluginScan(game.value));selected.clear();inventoryStatus();paintLocal();paintRequirements();refreshCloudChoices();});
  on("plugin-open-dir",()=>api.PluginOpen(game.value,"","directory"));
  on("plugin-install",async()=>prepare(await api.PluginChooseSource(false)));
  page.addEventListener("onion:plugin-package-drop",({detail:paths})=>{void prepare(paths[0]).catch(error=>report(failure(error)));});
  on("plugin-enable",()=>change("enable"));
  on("plugin-disable",()=>change("disable"));
  on("plugin-archive",()=>change("archive"));
  on("plugin-reveal-file",()=>api.PluginOpen(game.value,currentRecord()?.id,"file"));
  on("plugin-open-config",()=>api.PluginOpen(game.value,currentRecord()?.id,"config"));
  on("plugin-copy-guid",()=>window.runtime?.ClipboardSetText?.(currentRecord()?.guid));
  on("plugin-open-website",()=>browseLink(currentRecord()?.declarations?.find(d=>d.website)?.website));
  get("plugin-local-search").oninput=paintLocal;
  get("plugin-local-filter").onchange=paintLocal;
  get("plugin-local-table").querySelectorAll("th button").forEach(button=>button.addEventListener("click",paintLocal));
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
    draft=undefined;get("plugin-submission-directory").value="";detail("plugin-submission-detail","游戏已切换，请重新选择插件目录。");submissionState();
    cloudSequence++;
    cloudChoices={};chosenTargets.clear();inventory=undefined;
    paintLocal();paintCloud();paintRequirements();
    void readInventory().catch(error=>report(failure(error)));
  };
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
