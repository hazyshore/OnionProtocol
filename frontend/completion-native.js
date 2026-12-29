(() => {
  const api=window.onionDesktopApp;
  if (!api?.CompletionCheck) return;

  const {get,page,addNativeCards,cards,pathKey,cardFilter,setQueueStatus,setQueueBusy}=window.onionCompletionUI;
  const number=new Intl.NumberFormat("zh-CN");
  const collator=new Intl.Collator("zh-CN",{numeric:true});
  const sizeFormatter=new Intl.NumberFormat("zh-CN",{maximumFractionDigits:1});
  const table=get("completion-result-rows");
  const scope=get("completion-scope");
  const view=get("completion-view");
  const frame=get("completion-table-frame");
  const inspector=get("completion-inspector");
  const action=get("completion-action");
  const pageSize=50;
  const localNames={installed:"已安装",available:"仓库可补",guid_only:"GUID 命中需确认",version_mismatch:"版本不匹配",not_found:"仓库未找到",
    shader_installed:"Shader 已安装",shader_builtin:"游戏内置 Shader",shader_repository_available:"Shader 仓库有",shader_unmatched:"Shader 来源未匹配",
    downloaded:"已下载",downloaded_to_repository:"已下载到仓库",downloaded_to_card:"已保存到卡片目录"};
  const cloudNames={unchecked:"未检查",not_listed:"未收录",available:"云端可补",shader_available:"云端 Shader 可补",multiple:"多候选待确认",downloaded:"已下载"};
  const installedStates=new Set(["installed","shader_installed","shader_builtin","downloaded"]);
  const copyStates=new Set(["available","guid_only","shader_repository_available","downloaded_to_repository"]);
  const missingGUIDStates=new Set(["not_found","guid_only","version_mismatch"]);
  const cloudStates=new Set(["available","shader_available","multiple"]);
  const isMissing=row=>!installedStates.has(row.local);
  const canCopy=row=>copyStates.has(row.local);
  const canQuery=row=>missingGUIDStates.has(row.local) || row.local==="shader_unmatched";
  const canRetry=row=>row.cloudPending && canQuery(row);
  const canDownload=row=>canQuery(row) && Boolean(row.candidates?.length);
  const canExport=row=>row.guid && missingGUIDStates.has(row.local);
  const localReview=row=>row.local==="guid_only" || row.local==="version_mismatch";
  const needsReview=row=>row.cloud==="multiple" || localReview(row);
  const filters={all:()=>true,missing:isMissing,available:canCopy,not_found:row=>row.local==="not_found",
    cloud_available:row=>cloudStates.has(row.cloud),cloud_checked:row=>!row.cloudPending && row.cloud!=="unchecked",
    cloud_pending:canRetry,installed:row=>!isMissing(row),review:needsReview};
  const operationNames={"completion-copy":"从本地仓库补齐","completion-cloud-check":"检查云端",
    "completion-cloud-retry":"仅重试未完成项","completion-download":"下载云端 Mod","completion-export":"导出仍缺失清单"};
  const idOf=row=>row.shader || row.guid;
  const nameOf=row=>row.name || idOf(row) || "未知 Mod";
  const rowsOf=item=>item.members || [item];
  let index;
  let report;
  let reportRevision=0;
  let busy=false;
  let selected=new Set();
  let anchor;
  let inspected;
  let filter="missing";
  let resultPage=0;
  let sort;
  let matches=[];
  let groups=[];
  let displayed=[];
  let baseCount=0;
  let inGroups=false;
  let missingCards=0;

  page.dataset.native="true";

  function element(tag,text,className) {
    const item=document.createElement(tag);
    if (text) item.textContent=text;
    if (className) item.className=className;
    return item;
  }
  function note(text,error=false) {
    const panel=get("completion-result-feedback");
    panel.textContent=text;
    panel.hidden=!text;
    panel.classList.toggle("completion-error",error);
  }
  const cloudAdvice={
    disabled:"请在云端设置中启用云端补全，再试一次。",
    missing_key:"尚未填写会员 Key。请在云端设置中粘贴完整的 Key，点击「检查会员状态」确认后再试。",
    invalid_key:"会员 Key 验证失败。请在云端设置中重新粘贴完整的 Key，点击「检查会员状态」确认后再试。",
    inactive_key:"会员 Key 已停用或被撤销，请联系服务管理员。",
    device_limit:"会员 Key 绑定的设备已达上限。如更换过设备或系统，请联系管理员重置绑定。",
    device_identity:"云端未收到设备标识。请重启软件后再试。",
    access_denied:"云端拒绝访问。请检查会员状态和设备绑定，确认当前账号有访问权限。",
    quota:"下载额度已用完。请查看会员状态，等额度恢复后再试。",
    rate_limited:"请求过于频繁，请稍后再试。",
    ticket_expired:"下载凭证已过期。请重新检查云端后再下载。",
    endpoint:"找不到云端接口。请核对云端设置中「高级设置」下的服务地址。",
    request:"云端无法处理这批依赖。请检查软件版本，重试后仍有问题可将详情发给管理员。",
    server:"云端服务暂时不可用，请稍后再试。",
    dns:"无法解析云端服务地址。请检查网络、DNS 和代理设置。",
    tls:"无法建立安全连接。请核对系统时间和网络代理设置。",
    timeout:"云端响应超时。请检查网络连接，稍后再试。",
    connection_refused:"云端连接被拒绝。请检查服务地址、代理或防火墙设置。",
    network:"无法连接云端。请检查网络和代理设置后重试。",
    response:"云端返回的数据无法识别。请核对服务地址，稍后再试。",
    unknown:"云端请求失败。请稍后重试，若仍然失败可将详情发给管理员。"
  };
  const settingsIssues=new Set(["disabled","missing_key","invalid_key","inactive_key","device_limit","access_denied","quota","endpoint","response"]);
  function showOutcome(title,stats,{issues=[],warnings=[],canceled=false,savedFolders=[]}={}) {
    const panel=get("completion-result-feedback");
    note("");
    const heading=element("div",null,"completion-outcome");
    const failed=issues.length || warnings.length;
    heading.append(element("strong",title,failed && !canceled?"completion-error":""),element("span",stats,"completion-note"));
    if (issues.some(issue=>settingsIssues.has(issue.kind))) {
      const button=element("button","打开云端设置","completion-button");
      button.type="button";
      button.addEventListener("click",()=>{
        get("completion-settings").click();
        requestAnimationFrame(()=>{
          settings.scrollIntoView({block:"center"});
          (enabled.checked?token:enabled).focus({preventScroll:true});
        });
      });
      heading.append(button);
    }
    if (savedFolders.length) {
      const recent=element("button","查看本次下载","completion-button");
      recent.type="button";
      recent.onclick=()=>openHistory(true);
      heading.append(recent);
    }
    panel.append(heading);
    for (const dir of savedFolders) panel.append(folderLink("保存至",dir));
    const advice=issue=>cloudAdvice[issue.kind] || cloudAdvice.unknown;
    const primary=issues.find(issue=>settingsIssues.has(issue.kind)) || issues[0];
    if (primary) panel.append(element("p",advice(primary),"completion-advice"));
    else if (warnings.length) panel.append(element("p",warnings[0],"completion-advice"));
    if (failed) {
      const details=element("details");
      details.append(element("summary","查看详情"));
      details.addEventListener("toggle",()=>{
        if (!details.open || details.querySelector("pre")) return;
        const lines=issues.map(issue=>[
          advice(issue),issue.status?"HTTP "+issue.status:"",issue.code,
          issue.count>1?"共 "+number.format(issue.count)+" 次":"",issue.dependencies?.join("、")
        ].filter(Boolean).join(" · "));
        details.append(element("pre",lines.concat(warnings).join("\n")));
      });
      panel.append(details);
    }
    panel.hidden=false;
    panel.scrollTop=0;
  }
  function showCloudCheck({total,checked,available,canceled,issues=[]}) {
    const title=canceled?"云端检查已取消":!checked?"云端检查失败":checked<total?"云端检查部分完成":"云端检查完成";
    const stats=[checked?"已检查 "+number.format(checked)+" 条":"",
      checked?"云端可补 "+number.format(available)+" 条":"",
      checked<total?number.format(total-checked)+" 条未完成，已保留原检查结果":""];
    showOutcome(title,stats.filter(Boolean).join(" · "),{issues,canceled});
  }
  async function run(callback) {
    try {return await callback();}
    catch (error) {note(String(error?.message || error),true);}
  }
  function allRows() {return report?.rows || [];}
  function visibleCardRows() {
    const path=cardFilter();
    return path ? allRows().filter(row=>pathKey(row.cardPath)===path) : allRows();
  }
  function operationScope() {
    const selectedOnly=scope.value==="selected";
    const restricted=selectedOnly || Boolean(cardFilter());
    const rows=selectedOnly ? allRows().filter(row=>selected.has(row.id)) : visibleCardRows();
    return {rows,ids:restricted?rows.map(row=>row.id):[],restricted};
  }

  function recommendation(rows) {
    if (!report) return ["",index?.ready?"等待检查卡片":"等待准备索引"];
    if (scope.value==="selected" && !rows.length) return ["","勾选要处理的 Mod，再选择补齐操作。"];
    const missing=rows.filter(isMissing).length;
    if (!missing) return ["",rows.length?"当前范围没有缺失项。":"当前范围没有依赖记录。"];
    const status=number.format(missing)+" 条缺失记录。";
    const local=rows.filter(canCopy).length;
    if (local) return ["completion-copy",status+"其中 "+number.format(local)+" 条可以从本地仓库补齐。"];
    if (rows.some(canRetry)) return ["completion-cloud-retry",status+"重试时会跳过已检查成功的记录。"];
    if (rows.some(row=>canQuery(row) && row.cloud==="unchecked")) return ["completion-cloud-check",status+"检查云端，看看剩余 Mod 能否下载。"];
    const cloud=rows.filter(canDownload).length;
    if (cloud) return ["completion-download",status+"其中 "+number.format(cloud)+" 条可以从云端补齐。"];
    if (rows.some(canExport)) return ["completion-export",status+"可导出清单，留待手动查找。"];
    return ["",status+"目前没有可补齐的文件。"];
  }
  function selectionUI() {
    const selecting=scope.value==="selected";
    get("completion-table").dataset.selecting=String(selecting);
    let total=0;
    let checked=0;
    for (const [offset,item] of displayed.entries()) {
      const members=rowsOf(item);
      const count=members.filter(row=>selected.has(row.id)).length;
      const checkbox=table.rows[offset].querySelector("input");
      checkbox.checked=count===members.length;
      checkbox.indeterminate=count>0 && count<members.length;
      checkbox.disabled=busy || !selecting;
      total+=members.length;
      checked+=count;
    }
    const selectPage=get("completion-select-page");
    selectPage.disabled=busy || !selecting || !total;
    selectPage.checked=Boolean(total && checked===total);
    selectPage.indeterminate=checked>0 && checked<total;
    const label=inGroups?number.format(groups.length)+" 组 · "+number.format(matches.length)+" 条卡片记录"
      :"显示 "+number.format(matches.length)+" / "+number.format(baseCount)+" 条";
    get("completion-result-count").textContent=label+(selecting?" · 已勾选 "+number.format(selected.size)+" 条":" · 点击 Mod 名称查看详情");
  }
  function controls() {
    const queue=cards();
    const hasCards=Boolean(queue.length);
    const current=!index?.ready?"index":report?"results":"queue";
    for (const name of ["index","queue","results"]) get("completion-"+name+"-step").dataset.currentStep=String(current===name);
    const active=index?.ready && !busy;
    get("completion-history-open").disabled=busy;
    get("completion-build").disabled=busy || !index?.configured;
    get("completion-build").classList.toggle("completion-primary",Boolean(!index?.ready && index?.configured && !busy));
    get("completion-settings").classList.toggle("completion-primary",Boolean(index && !index.configured && !busy));
    get("completion-check").disabled=!active || !hasCards;
    get("completion-check").classList.toggle("completion-primary",Boolean(active && hasCards && !report));
    get("completion-add-files").classList.toggle("completion-primary",Boolean(active && !hasCards));
    get("completion-check").textContent=report?"重新检查":queue.length>12?"检查全部卡片":"检查卡片";
    get("completion-queue-status").textContent=!index?.ready?"索引就绪后即可检查":report
      ?"队列 "+number.format(queue.length)+" 张 · "+number.format(missingCards)+" 张有缺失"
      :hasCards?number.format(queue.length)+" 张已加入，可以检查":"添加 PNG 卡片或包含卡片的文件夹。";
    for (const id of ["completion-add-files","completion-pick-files","completion-add-folder","completion-game-source","completion-settings","completion-manage","completion-more"]) get(id).disabled=busy;
    setQueueBusy(busy);

    const {rows}=operationScope();
    const available={"completion-copy":rows.some(canCopy),"completion-cloud-check":rows.some(canQuery),"completion-cloud-retry":rows.some(canRetry),
      "completion-download":rows.some(canDownload),"completion-export":allRows().some(canExport)};
    const [next,summary]=recommendation(rows);
    for (const [id,enabled] of Object.entries(available)) {
      get(id).disabled=busy || !enabled;
      get(id).hidden=id===next || (id==="completion-cloud-retry" && !enabled);
    }
    get("completion-result-actions").hidden=!report;
    const primary=get("completion-next");
    primary.hidden=!next;
    primary.disabled=busy || !available[next];
    primary.dataset.action=next;
    const label=operationNames[next] || "";
    if (primary.textContent!==label) primary.textContent=label;
    if (get("completion-results-summary").textContent!==summary) get("completion-results-summary").textContent=summary;
    scope.options[0].textContent=cardFilter()?"当前卡片":"全部卡片";
    scope.disabled=busy;
    selectionUI();
  }
  async function refreshIndex() {
    index=await api.CompletionIndex();
    const badge=get("completion-index-state");
    badge.hidden=false;
    badge.dataset.tone=index.ready?"installed":"manual";
    badge.textContent=index.ready?"已就绪":index.configured?"待建立":"未配置";
    const time=index.updated>0 ? new Date(index.updated*1000).toLocaleString("sv-SE").slice(0,16) : "时间未知";
    get("completion-stage").textContent=index.ready ? number.format(index.count)+" 个 Mod · 更新于 "+time
      :index.configured?"建立索引后即可检查卡片。":"请先配置游戏 Mods 或 Mod 仓库目录。";
    get("completion-build").textContent=index.ready?"重建索引":"建立索引";
    controls();
  }

  const progress=get("completion-cloud-progress");
  const progressStatus=get("completion-cloud-progress-message");
  const cancelButton=get("completion-cloud-cancel");
  const progressRow=get("completion-cloud-progress-row");
  let cancelLocal;
  cancelButton.addEventListener("click",()=>{
    cancelButton.disabled=true;
    progressStatus.textContent="正在取消…";
    if (cancelLocal) { cancelLocal(); return; }
    void run(()=>api.ModRepositoryCancel());
  });
  async function working(title,callback,cancel) {
    if (busy) return;
    busy=true;
    cancelLocal=cancel;
    controls();
    note("");
    progressRow.hidden=false;
    cancelButton.disabled=false;
    progress.removeAttribute("value");
    progressStatus.textContent=title;
    let active=true;
    let polling=false;
    const timer=cancel ? null : setInterval(async()=>{
      if (polling || cancelButton.disabled || cancelLocal) return;
      polling=true;
      try {
        const state=await api.ModRepositoryProgress();
        if (!active || cancelButton.disabled || cancelLocal || !state.phase) return;
        const hasTotal=state.total>0;
        if (hasTotal) {
          progress.max=state.total;
          progress.value=state.current;
        } else progress.removeAttribute("value");
        const count=hasTotal?number.format(state.current)+" / "+number.format(state.total):"";
        const status=[state.phase,count,state.file].filter(Boolean).join(" · ");
        if (progressStatus.textContent!==status) progressStatus.textContent=status;
      } catch {} finally {polling=false;}
    },175);
    try {return await callback();}
    finally {
      active=false;
      cancelLocal=null;
      clearInterval(timer);
      progressRow.hidden=true;
      busy=false;
      controls();
    }
  }

  function workingReport(title,callback) {
    return working(title,async()=>{
      const result=await callback();
      const first=result.report || result;
      const revision=reportRevision;
      let canceled=false;
      cancelLocal=()=>{canceled=true;};
      try {
        await window.onionReadCompletionReport(first,(loaded,total)=>{
          if (canceled || revision!==reportRevision) throw new Error("已停止加载结果，请重新检查卡片。已完成的文件操作会保留。");
          progress.max=total;
          progress.value=loaded;
          progressStatus.textContent="正在加载依赖记录 · "+number.format(loaded)+" / "+number.format(total);
        });
        return result;
      } catch (error) {
        // The backend has already committed this operation. Never act on a
        // previous report or on a partially received selection.
        resetReport();
        throw error;
      }
    });
  }

  function setReport(value) {
    report=value;
    const missing=new Map();
    for (const row of allRows()) {
      const path=pathKey(row.cardPath);
      missing.set(path,(missing.get(path)||0)+Number(isMissing(row)));
    }
    missingCards=Array.from(missing.values()).filter(Boolean).length;
    setQueueStatus(Boolean(report),missing);
    paint();
  }
  function resetReport() {
    if (get("completion-result-feedback").querySelector(".completion-outcome")) note("");
    reportRevision++;
    selected.clear();
    anchor=inspected=undefined;
    resultPage=0;
    setReport(undefined);
  }

  function groupRows(rows) {
    const grouped=new Map();
    for (const row of rows) {
      const key=JSON.stringify([row.game,idOf(row),row.category,row.slot,row.localSlot,row.property,row.source,row.local,row.cloud,row.cloudPending,
        row.modPath,row.copyDirectory,row.downloadDirectory,row.diagnostic,row.candidates?.map(file=>file.id)]);
      const existing=grouped.get(key);
      if (existing) existing.members.push(row);
      else grouped.set(key,{...row,members:[row]});
    }
    return [...grouped.values()];
  }
  function cardLabel(item) {
    return item.members ? number.format(new Set(item.members.map(row=>pathKey(row.cardPath))).size)+" 张卡片" : item.card;
  }
  function sortValue(item,key) {
    if (key==="card") return item.members ? String(item.members.length) : item.card;
    if (key==="identifier") return idOf(item);
    if (key==="local") return localNames[item.local] || item.local;
    if (key==="cloud") return cloudLabel(item);
    return nameOf(item);
  }
  function localTone(item) {
    if (localReview(item)) return "manual";
    if (canCopy(item)) return "available";
    return isMissing(item)?"missing":"installed";
  }
  function cloudLabel(item) {
    const name=cloudNames[item.cloud] || item.cloud;
    if (!item.cloudPending) return name;
    return item.cloud==="unchecked"?"检查未完成":"未完成 · 上次"+name;
  }
  function cloudTone(item) {
    if (item.cloudPending) return "manual";
    if (item.cloud==="multiple") return "manual";
    if (item.cloud==="downloaded") return "installed";
    return cloudStates.has(item.cloud)?"available":"";
  }
  function badge(text,tone) {
    const node=element("span",text,"completion-state");
    node.dataset.tone=tone;
    return node;
  }
  function buildRow(item) {
    const row=document.createElement("tr");
    row.dataset.id=item.id;
    row.dataset.inspected=String(inspected===item.id);
    const check=row.insertCell();
    check.className="completion-check-cell";
    const checkbox=element("input");
    checkbox.type="checkbox";
    checkbox.setAttribute("aria-label","勾选 "+nameOf(item)+" · "+cardLabel(item));
    check.append(checkbox);
    const mod=row.insertCell();
    const name=element("button",nameOf(item),"completion-name");
    name.type="button";
    name.title="查看依赖详情";
    const id=element("code",idOf(item),"completion-identifier");
    id.title=idOf(item);
    mod.append(name,id);
    const card=row.insertCell();
    card.title=item.members?cardLabel(item):item.cardPath;
    card.append(element("span",cardLabel(item)),element("span",item.game.toUpperCase(),"completion-meta"));
    row.insertCell().append(badge(localNames[item.local] || item.local,localTone(item)));
    row.insertCell().append(badge(cloudLabel(item),cloudTone(item)));
    return row;
  }
  function paint() {
    const source=visibleCardRows();
    baseCount=source.length;
    const query=get("completion-search").value.trim().toLowerCase();
    matches=source.filter(row=>filters[filter](row) && (!query || [row.name,row.guid,row.shader,row.card,row.cardPath].some(value=>value?.toLowerCase().includes(query))));
    const allowGrouping=cards().length>12 && !cardFilter();
    inGroups=allowGrouping && view.value==="group";
    get("completion-view-label").hidden=!allowGrouping;
    groups=inGroups ? groupRows(matches) : matches;
    if (sort) groups.sort((left,right)=>collator.compare(sortValue(left,sort.key),sortValue(right,sort.key))*(sort.direction==="ascending"?1:-1));
    const pages=Math.max(1,Math.ceil(groups.length/pageSize));
    resultPage=Math.min(resultPage,pages-1);
    displayed=groups.slice(resultPage*pageSize,(resultPage+1)*pageSize);
    if (!displayed.some(item=>item.id===inspected)) inspected=undefined;
    table.replaceChildren(...displayed.map(buildRow));
    get("completion-result-toolbar").hidden=!report;
    get("completion-result-footer").hidden=!report;
    get("completion-table").hidden=!displayed.length;
    const empty=get("completion-empty-results");
    empty.hidden=Boolean(displayed.length);
    empty.textContent=report?"没有符合当前筛选条件的 Mod。":"检查完成后，这里会列出缺失的 Mod。";
    get("completion-result-pager").hidden=pages===1;
    get("completion-result-page").textContent=(resultPage+1)+" / "+pages;
    get("completion-result-prev").disabled=resultPage===0;
    get("completion-result-next").disabled=resultPage+1===pages;
    get("completion-more-filters").dataset.active=String(!["all","missing","available","cloud_available"].includes(filter));
    for (const button of page.querySelectorAll("[data-completion-filter]")) {
      const key=button.dataset.completionFilter;
      button.setAttribute("aria-pressed",String(key===filter));
      const label=button.querySelector("span");
      if (label) label.textContent=number.format(source.filter(filters[key]).length);
    }
    for (const button of page.querySelectorAll("[data-sort]")) {
      if (sort?.key===button.dataset.sort) button.parentElement.setAttribute("aria-sort",sort.direction);
      else button.parentElement.removeAttribute("aria-sort");
    }
    page.querySelector('[data-sort="card"]').textContent=inGroups?"涉及卡片":"所属卡片";
    get("completion-sort-guid").setAttribute("aria-pressed",String(sort?.key==="identifier"));
    renderInspector();
    controls();
  }

  function renderInspector() {
    const item=displayed.find(row=>row.id===inspected);
    inspector.hidden=!item;
    if (!item) return;
    const detail=element("section");
    detail.append(element("h3",nameOf(item)),element("code",idOf(item),"completion-identifier"));
    const card=element("p","来源卡片 · "+cardLabel(item)+" · "+item.game.toUpperCase());
    card.title=item.members?item.members.slice(0,5).map(row=>row.card).join("、"):item.cardPath;
    detail.append(card);
    const fields=[item.category&&"分类 "+item.category,item.slot&&"槽位 "+item.slot,item.localSlot&&"本地槽位 "+item.localSlot,item.property&&"属性 "+item.property].filter(Boolean);
    if (fields.length) detail.append(element("p",fields.join(" · "),"completion-note"));
    const origin={scene_modid:"场景本体",scene_embedded_kkex:"内嵌角色"}[item.source];
    if (origin) detail.append(element("p","来源 · "+origin,"completion-note"));
    if (item.shader && item.materials) detail.append(element("p","MaterialEditor Shader · "+item.materials+" 个材质"+(item.samples?.length?" · "+item.samples.join("、"):""),"completion-note"));

    const local=element("section");
    local.append(element("h3","本地匹配"),badge(localNames[item.local] || item.local,localTone(item)));
    if (item.diagnostic) local.append(element("p",item.diagnostic,"completion-note"));
    if (item.modPath) local.append(element("p",item.modPath,"completion-note"));
    if (item.copyDirectory) local.append(element("p","目标目录 · "+item.copyDirectory,"completion-note"));

    const cloud=element("section");
    cloud.append(element("h3","云端候选"),badge(cloudLabel(item),cloudTone(item)));
    if (item.candidates?.length) {
      const files=element("ul");
      for (const file of item.candidates) {
        files.append(element("li",[file.name,file.version,file.author,formatSize(file.size)].filter(Boolean).join(" · ")));
      }
      cloud.append(files);
      if (item.downloadDirectory) cloud.append(element("p",(canDownload(item)?"默认下载到 ":"保存至 ")+item.downloadDirectory,"completion-note"));
      else if (canDownload(item)) cloud.append(element("p","下载前选择保存位置","completion-note"));
      if (canDownload(item)) {
        const download=element("button",item.candidates.length>1?"选择候选":"下载此依赖","completion-button");
        download.type="button";
        download.disabled=busy;
        download.addEventListener("click",()=>void run(()=>downloadRows(rowsOf(item))));
        cloud.append(download);
      }
    } else if (canQuery(item) && item.cloud==="unchecked") cloud.append(element("p","检查云端后可查看候选。","completion-note"));
    get("completion-inspector-content").replaceChildren(detail,local,cloud);
  }

  function showInspector(id) {
    inspected=id;
    for (const row of table.rows) row.dataset.inspected=String(row.dataset.id===id);
    renderInspector();
  }
  function redrawFirstPage() {
    resultPage=0;
    frame.scrollTop=0;
    paint();
  }
  table.addEventListener("click",event=>{
    const row=event.target.closest("tr");
    const item=displayed.find(entry=>entry.id===row?.dataset.id);
    if (!item) return;
    if (!event.target.matches("input")) {
      showInspector(item.id);
      return;
    }
    const start=event.shiftKey && anchor?groups.findIndex(entry=>entry.id===anchor):-1;
    const end=groups.indexOf(item);
    const targets=start<0?[item]:groups.slice(Math.min(start,end),Math.max(start,end)+1);
    for (const {id} of targets.flatMap(rowsOf)) {
      if (event.target.checked) selected.add(id);
      else selected.delete(id);
    }
    anchor=item.id;
    controls();
  });
  table.addEventListener("keydown",event=>{
    if (event.key!=="ArrowDown" && event.key!=="ArrowUp") return;
    const row=event.target.closest("tr");
    const next=event.key==="ArrowDown"?row?.nextElementSibling:row?.previousElementSibling;
    if (!next) return;
    event.preventDefault();
    next.querySelector(event.target.matches("input")?"input":"button").focus();
    if (inspected && !event.target.matches("input")) showInspector(next.dataset.id);
  });
  get("completion-close-inspector").addEventListener("click",()=>{
    const row=Array.from(table.rows).find(item=>item.dataset.id===inspected);
    showInspector(undefined);
    row?.querySelector("button")?.focus();
  });
  get("completion-select-page").addEventListener("change",event=>{
    for (const {id} of displayed.flatMap(rowsOf)) {
      if (event.target.checked) selected.add(id);
      else selected.delete(id);
    }
    controls();
  });
  for (const [id,delta] of [["completion-result-prev",-1],["completion-result-next",1]]) get(id).addEventListener("click",()=>{
    resultPage+=delta;
    frame.scrollTop=0;
    paint();
  });
  for (const button of page.querySelectorAll("[data-completion-filter]")) button.addEventListener("click",()=>{
    filter=button.dataset.completionFilter;
    button.closest("[popover]")?.hidePopover();
    redrawFirstPage();
  });
  get("completion-search").addEventListener("input",redrawFirstPage);
  view.addEventListener("change",redrawFirstPage);
  scope.addEventListener("change",controls);
  get("completion-sort-guid").addEventListener("click",()=>{
    sort={key:"identifier",direction:sort?.key==="identifier" && sort.direction==="ascending"?"descending":"ascending"};
    redrawFirstPage();
  });
  page.addEventListener("onion:completion-sort",({detail})=>{sort=detail;redrawFirstPage();});
  page.addEventListener("onion:completion-queuechange",()=>{
    if (report) note("队列已变更，请重新检查卡片。");
    resetReport();
  });
  page.addEventListener("onion:completion-cardfilter",redrawFirstPage);
  get("completion-action-menu").addEventListener("click",event=>{
    if (event.target.closest("button")) get("completion-action-menu").hidePopover();
  });
  get("completion-next").addEventListener("click",event=>get(event.currentTarget.dataset.action)?.click());

  async function addPaths(paths) {
    if (busy || !paths?.length) return;
    const result=await working("正在添加卡片…",()=>api.CompletionQueuePaths(paths));
    if (result) addNativeCards(result);
  }
  // Keep each WebView message small and publish only complete selections.
  // The gallery may refresh while the queue is being assembled.
  function addBrowserCards(ids) {
    return run(async()=>{
      if (!ids.length || busy) return;
      let canceled=false;
      const result=await working("正在添加所选卡片…",async()=>{
        const batchSize=2048;
        const cards=[];
        progress.max=ids.length;
        progress.value=0;
        for(let i=0;i<ids.length;i+=batchSize){
          const batch=await api.CompletionBrowserCards(ids.slice(i,i+batchSize));
          if(canceled){note("已取消添加，原队列保持不变。");return;}
          cards.push(...batch);
          progress.value=cards.length;
          progressStatus.textContent="正在添加卡片 · "+number.format(cards.length)+" / "+number.format(ids.length);
        }
        return {cards};
      },()=>{canceled=true;});
      if(result)addNativeCards(result);
    });
  }
  page.addEventListener("onion:completion-drop",({detail})=>run(()=>addPaths(detail)));
  async function choose(folder) {
    return run(async()=>{
      if (busy) return;
      if (folder) {
        const path=await api.CompletionChooseFolder();
        if (path) await addPaths([path]);
      } else await addPaths(await api.CompletionChooseCards());
    });
  }
  async function addConfigured(game,kind) {
    return run(async()=>{
      if (busy) return;
      const result=await working("正在收集游戏卡片…",()=>api.CompletionGameQueue(game,kind));
      if (result) addNativeCards(result);
    });
  }

  function on(id,callback) {get(id).addEventListener("click",()=>void run(callback));}
  on("completion-build",async()=>{
    await working("正在建立全局 Mod 索引…",()=>api.ModRepositoryBuild());
    resetReport();
    await refreshIndex();
    note("全局索引已更新。");
  });
  on("completion-check",async()=>{
    const queue=cards();
    const revision=reportRevision;
    const result=await workingReport("正在检查卡片依赖…",()=>api.CompletionCheck(queue));
    if (!result || revision!==reportRevision) return;
    selected.clear();
    anchor=inspected=undefined;
    resultPage=0;
    filter=result.rows?.some(isMissing)?"missing":"all";
    scope.value="all";
    setReport(result);
    const stats=number.format(queue.length)+" 张卡片 · "+number.format(allRows().length)+" 条依赖记录";
    if (result.warnings?.length) showOutcome("卡片检查有提示",stats+" · "+number.format(result.warnings.length)+" 条提示",result);
    else note("检查完成 · "+stats);
    if (!get("completion-next").hidden) get("completion-next").focus({preventScroll:true});
  });


  function formatSize(bytes) {
    if (!(bytes>0)) return "";
    const unit=Math.min(3,Math.floor(Math.log(bytes)/Math.log(1024)));
    return sizeFormatter.format(bytes/1024**unit)+" "+["B","KiB","MiB","GiB"][unit];
  }
  function confirm(title,buttonText,preview,download=null) {
    get("completion-action-title").textContent=title;
    const list=get("completion-candidate-list");
    const message=get("completion-action-message");
    const submit=action.querySelector('[value="apply"]');
    submit.textContent=buttonText;
    list.replaceChildren();
    const selectors=new Map();
    const choices=()=>new Map(Array.from(selectors,([key,options])=>[key,options.filter(input=>input.checked).map(input=>input.value)]));
    const update=()=>{
      const chosen=choices();
      submit.disabled=[...chosen.values()].some(files=>files.length===0);
      message.textContent=preview(chosen);
    };
    const settings=get("completion-destinations");
    const modes=get("completion-destination-options");
    settings.hidden=!download;
    modes.replaceChildren();
    const drawGroups=groups=>{
      list.replaceChildren();
      selectors.clear();
      for (const {key,item,uses} of groups) {
        const fieldset=element("fieldset");
        fieldset.append(element("legend",nameOf(item)));
        fieldset.append(element("p",[uses>1?number.format(uses)+" 条卡片引用":item.card,item.game.toUpperCase(),idOf(item)].join(" · "),"completion-note"));
        const options=[];
        for (const entry of item.candidates) {
          const label=element("label");
          const input=element("input");
          input.type="checkbox";
          input.value=entry.id;
          input.addEventListener("change",update);
          label.append(input,[entry.name || idOf(item),entry.version,entry.author,formatSize(entry.size),entry.id.slice(0,10)].filter(Boolean).join(" · "));
          options.push(input);
          fieldset.append(label);
        }
        const all=element("button","全选","completion-button completion-quiet");
        all.type="button";
        all.addEventListener("click",()=>{
          for (const input of options) input.checked=true;
          update();
        });
        fieldset.append(all);
        list.append(fieldset);
        selectors.set(key,options);
      }
      update();
    };
    if (download) {
      const names={game:"游戏 Mods",repository:"Mod 仓库",card:"卡片所在位置"};
      const notes={game:"按卡片所属游戏保存到 KK 或 KKS 的 Mods 目录。",
        repository:"保存到已配置的 Mod 仓库，不会安装到游戏。",
        card:"分别保存到每张卡片所在的文件夹。同一文件夹内相同的 Mod 只下载一次，不会自动安装到游戏。"};
      const initial=download.options.find(o=>!o.reason);
      if (!initial) {
        note([...new Set(download.options.map(o=>o.reason))].join(" · "),true);
        return Promise.resolve(null);
      }
      for (const option of download.options) {
        const label=element("label");
        const input=element("input");
        input.type="radio";
        input.name="completion-destination";
        input.value=option.mode;
        input.disabled=Boolean(option.reason);
        label.title=option.reason || notes[option.mode];
        label.append(input, names[option.mode]);
        modes.append(label);
        input.onchange=()=>{
          get("completion-destination-note").textContent=notes[option.mode];
          drawGroups(download.select(option));
        };
        if (option===initial){input.checked=true;input.onchange();}
      }
    } else update();
    action.returnValue="cancel";
    return new Promise(resolve=>{
      action.addEventListener("close",()=>{modes.replaceChildren();resolve(action.returnValue==="apply"?choices():null);},{once:true});
      action.showModal();
    });
  }
  const historyDialog=get("completion-history");
  const historyQuery=get("completion-history-query");
  const historyRange=get("completion-history-range");
  const historyList=get("completion-history-list");
  const historyError=get("completion-history-error");
  const historyFolders=get("completion-history-folders");
  const historyPrev=get("completion-history-prev");
  const historyNext=get("completion-history-next");
  const historySources={card:"卡片所在位置",kk_mods:"KK Mods",kks_mods:"KKS Mods",mod_repository:"Mod 仓库",mod_repository_2:"Mod 仓库 2"};
  let historyRequest=0;
  const historyOffsets=[0];
  let nextOffset=0;
  function historyMessage(message) {
    historyError.textContent=message;
    historyError.hidden=!message;
  }
  function folderLink(label,dir) {
    const line=element("div",null,"completion-saved");
    const path=element("span",label+" · "+dir);
    path.dataset.onionLiteral="";
    const open=element("button","打开文件夹","completion-button");
    open.type="button";
    open.title=dir;
    open.onclick=async()=>{
      const error=element("p",null,"completion-error");
      line.querySelector(".completion-error")?.remove();
      try {await api.ShareOpenFolder(dir);}
      catch (e) {error.textContent=String(e?.message || e);line.append(error);}
    };
    line.append(path,open);
    return line;
  }
  function historyFile(file) {
    const row=element("div",null,"completion-history-file");
    const desc=element("div");
    desc.dataset.onionLiteral="";
    const name=file.path.split(/[\\/]/).pop();
    const meta=[new Date(file.savedAt).toLocaleString(),historySources[file.source] || "自选目录",
      file.version,file.guid,...(file.dependencies || [])].filter(Boolean);
    desc.append(element("strong",name),element("p",meta.join(" · "),"completion-note"),element("p",file.path));
    const reveal=element("button","定位文件","completion-button");
    reveal.type="button";
    reveal.setAttribute("aria-label","定位文件 "+name);
    reveal.onclick=async()=>{
      historyMessage("");
      try {await api.CompletionRevealDownload(file.id);}
      catch (e) {historyMessage(name+" · "+String(e?.message || e));}
    };
    row.append(desc,reveal);
    return row;
  }
  async function loadHistory(reset=false) {
    if (reset) historyOffsets.length=1;
    const request=++historyRequest;
    const offset=historyOffsets.at(-1);
    const query=historyQuery.value.trim();
    const latest=historyRange.value==="latest";
    historyMessage("");
    historyPrev.disabled=historyNext.disabled=true;
    try {
      const {files,total}=await api.CompletionDownloadHistory(query,latest,offset);
      if (request!==historyRequest || !historyDialog.open) return;
      historyList.replaceChildren(...files.map(historyFile));
      historyList.scrollTop=0;
      if (!total) {
        historyList.append(element("p",query?"没有符合条件的下载记录。":"暂无下载记录。旧版下载可从下方的目录查找。","completion-empty"));
        if (!query) historyFolders.open=true;
      }
      nextOffset=offset+files.length;
      historyPrev.disabled=!offset;
      historyNext.disabled=nextOffset>=total;
      get("completion-history-count").textContent=(total?number.format(offset+1)+"–"+number.format(nextOffset)+" / ":"")+number.format(total)+" 个文件";
    } catch (e) {
      if (request!==historyRequest) return;
      historyMessage(String(e?.message || e));
      historyList.replaceChildren();
      get("completion-history-count").textContent="";
    }
  }
  async function openHistory(latest) {
    historyRange.value=latest?"latest":"all";
    historyQuery.value="";
    historyFolders.open=false;
    const folders=historyFolders.querySelector("div");
    folders.replaceChildren();
    historyList.replaceChildren();
    historyDialog.showModal();
    void loadHistory(true);
    try {
      const sources=await api.ModRepositorySources();
      for (const source of sources) {
        if (source.root && historySources[source.key]) folders.append(folderLink(historySources[source.key],source.root));
      }
      if (!folders.childElementCount) folders.textContent="尚未配置游戏 Mods 目录或外部仓库。";
    } catch (e) {folders.textContent=String(e?.message || e);}
  }
  get("completion-history-open").hidden=!api.CompletionDownloadHistory;
  on("completion-history-open",()=>openHistory(false));
  on("completion-history-close",()=>historyDialog.close());
  historyQuery.oninput=historyRange.onchange=()=>loadHistory(true);
  historyPrev.onclick=()=>{historyOffsets.pop();void loadHistory();};
  historyNext.onclick=()=>{historyOffsets.push(nextOffset);void loadHistory();};

  function summarize(result,label) {
    setReport(result.report);
    const {count,skipped,warnings=[],cloudIssues:issues=[],canceled,savedFolders=[]}=result;
    const stats=number.format(count)+" 个 Mod"+(skipped?" · 跳过 "+number.format(skipped)+" 个":"");
    const failures=issues.reduce((sum,item)=>sum+item.count,0);
    if (!failures && !warnings.length && !canceled && !savedFolders.length) return note(label+"完成 · "+stats);
    const state=canceled?"已取消":failures?(count?"部分完成":"失败"):warnings.length?"有提示":"完成";
    showOutcome(label+state,stats+(failures?" · "+number.format(failures)+" 个文件下载失败":"")+
      (warnings.length?" · "+number.format(warnings.length)+" 条提示":""),{issues,warnings,canceled,savedFolders});
  }
  function confirmReport(snapshot) {
    if (report===snapshot) return true;
    note("检查结果已更新，请重新确认补齐范围。",true);
    return false;
  }
  on("completion-copy",async()=>{
    if (busy || !report) return;
    const snapshot=report;
    const {rows,ids,restricted}=operationScope();
    const targets=new Map();
    const review=new Set();
    for (const row of rows.filter(canCopy)) {
      const directory=row.copyDirectory || row.game.toUpperCase()+" Mods/"+(row.targetFolder || "ForCharactersLoading");
      const key=pathKey(directory);
      if (!targets.has(key)) targets.set(key,{directory,files:new Set()});
      targets.get(key).files.add(row.modPath?pathKey(row.modPath):row.id);
      if (row.local==="guid_only") review.add(nameOf(row));
    }
    if (!targets.size) return;
    const refs=rows.filter(canCopy);
    const affected=new Set(refs.map(row=>pathKey(row.cardPath))).size;
    const files=[...targets.values()].reduce((total,target)=>total+target.files.size,0);
    const summary=[
      number.format(files)+" 个文件 · 涉及 "+number.format(affected)+" 张卡片。遇到同名文件会跳过。",
      ...Array.from(targets.values(),target=>target.directory+" · "+number.format(target.files.size)+" 个文件")
    ];
    if (review.size) summary.push("以下 Mod 仅匹配到 GUID，请核对版本 · "+[...review].slice(0,8).join("、")+(review.size>8?" 等 "+review.size+" 项":""));
    if (!await confirm("从外部仓库复制到游戏 Mods","确认复制",()=>summary.join("\n")) || !confirmReport(snapshot)) return;
    const result=await workingReport("正在复制 Mod…",()=>api.CompletionCopy(snapshot.id,ids,restricted));
    if (result && report===snapshot) summarize(result,"本地复制");
    await refreshIndex();
  });
  async function checkCloud(retry) {
    if (busy || !report) return;
    if (!index?.cloudReady) {
      showOutcome("云端补全未启用","",{issues:[{kind:"disabled"}]});
      return;
    }
    const snapshot=report;
    const scope=operationScope();
    const ids=retry?scope.rows.filter(canRetry).map(row=>row.id):scope.ids;
    if (retry && !ids.length) return;
    const result=await workingReport("正在检查云端…",()=>api.CompletionCheckCloud(snapshot.id,ids,retry || scope.restricted));
    if (!result || report!==snapshot) return;
    setReport(result);
    showCloudCheck(result.cloudCheck);
  }
  on("completion-cloud-check",()=>checkCloud(false));
  on("completion-cloud-retry",()=>checkCloud(true));

  async function downloadRows(specific) {
    if (busy || !report) return;
    if (!index?.cloudReady) {
      showOutcome("云端补全未启用","",{issues:[{kind:"disabled"}]});
      return;
    }
    const snapshot=report;
    const current=operationScope();
    const rows=(specific || current.rows).filter(canDownload);
    if (!rows.length) return;
    const ids=rows.map(row=>row.id);
    const options=await working("正在确认下载位置…",()=>api.CompletionPrepareDownloads(snapshot.id,ids));
    if (!options || !confirmReport(snapshot)) return;
    let destination;
    const downloadDirectory=row=>destination.targets[row.id];
    const keys=new Map();
    const select=option=>{
      destination=option;
      keys.clear();
      const groups=new Map();
      for (const item of rows) {
        if (item.candidates.length<2) continue;
        const key=JSON.stringify([item.game,idOf(item),item.category,item.slot,item.property,pathKey(downloadDirectory(item)),
          item.candidates.map(entry=>entry.id).sort()]);
        keys.set(item.id,key);
        if (!groups.has(key)) groups.set(key,{key,item,uses:0});
        groups.get(key).uses++;
      }
      return [...groups.values()];
    };
    const preview=chosen=>{
      const targets=new Map();
      const affected=new Set();
      let totalSize=0;
      let count=0;
      for (const row of rows) {
        const directory=downloadDirectory(row);
        const target=pathKey(directory);
        if (!targets.has(target)) targets.set(target,{directory,files:new Set()});
        for (const file of row.candidates) {
          if (row.candidates.length>1 && !chosen.get(keys.get(row.id))?.includes(file.id)) continue;
          affected.add(pathKey(row.cardPath));
          const files=targets.get(target).files;
          if (files.has(file.id)) continue;
          files.add(file.id);
          count++;
          totalSize+=file.size || 0;
        }
      }
      return [number.format(count)+" 个文件 · 涉及 "+number.format(affected.size)+" 张卡片"+(totalSize?" · 预计 "+formatSize(totalSize):""),
        ...Array.from(targets.values(),target=>target.directory+" · "+number.format(target.files.size)+" 个文件")].join("\n");
    };
    const chosen=await confirm("下载云端 Mod","确认下载",preview,{options,select});
    if (!chosen || !confirmReport(snapshot)) return;
    const choices=Object.fromEntries(Array.from(keys,([id,key])=>[id,chosen.get(key)]));
    const result=await workingReport("正在下载云端 Mod…",()=>api.CompletionDownloadTo(snapshot.id,ids,choices,destination.mode,destination.targets));
    if (result && report===snapshot) summarize(result,"云端下载");
    await refreshIndex();
  }
  on("completion-download",()=>downloadRows());
  on("completion-export",async()=>{
    if (busy || !report) return;
    const snapshot=report;
    const path=await api.CompletionChooseExport();
    if (!path || !confirmReport(snapshot)) return;
    const count=await api.CompletionExport(snapshot.id,path);
    note("已导出 "+number.format(count)+" 条仍缺失的 Mod。");
  });


  const settings=get("completion-cloud-settings");
  const enabled=get("completion-cloud-enabled");
  const endpoint=get("completion-cloud-endpoint");
  const token=get("completion-cloud-token");
  const clearToken=get("completion-cloud-clear-token");
  const advanced=get("settings-cloud-advanced");
  const settingsStatus=get("completion-cloud-settings-status");
  const cardSettings=get("completion-card-settings");
  const cardSettingsStatus=get("completion-card-settings-status");
  settings.hidden=false;
  cardSettings.hidden=false;
  async function refreshCardSources() {
    const sources=await api.CompletionCardSources();
    get("completion-card-sources").replaceChildren(...sources.map(source=>{
      const row=document.createElement("div");
      row.className="settings-row";
      const label=document.createElement("label");
      const path=document.createElement("input");
      path.className="settings-field";
      path.id="completion-source-"+source.key;
      path.readOnly=true;
      path.value=source.path;
      label.htmlFor=path.id;
      label.textContent=source.label;
      const button=document.createElement("button");
      button.type="button";
      button.className="share-button";
      button.textContent="选择";
      button.setAttribute("aria-label","选择 "+source.label+"目录");
      button.addEventListener("click",async()=>{
        try {
          const chosen=await api.CompletionChooseCardSource(source.key);
          if (chosen) {path.value=chosen;cardSettingsStatus.textContent="目录已保存。";}
        } catch (error) {cardSettingsStatus.textContent=String(error?.message || error);}
      });
      row.append(label,path,button);
      return row;
    }));
  }
  async function refreshSettings() {
    await savingCloud;
    const state=await api.CompletionCloudSettings();
    enabled.checked=state.enabled;
    endpoint.value=state.endpoint || "";
    token.value="";
    delete token.dataset.revealed;
    token.dataset.saved=String(Boolean(state.hasToken));
    token.placeholder=state.hasToken ? "已保存密钥，留空保留" : "云端访问密钥";
    clearToken.checked=false;
    if (api.SettingsSaveCloud) {
      advanced.checked=state.advancedVisible;
      get("settings-cloud-endpoint-row").hidden=!advanced.checked;
    }
  }
  let savingCloud = Promise.resolve();
  async function saveCloudSettings() {
    const operation = savingCloud.then(async () => {
      const value = token.dataset.revealed ? "" : token.value;
      const clear = clearToken.checked;
      const address = endpoint.value;
      const state = api.SettingsSaveCloud
        ? await api.SettingsSaveCloud(enabled.checked, address, value, clear, advanced.checked)
        : await api.CompletionSaveCloud(enabled.checked, address, value, clear);
      if (endpoint.value === address) endpoint.value=state.endpoint || address;
      if (!token.dataset.revealed && token.value === value) token.value="";
      if (!state.hasToken && token.dataset.revealed) {
        token.value="";
        delete token.dataset.revealed;
        token.type="password";
      }
      if (clearToken.checked === clear) clearToken.checked=false;
      token.dataset.saved=String(Boolean(state.hasToken));
      token.placeholder=state.hasToken?"已保存密钥，留空保留":"云端访问密钥";
      settingsStatus.textContent="云端设置已保存。";
      return state;
    });
    savingCloud = operation.catch(() => {});
    return operation;
  }
  function saveCloudFromPage() {
    void saveCloudSettings().catch(error=>{settingsStatus.textContent=String(error?.message || error);});
  }
  get("completion-cloud-form").addEventListener("submit",event=>{
    event.preventDefault();
    saveCloudFromPage();
  });
  if (api.SettingsSaveCloud) {
    for (const control of [enabled,endpoint,token,advanced]) control.addEventListener("change", saveCloudFromPage);
  }
  window.addEventListener("onion:page",({detail})=>{
    if (detail==="completion") run(refreshIndex);
    if (detail==="settings") {
      void refreshSettings().catch(error=>{settingsStatus.textContent=String(error?.message || error);});
      void refreshCardSources().catch(error=>{cardSettingsStatus.textContent=String(error?.message || error);});
    }
  });
  window.addEventListener("onion:mod-sources-changed", resetReport);
  window.addEventListener("onion:mod-index-changed", resetReport);
  window.onionCompletionNative={choose,addConfigured,addBrowserCards,get busy(){return busy;},saveCloudSettings,refreshCardSources};
  paint();
})();

