(() => {
  const api=window.onionDesktopApp;
  if (!api?.CompletionCheck) return;
  const {get,page,feedback,addNativeCards,cards}=window.onionCompletionUI;
  page.dataset.native="true";
  const number=new Intl.NumberFormat("zh-CN");
  const filter=get("completion-filter");
  const work=get("completion-work");
  const action=get("completion-action");
  const table=get("completion-result-rows");
  const localNames={installed:"已安装",available:"仓库可补",guid_only:"GUID 命中需确认",version_mismatch:"版本不匹配",not_found:"仓库未找到",
    shader_installed:"Shader 已安装",shader_builtin:"游戏内置 Shader",shader_repository_available:"Shader 仓库有",shader_unmatched:"Shader 来源未匹配",
    downloaded:"已下载",downloaded_to_repository:"已下载到仓库"};
  const cloudNames={unchecked:"未检查",not_listed:"未收录",available:"云端可补",shader_available:"云端 Shader 可补",multiple:"云端多候选需确认",downloaded:"已下载"};
  const installedStates=new Set(["installed","shader_installed","shader_builtin","downloaded","downloaded_to_repository"]);
  const copyStates=new Set(["available","guid_only","shader_repository_available","downloaded_to_repository"]);
  const missingGUIDStates=new Set(["not_found","guid_only","version_mismatch"]);
  const cloudAvailableStates=new Set(["available","shader_available"]);
  const queryable=row=>missingGUIDStates.has(row.local) || row.local==="shader_unmatched";
  let index;
  let report;
  let busy=false;
  let selected=new Set();
  let anchor;
  let sort={index:0,direction:"descending"};
  let resultRows=[];

  function note(text,error) {
    feedback.textContent=text;
    feedback.classList.toggle("completion-error",Boolean(error));
  }
  async function run(callback) {
    try {return await callback();}
    catch (error) {note(String(error?.message || error),true);return undefined;}
  }

  function checkedScope() {
    return page.querySelector('[name="completion-scope"]:checked').value==="selected";
  }
  function scoped() {
    const rows=report?.rows || [];
    return checkedScope() ? rows.filter(row=>selected.has(row.id)) : rows;
  }
  function controls() {
    get("completion-build").disabled=busy || !index?.configured;
    get("completion-check").disabled=busy || !index?.ready || !cards().length;
    const rows=scoped();
    get("completion-copy").disabled=busy || !rows.some(row=>copyStates.has(row.local));
    get("completion-cloud-check").disabled=busy || !rows.some(queryable);
    get("completion-cloud-check").title=index?.cloudReady?"":"请在软件设置中启用云端服务";
    get("completion-download").disabled=busy || !rows.some(row=>queryable(row) && row.candidates?.length);
    get("completion-export").disabled=busy || !report?.rows?.some(row=>row.guid && missingGUIDStates.has(row.local));
    for (const id of ["completion-add-files","completion-add-folder","completion-game-source","completion-settings"]) get(id).disabled=busy;
    for (const button of page.querySelectorAll(".completion-remove")) button.disabled=busy;
    get("completion-clear").disabled=busy || cards().length===0;
  }
  async function refreshIndex() {
    index=await api.CompletionIndex();
    if (index.ready) {
      const time=index.updated>0 ? new Date(index.updated*1000).toLocaleString("sv-SE").slice(0,16) : "时间未知";
      get("completion-stage").textContent="索引已就绪："+number.format(index.count)+" 个 Mod，更新于 "+time;
    } else {
      get("completion-stage").textContent=index.configured ? "尚未建立全局 Mod 索引。建立后才能检查卡片。" : "尚未配置游戏 Mods 或 Mod 仓库目录。";
    }
    get("completion-build").textContent=index.ready?"重新建立索引":"建立全局 Mod 索引";
    get("completion-settings").hidden=Boolean(index.configured);
    controls();
  }
  function cancel(inline=false) {
    get(inline?"completion-cloud-cancel":"completion-cancel").disabled=true;
    get(inline?"completion-cloud-progress-message":"completion-progress-message").textContent="正在取消…";
    void api.ModRepositoryCancel();
  }
  get("completion-cancel").addEventListener("click",()=>cancel());
  get("completion-cloud-cancel").addEventListener("click",()=>cancel(true));
  work.addEventListener("cancel",event=>{event.preventDefault();cancel();});

  async function working(title,callback,inline=false) {
    if (busy) return undefined;
    busy=true;
    controls();
    const progress=get(inline?"completion-cloud-progress":"completion-progress");
    const status=get(inline?"completion-cloud-progress-message":"completion-progress-message");
    const cancelButton=get(inline?"completion-cloud-cancel":"completion-cancel");
    const inlineRow=get("completion-cloud-progress-row");
    if (inline) inlineRow.hidden=false;
    else get("completion-work-title").textContent=title;
    cancelButton.disabled=false;
    progress.removeAttribute("value");
    status.textContent=inline?title:"";
    if (!inline) work.showModal();
    let active=true;
    let polling=false;
    const timer=setInterval(async()=>{
      if (polling || cancelButton.disabled) return;
      polling=true;
      try {
        const state=await api.ModRepositoryProgress();
        if (!active) return;
        if (state.total>0) {
          progress.max=state.total;
          progress.value=state.current;
        }else progress.removeAttribute("value");
        status.textContent=[state.phase,state.file].filter(Boolean).join(" · ");
      } catch {} finally {polling=false;}
    },175);
    try {return await callback();}
    finally {
      active=false;
      clearInterval(timer);
      if (inline) inlineRow.hidden=true;
      else work.close();
      busy=false;
      controls();
    }
  }

  function filterRow(row) {
    switch(filter.value) {
      case "missing":return !installedStates.has(row.local);
      case "available":return copyStates.has(row.local) && row.local!=="downloaded_to_repository";
      case "not_found":return row.local==="not_found";
      case "cloud_available":return cloudAvailableStates.has(row.cloud);
      case "cloud_checked":return row.cloud!=="unchecked";
      case "installed":return installedStates.has(row.local);
      default:return true;
    }
  }
  const labels=(row)=>[row.card,row.game.toUpperCase(),row.guid,row.name || "",localNames[row.local] || row.local,cloudNames[row.cloud] || row.cloud];
  const collator=new Intl.Collator("zh-CN",{numeric:true});

  function summary() {
    const rows=report?.rows || [];
    if (!report) return "表格：0 行";
    const count=predicate=>number.format(rows.filter(predicate).length);
    const shaderRows=rows.filter(row=>row.local==="shader_unmatched");
    const available=count(row=>cloudAvailableStates.has(row.cloud));
    const candidates=count(row=>row.cloud==="multiple");
    return "表格："+number.format(resultRows.length)+" / "+number.format(rows.length)+" 行"
      +" | 已安装 "+count(row=>installedStates.has(row.local))
      +" | 仓库可补 "+count(row=>copyStates.has(row.local) && row.local!=="downloaded_to_repository")
      +" | 云端可补 "+available
      +" | 仓库未找到 "+count(row=>row.cloud==="not_listed")
      +" | 云端多候选需确认 "+count(row=>row.cloud==="multiple" || row.local==="guid_only" || row.local==="version_mismatch")
      +(candidates!=="0"?"｜多候选 "+candidates:"")
      +(shaderRows.length?"｜Shader 来源未匹配 "+number.format(new Set(shaderRows.map(row=>row.shader?.toLowerCase()).filter(Boolean)).size)+" 个唯一名称 / "+number.format(shaderRows.length)+" 条引用":"")
      +(selected.size?" · 选中 "+number.format(selected.size)+" 行":"");
  }

  function rowTooltip(row) {
    const origin={scene_modid:"场景本体",scene_embedded_kkex:"内嵌角色"}[row.source];
    const fields=[row.category&&"分类 "+row.category,row.slot&&"槽位 "+row.slot,row.localSlot&&"本地槽位 "+row.localSlot,row.property&&"属性 "+row.property].filter(Boolean);
    return [row.cardPath,row.guid&&"GUID："+row.guid,row.shader&&"Shader："+row.shader,
      row.shader&&"MaterialEditor Shader · "+row.materials+" 个材质"+(row.samples?.length?" · "+row.samples.slice(0,4).join("、"):""),
      fields.join(" · "),origin&&"来源："+origin,row.targetFolder&&"补齐目录："+row.targetFolder,
      row.diagnostic,row.candidates?.length>1&&"云端候选："+row.candidates.length,row.modPath].filter(Boolean).join("\n");
  }

  function rowTone(row) {
    if (cloudAvailableStates.has(row.cloud)) return "cloud";
    if (row.cloud==="multiple" || ["guid_only","version_mismatch","shader_unmatched"].includes(row.local)) return "manual";
    if (row.local==="not_found") return "missing";
    if (installedStates.has(row.local)) return "installed";
    return "available";
  }

  function selectRow(row,event,focus) {
    if (event.shiftKey && anchor) {
      const start=resultRows.findIndex(item=>item.id===anchor);
      const end=resultRows.findIndex(item=>item.id===row.id);
      if (start>=0 && end>=0) {
        if (!event.ctrlKey && !event.metaKey) selected.clear();
        for (const item of resultRows.slice(Math.min(start,end),Math.max(start,end)+1)) selected.add(item.id);
      }
    } else if (event.ctrlKey || event.metaKey) {
      if (selected.has(row.id)) selected.delete(row.id);else selected.add(row.id);
      anchor=row.id;
    } else {
      selected=new Set([row.id]);
      anchor=row.id;
    }
    for (const element of table.rows) element.setAttribute("aria-selected",String(selected.has(element.dataset.id)));
    const count=get("completion-result-count");
    count.textContent=summary();
    if (focus) Array.from(table.rows).find(element=>element.dataset.id===row.id)?.focus();
    controls();
  }

  function paint() {
    resultRows=(report?.rows || []).filter(filterRow);
    resultRows.sort((a,b)=>collator.compare(labels(a)[sort.index],labels(b)[sort.index])*(sort.direction==="ascending"?1:-1));
    const visible=new Set(resultRows.map(row=>row.id));
    selected=new Set([...selected].filter(id=>visible.has(id)));
    if (!visible.has(anchor)) anchor=undefined;
    const fragment=document.createDocumentFragment();
    for (const [position,item] of resultRows.entries()) {
      const row=document.createElement("tr");
      row.tabIndex=0;
      row.dataset.id=item.id;
      row.dataset.tone=rowTone(item);
      row.setAttribute("aria-selected",String(selected.has(item.id)));
      const tooltip=rowTooltip(item);
      for (const name of labels(item)) {
        const cell=row.insertCell();
        cell.textContent=name;
        cell.title=tooltip || name;
      }
      row.addEventListener("click",event=>selectRow(item,event,false));
      row.addEventListener("keydown",event=>{
        if (event.key===" "||event.key==="Enter") {
          event.preventDefault();
          selectRow(item,event,false);
        }else if (event.key==="ArrowDown"||event.key==="ArrowUp") {
          const next=resultRows[position+(event.key==="ArrowDown"?1:-1)];
          if (next) {event.preventDefault();selectRow(next,event,true);}
        }
      });
      fragment.append(row);
    }
    table.replaceChildren(fragment);
    get("completion-result-count").textContent=summary();
    controls();
  }

  page.addEventListener("onion:completion-queuechange",()=>{
    report=undefined;
    selected.clear();
    anchor=undefined;
    paint();
  });
  page.addEventListener("onion:completion-sort",({detail})=>{sort=detail;paint();});
  filter.addEventListener("change",paint);
  for (const control of page.querySelectorAll('[name="completion-scope"]')) control.addEventListener("change",controls);

  async function addPaths(paths) {
    if (!paths?.length) return;
    const result=await working("正在添加卡片…",()=>api.CompletionQueuePaths(paths));
    if (result) addNativeCards(result);
  }
  page.addEventListener("onion:completion-drop",({detail})=>run(()=>addPaths(detail)));
  async function choose(folder) {
    return run(async()=>{
      if (folder) {
        const path=await api.CompletionChooseFolder();
        if (path) await addPaths([path]);
      }else await addPaths(await api.CompletionChooseCards());
    });
  }

  async function addConfigured(game,kind) {
    return run(async()=>{
      const result=await working("正在收集游戏卡片…",()=>api.CompletionGameQueue(game,kind));
      if (result) addNativeCards(result);
    });
  }

  function on(id,callback) {get(id).addEventListener("click",()=>run(callback));}
  on("completion-build",async()=>{
    await working("正在建立全局 Mod 索引…",()=>api.ModRepositoryBuild());
    report=undefined;
    selected.clear();
    await refreshIndex();
    paint();
    note("全局索引已更新。");
  });
  on("completion-check",async()=>{
    report=await working("正在检查卡片依赖…",()=>api.CompletionCheck(cards()));
    selected.clear();
    anchor=undefined;
    paint();
    note(["检查完成 · "+number.format(report.rows.length)+" 条依赖",...(report.warnings || []).slice(0,4)].join("\n"));
  });

  function formatSize(bytes) {
    if (!(bytes>0)) return "";
    const unit=Math.min(3,Math.floor(Math.log(bytes)/Math.log(1024)));
    return new Intl.NumberFormat("zh-CN",{maximumFractionDigits:1}).format(bytes/1024**unit)+" "+["B","KiB","MiB","GiB"][unit];
  }

  function confirm(title,text,candidates=[]) {
    get("completion-action-title").textContent=title;
    const list=get("completion-candidate-list");
    const message=get("completion-action-message");
    const submit=action.querySelector('[value="apply"]');
    list.replaceChildren();
    const selectors=new Map();
    const choices=()=>Object.fromEntries(Array.from(selectors,([id,options])=>[id,options.filter(input=>input.checked).map(input=>input.value)]));
    const update=()=>{
      const selectedFiles=choices();
      submit.disabled=Object.values(selectedFiles).some(files=>files.length===0);
      message.textContent=typeof text==="function" ? text(selectedFiles) : text;
    };
    for (const row of candidates) {
      const group=document.createElement("fieldset");
      const legend=document.createElement("legend");
      legend.textContent=row.card+" · "+(row.shader || row.guid);
      group.append(legend);
      const options=[];
      for (const entry of row.candidates) {
        const label=document.createElement("label");
        const input=document.createElement("input");
        input.type="checkbox";
        input.value=entry.id;
        input.addEventListener("change",update);
        label.append(input,[entry.name || row.shader || row.guid,entry.version,entry.author,formatSize(entry.size),entry.id.slice(0,10)].filter(Boolean).join(" · "));
        options.push(input);
        group.append(label);
      }
      const all=document.createElement("button");
      all.className="completion-button";
      all.type="button";
      all.textContent="全选";
      all.addEventListener("click",()=>{
        for (const input of options) input.checked=true;
        update();
      });
      group.append(all);
      list.append(group);
      selectors.set(row.id,options);
    }
    update();
    action.returnValue="cancel";
    return new Promise((resolve)=>{
      action.addEventListener("close",()=>{
        if (action.returnValue!=="apply"){resolve(null);return;}
        resolve(choices());
      },{once:true});
      action.showModal();
    });
  }

  function summarize(result,label) {
    report=result.report;
    paint();
    note([label+" · "+number.format(result.count)+" 个 Mod"+(result.skipped?" · 跳过 "+result.skipped+" 个":""),
      ...(result.warnings || []).slice(0,5)].join("\n"));
  }
  on("completion-copy",async()=>{
    const rows=scoped().filter(row=>copyStates.has(row.local));
    const groups=new Map();
    for (const row of rows) {
      const group=row.copyDirectory || row.game.toUpperCase()+" Mods/"+(row.targetFolder || "ForCharactersLoading");
      if (!groups.has(group)) groups.set(group,new Set());
      groups.get(group).add(row.modPath || row.id);
    }
    const message=["将处理 "+rows.length+" 条仓库可补的依赖，遇到同名文件会跳过。",
      ...Array.from(groups,([group,files])=>group+" · "+files.size+" 个文件")].join("\n");
    if (!await confirm("从外部仓库复制到游戏 Mods",message)) return;
    const result=await working("正在复制 Mod…",()=>api.CompletionCopy(report.id,[...selected],checkedScope()));
    summarize(result,"本地复制完成");
    await refreshIndex();
  });
  on("completion-cloud-check",async()=>{
    if (!index?.cloudReady) {
      note("请在软件设置中启用并配置云端服务。",true);
      return;
    }
    report=await working("正在检查云端…",()=>api.CompletionCheckCloud(report.id,[...selected],checkedScope()),true);
    paint();
    note(["云端检查完成。",...(report.cloudWarnings || []).slice(0,5)].join("\n"),Boolean(report.cloudWarnings?.length));
  });
  on("completion-download",async()=>{
    if (!index?.cloudReady) {
      note("请在软件设置中启用并配置云端服务。",true);
      return;
    }
    const rows=scoped().filter(row=>queryable(row) && row.candidates?.length);
    const preview=choices=>{
      const groups=new Map();
      let totalSize=0;
      let count=0;
      for (const row of rows) {
        const directory=row.downloadDirectory || row.game.toUpperCase()+" Mods";
        if (!groups.has(directory)) groups.set(directory,new Set());
        const files=groups.get(directory);
        for (const file of row.candidates) {
          if (files.has(file.id) || row.candidates.length>1 && !choices[row.id]?.includes(file.id)) continue;
          files.add(file.id);
          count++;
          totalSize+=file.size || 0;
        }
      }
      return ["已选 "+count+" 个文件"+(totalSize?" · 预计 "+formatSize(totalSize):""),
        ...Array.from(groups,([directory,files])=>files.size?directory+" · "+files.size+" 个文件":"").filter(Boolean)].join("\n");
    };
    const choices=await confirm("下载云端可补 Mod",preview,rows.filter(row=>row.candidates.length>1));
    if (choices===null) return;
    const result=await working("正在下载云端 Mod…",()=>api.CompletionDownloadSelection(report.id,[...selected],checkedScope(),choices),true);
    summarize(result,"云端下载完成");
    await refreshIndex();
  });
  on("completion-export",async()=>{
    const path=await api.CompletionChooseExport();
    if (!path) return;
    const count=await api.CompletionExport(report.id,path);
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
  function resetReport() {
    report=undefined;
    selected.clear();
    paint();
  }
  window.addEventListener("onion:mod-sources-changed", resetReport);
  window.addEventListener("onion:mod-index-changed", resetReport);
  window.onionCompletionNative={choose,addConfigured,saveCloudSettings,refreshCardSources};
  controls();
})();

