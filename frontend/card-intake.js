// The scanner and its temporary extraction directory are scoped to this
// window. Selection uses native IDs, independent of filtering and paging.
window.createCardIntake=function({get,api,roots,current,collected,reveal}){
  const trigger=get("rb-intake-open"),dialog=get("rb-intake");
  if(!api?.PreviewCardIntake)return {drop:()=>false};
  trigger.hidden=false;
  const ui=id=>get("ri-"+id);
  const target=ui("target"),mode=ui("mode"),keep=ui("keep"),apply=ui("apply"),notice=ui("notice");
  const list=ui("list"),filter=ui("filter"),all=ui("all"),details=ui("mods"),progress=ui("progress");
  const size=36,selected=new Set();
  let paths=[],plan,visible=[],page=0,busy=false,timer,completed,revision=0;
  const textOf=e=>e?.message||String(e);
  const leaf=path=>path.split(/[\\/]/).pop();
  const element=(tag,text,cls)=>{
    const node=document.createElement(tag);
    if(text!=null)node.textContent=text;
    if(cls)node.className=cls;
    return node;
  };
  function destinations(path){
    const options=[...new Set([path,...roots()].filter(Boolean))];
    target.replaceChildren(new Option("请选择收录目录",""),...options.map(dir=>new Option(dir,dir)));
    target.value=path||(options.length===1?options[0]:"");
    target.title=target.value;
  }
  function setBusy(value){
    busy=value;
    for(const id of ["files","folder","close","password","retry","clear","choose","target","mode","keep","filter","all"]){
      ui(id).disabled=value || !!completed;
    }
    ui("close").disabled=value;
    ui("cancel").hidden=progress.hidden=!value;
    ui("cancel").disabled=false;
    ui("retry").disabled=ui("clear").disabled=value||!paths.length||!!completed;
    list.inert=value||!!completed;
    clearInterval(timer);
    if(value){
      apply.disabled=true;
      progress.removeAttribute("value");
      const ticket=revision;
      timer=setInterval(async()=>{
        try{
          const state=await api.CardIntakeProgress();
          if(!busy||ticket!==revision||!state?.phase)return;
          ui("stats").textContent=state.phase;
          if(state.total){progress.max=state.total;progress.value=state.current}
        }catch{}
      },300);
    }
  }
  function clear(){
    plan=completed=null;
    paths=[];visible=[];page=0;selected.clear();
    ui("password").value=filter.value="";
    ui("source-text").textContent="拖入 ZIP、7z、RAR、PNG 或文件夹";
    ui("source-text").title="";
    ui("stats").textContent="未添加文件";
    ui("selection").hidden=details.hidden=true;
    list.replaceChildren(element("p","添加文件后，在这里勾选需要收录的卡片。","ri-empty"));
    ui("example").textContent="";
    notice.textContent="只提取卡片和随卡 Mod，确认前不会写入卡库。";
    apply.textContent="确认收录";apply.disabled=true;
    setBusy(false);
  }
  function open(key){
    clear();
    destinations(current(key));
    dialog.showModal();
  }
  function action(fn){
    return async()=>{try{await fn()}catch(e){notice.textContent=textOf(e)}};
  }
  function relative(card){
    if(mode.value==="category")return card.category;
    if(mode.value==="package")return card.package+"\\卡片";
    return "";
  }
  function update(){
    if(!plan||busy||completed)return;
    const mods=new Set();
    let first;
    for(const card of plan.cards||[]){
      if(!selected.has(card.id))continue;
      first ||= card;
      for(const index of card.mods||[])mods.add(index);
    }
    const count=visible.filter(c=>selected.has(c.id)).length;
    all.indeterminate=count>0&&count<visible.length;
    all.checked=!!count&&count===visible.length;
    all.disabled=!visible.length;
    target.title=target.value;
    details.hidden=!mods.size||!keep.checked;
    details.querySelector("summary").textContent="查看匹配的 "+mods.size+" 个 Mod";
    details.querySelector("div").replaceChildren();
    if(details.open && !details.hidden)for(const i of mods){
      const mod=plan.mods[i];
      const line=element("p",[mod.name||mod.guid,mod.version].filter(Boolean).join(" · "));
      line.title=mod.source;
      line.dataset.onionLiteral="";
      details.querySelector("div").append(line);
    }
    const example=ui("example");
    example.textContent=first&&target.value?"示例路径\n"+[target.value.replace(/[\\/]+$/,""),relative(first),first.file].filter(Boolean).join("\\"):"";
    apply.disabled=!target.value||!selected.size;
    apply.textContent=selected.size?"确认收录 "+selected.size+" 张":"确认收录";
    const warnings=plan.warnings||[];
    notice.textContent=[target.value?"":"请先选择收录目录",warnings.length?warnings.join("\n"):"",selected.size?"已选 "+selected.size+" 张"+(keep.checked?" · 匹配 "+mods.size+" 个随卡 Mod":""):""].filter(Boolean).join("\n");
  }
  function paint(){
    const pages=Math.max(1,Math.ceil(visible.length/size));
    page=Math.min(page,pages-1);
    ui("page").textContent=(page+1)+" / "+pages;
    ui("prev").disabled=page===0;
    ui("next").disabled=page===pages-1;
    const fragment=document.createDocumentFragment();
    for(const card of visible.slice(page*size,(page+1)*size)){
      const item=element("label",null,"ri-card");
      const input=element("input");
      input.type="checkbox";
      input.checked=selected.has(card.id);
      input.onchange=()=>{if(input.checked)selected.add(card.id);else selected.delete(card.id);update()};
      const art=element("span","PNG","ri-art");
      const img=new Image();
      img.alt="";
      img.loading="lazy";
      img.decoding="async";
      img.onerror=()=>img.remove();
      img.src="/card-intake/"+encodeURIComponent(plan.id)+"/"+encodeURIComponent(card.id);
      art.append(img);
      const body=element("div");
      const name=element("strong",card.name);
      const source=element("small",card.source);
      source.title=card.source;
      name.dataset.onionLiteral=source.dataset.onionLiteral="";
      const classification=element("span",card.category.split(/[\\/]/).join(" · "));
      const dest=element("span","→ "+[relative(card),card.file].filter(Boolean).join("\\"),"ri-relative");
      dest.dataset.onionLiteral="";
      dest.title=dest.textContent;
      body.append(name,classification,source,dest);
      const badge=element("span",card.mods?.length?card.mods.length+" 个 Mod":"","ri-match");
      item.append(input,art,body,badge);
      fragment.append(item);
    }
    if(!visible.length)fragment.append(element("p",filter.value?"没有符合筛选条件的卡片。":"没有识别到可收录的卡片。请添加 PNG 卡片或检查解压密码。","ri-empty"));
    list.replaceChildren(fragment);
    list.scrollTop=0;
    update();
  }
  function filterCards(){
    const query=filter.value.trim().toLowerCase();
    visible=(plan.cards||[]).filter(c=>!query||[c.name,c.file,c.category].join(" ").toLowerCase().includes(query));
    page=0;
    paint();
  }
  async function scan(add=[]){
    if(busy||completed)return;
    const oldSelection=new Map((plan?.cards||[]).map(c=>[c.source,selected.has(c.id)]));
    paths=[...new Set([...paths,...add].filter(Boolean))];
    if(!paths.length)return;
    const ticket=++revision;
    plan=null;selected.clear();
    ui("selection").hidden=details.hidden=true;
    filter.value=ui("example").textContent="";
    list.replaceChildren();
    ui("source-text").textContent=paths.length===1?leaf(paths[0]):"已添加 "+paths.length+" 个来源";
    ui("source-text").title=paths.join("\n");
    ui("stats").textContent="正在识别卡片和随卡 Mod…";
    notice.textContent="正在读取文件，可随时停止。";
    setBusy(true);
    try{
      const result=await api.PreviewCardIntake(paths,ui("password").value);
      if(ticket!==revision)return;
      plan=result;
      const cards=plan.cards||[];
      for(const card of cards)if(oldSelection.get(card.source)!==false)selected.add(card.id);
      ui("selection").hidden=!cards.length;
      ui("stats").textContent="识别到 "+cards.length+" 张卡片 · "+(plan.mods?.length||0)+" 个 Mod"+(plan.ignored?" · 忽略 "+plan.ignored+" 项":"");
    }catch(e){
      ui("stats").textContent="未完成识别";
      notice.textContent=textOf(e);
    }finally{
      if(ticket===revision){setBusy(false);if(plan)filterCards()}
    }
  }
  async function save(){
    if(completed){
      const path=completed.destination;
      dialog.close();
      await reveal(path);
      return;
    }
    if(!plan||!selected.size||!target.value||busy)return;
    revision++;
    setBusy(true);
    notice.textContent="正在复制卡片和匹配的随卡 Mod…";
    try{
      const result=await api.ApplyCardIntake(plan.id,[...selected],target.value,mode.value,keep.checked);
      completed=result;
      const ok=result.cards||result.skipped;
      ui("stats").textContent="收录 "+result.cards+" 张卡片 · 保存 "+result.mods+" 个 Mod · 跳过 "+result.skipped+" 项";
      notice.textContent=result.warnings?.length?result.warnings.join("\n"):"已保存到 "+result.destination;
      ui("selection").hidden=true;
      list.replaceChildren(element("p",ok?"可前往卡库预览角色和补全所需 Mod。":"没有写入新文件。","ri-empty"));
      apply.textContent="查看收录目录";
      if(ok)await collected(result.destination);
    }catch(e){notice.textContent=textOf(e)}
    finally{
      setBusy(false);
      apply.disabled=completed?!(completed.cards||completed.skipped):false;
    }
  }
  trigger.onclick=()=>open("");
  ui("files").onclick=action(async()=>{const files=await api.ChooseCardIntakeFiles();if(files?.length)await scan(files)});
  ui("folder").onclick=action(async()=>{const dir=await api.ChooseCardIntakeFolder();if(dir)await scan([dir])});
  ui("choose").onclick=action(async()=>{const dir=await api.ChooseCardIntakeFolder();if(dir){destinations(dir);update()}});
  ui("close").onclick=()=>dialog.close();
  ui("retry").onclick=()=>scan();
  ui("clear").onclick=action(async()=>{await api.CancelCardIntake();clear()});
  ui("cancel").onclick=action(async()=>{ui("cancel").disabled=true;await api.CancelCardIntake()});
  ui("prev").onclick=()=>{page--;paint()};
  ui("next").onclick=()=>{page++;paint()};
  filter.oninput=filterCards;
  target.onchange=update;
  mode.onchange=()=>{if(plan)paint()};
  keep.onchange=update;
  details.ontoggle=update;
  all.onchange=()=>{for(const c of visible)if(all.checked)selected.add(c.id);else selected.delete(c.id);paint()};
  apply.onclick=action(save);
  dialog.addEventListener("cancel",event=>{if(busy)event.preventDefault()});
  dialog.addEventListener("close",()=>{
    revision++;
    clearInterval(timer);
    void api.CancelCardIntake().catch(()=>{});
    clear();
  });
  dialog.ondragover=e=>{e.preventDefault();e.dataTransfer.dropEffect="copy"};
  dialog.ondrop=e=>e.preventDefault();
  return {drop(files,key,node){
    if(!dialog.open && !node?.closest("#rb-intake-open") && !files?.some(p=>/\.(zip|7z|rar)$/i.test(p)))return false;
    if(!dialog.open)open(key);
    if(!busy&&!completed)void scan(files);
    return true;
  }};
};
