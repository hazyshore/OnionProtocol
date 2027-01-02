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
    downloaded:"已下载",downloaded_to_repository:"已下载到仓库",downloaded_to_card:"已保存到卡片目录",
    get downloaded_to_custom(){return window.onionI18n.t("completion.custom_saved",{},"已保存到自定义目录");}};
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
  let remotePage, viewRequest=0, loadingView=false, searchTimer;

  page.dataset.native="true";

  const cardsDialog=get("completion-cards-dialog");
  const cardsGrid=get("completion-cards-grid");
  const cardsSummary=get("completion-cards-summary");
  const cardsCount=get("completion-cards-count");
  const cardsMore=get("completion-cards-more");
  const cardThumbPaths=new WeakMap();
  // Share the same blob URL across rows and the dialog. Native thumbnails
  // are at most 192 x 272. Keep only a bounded, report-local working set.
  const thumbLimit=96;
  const thumbCache=new Map();
  const pendingThumbs=new Map();
  let loadingThumb=false;
  function discardThumb(key) {
    URL.revokeObjectURL(thumbCache.get(key).url);
    thumbCache.delete(key);
  }
  function clearThumbs(root,observer) {
    observer.disconnect();
    for (const [target,owner] of pendingThumbs) {
      if (owner===root) pendingThumbs.delete(target);
    }
  }
  async function drainThumbs() {
    if (loadingThumb) return;
    loadingThumb=true;
    try {
      while (pendingThumbs.size) {
        const [target,root]=pendingThumbs.entries().next().value;
        const path=cardThumbPaths.get(target);
        const key=pathKey(path);
        try {
          if (root===cardsGrid && !cardsDialog.open) continue;
          let cached=thumbCache.get(key);
          if (!cached) {
            const encoded=await api.ShareCardThumbnail?.(path);
            // A native call already in flight cannot be aborted. Never publish
            // its result after a redraw, scroll out of view or dialog close.
            if (!encoded || !pendingThumbs.has(target) || (root===cardsGrid && !cardsDialog.open)) continue;
            const bytes=Uint8Array.from(atob(encoded),char=>char.charCodeAt(0));
            cached={url:URL.createObjectURL(new Blob([bytes],{type:"image/png"})),table:false};
          }
          if (root===frame) cached.table=true;
          thumbCache.delete(key);
          thumbCache.set(key,cached);
          if (thumbCache.size>thumbLimit) discardThumb(thumbCache.keys().next().value);
          const img=new Image();
          img.alt="";
          img.decoding="async";
          img.src=cached.url;
          target.replaceChildren(img);
        } catch {
          // A missing or invalid preview must not stop other visible cards.
        } finally {
          pendingThumbs.delete(target);
        }
      }
    } finally {
      loadingThumb=false;
    }
  }
  function thumbObserver(root) {
    const observer=new IntersectionObserver(entries=>{
      for (const {target,isIntersecting} of entries) {
        if (!isIntersecting || !root.contains(target) || (root===cardsGrid && !cardsDialog.open)) {
          pendingThumbs.delete(target);
          if (root===cardsGrid) target.replaceChildren();
        } else if (!target.firstChild) {
          pendingThumbs.set(target,root);
        }
      }
      void drainThumbs();
    },{root});
    return observer;
  }
  const tableThumbs=thumbObserver(frame);
  const gridThumbs=thumbObserver(cardsGrid);
  function observeCardThumb(target,path,observer) {
    if (!path) return;
    cardThumbPaths.set(target,path);
    observer.observe(target);
  }

  function element(tag,text,className) {
    const item=document.createElement(tag);
    if (text) item.textContent=text;
    if (className) item.className=className;
    return item;
  }
  function note(text,error=false) {
    const panel=get("completion-result-feedback");
    if (text && text.includes(" · ")) window.onionI18n.present(panel, () => window.onionI18n.status(text));
    else panel.textContent=text;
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
    const name = element("strong",null,failed && !canceled?"completion-error":"");
    const counts = element("span",null,"completion-note");
    window.onionI18n.present(name, () => window.onionI18n.status(title));
    window.onionI18n.present(counts, () => window.onionI18n.status(stats));
    heading.append(name,counts);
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
        const output = element("pre");
        window.onionI18n.present(output, () => {
          const {text, t} = window.onionI18n;
          const lines=issues.map(issue=>[
            text(advice(issue)),issue.status?"HTTP "+issue.status:"",issue.code,
            issue.count>1?t("completion.attempts",{count:number.format(issue.count)},"共 {count} 次"):"",issue.dependencies?.join(", ")
          ].filter(Boolean).join(" · "));
          return lines.concat(warnings.map(text)).join("\n");
        });
        details.append(output);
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

  async function actionScope(kind,specific) {
    if (!report?.overview) {
      const current=operationScope();
      return specific?{rows:rowsOf(specific),restricted:true}:current;
    }
    const snapshot=report;
    const card=cardFilter();
    const selectedOnly=scope.value==="selected";
    if (kind==="query" && !card && !selectedOnly) return {ids:[],restricted:false};
    return working("正在准备补齐范围…",async()=>{
      let canceled=false,offset=0;
      cancelLocal=()=>{canceled=true;};
      const rows=[],ids=[];
      do {
        const part=await api.CompletionActionPage(snapshot.id,snapshot.revision,kind,card,selectedOnly,specific?.id || "",offset);
        if (canceled || snapshot!==report) throw new Error("已停止准备补齐范围。");
        for (const row of part.rows) {
          ids.push(row.id);
          if (kind==="copy" || kind==="download") rows.push(row);
        }
        offset=part.next;
      } while (offset);
      return {rows,ids,restricted:true};
    });
  }

  function recommendation(rows,counts) {
    if (!report) return ["",index?.ready?"等待检查卡片":"等待准备索引"];
    const total=counts?counts.all:rows.length;
    if (scope.value==="selected" && !total) return ["","勾选要处理的 Mod，再选择补齐操作。"];
    const missing=counts?counts.missing:rows.filter(isMissing).length;
    if (!missing) return ["",total?"当前范围没有缺失项。":"当前范围没有依赖记录。"];
    const status=number.format(missing)+" 条缺失记录。";
    const local=counts?counts.available:rows.filter(canCopy).length;
    if (local) return ["completion-copy",status+"其中 "+number.format(local)+" 条可以从本地仓库补齐。"];
    if (counts?counts.retry:rows.some(canRetry)) return ["completion-cloud-retry",status+"重试时会跳过已检查成功的记录。"];
    if (counts?counts.unchecked:rows.some(row=>canQuery(row) && row.cloud==="unchecked")) return ["completion-cloud-check",status+"检查云端，看看剩余 Mod 能否下载。"];
    const cloud=counts?counts.download:rows.filter(canDownload).length;
    if (cloud) return ["completion-download",status+"其中 "+number.format(cloud)+" 条可以从云端补齐。"];
    if (counts?counts.export:rows.some(canExport)) return ["completion-export",status+"可导出清单，留待手动查找。"];
    return ["",status+"目前没有可补齐的文件。"];
  }
  function selectionUI() {
    const selecting=scope.value==="selected";
    get("completion-table").dataset.selecting=String(selecting);
    let total=0;
    let checked=0;
    for (const [offset,item] of displayed.entries()) {
      const length=item.viewInfo?.members ?? rowsOf(item).length;
      const count=item.viewInfo?.checked ?? rowsOf(item).filter(row=>selected.has(row.id)).length;
      const checkbox=table.rows[offset].querySelector("input");
      checkbox.checked=count===length;
      checkbox.indeterminate=count>0 && count<length;
      checkbox.disabled=busy || loadingView || !selecting;
      total+=length;
      checked+=count;
    }
    const selectPage=get("completion-select-page");
    selectPage.disabled=busy || loadingView || !selecting || !total;
    selectPage.checked=Boolean(total && checked===total);
    selectPage.indeterminate=checked>0 && checked<total;
    const matched=number.format(remotePage?.matches ?? matches.length);
    const label=inGroups?number.format(remotePage?.groups ?? groups.length)+" 组 · "+matched+" 条卡片记录"
      :"显示 "+matched+" / "+number.format(baseCount)+" 条";
    get("completion-result-count").textContent=label+(selecting?" · 已勾选 "+number.format(remotePage?.selected ?? selected.size)+" 条":" · 点击 Mod 名称查看详情");
  }
  function controls() {
    const queue=cards();
    const hasCards=Boolean(queue.length);
    const current=!index?.ready?"index":report?"results":"queue";
    for (const name of ["index","queue","results"]) get("completion-"+name+"-step").dataset.currentStep=String(current===name);
    const active=index?.ready && !busy && !loadingView;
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

    const rows=report?.overview?[]:operationScope().rows;
    const counts=remotePage?.scope;
    const available=counts?{"completion-copy":counts.available,"completion-cloud-check":counts.query,"completion-cloud-retry":counts.retry,
      "completion-download":counts.download,"completion-export":remotePage.exportable}:
      {"completion-copy":rows.some(canCopy),"completion-cloud-check":rows.some(canQuery),"completion-cloud-retry":rows.some(canRetry),
      "completion-download":rows.some(canDownload),"completion-export":allRows().some(canExport)};
    const [next,summary]=loadingView?["","正在整理检查结果…"]:recommendation(rows,counts);
    for (const [id,enabled] of Object.entries(available)) {
      get(id).disabled=busy || loadingView || !enabled;
      get(id).hidden=id===next || (id==="completion-cloud-retry" && !enabled);
    }
    get("completion-result-actions").hidden=!report;
    const primary=get("completion-next");
    primary.hidden=!next;
    primary.disabled=busy || loadingView || !available[next];
    primary.dataset.action=next;
    const label=operationNames[next] || "";
    if (primary.textContent!==label) primary.textContent=label;
    if (get("completion-results-summary").textContent!==summary) get("completion-results-summary").textContent=summary;
    scope.options[0].textContent=cardFilter()?"当前卡片":"全部卡片";
    scope.disabled=busy || loadingView;
    selectionUI();
  }
  async function refreshIndex() {
    index=await api.CompletionIndex();
    const badge=get("completion-index-state");
    badge.hidden=false;
    badge.dataset.tone=index.ready?"installed":"manual";
    badge.textContent=index.ready?"已就绪":index.configured?"待建立":"未配置";
    const stage = get("completion-stage");
    if (index.ready) {
      const {updated, count} = index;
      window.onionI18n.present(stage, () => {
        const locale = document.documentElement.lang;
        const time = updated > 0 ? new Date(updated*1000).toLocaleString(locale, {dateStyle:"short",timeStyle:"short"})
          : window.onionI18n.text("时间未知");
        return window.onionI18n.t("completion.stage_ready", {count:count.toLocaleString(locale),time},
          "索引包含 {count} 个 Mod · 更新于 {time}");
      });
    } else stage.textContent=index.configured?"建立索引后即可检查卡片。":"请先配置游戏 Mods 或 Mod 仓库目录。";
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
      const revision=reportRevision;
      const result=await callback();
      const first=result.report || result;
      let canceled=false;
      cancelLocal=()=>{canceled=true;};
      try {
        if (first.total>first.rows.length && api.CompletionReportView) {
          first.rows=[];
          first.overview=new Map();
          let offset=0;
          progress.max=first.total;
          do {
            progressStatus.textContent="正在统计卡片缺失项…";
            const part=await api.CompletionReportOverview(first.id,first.revision,offset);
            if (canceled || revision!==reportRevision) throw new Error("已停止加载结果，请重新检查卡片。已完成的文件操作会保留。");
            if (part.next && (part.next<=offset || part.next>=first.total)) throw new Error("卡片统计不完整，请重新检查卡片。");
            for (const [path,count] of Object.entries(part.counts)) first.overview.set(pathKey(path),count);
            offset=part.next;
            progress.value=offset || first.total;
          } while (offset);
          return result;
        }
        await window.onionReadCompletionReport(first,(loaded,total)=>{
          if (canceled || revision!==reportRevision) throw new Error("已停止加载结果，请重新检查卡片。已完成的文件操作会保留。");
          progress.max=total;
          progress.value=loaded;
          progressStatus.textContent=window.onionI18n.t("completion.progress_dependencies",{done:number.format(loaded),total:number.format(total)},"正在加载依赖记录 · {done} / {total}");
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
    clearTimeout(searchTimer);
    if (!value || report?.id!==value.id) {
      if (cardsDialog.open) cardsDialog.close();
      clearCardsDialog();
      clearThumbs(frame,tableThumbs);
      for (const key of thumbCache.keys()) discardThumb(key);
    }
    viewRequest++;
    loadingView=false;
    remotePage=undefined;
    report=value;
    const missing=value?.overview || new Map();
    if (!value?.overview) {
      for (const row of allRows()) {
        const path=pathKey(row.cardPath);
        missing.set(path,(missing.get(path)||0)+Number(isMissing(row)));
      }
    }
    missingCards=0;
    for (const count of missing.values()) if (count) missingCards++;
    setQueueStatus(Boolean(report),missing);
    return paint();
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
    if (item.viewInfo && inGroups) return number.format(item.viewInfo.cards)+" 张卡片";
    return item.members ? number.format(new Set(item.members.map(row=>pathKey(row.cardPath))).size)+" 张卡片" : item.card;
  }
  function sortValue(item,key) {
    if (key==="card") return item.members ? String(item.members.length) : item.card;
    if (key==="identifier") return idOf(item);
    if (key==="local") return localNames[item.local] || item.local;
    if (key==="cloud") return cloudLabel(item);
    return nameOf(item);
  }
  function localLabel(item) {
    const label=localNames[item.local] || item.local;
    return item.resolvedGUID?label+" · GUID 迁移":label;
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
    card.title=inGroups?cardLabel(item):item.cardPath;
    const openCards=element("button",null,"completion-card-open");
    openCards.type="button";
    openCards.title=window.onionI18n.t("completion.mod_cards_open",{},"查看使用该 Mod 的卡片");
    const thumbs=inGroups
      ?(item.viewInfo?.thumbs || [...new Set((item.members || []).map(row=>row.cardPath).filter(Boolean))].slice(0,3))
      :(item.cardPath?[item.cardPath]:[]);
    if (thumbs.length) {
      const strip=element("span",null,"completion-card-thumbs");
      strip.setAttribute("aria-hidden","true");
      for (const path of thumbs.slice(0,3)) {
        const thumb=element("span",null,"completion-card-thumb");
        observeCardThumb(thumb,path,tableThumbs);
        strip.append(thumb);
      }
      openCards.append(strip);
    }
    const cardText=element("span",null,"completion-card-text");
    cardText.append(element("span",cardLabel(item)),element("span",item.game.toUpperCase(),"completion-meta"));
    openCards.append(cardText);
    card.append(openCards);
    const local=badge(localLabel(item),localTone(item));
    if (item.resolvedGUID) local.title=item.guid+" → "+item.resolvedGUID;
    row.insertCell().append(local);
    row.insertCell().append(badge(cloudLabel(item),cloudTone(item)));
    return row;
  }
  async function requestView(query,change) {
    const request=++viewRequest;
    loadingView=true;
    frame.setAttribute("aria-busy","true");
    table.inert=inspector.inert=true;
    controls();
    try {
      const result=await api.CompletionReportView(report.id,report.revision,query,resultPage,scope.value==="selected",change || {});
      if (request!==viewRequest) return false;
      remotePage=result;
      baseCount=result.counts.all || 0;
      resultPage=result.page;
      displayed=result.items.map(({row,...info})=>({...row,viewInfo:info}));
      loadingView=false;
      renderPage(result.groups,result.counts);
      return true;
    } catch (error) {
      if (request!==viewRequest) return false;
      resetReport();
      note("无法显示检查结果，请重新检查卡片。"+String(error?.message || error),true);
      return false;
    } finally {
      if (request===viewRequest) {
        frame.removeAttribute("aria-busy");
        table.inert=inspector.inert=false;
      }
    }
  }

  function paint(change) {
    clearTimeout(searchTimer);
    frame.removeAttribute("aria-busy");
    table.inert=inspector.inert=false;
    const allowGrouping=cards().length>12 && !cardFilter();
    inGroups=allowGrouping && view.value==="group";
    get("completion-view-label").hidden=!allowGrouping;
    const query=get("completion-search").value.trim().toLowerCase();
    if (report?.overview) {
      return requestView({card:cardFilter(),filter,search:query,group:inGroups,sort:sort?.key || "",desc:sort?.direction==="descending"},change);
    }
    const source=visibleCardRows();
    baseCount=source.length;
    matches=source.filter(row=>filters[filter](row) && (!query || [row.name,row.guid,row.resolvedGUID,row.shader,row.card,row.cardPath].some(value=>value?.toLowerCase().includes(query))));
    groups=inGroups ? groupRows(matches) : matches;
    if (sort) groups.sort((left,right)=>collator.compare(sortValue(left,sort.key),sortValue(right,sort.key))*(sort.direction==="ascending"?1:-1));
    const pages=Math.max(1,Math.ceil(groups.length/pageSize));
    resultPage=Math.min(resultPage,pages-1);
    displayed=groups.slice(resultPage*pageSize,(resultPage+1)*pageSize);
    renderPage(groups.length,null,source);
    return true;
  }
  function renderPage(total,counts,source) {
    const pages=Math.max(1,Math.ceil(total/pageSize));
    if (!displayed.some(item=>item.id===inspected)) inspected=undefined;
    clearThumbs(frame,tableThumbs);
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
      if (label) label.textContent=number.format(counts?(counts[key] || 0):source.filter(filters[key]).length);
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
    card.title=item.viewInfo && inGroups?item.viewInfo.sample.join("、"):item.members?item.members.slice(0,5).map(row=>row.card).join("、"):item.cardPath;
    detail.append(card);
    const fields=[item.category&&"分类 "+item.category,item.slot&&"槽位 "+item.slot,item.localSlot&&"本地槽位 "+item.localSlot,item.property&&"属性 "+item.property].filter(Boolean);
    if (fields.length) detail.append(element("p",fields.join(" · "),"completion-note"));
    const origin={scene_modid:"场景本体",scene_embedded_kkex:"内嵌角色"}[item.source];
    if (origin) detail.append(element("p","来源 · "+origin,"completion-note"));
    if (item.shader && item.materials) detail.append(element("p","MaterialEditor Shader · "+item.materials+" 个材质"+(item.samples?.length?" · "+item.samples.join("、"):""),"completion-note"));

    const local=element("section");
    local.append(element("h3","本地匹配"),badge(localLabel(item),localTone(item)));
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
        download.addEventListener("click",()=>void run(()=>downloadRows(item)));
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
  let cardsState;
  function cardSource(item) {
    if (item.viewInfo && api.CompletionRowCards) {
      const snapshot={id:report.id,revision:report.revision};
      return offset=>api.CompletionRowCards(snapshot.id,snapshot.revision,item.id,offset);
    }
    const cards=[];
    const seen=new Set();
    for (const row of (item.members || [item])) {
      const key=pathKey(row.cardPath || "");
      if (!key || seen.has(key)) continue;
      seen.add(key);
      cards.push({path:row.cardPath,name:row.card,game:row.game});
    }
    return async offset=>{
      const slice=cards.slice(offset,offset+60);
      const next=offset+slice.length;
      return {cards:slice,total:cards.length,next:next<cards.length?next:0};
    };
  }
  function cardTile(card) {
    const tile=element("div",null,"completion-card-tile");
    tile.title=card.path || card.name || "";
    const thumb=element("span",null,"completion-card-tile-thumb");
    thumb.setAttribute("aria-hidden","true");
    observeCardThumb(thumb,card.path,gridThumbs);
    tile.append(thumb,element("span",card.name || card.path,"completion-card-tile-name"));
    return tile;
  }
  async function loadCardsPage() {
    const state=cardsState;
    if (!state) return;
    const request=++state.request;
    cardsMore.disabled=true;
    try {
      const page=await state.load(state.offset);
      if (state!==cardsState || request!==state.request || !cardsDialog.open) return;
      for (const card of page.cards) cardsGrid.append(cardTile(card));
      state.offset+=page.cards.length;
      state.total=page.total;
      cardsMore.hidden=state.offset>=state.total;
      cardsMore.disabled=false;
      cardsCount.textContent=window.onionI18n.t("completion.mod_cards_count",{count:number.format(state.offset),total:number.format(state.total)},"已显示 {count} / {total} 张卡片");
      if (!state.total) cardsGrid.append(element("p",window.onionI18n.t("completion.mod_cards_empty",{},"没有卡片使用这个 Mod。"),"completion-empty"));
    } catch (error) {
      if (state!==cardsState || request!==state.request) return;
      cardsSummary.textContent=String(error?.message || error);
      cardsMore.hidden=true;
    }
  }
  function clearCardsDialog() {
    cardsState=undefined;
    clearThumbs(cardsGrid,gridThumbs);
    cardsGrid.replaceChildren();
    cardsGrid.scrollTop=0;
    cardsSummary.textContent=cardsCount.textContent="";
    for (const [key,entry] of thumbCache) {
      if (!entry.table) discardThumb(key);
    }
  }
  function openModCards(item) {
    if (!report || !cardsDialog) return;
    clearCardsDialog();
    cardsState={load:cardSource(item),offset:0,total:0,request:0};
    cardsMore.hidden=true;
    cardsMore.disabled=true;
    cardsCount.textContent="";
    cardsSummary.textContent=[nameOf(item),idOf(item)].filter(Boolean).join(" · ");
    get("completion-cards-title").textContent=window.onionI18n.t("completion.mod_cards_title",{},"使用该 Mod 的卡片");
    if (!cardsDialog.open) cardsDialog.showModal();
    void loadCardsPage();
  }
  cardsMore.addEventListener("click",()=>void loadCardsPage());
  cardsDialog.addEventListener("close",()=>{if (!cardsDialog.open) clearCardsDialog();});
  table.addEventListener("click",event=>{
    const row=event.target.closest("tr");
    const item=displayed.find(entry=>entry.id===row?.dataset.id);
    if (!item) return;
    if (event.target.closest(".completion-card-open")) {
      showInspector(item.id);
      openModCards(item);
      return;
    }
    if (!event.target.matches("input")) {
      showInspector(item.id);
      return;
    }
    if (report?.overview) {
      const first=event.shiftKey && anchor?anchor:item.id;
      anchor=item.id;
      return void paint({first,last:item.id,checked:event.target.checked});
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
    if (report?.overview && displayed.length) return void paint({first:displayed[0].id,last:displayed.at(-1).id,checked:event.target.checked});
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
  get("completion-search").addEventListener("input",()=>{
    if (!report?.overview) return redrawFirstPage();
    clearTimeout(searchTimer);
    viewRequest++;
    searchTimer=setTimeout(redrawFirstPage,160);
  });
  view.addEventListener("change",redrawFirstPage);
  scope.addEventListener("change",()=>report?.overview?paint():controls());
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
          progressStatus.textContent=window.onionI18n.t("completion.progress_cards",{done:number.format(cards.length),total:number.format(ids.length)},"正在添加卡片 · {done} / {total}");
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
    filter=(result.overview?Array.from(result.overview.values()).some(Boolean):result.rows?.some(isMissing))?"missing":"all";
    scope.value="all";
    if (!await setReport(result)) return;
    const stats=number.format(queue.length)+" 张卡片 · "+number.format(result.total ?? result.rows.length)+" 条依赖记录";
    if (result.warnings?.length) showOutcome("卡片检查有提示",stats+" · "+number.format(result.warnings.length)+" 条提示",result);
    else note("检查完成 · "+stats);
    if (!get("completion-next").hidden) get("completion-next").focus({preventScroll:true});
  });


  function formatSize(bytes) {
    if (!(bytes>0)) return "";
    const unit=Math.min(3,Math.floor(Math.log(bytes)/Math.log(1024)));
    return sizeFormatter.format(bytes/1024**unit)+" "+["B","KiB","MiB","GiB"][unit];
  }
  const candidateList=get("completion-candidate-list");
  let lastJump;
  get("completion-candidate-next").addEventListener("click",()=>{
    const groups=Array.from(candidateList.children);
    const top=candidateList.getBoundingClientRect().top;
    const start=lastJump && lastJump.scroll===candidateList.scrollTop
      ? lastJump.index+1 : groups.findIndex(group=>group.getBoundingClientRect().bottom>top);
    for (let offset=0;offset<groups.length;offset++) {
      const index=(Math.max(start,0)+offset)%groups.length;
      const group=groups[index];
      if (group.querySelector("input:checked")) continue;
      group.scrollIntoView({block:"start",inline:"nearest",behavior:"instant"});
      group.querySelector("input").focus({preventScroll:true});
      lastJump={index,scroll:candidateList.scrollTop};
      break;
    }
  });

  function confirm(title,buttonText,preview,download=null) {
    get("completion-action-title").textContent=title;
    const list=candidateList;
    const message=get("completion-action-message");
    const submit=action.querySelector('[value="apply"]');
    submit.textContent=buttonText;
    list.replaceChildren();
    const selectors=new Map();
    const choices=()=>new Map(Array.from(selectors,([key,options])=>[key,options.filter(input=>input.checked).map(input=>input.value)]));
    let activeOption;
    const update=()=>{
      const next=get("completion-candidate-next");
      next.hidden=!selectors.size;
      next.disabled=!list.querySelector("fieldset:not(:has(input:checked))");
      const chosen=choices();
      const total=chosen.size;
      const skipped=[...chosen.values()].filter(files=>!files.length).length;
      submit.disabled=!!download && !download.hasSingle && skipped===total;
      get("completion-candidate-tools").hidden=!total;
      get("completion-candidate-progress").textContent=total ? window.onionI18n.t("completion.candidate_progress",
        {done:number.format(total-skipped),total:number.format(total)},"多候选组已选 {done} / {total}") : "";
      const hint=get("completion-candidate-skip");
      hint.hidden=!skipped;
      hint.textContent=skipped ? window.onionI18n.t("completion.candidate_skip",{count:number.format(skipped)},"将跳过 {count} 组未选项") : "";
      message.textContent=preview(chosen);
      if (activeOption?.mode==="custom" && !activeOption.folder) {
        message.textContent="";
        submit.disabled=true;
      }
    };
    const settings=get("completion-destinations");
    const modes=get("completion-destination-options");
    settings.hidden=!download;
    modes.replaceChildren();
    // Remember explicit edits per dependency, even if a destination merges groups.
    const remembered=new Map();
    const drawGroups=groups=>{
      list.replaceChildren();
      lastJump=null;
      selectors.clear();
      for (const {key,item,ids} of groups) {
        const uses=ids.length;
        const fieldset=element("fieldset");
        fieldset.append(element("legend",nameOf(item)));
        fieldset.append(element("p",[uses>1?number.format(uses)+" 条卡片引用":item.card,item.game.toUpperCase(),idOf(item)].join(" · "),"completion-note"));
        const options=[];
        const previous=remembered.get(ids[0]) || [];
        const conflict=ids.some(id=>{
          const files=remembered.get(id) || [];
          return files.length!==previous.length || files.some(file=>!previous.includes(file));
        });
        const warning=element("p",null,"completion-note");
        if (conflict) {
          warning.textContent=window.onionI18n.t("completion.candidate_conflict",{},"不同目录的选择不一致，请重新选择。");
          fieldset.append(warning);
        }
        const changed=()=>{
          const files=options.filter(input=>input.checked).map(input=>input.value);
          for (const id of ids) remembered.set(id,files);
          warning.remove();
          update();
        };
        for (const entry of item.candidates) {
          const label=element("label");
          const input=element("input");
          input.type="checkbox";
          input.value=entry.id;
          input.checked=!conflict && previous.includes(entry.id);
          input.addEventListener("change",changed);
          label.append(input,[entry.name || idOf(item),entry.version,entry.author,formatSize(entry.size),entry.id.slice(0,10)].filter(Boolean).join(" · "));
          options.push(input);
          fieldset.append(label);
        }
        const all=element("button","全选","completion-button completion-quiet");
        all.type="button";
        all.addEventListener("click",()=>{
          for (const input of options) input.checked=true;
          changed();
        });
        fieldset.append(all);
        list.append(fieldset);
        selectors.set(key,options);
      }
      update();
      list.scrollTop=0;
    };
    if (download) {
      const names={game:"游戏 Mods",repository:"Mod 仓库",card:"卡片所在位置",
        custom:window.onionI18n.t("completion.custom_folder",{},"自定义目录")};
      const notes={game:"按卡片所属游戏保存到 KK 或 KKS 的 Mods 目录。",
        custom:window.onionI18n.t("completion.custom_note",{},"仅保存文件，不添加到 Mod 索引。"),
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
          activeOption=option;
          const note=get("completion-destination-note");
          note.textContent=notes[option.mode];
          if (option.mode==="custom") {
            const browse=element("button",window.onionI18n.t("completion.custom_browse",{},"选择文件夹…"),"completion-button");
            browse.type="button";
            const error=element("span",null,"completion-error");
            error.setAttribute("role","alert");
            note.append(" ",browse,error);
            browse.onclick=async()=>{
              browse.disabled=true;
              error.textContent="";
              try {
                const folder=await option.chooseFolder();
                if (folder && browse.isConnected && action.open) {
                  option.folder=folder;
                  option.targets=option.paths(folder);
                  update();
                }
              } catch (e) {
                error.textContent=String(e?.message || e);
              } finally {
                browse.disabled=false;
              }
            };
          }
          drawGroups(download.select(option));
        };
        if (option===initial){input.checked=true;input.onchange();}
      }
    } else update();
    action.returnValue="cancel";
    return new Promise(resolve=>{
      action.addEventListener("close",()=>{modes.replaceChildren();get("completion-destination-note").replaceChildren();resolve(action.returnValue==="apply"?choices():null);},{once:true});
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
  const historySources={
    get custom(){return window.onionI18n.t("completion.custom_folder",{},"自定义目录");},
    card:"卡片所在位置",kk_mods:"KK Mods",kks_mods:"KKS Mods",mod_repository:"Mod 仓库",mod_repository_2:"Mod 仓库 2"};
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

  async function summarize(result,label) {
    if (!await setReport(result.report)) return;
    const {count,reused=0,skipped,warnings=[],cloudIssues:issues=[],canceled,savedFolders=[]}=result;
    const stats=[
      (count || !reused) && number.format(count)+" 个 Mod",
      reused && window.onionI18n.t("completion.reused_files",{count:number.format(reused)},"已复用 {count} 个已有文件"),
      skipped && "跳过 "+number.format(skipped)+" 个"
    ].filter(Boolean).join(" · ");
    const failures=issues.reduce((sum,item)=>sum+item.count,0);
    if (!failures && !warnings.length && !canceled && !savedFolders.length) return note(label+" · 完成 · "+stats);
    const state=canceled?"已取消":failures?(count || reused?"部分完成":"失败"):warnings.length?"有提示":"完成";
    showOutcome(label+" · "+state,stats+(failures?" · "+number.format(failures)+" 个文件下载失败":"")+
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
    const current=await actionScope("copy");
    if (!current || report!==snapshot) return;
    const {rows,ids,restricted}=current;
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
    if (result && report===snapshot) await summarize(result,"本地复制");
    await refreshIndex();
  });
  async function checkCloud(retry) {
    if (busy || !report) return;
    if (!index?.cloudReady) {
      showOutcome("云端补全未启用","",{issues:[{kind:"disabled"}]});
      return;
    }
    const snapshot=report;
    const scope=await actionScope(retry?"retry":"query");
    if (!scope || report!==snapshot) return;
    const ids=retry && !snapshot.overview?scope.rows.filter(canRetry).map(row=>row.id):scope.ids;
    if (retry && !ids.length) return;
    const result=await workingReport("正在检查云端…",()=>api.CompletionCheckCloud(snapshot.id,ids,retry || scope.restricted));
    if (!result || report!==snapshot) return;
    if (!await setReport(result)) return;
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
    const current=await actionScope("download",specific);
    if (!current || report!==snapshot) return;
    const rows=current.rows.filter(canDownload);
    if (!rows.length) return;
    const ids=rows.map(row=>row.id);
    const options=await working("正在确认下载位置…",()=>api.CompletionPrepareDownloads(snapshot.id,ids));
    if (!options || !confirmReport(snapshot)) return;
    if (api.CompletionChooseDownloadFolder) {
      const paths=folder=>Object.fromEntries(ids.map(id=>[id,folder]));
      options.push({mode:"custom",folder:"",targets:paths(""),paths,
        chooseFolder:()=>api.CompletionChooseDownloadFolder(snapshot.id)});
    }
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
        if (!groups.has(key)) groups.set(key,{key,item,ids:[]});
        groups.get(key).ids.push(item.id);
      }
      return [...groups.values()];
    };
    const included=(row,chosen)=>row.candidates.length===1 || chosen.get(keys.get(row.id))?.length;
    const preview=chosen=>{
      const targets=new Map();
      const affected=new Set();
      let totalSize=0;
      let count=0;
      for (const row of rows) {
        if (!included(row,chosen)) continue;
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
      if (!targets.size && destination.mode==="custom" && destination.folder) {
        targets.set(pathKey(destination.folder),{directory:destination.folder,files:new Set()});
      }
      return [number.format(count)+" 个文件 · 涉及 "+number.format(affected.size)+" 张卡片"+(totalSize?" · 预计 "+formatSize(totalSize):""),
        ...Array.from(targets.values(),target=>target.directory+" · "+number.format(target.files.size)+" 个文件")].join("\n");
    };
    const hasSingle=rows.some(row=>row.candidates.length===1);
    const chosen=await confirm("下载云端 Mod","确认下载",preview,{options,select,hasSingle});
    if (!chosen || !confirmReport(snapshot)) return;
    const selectedIds=rows.filter(row=>included(row,chosen)).map(row=>row.id);
    if (!selectedIds.length) return;
    const choices=Object.fromEntries(selectedIds.filter(id=>keys.has(id)).map(id=>[id,chosen.get(keys.get(id))]));
    const targets=Object.fromEntries(selectedIds.map(id=>[id,destination.targets[id]]));
    const result=await workingReport("正在下载云端 Mod…",()=>api.CompletionDownloadTo(snapshot.id,selectedIds,choices,destination.mode,targets));
    if (result && report===snapshot) await summarize(result,"云端下载");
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
  window.onionCompletionNative={choose,addConfigured,addBrowserCards,get busy(){return busy || loadingView;},saveCloudSettings,refreshCardSources};
  paint();
})();

