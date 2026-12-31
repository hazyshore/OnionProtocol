(() => {
  const api=window.onionDesktopApp;
  if (!api?.EditorRead) return;
  const {get,form,page,report,chooseTab,validateForm,encodedURL,showNativeCard,addNativeQueue,setQueueStatus,showDroppedImage,clearDroppedImage,paths}=window.onionEditorUI;
  const work=get("editor-work-dialog");
  const action=get("editor-action-dialog");
  get("editor-stage").textContent="本地编辑 · 覆盖写回前自动备份";
  let active;
  let baseline=new Map();
  let savedCopy=null;
  let jsonLoaded=false;
  let applying=false;
  const selectedTextures=new Set();
  const replacements=new Map();
  const textures=new Map();
  const textureURLs=new Set();
  const loadedImages=new WeakMap();
  const textureViewer=window.onionEditorTexture;
  let loadThumbnails=Promise.resolve();

  function message(error) {
    return String(error?.message || error);
  }
  async function run(callback) {
    try {return await callback();}
    catch (error) {report(message(error)); return undefined;}
  }
  let batchCanCancel=false;
  const progress=get("editor-work-progress");
  const progressFile=get("editor-work-file");
  function cancelBatch() {
    if (!batchCanCancel) return;
    get("editor-work-cancel").disabled=true;
    get("editor-work-title").textContent="正在取消…";
    void api.EditorBatchCancel();
  }
  get("editor-work-cancel").addEventListener("click",cancelBatch);
  async function working(title,callback,batch=false) {
    if (applying) throw new Error("请等待当前编辑操作完成。");
    applying=true;
    get("editor-work-title").textContent=title;
    batchCanCancel=batch;
    get("editor-work-footer").hidden=!batch;
    get("editor-work-cancel").disabled=false;
    progress.removeAttribute("value");
    progressFile.hidden=true;
    work.showModal();
    let checking=false;
    let done=false;
    const timer=batch ? setInterval(async()=>{
      if (checking) return;
      checking=true;
      try {
        const state=await api.EditorBatchProgress();
        if (done || !state.total) return;
        progress.max=state.total;
        progress.value=state.current;
        progressFile.textContent=state.file || "";
        progressFile.hidden=!state.file;
      } catch {} finally {checking=false;}
    },160) : undefined;
    try {return await callback();}
    finally {done=true;clearInterval(timer);work.close();applying=false;batchCanCancel=false;}
  }
  work.addEventListener("cancel",(event)=>{event.preventDefault();cancelBatch();});

  function confirm(title,text) {
    get("editor-action-title").textContent=title;
    get("editor-action-message").textContent=text;
    action.returnValue="cancel";
    return new Promise((resolve)=>{
      action.addEventListener("close",()=>resolve(action.returnValue==="confirm"),{once:true});
      action.showModal();
    });
  }

  function controls() {
    const basic=["editor-show-blocks","editor-export-json","editor-show-compat","editor-kkex-refresh"];
    for (const id of basic) get(id).disabled=!active;
    const readOnly=Boolean(active?.readOnlyReason);
    for (const id of ["editor-save-as","editor-overwrite","editor-convert"]) get(id).disabled=!active || readOnly;
    for (const id of ["editor-preview-diff","editor-replace-image","editor-choose-image"]) get(id).disabled=readOnly;
    get("editor-export-kkex-json").disabled=!active?.hasKKEx;
    const kkex=active?.blocks?.find(block=>block.name==="KKEx");
    get("editor-export-kkex-bin").disabled=!active?.hasKKEx || kkex?.raw_size===0;
    for (const id of ["editor-batch-kk","editor-batch-kks"]) get(id).disabled=!paths().length;
    for (const id of ["editor-texture-all","editor-texture-none","editor-texture-invert"]) get(id).disabled=!textures.size;
    get("editor-texture-export").disabled=!selectedTextures.size;
  }
  page.addEventListener("onion:editor-queue",controls);

  function fieldValues() {
    const values=new Map();
    for (const field of form.elements) {
      if (!field.name || field.disabled || field.readOnly) continue;
      values.set(field.name,field.type==="checkbox" ? field.checked : field.value);
    }
    return values;
  }

  function draftFields() {
    const values={};
    for (const [name,value] of fieldValues()) {
      if (value===baseline.get(name)) continue;
      const key=name.split(".");
      if (key.length===2) {
        (values[key[0]] ||= {})[key[1]]=value;
      } else if (["personality","blood","club","birth_month","birth_day","weak_point"].includes(name)) {
        if (value!=="") values[name]=Number(value);
        else if (name==="birth_month" || name==="birth_day") values[name]=0;
      } else values[name]=value;
    }
    return values;
  }
  function request() {
    return {path:active.path,token:active.token,fields:draftFields(),textures:Array.from(replacements,([id,value])=>({id,data:value.data}))};
  }
  function draftExists(fields=draftFields()) {
    if (!active || (!replacements.size && !Object.keys(fields).length)) return false;
    if (!savedCopy || savedCopy.fields!==JSON.stringify(fields) || savedCopy.textures.size!==replacements.size) return true;
    for (const [id,record] of replacements) if (savedCopy.textures.get(id)!==record.data) return true;
    return false;
  }
  function updateDraftStatus() {
    if (!active) return;
    const draft=draftFields(), dirty=draftExists(draft);
    window.onionDrafts?.set("editor",dirty);
    const fields=Object.values(draft).reduce((count,value)=>count+
      (typeof value==="object" ? Object.keys(value).length : 1),0);
    const count=fields+replacements.size;
    const status=get("editor-draft-status");
    status.dataset.dirty=String(dirty);
    if (dirty) window.onionI18n.bind(status,"editor.unsaved_count",{count},"未保存的修改：{count}");
    else status.textContent=count ? "修改已另存" : "当前无修改";
  }
  form.addEventListener("input",updateDraftStatus);
  function changeText(changes) {
    return changes.length ? changes.map((entry)=>entry.field+"  "+(entry.before || "∅")+" → "+(entry.after || "∅")).join("\n") : "没有字段改动。";
  }

  async function loadCard(path,replaceMessage) {
    const view=await working("正在读取角色卡…",()=>api.EditorRead(path));
    active=view;
    savedCopy=null;
    jsonLoaded=false;
    await showNativeCard(view);
    baseline=fieldValues();
    renderPlugins(view.plugins,view.kkexSummary);
    renderTextures(view.textures);
    controls();
    if (replaceMessage) report(replaceMessage);
    renderReading(view,Boolean(replaceMessage));
  }

  async function load(path) {
    return run(async()=>{
      if (draftExists() && !await confirm("切换角色卡","当前字段或贴图还有未保存的修改。继续载入会放弃这些修改。")) return;
      await loadCard(path);
    });
  }

  async function chooseCards(queueMode) {
    return run(async()=>{
      const chosen=await api.EditorChooseCards();
      if (!chosen?.length) return;
      if (queueMode || chosen.length>1) addNativeQueue(await working("正在检查编辑队列…",()=>api.EditorInspectQueue(chosen)));
      else await load(chosen[0]);
    });
  }
  async function enqueue(files) {
    return run(async()=>addNativeQueue(await working("正在检查编辑队列…",()=>api.EditorInspectQueue(files))));
  }
  page.addEventListener("onion:editor-file-drop",({detail})=>{
    run(async()=>{
      const selected=detail.paths.filter(path=>/\.png$/i.test(path));
      if (!selected.length) return;
      if (detail.target==="queue" || selected.length>1) {
        clearDroppedImage();
        addNativeQueue(await working("正在检查编辑队列…",()=>api.EditorInspectQueue(selected)));
      } else {
        const [item]=await api.EditorInspectQueue(selected);
        if (item?.error) {
          if (!showDroppedImage()) report(item.error);
        } else {
          clearDroppedImage();
          await load(selected[0]);
        }
      }
    });
  });

  async function diff() {
    return run(async()=>{
      const result=await working("正在检查写回差异…",()=>api.EditorPreviewDiff(request()));
      report("写回差异预览\n\n"+changeText(result || []));
    });
  }

  function resultText(title,result) {
    const fields=[title,result.output];
    if (result.backup) fields.push("原卡备份 · "+result.backup);
    fields.push(result.verified ? "重新读取验证通过。" : "结果尚未验证。");
    return fields.join("\n");
  }

  async function save(overwrite) {
    if (!active || !validateForm()) return;
    const draft=request();
    const differences=await working("正在检查写回差异…",()=>api.EditorPreviewDiff(draft)) || [];
    if (overwrite && !differences.length) {report("没有需要写回的改动。");return;}
    const output=overwrite ? "" : await api.EditorChooseOutput(active.path,"card");
    if (!overwrite && !output) return;
    const title=overwrite ? "覆盖原卡并备份" : "另存为新卡";
    if (!await confirm(title, (overwrite ? "覆盖前会先保存原卡备份。\n\n" : output+"\n\n")+changeText(differences))) return;
    const result=await working("正在写回角色卡…",()=>api.EditorSave(draft,output,overwrite));
    if (overwrite) await loadCard(result.output,resultText("已覆盖原卡",result));
    else {
      if (result.verified) {
        savedCopy={fields:JSON.stringify(draft.fields),textures:new Map(draft.textures.map(t=>[t.id,t.data]))};
        updateDraftStatus();
      }
      report(resultText("已另存为新卡",result));
    }
  }
  get("editor-save-as").addEventListener("click",()=>run(()=>save(false)));
  get("editor-overwrite").addEventListener("click",()=>run(()=>save(true)));

  function encodeBlob(blob) {
    return new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onerror=()=>reject(new Error("无法读取所选图片"));
      reader.onload=()=>resolve(String(reader.result).split(",",2)[1]);
      reader.readAsDataURL(blob);
    });
  }

  async function commitPreview(blob) {
    return run(async()=>{
      if (!active) {report("请先载入要替换预览图的角色卡。");return;}
      const text="将替换原卡的外层 PNG 图片并创建备份。角色块数据会保留。"+
        (draftExists() ? "\n\n重新载入后，未保存的字段和贴图修改会重置。":"");
      if (!await confirm("更换角色卡预览图",text)) return;
      const data=await encodeBlob(blob);
      const result=await working("正在替换外层预览图…",
        ()=>api.EditorSave({path:active.path,token:active.token,fields:{},preview:data},"",true));
      await loadCard(result.output,resultText("已更换角色卡预览图",result));
    });
  }

  async function inspect(mode,plugin="") {
    return working("正在读取解析数据…",()=>api.EditorInspect(active.path,active.token,mode,plugin));
  }

  async function inspectJSON() {
    return run(async()=>{
      const data=await inspect("json");
      get("editor-json").querySelector("p").textContent=data;
      jsonLoaded=true;
      chooseTab(get("editor-tab-json"));
    });
  }
  page.addEventListener("onion:editor-tab",({detail})=>{
    if (detail==="editor-tab-json" && active && !jsonLoaded && !applying) void inspectJSON();
  });

  get("editor-show-blocks").addEventListener("click",()=>run(async()=>report(await inspect("blocks"))));
  get("editor-show-compat").addEventListener("click",()=>run(async()=>{
    get("editor-detail").querySelector("p").textContent=await inspect("compatibility");
    chooseTab(get("editor-tab-detail"));
  }));
  get("editor-kkex-refresh").addEventListener("click",()=>{if (active) void load(active.path);});

  for (const [id,type] of [
    ["editor-export-json","json"],["editor-export-kkex-json","kkex-json"],["editor-export-kkex-bin","kkex-bin"]
  ]) {
    get(id).addEventListener("click",()=>run(async()=>{
      const target=await api.EditorChooseOutput(active.path,type);
      if (!target) return;
      await working("正在导出…",()=>api.EditorExport(active.path,active.token,type,target));
      report("已导出\n"+target);
    }));
  }

  get("editor-convert").addEventListener("click",()=>run(async()=>{
    const target=active.game==="kk" ? "kks" : "kk";
    const changes=await working("正在检查转换方案…",()=>api.EditorConversionPreview(active.path,active.token,target)) || [];
    const text="转换到 "+target.toUpperCase()+" 后覆盖原卡并创建备份。插件数据会保留。\n\n"+changeText(changes)+
      (draftExists() ? "\n\n未保存的字段和贴图修改会重置。":"");
    if (!await confirm("转换角色卡",text)) return;
    const result=await working("正在转换角色卡…",()=>api.EditorConvert(active.path,active.token,target));
    await loadCard(result.output,resultText("转换完成",result));
  }));

  const batchDialog=get("editor-batch-dialog");
  const batchFolder=get("editor-batch-folder");
  const batchCopy=get("editor-batch-copy");
  const batchPreserve=get("editor-batch-preserve");
  const batchStart=get("editor-batch-start");
  let batchSetup;
  let batchFolderResult;
  function updateBatchSetup() {
    if (!batchSetup) return;
    const folder=batchFolder.value;
    get("editor-batch-counts").textContent="待转换 "+batchSetup.convert+" 张 · 已是目标类型 "+batchSetup.copy+" 张 · 无法读取 "+batchSetup.invalid+" 张";
    get("editor-batch-destination").textContent=folder
      ? "输出 "+folder.replace(/[\\/]+$/,"")+"\\"+batchSetup.taskName : "请先选择有效的输出位置。";
    batchStart.disabled=!folder || !(batchSetup.convert>0 || batchCopy.checked && batchSetup.copy>0);
  }
  batchCopy.addEventListener("change",updateBatchSetup);
  get("editor-batch-browse").addEventListener("click",()=>run(async()=>{
    if (!batchSetup) return;
    const folder=await api.EditorChooseBatchFolder(batchFolder.value);
    if (!folder) return;
    await api.EditorRememberBatchFolder(batchSetup.game,folder);
    batchFolder.value=folder;
    updateBatchSetup();
  }));
  get("editor-batch-open").addEventListener("click",()=>run(()=>api.ShareOpenFolder(batchFolderResult)));
  function batchLabel(item) {
    if (item.status==="cancelled") return "未处理";
    if (item.status==="failed") return "转换失败";
    if (item.action==="skip") return "已是 "+item.targetGame.toUpperCase();
    if (item.action==="copy") return "原本就是 "+item.targetGame.toUpperCase()+"，已复制";
    return "已转换 "+item.sourceGame.toUpperCase()+" → "+item.targetGame.toUpperCase();
  }
  for (const game of ["kk","kks"]) get("editor-batch-"+game).addEventListener("click",()=>run(async()=>{
    const items=paths();
    if (!items.length) return;
    batchSetup={...await working("正在检查编辑队列…",()=>api.EditorBatchPreview(items,game)),game};
    window.onionI18n.bind(get("editor-batch-title"),"editor.batch_settings",{game:game.toUpperCase()},"批量转 {game} 输出设置");
    window.onionI18n.bind(get("editor-batch-copy-text"),"editor.batch_copy",{game:game.toUpperCase()},"复制已经是 {game} 的角色卡");
    batchFolder.value=batchSetup.folder || "";
    batchCopy.checked=true;
    batchPreserve.checked=true;
    updateBatchSetup();
    batchDialog.returnValue="cancel";
    const ok=await new Promise((resolve)=>{
      batchDialog.addEventListener("close",()=>resolve(batchDialog.returnValue==="confirm"),{once:true});
      batchDialog.showModal();
    });
    if (!ok || !batchFolder.value) return;
    const options={folder:batchFolder.value,game,taskName:batchSetup.taskName,copyExisting:batchCopy.checked,preserveStructure:batchPreserve.checked};
    const result=await working("正在批量转换角色卡…",()=>api.EditorBatchConvertWithOptions(items,options),true);
    for (const row of result.rows || []) setQueueStatus(row.source,batchLabel(row));
    batchFolderResult=result.output;
    const completed=["批量转换完成",result.output,"转换 "+result.converted+" 张 · 复制 "+result.copied+" 张 · 跳过 "+result.skipped+
      " 张 · 失败 "+result.failed.length+" 张 · 未处理 "+result.remaining+" 张",result.record || "",...result.failed.slice(0,20)].filter(Boolean).join("\n");
    report(completed);
    get("editor-batch-done-message").textContent=completed;
    get("editor-batch-done").showModal();
  }));

  function renderReading(view,showFeedback) {
    const blocks=view.blocks || [];
    const blockRows=get("editor-block-summary");
    const pluginRows=get("editor-plugin-summary");
    const contextRows=get("editor-context-blocks");
    blockRows.replaceChildren();
    pluginRows.replaceChildren();
    contextRows.replaceChildren();
    const appendRow=(body,values)=>{
      const row=body.insertRow();
      for (const value of values) {
        const cell=row.insertCell();
        cell.dataset.onionLiteral="";
        cell.textContent=value;
        cell.title=String(value);
      }
      return row;
    };
    for (const block of blocks) {
      const size=block.raw_size>=1024 ? (block.raw_size/1024).toFixed(1)+" KiB" : block.raw_size+" B";
      const row=appendRow(blockRows,[block.name,block.version || "—",size]);
      appendRow(contextRows,[block.name,size]);
      if (block.parse_error) row.cells[0].title=block.name+" · "+block.parse_error;
    }
    for (const [index,plugin] of view.plugins.entries()) {
      const row=appendRow(pluginRows,["",plugin.version || "—",plugin.fields]);
      const link=document.createElement("button");
      link.type="button";
      link.textContent=link.title=plugin.name;
      link.setAttribute("data-onion-literal","");
      link.addEventListener("click",()=>{
        chooseTab(get("editor-tab-kkex"));
        const pluginRow=get("editor-plugin-table").tBodies[0].rows[index];
        pluginRow.focus();
        pluginRow.click();
      });
      row.cells[0].append(link);
    }
    get("editor-block-count").textContent=blocks.length;
    get("editor-plugin-count").textContent=view.plugins.length;
    get("editor-image-count").textContent=view.textures.length;
    get("editor-context-block-count").textContent=blocks.length;
    get("editor-context-plugin-count").textContent=view.plugins.length;
    get("editor-context-image-count").textContent=view.textures.length;
    get("editor-context-block-frame").hidden=!blocks.length;
    get("editor-context-overview").hidden=false;
    get("editor-block-overview").hidden=!blocks.length;
    get("editor-plugin-overview").hidden=!view.plugins.length;
    get("editor-reading-detail").open=false;
    const reportText = view.report;
    window.onionI18n.present(get("editor-reading-text"), () => window.onionReportText(reportText));
    get("editor-report-text").hidden=!showFeedback;
    get("editor-feedback").hidden=!showFeedback;
    get("editor-reading").hidden=false;
  }

  function renderPlugins(plugins,summary) {
    const body=get("editor-plugin-table").tBodies[0];
    body.replaceChildren();
    const info = summary || (plugins.length?"选择插件可查看字段。":"当前卡片没有可读取的插件记录。");
    window.onionI18n.present(get("editor-plugin-detail"), () => window.onionReportText(info));
    for (const plugin of plugins) {
      const row=body.insertRow();
      row.tabIndex=0;
      for (const value of [plugin.name,plugin.version || "—",plugin.fields,plugin.bytes]) {
        const cell=row.insertCell();
        cell.dataset.onionLiteral="";
        cell.textContent=value;
        cell.title=String(value);
      }
      const select=()=>run(async()=>{
        for (const item of body.rows) item.toggleAttribute("data-selected",item===row);
        const description=await api.EditorInspect(active.path,active.token,"plugin",plugin.name);
        window.onionI18n.present(get("editor-plugin-detail"), () => window.onionReportText(description, true));
      });
      row.addEventListener("click",select);
      row.addEventListener("keydown",(event)=>{if (event.key==="Enter") void select();});
    }
  }

  const observer=new IntersectionObserver((entries)=>{
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      observer.unobserve(entry.target);
      const item=loadedImages.get(entry.target);
      if (!item) continue;
      loadThumbnails=loadThumbnails.then(async()=>{
        if (!entry.target.isConnected || item.context!==active) return;
        await rawTexture(item.record);
        await displayTexture(item.record);
      }).catch(()=>{});
    }
  });

  async function rawTexture(record) {
    if (record.raw) return record.raw;
    if (!record.fetching) {
      const context=active;
      record.fetching=(async()=>{
        const encoded=await api.EditorTextureBytes(context.path,context.token,record.info.id);
        if (context!==active || !record.img.isConnected) return undefined;
        if (record.raw) return record.raw;
        const format=record.info.format;
        const type=format==="JPG"?"image/jpeg":"image/"+format.toLowerCase();
        const url=encodedURL(encoded,type);
        textureURLs.add(url);
        record.raw=url;
        return url;
      })().finally(()=>{record.fetching=undefined;});
    }
    return record.fetching;
  }
  async function displayTexture(record) {
    const ticket=++record.renderNumber;
    const raw=record.raw;
    if (!raw) return;
    const url=record.mode==="raw"?raw:await textureViewer.normalURL(raw,record.mode,192);
    if (ticket!==record.renderNumber || !record.img.isConnected) {
      if (url!==raw) URL.revokeObjectURL(url);
      return;
    }
    if (record.variant) {URL.revokeObjectURL(record.variant);textureURLs.delete(record.variant);}
    record.variant=url===raw?undefined:url;
    if (record.variant) textureURLs.add(record.variant);
    record.img.src=url;
  }

  function textureSummary() {
    const total=Array.from(textures.values()).reduce((sum,record)=>sum+record.info.bytes,0);
    window.onionI18n.bind(get("editor-texture-summary"), "editor.texture_info", {count:textures.size, pending:replacements.size, size:total}, "图片 {count} 张 · 待保存替换 {pending} 张 · {size} 字节");
    controls();
    updateDraftStatus();
  }

  function replaceTexture(record) {
    const input=document.createElement("input");
    input.type="file";
    input.accept=".png,.webp,image/png,image/webp";
    input.addEventListener("change",()=>run(async()=>{
      const file=input.files[0];
      if (!file) return;
      if (!/\.(png|webp)$/i.test(file.name) || file.size>16*1024*1024) throw new Error("请选择 16 MiB 以内的 PNG 或 WebP 贴图。");
      const data=await encodeBlob(file);
      const url=URL.createObjectURL(file);
      textureURLs.add(url);
      replacements.set(record.info.id,{data,size:file.size});
      updateDraftStatus();
      if (record.raw) { URL.revokeObjectURL(record.raw);textureURLs.delete(record.raw); }
      record.raw=url;
      await displayTexture(record);
      updateTextureLabels(record);
      textureSummary();
    }),{once:true});
    input.click();
  }

  function updateTextureLabels(record) {
    const {info:item, preview, label, selected, img, modeControl, caption} = record;
    const {t, text} = window.onionI18n;
    const name = ["preview", "face_image"].includes(item.source) ? text(item.name) : item.name;
    img.alt = label.title = name;
    label.textContent = replacements.has(item.id) ? t("editor.texture_dirty",{name},"{name} · 待保存") : name;
    preview.setAttribute("aria-label", t("editor.texture_preview",{name},"查看大图：{name}"));
    selected.setAttribute("aria-label", t("editor.texture_select",{name},"选择贴图：{name}"));
    if (modeControl) modeControl.setAttribute("aria-label", t("editor.texture_mode",{name},"预览方式：{name}"));
    caption.textContent = textureViewer.meta(item) + (item.risks?.length && !item.replaceable ? " · " + text("与其他插件共用") : "");
  }
  window.addEventListener("onion:locale", () => {
    for (const record of textures.values()) updateTextureLabels(record);
  });

  function renderTextures(items) {
    observer.disconnect();
    textures.clear();
    selectedTextures.clear();
    replacements.clear();
    for (const url of textureURLs) URL.revokeObjectURL(url);
    textureURLs.clear();
    const groups={};
    for (const group of ["embedded","material","ksox"]) {
      const panel=get("editor-texture-"+group);
      panel.replaceChildren();
      const grid=document.createElement("div");
      grid.className="editor-texture-grid";
      groups[group]=grid;
      panel.append(grid);
    }
    for (const item of items) {
      const tile=document.createElement("article");
      tile.className="editor-texture-card";
      const image=document.createElement("img");
      const preview=document.createElement("button");
      preview.type="button";
      preview.className="editor-texture-preview";
      preview.disabled=item.format==="BIN";
      preview.append(image);
      const label=document.createElement("strong");
      const info=document.createElement("p");
      const row=document.createElement("div");
      row.className="editor-toolbar";
      const selection=document.createElement("label");
      const selected=document.createElement("input");
      selected.type="checkbox";
      selection.append(selected,document.createTextNode(" 选择"));
      row.append(selection);
      selected.addEventListener("change",()=>{
        if (selected.checked) selectedTextures.add(item.id);else selectedTextures.delete(item.id);
        controls();
      });
      const record={info:item,img:image,label,selected,mode:"raw",renderNumber:0};
      preview.addEventListener("click",()=>run(async()=>{
        const url=await rawTexture(record);
        if (url) textureViewer.show(item,url,record.mode);
      }));
      let modeControl;
      if (textureViewer.hasNormal(item)) {
        modeControl=document.createElement("select");
        for (const [text,key] of [["原图","raw"],["法线解码","normal"],["光照预览","lit"]]) modeControl.add(new Option(text,key));
        modeControl.addEventListener("change",()=>run(async()=>{
          record.mode=modeControl.value;
          await rawTexture(record);
          await displayTexture(record);
        }));
      }
      if (item.replaceable && !active?.readOnlyReason) {
        const replace=document.createElement("button");
        replace.type="button";
        replace.className="editor-button";
        replace.textContent="替换";
        replace.addEventListener("click",()=>replaceTexture(record));
        row.append(replace);
      }
      for (const literal of [preview, label, selected, info]) literal.dataset.onionLiteral = "";
      Object.assign(record, {preview, modeControl, caption:info});
      updateTextureLabels(record);
      tile.append(preview);
      if (modeControl) tile.append(modeControl);
      tile.append(label,info,row);
      groups[item.group]?.append(tile);
      textures.set(item.id,record);
      loadedImages.set(image,{context:active,record});
      if (!preview.disabled) observer.observe(image);
    }
    for (const grid of Object.values(groups)) if (!grid.children.length) grid.parentElement.append("当前没有可显示的图片。");
    textureSummary();
  }

  for (const mode of ["all","none","invert"]) {
    get("editor-texture-"+mode).addEventListener("click",()=>{
      for (const [id,record] of textures) {
        record.selected.checked=mode==="all" || (mode==="invert" && !record.selected.checked);
        if (record.selected.checked) selectedTextures.add(id);else selectedTextures.delete(id);
      }
      controls();
    });
  }
  get("editor-texture-export").addEventListener("click",()=>run(async()=>{
    if (!selectedTextures.size) return;
    const folder=await api.ShareChooseFolder("选择贴图导出目录");
    if (!folder) return;
    const count=await working("正在导出贴图…",()=>api.EditorExportTexturesWithDrafts(active.path,active.token,folder,
      Array.from(selectedTextures),Array.from(replacements,([id,value])=>({id,data:value.data}))));
    report("已导出 "+count+" 张贴图\n"+folder);
  }));

  window.onionEditorNative={hasCard:()=>Boolean(active),load,chooseCards,enqueue,commitPreview,diff,inspectJSON};
  controls();
})();

