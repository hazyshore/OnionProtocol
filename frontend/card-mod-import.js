// One card, one review. The native plan owns the source files and the
// destination. Neither the global completion queue nor the card PNG changes.
window.createCardModImport=function({get,api,formatBytes,refresh}){
  const panel=get("cf-supply"),review=get("cf-import-review"),note=get("cf-supply-note");
  const search=get("cf-supply-search"),openButton=get("cf-supply-open");
  const list=get("cf-supply-list"),summary=get("cf-supply-summary"),dest=get("cf-supply-dest");
  const message=get("cf-supply-message"),apply=get("cf-supply-apply"),back=get("cf-supply-back"),full=get("cf-supply-full");
  const host=get("rb-focus"),feedback=get("cf-feedback");
  const sourceNames={repository:"本地仓库",nearby:"附近找到",drop:"手动拖入",installed:"游戏目录"};
  let info,plan,revision=0,timer,feedbackTimer,paths=[],scanning=false,saving=false,failure="";
  const messageOf=e=>e?.message||String(e);
  function el(tag,text,cls){
    const n=document.createElement(tag);
    if(text!=null)n.textContent=text;
    if(cls)n.className=cls;
    return n;
  }
  function notify(text){
    clearTimeout(feedbackTimer);
    feedback.textContent=text;
    feedback.hidden=false;
    feedbackTimer=setTimeout(()=>feedback.hidden=true,4500);
  }
  function reset(){
    revision++;
    clearTimeout(timer);
    clearTimeout(feedbackTimer);
    if(info?.importID)void api?.CancelCardModImport?.(info.importID)?.catch?.(()=>{});
    if(review.open)review.close();
    host.classList.remove("cf-mod-drag");
    panel.hidden=true;
    list.replaceChildren();
    info=plan=null;
    paths=[];
    failure="";
    scanning=saving=false;
    back.disabled=full.disabled=false;
    note.textContent="";
  }
  function failed(text){
    failure=text;
    if(paths.length)notify(text);
  }
  function bind(next){
    const queuedDrop=!info && paths.length>0;
    clearTimeout(timer);
    revision++;
    info=next;
    plan=null;
    scanning=false;
    failure="";
    const available=info.importID && api?.PreviewCardModImport;
    const needed=info.mods?.some(row=>["missing","repository","unknown"].includes(row.state));
    panel.hidden=!available || !needed;
    if(!available){
      if(paths.length)notify("未读取到可匹配的 Mod 依赖");
      paths=[];
      return;
    }
    buttons();
    if(queuedDrop){void scan(true);return}
    if(!needed)return;
    note.textContent=info.indexed?"":"尚无游戏索引，查找时将核对游戏目录";
    if(info.indexed)timer=setTimeout(()=>scan(false),650);
  }
  function label(row,status){
    if(!["missing","repository","unknown"].includes(row.state))return;
    const group=plan?.groups?.find(g=>g.guid===row.guid);
    if(!group)return;
    const options=group.options;
    const button=el("button",options.length>1?"版本待选":options[0].blocked?"需核对":sourceNames[options[0].source]);
    button.type="button";
    button.title="查看匹配文件 · "+row.guid;
    button.onclick=event=>{
      event.preventDefault();
      render();
      show();
      list.children[plan.groups.indexOf(group)]?.scrollIntoView({block:"start"});
    };
    status.replaceChildren(button);
    status.className="cf-supply-match";
  }
  function updateLabels(){
    const rows=new Map((info?.mods||[]).map(row=>[row.guid,row]));
    for(const detail of get("cf-mod-list").children){
      const row=rows.get(detail.dataset.guid),status=detail.querySelector("summary small");
      if(!row||!status||!["missing","repository","unknown"].includes(row.state))continue;
      status.className="";
      status.textContent={missing:"缺失",repository:"仓库有",unknown:"待核对"}[row.state];
      label(row,status);
    }
  }
  function buttons(){
    search.disabled=scanning||saving;
    search.textContent=scanning?"查找中…":"查找附近";
    const groups=plan?.groups||[];
    const ready=groups.filter(g=>g.options.length===1&&!g.options[0].blocked).length;
    openButton.disabled=saving;
    openButton.textContent=ready?"一键补全 "+ready:plan?"查看结果":"一键补全";
  }
  function show(){
    if(!review.open)review.showModal();
  }
  function describe(p){
    const groups=p.groups||[];
    const conflicts=groups.filter(g=>g.options.length>1).length;
    return ["读取 "+p.scanned+" 个文件","匹配 "+groups.length+" 组",
      conflicts&&"待对比 "+conflicts,p.installed&&"已安装或已禁用 "+p.installed,
      p.unrelated&&"无关 "+p.unrelated,p.incompatible&&"游戏不符 "+p.incompatible,
      p.invalid&&"无法识别 "+p.invalid].filter(Boolean).join(" · ");
  }
  async function scan(showReview){
    if(!info?.importID || saving)return;
    clearTimeout(timer);
    const id=++revision;
    const key=info.importID;
    scanning=true;
    panel.hidden=false;
    plan=null;
    buttons();
    updateLabels();
    note.textContent="正在匹配当前卡片所需的 Mod…";
    summary.textContent=info.indexed?note.textContent:"正在核对游戏目录和本地 Mod，首次读取可能需要一些时间…";
    dest.textContent=message.textContent="";
    list.replaceChildren();
    apply.disabled=true;
    apply.textContent="确认导入";
    if(showReview)show();
    try{
      const result=await api.PreviewCardModImport(key,paths,true);
      if(id!==revision)return;
      plan=result;
      const groups=plan.groups||[];
      const nearby=groups.filter(g=>g.options.length===1&&g.options[0].source==="nearby").length;
      const repo=groups.filter(g=>g.options.length===1&&g.options[0].source==="repository").length;
      const conflicts=groups.filter(g=>g.options.length>1).length;
      note.textContent=[nearby&&"附近找到 "+nearby,repo&&"仓库有 "+repo,conflicts&&"待对比 "+conflicts,
        plan.limited&&"仅查找了部分目录"].filter(Boolean).join(" · ") || (groups.length?"匹配 "+groups.length+" 组":"未找到可补全的本地 Mod");
      updateLabels();
      if(review.open)render();
    }catch(error){
      if(id!==revision)return;
      note.textContent=summary.textContent=messageOf(error);
    }finally{
      if(id===revision){scanning=false;buttons()}
    }
  }
  function drop(files){
    host.classList.remove("cf-mod-drag");
    if(!files?.length || saving)return;
    if(failure){notify(failure);return}
    if(!api?.PreviewCardModImport || info && !info.importID){notify("当前卡片没有可匹配的 Mod 依赖");return}
    paths=[...new Set([...paths,...files])];
    if(!info){notify("正在读取卡片，稍后匹配拖入的文件");return}
    void scan(true);
  }
  function selection(){
    return Array.from(list.querySelectorAll("input:checked:not(:disabled)"),n=>n.value);
  }
  function sync(){
    const selected=new Set(selection()),n=selected.size;
    const targets=new Set();
    for(const group of plan?.groups||[])for(const o of group.options){
      if(selected.has(o.id))targets.add(o.target.toLowerCase());
    }
    const clash=targets.size<n;
    message.textContent=clash?"有多个文件将写入同一路径，请取消其中一个。":
      (plan?.limited?"已达到查找上限，可单独拖入目标文件。 ":"")+"仅复制选中的文件，保留原件，不覆盖已有文件。";
    apply.disabled=!n || saving || !plan || clash;
    apply.textContent=n?"确认导入 "+n+" 个":"确认导入";
  }
  function optionRow(option,group,conflict){
    const label=el("label",null,"cf-supply-item");
    const input=el("input");
    input.type=conflict?"radio":"checkbox";
    input.name=group.guid;
    input.value=option.id;
    input.disabled=!!option.blocked;
    input.checked=!conflict && !input.disabled;
    input.onchange=sync;
    const body=el("div"),heading=el("div",null,"cf-supply-heading");
    const title=el("strong",option.name);
    title.dataset.onionLiteral="";
    heading.append(title,el("span",sourceNames[option.source]));
    const meta=el("div",[option.version&&"v"+option.version,option.author,formatBytes(option.size)].filter(Boolean).join(" · "));
    meta.dataset.onionLiteral="";
    const path=el("div",option.path,"cf-supply-path");
    path.dataset.onionLiteral="";
    body.append(heading,meta,path);
    if(option.blocked)body.append(el("b",option.blocked));
    else{
      const target=el("div","→ "+option.target,"cf-supply-path");
      target.dataset.onionLiteral="";
      body.append(target);
    }
    label.append(input,body);
    return label;
  }
  function conflictTools(group){
    const options=group.options,tools=el("div",null,"cf-supply-conflict");
    const bar=el("div",null,"cf-supply-actions");
    const compare=el("button","对比版本"),clear=el("button","暂不导入");
    compare.type=clear.type="button";
    clear.hidden=!!group.reviewOnly;
    const evidence=el("div",null,"cf-supply-evidence");
    let pair=[0,1];
    if(options.length>2){
      for(const side of [0,1]){
        const select=el("select");
        select.ariaLabel=side?"第二份候选":"第一份候选";
        options.forEach((o,i)=>select.add(new Option((i+1)+". "+o.name+" "+o.version,i)));
        select.selectedIndex=side;
        select.onchange=()=>{
          pair[side]=select.selectedIndex;
          compare.disabled=pair[0]===pair[1];
          evidence.replaceChildren();
        };
        bar.append(select);
      }
    }
    clear.onclick=()=>{
      for(const radio of tools.parentElement.querySelectorAll("input"))radio.checked=false;
      sync();
    };
    compare.onclick=async()=>{
      const id=revision;
      const [i,j]=pair;
      compare.disabled=true;
      evidence.textContent="正在比较 ZIP 内容和 ChaList…";
      try{
        const value=await api.CompareCardModImport(plan.id,options[i].id,options[j].id);
        if(id!==revision || pair[0]!==i || pair[1]!==j)return;
        evidence.textContent=window.modComparison.reason(value)+(group.reviewOnly?"。游戏中已有该 Mod，本次跳过。":"。请选择需要的版本。");
        const columns=el("div",null,"cf-supply-columns");
        for(const [k,lines] of [[i,value.leftList],[j,value.rightList]]){
          const o=options[k],column=el("div");
          column.append(el("strong",(k+1)+". "+o.name+" "+o.version),el("pre",(lines||[]).join("\n")));
          columns.append(column);
        }
        evidence.append(columns);
        tools.scrollIntoView({block:"nearest"});
      }catch(e){if(id===revision)evidence.textContent=messageOf(e)}
      finally{compare.disabled=pair[0]===pair[1]}
    };
    bar.append(compare,clear);
    tools.append(bar,evidence);
    return tools;
  }
  function render(){
    const groups=plan.groups||[];
    dest.textContent=[info.title,(plan.game||"").toUpperCase(),plan.destination].filter(Boolean).join("  ·  ");
    summary.textContent=describe(plan);
    list.replaceChildren();
    if(!groups.length)list.append(el("p","没有匹配的待安装文件。可拖入其他 .zipmod、文件夹或压缩包，或前往 Mod 缺失补全。"));
    for(const group of groups){
      const section=el("section"),conflict=group.options.length>1;
      const heading=el("h3",group.guid);
      heading.dataset.onionLiteral="";
      section.append(heading);
      if(conflict)section.append(el("p",group.reviewOnly?"游戏已有其他版本，仅供对比":"多个版本匹配，请选择一个或暂不导入。","cf-supply-tip"));
      for(const option of group.options)section.append(optionRow(option,group,conflict));
      if(conflict)section.append(conflictTools(group));
      list.append(section);
    }
    list.scrollTop=0;
    sync();
  }
  async function install(){
    const ids=selection();
    if(!plan || !ids.length || saving || apply.disabled)return;
    const id=revision,game=plan.game;
    saving=true;
    apply.disabled=back.disabled=full.disabled=true;
    list.inert=true;
    message.textContent="正在核对游戏目录并复制文件…";
    apply.textContent="导入中…";
    try{
      const result=await api.ApplyCardModImport(plan.id,ids);
      if(result.count)window.dispatchEvent(new CustomEvent("onion:mods-indexed",{detail:{game,added:result.count}}));
      if(id!==revision)return;
      const text="已导入 "+result.count+" 个 Mod";
      plan=null;
      paths=[];
      list.replaceChildren();
      summary.textContent=text;
      apply.textContent="已处理";
      if(result.warnings?.length)message.textContent=result.warnings.join("\n");
      else {review.close();notify(text)}
      try{await refresh()}catch(error){notify(text+"，刷新依赖失败："+messageOf(error))}
      if(result.warnings?.length)clearTimeout(timer);
    }catch(error){
      if(id!==revision)return;
      message.textContent=messageOf(error)+"。请返回预览重新查找。";
      plan=null;
      list.replaceChildren();
      updateLabels();
      note.textContent="导入未完成，请重新查找";
      apply.textContent="导入未完成";
    }finally{
      saving=false;
      list.inert=false;
      back.disabled=full.disabled=false;
      buttons();
    }
  }
  openButton.onclick=()=>{
    if(plan){render();show()}
    else if(scanning)show();
    else void scan(true);
  };
  search.onclick=()=>scan(true);
  apply.onclick=install;
  back.onclick=()=>review.close();
  full.onclick=()=>{review.close();get("cf-check").click()};
  review.addEventListener("cancel",event=>{event.stopPropagation();if(saving)event.preventDefault()});
  host.addEventListener("dragover",event=>{
    if(!event.dataTransfer?.types.includes("Files") || host.hasAttribute("data-comparing"))return;
    event.preventDefault();
    event.dataTransfer.dropEffect="copy";
    host.classList.add("cf-mod-drag");
  });
  host.addEventListener("dragleave",event=>{
    if(!event.relatedTarget || !host.contains(event.relatedTarget))host.classList.remove("cf-mod-drag");
  });
  host.addEventListener("drop",event=>{event.preventDefault();host.classList.remove("cf-mod-drag")});
  return {reset,bind,failed,label,drop,open:()=>review.open};
};
