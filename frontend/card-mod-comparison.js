// The current card stays mounted while its dependency groups are reviewed.
window.createCardModComparison = function({get,api,formatBytes,copy,openRepository,resetTilt,refresh}) {
  const dialog=get("rb-focus"), panel=get("cf-compare"), pairBox=get("cf-pair");
  const menu=get("cf-pack-menu"), confirm=get("cf-confirm"), feedback=get("cf-feedback");
  const deep=get("cf-deep"), recommended=get("cf-recommended"), more=get("cf-more");
  const prev=get("cf-group-prev"), next=get("cf-group-next"), backButton=get("cf-back");
  const repository=get("cf-repository"), comparison=window.modComparison;
  const hero=get("rb-hero"), fly=hero.parentElement;
  let groups=[], byRow=new Map(), index=0, origin, revision=0, noticeTimer;
  let pair=[], advice={}, matches, analysis, saving=false, expanded=false, ready=false;
  const active=()=>!panel.hidden;
  const message=error=>error?.message || String(error);
  const el=(tag,text,cls)=>{
    const item=document.createElement(tag);
    if(text!=null)item.textContent=text;
    if(cls)item.className=cls;
    return item;
  };
  function button(text,action,cls){
    const btn=el("button",text,cls);
    btn.type="button";
    btn.onclick=action;
    return btn;
  }
  function notify(text){
    clearTimeout(noticeTimer);
    feedback.textContent=text;
    feedback.hidden=false;
    noticeTimer=setTimeout(()=>feedback.hidden=true,4200);
  }
  async function attempt(fn){
    const id=revision;
    try { await fn(); } catch(error){ if(id===revision)notify(message(error)); }
  }
  function setRows(rows){
    const unique=new Map();
    byRow=new Map();
    for(const row of rows){
      if(row.state!=="duplicate" || !(row.packages?.length>=2) || !row.packages.every(p=>p.candidate))continue;
      const packs=row.packages;
      const {primary,candidate}=packs[0];
      const exact=primary && packs.every(p=>p.primary===primary && p.candidate.source===candidate.source);
      const guid=exact?primary:row.guid;
      const key=JSON.stringify([candidate.source,guid,packs.map(p=>p.candidate.path).sort()]);
      if(!unique.has(key))unique.set(key,{guid,source:candidate.source,packs,exact});
      byRow.set(row,unique.get(key));
    }
    groups=Array.from(unique.values());
  }
  function summary(host,items){
    if(!groups.length)return;
    const btn=button("重复 GUID "+groups.length,()=>open(groups[0]),"cf-duplicate");
    btn.title="逐组对比当前卡片的重复 Mod";
    host.replaceChildren(btn,...items.slice(1).map(value=>" · "+value));
  }
  function trigger(row){
    const group=byRow.get(row);
    if(!group)return;
    const btn=button("重复 GUID ⇄",event=>{
      event.preventDefault();
      open(group);
    },"cf-duplicate");
    btn.title="对比 "+group.guid;
    return btn;
  }
  function reveal(pack){
    return attempt(()=>api.ModRepositoryRevealFromSource(pack.candidate.source,pack.candidate.path));
  }
  function bindMenu(btn,row,pack){
    const group=byRow.get(row);
    if(!group)return;
    btn.title+=" · 右键查看更多操作";
    btn.oncontextmenu=event=>{
      event.preventDefault();
      event.stopPropagation();
      const item=(label,fn)=>button(label,()=>{menu.hidePopover();btn.focus();fn()});
      const start=()=>open(group,pack.candidate.path);
      menu.replaceChildren(item("对比重复 Mod",start),item("打开文件位置",()=>reveal(pack)),
        item("复制完整路径",()=>attempt(async()=>{await copy(pack.candidate.path);notify("已复制 Mod 路径")})));
      if(group.exact)menu.append(item("归档此文件…",()=>{start();ask(0,false)}));
      menu.showPopover();
      menu.style.left=Math.max(4,Math.min(event.clientX,innerWidth-menu.offsetWidth-5))+"px";
      menu.style.top=Math.max(4,Math.min(event.clientY,innerHeight-menu.offsetHeight-5))+"px";
      menu.firstChild.focus();
    };
  }
  function transition(show){
    const before=fly.getBoundingClientRect();
    resetTilt();
    panel.hidden=!show;
    const caption=get("cf-compare-card");
    caption.hidden=!show;
    caption.title=caption.textContent=get("cf-name").textContent;
    const close=get("cf-close");
    close.title=show?"返回卡片预览":"关闭卡片预览";
    close.setAttribute("aria-label",close.title);
    hero.inert=show;
    dialog.toggleAttribute("data-comparing",show);
    dialog.setAttribute("aria-labelledby",show?"cf-compare-title":"cf-name");
    dialog.scrollTop=0;
    const after=fly.getBoundingClientRect();
    if(!after.width || !before.width)return;
    const x=before.left-after.left+(before.width-after.width)/2;
    const y=before.top-after.top+(before.height-after.height)/2;
    fly.animate([{transform:"translate("+x+"px,"+y+"px) scale("+before.width/after.width+")"},{transform:"none"}],
      {duration:260,easing:"cubic-bezier(.18,.8,.2,1)"});
  }
  function open(group,path){
    origin=document.activeElement;
    if(!get("rt-panel").hidden)get("rt-close").click();
    expanded=false;
    transition(true);
    select(groups.indexOf(group),path);
    backButton.focus({preventScroll:true});
  }
  function back(){
    if(saving)return;
    if(confirm.open){confirm.close();return}
    revision++;
    analysis?.abort();
    analysis=null;
    transition(false);
    pairBox.replaceChildren();
    (origin?.isConnected?origin:get("cf-close")).focus({preventScroll:true});
    origin=null;
    pair=[];
    advice={};
    matches=undefined;
    get("cf-archive").onclick=null;
  }
  function reset(){
    saving=false;
    get("cf-close").disabled=false;
    if(confirm.open)confirm.close();
    if(menu.matches(":popover-open"))menu.hidePopover();
    menu.replaceChildren();
    if(active())back();
    revision++;
    feedback.hidden=true;
    clearTimeout(noticeTimer);
    setRows([]);
  }
  function status(text,tone=""){
    const line=get("cf-advice");
    line.textContent=text;
    line.dataset.tone=tone;
  }
  function sync(){
    const group=groups[index], locked=saving || !!analysis;
    prev.disabled=locked || index===0;
    next.disabled=locked || index===groups.length-1;
    repository.disabled=locked || !group.exact;
    backButton.disabled=get("cf-close").disabled=saving;
    deep.disabled=saving || !ready;
    deep.textContent=analysis?"取消分析":"深度分析";
    recommended.disabled=locked || !ready || !advice.side || !group.exact;
    for(const input of pairBox.querySelectorAll("select,.cf-manual"))input.disabled=locked;
    more.textContent=expanded?"收起详情":"更多详情";
    more.setAttribute("aria-expanded",String(expanded));
    pairBox.toggleAttribute("data-expanded",expanded);
  }
  function describeAdvice(text){
    const group=groups[index];
    advice.message=text;
    if(!group.exact){
      advice.side="";
      status("这些文件通过不同的主 GUID 匹配了该依赖，仅供对比，请手动核对。","warn");
    }else if(advice.side && pair[advice.side==="left"?0:1].enabled && !pair[advice.side==="left"?1:0].enabled){
      advice.side="";
      status("另一份 Mod 已禁用，归档当前启用的文件可能导致依赖缺失。请手动核对。","warn");
    }else status(text,advice.side?"ok":"warn");
  }
  function paintFacts(results=[]){
    const facts=pair.map((pack,i)=>{
      const file=pack.candidate, result=results[i]||{};
      return [["版本",pack.version],["作者",file.author],["文件大小",formatBytes(file.size)],
        ["状态",pack.enabled?"已启用":"已禁用"],["位置",file.relative||file.path],
        ["目标游戏",file.game],["主 GUID",pack.primary],["完整路径",file.path],
        ["SHA256",result.sha256 || file.sha256 || "未记录"],["ZIP 内容指纹",result.zip],
        ["Unity 对象",result.objects],["深度指纹",result.deep],["读取错误",result.error||result.deepError]];
    });
    for(const [i,column] of Array.from(pairBox.children).entries()){
      const list=column.querySelector("dl");
      list.replaceChildren();
      facts[i].forEach(([name,value],j)=>{
        const other=facts[1-i][j][1];
        if(j>=5 && value==null && other==null)return;
        const row=el("div",null,j>=5?"cf-extra":"");
        const dd=el("dd",value==null || value===""?"—":value);
        dd.dataset.onionLiteral="";
        dd.title=dd.textContent;
        if(j<4 && value!==other)row.classList.add("cf-diff");
        if(j===4)row.classList.add("cf-location");
        row.append(el("dt",name),dd);
        list.append(row);
      });
      column.querySelector("pre").textContent=((i?advice.rightList:advice.leftList)||[]).join("\n");
      column.toggleAttribute("data-recommended",advice.side===(i?"right":"left"));
    }
  }
  function column(pack,side){
    const group=groups[index], label=side?"右侧":"左侧";
    const box=el("section"), header=el("div",null,"cf-file");
    const art=el("span","Mod","cf-art");
    if(pack.thumbnail){
      const image=new Image();
      image.alt="";
      image.onload=()=>art.replaceChildren(image);
      image.src="/mods/thumb/"+encodeURIComponent(pack.thumbnail);
    }
    const name=el("div");
    const title=el("strong",pack.name||pack.file);
    title.dataset.onionLiteral="";
    title.title=title.textContent;
    name.append(title);
    if(group.packs.length>2){
      const select=el("select");
      select.setAttribute("aria-label",label+"候选");
      for(const [i,p] of group.packs.entries()){
        const option=new Option((i+1)+". "+p.file+" · "+(p.version||"—"),i);
        option.title=p.candidate.path;
        option.disabled=p===pair[1-side];
        select.add(option);
      }
      select.value=String(group.packs.indexOf(pack));
      select.onchange=()=>{
        pair[side]=group.packs[Number(select.value)];
        compare();
        pairBox.children[side].querySelector("select").focus();
      };
      name.append(select);
    }else{
      const file=el("span",pack.file);
      file.title=pack.file;
      file.dataset.onionLiteral="";
      name.append(file);
    }
    header.append(art,name);
    const actions=el("div",null,"cf-actions");
    actions.append(button("打开位置",()=>reveal(pack)));
    if(group.exact)actions.append(button("归档"+label+"…",()=>ask(side,false),"cf-manual"));
    const list=el("pre",null,"cf-extra");
    list.dataset.onionLiteral="";
    box.append(header,el("dl"),list,actions);
    return box;
  }
  function select(position,path){
    index=position;
    const group=groups[index];
    const first=group.packs.find(p=>p.candidate.path===path)||group.packs[0];
    pair=[first,group.packs.find(p=>p!==first)];
    get("cf-group-index").textContent=(index+1)+" / "+groups.length;
    get("cf-compare-guid").textContent=group.guid;
    panel.scrollTop=0;
    compare();
  }
  const files=()=>pair.map(p=>p.candidate);
  async function compare(){
    const id=++revision;
    advice={}; matches=undefined; ready=false;
    pairBox.replaceChildren(...pair.map(column));
    paintFacts();
    status("正在比较两个文件…");
    sync();
    try {
      const result=await api.ModRepositoryRecommend(...files());
      if(id!==revision)return;
      advice=result;
      describeAdvice(comparison.describe(advice));
      paintFacts();
    }catch(error){
      if(id===revision)status(message(error),"warn");
    }finally{
      if(id===revision){ready=true;sync()}
    }
  }
  deep.onclick=async()=>{
    if(analysis){
      analysis.abort();
      deep.disabled=true;
      status("正在取消深度分析…");
      return;
    }
    const id=revision;
    analysis=new AbortController();
    status("正在分析资源包和 Unity 对象…");
    sync();
    try {
      const results=await comparison.compareUnity(api,files(),analysis.signal);
      if(id!==revision)return;
      const outcome=comparison.deepAdvice(results,advice);
      advice=outcome.advice;
      matches=outcome.matches;
      describeAdvice(outcome.message);
      paintFacts(results);
    }catch(error){
      if(id===revision){
        advice.side="";
        status(analysis.signal.aborted?"已取消深度分析。":message(error),"warn");
        paintFacts();
      }
    }finally{
      if(id===revision){analysis=null;sync()}
    }
  };
  function ask(side,useAdvice){
    const chosen=pair[side], group=groups[index];
    if(!group.exact || saving || analysis)return;
    const onlyActive=chosen.enabled && !group.packs.some(p=>p!==chosen && p.enabled);
    get("cf-reason").textContent=onlyActive?"这是此组唯一启用的 Mod，归档后可能缺失依赖。":
      useAdvice?advice.message:"手动归档前，请确认其他文件能提供所需的资源。";
    get("cf-archive-path").textContent=chosen.candidate.path;
    get("cf-archive").onclick=()=>{
      confirm.close();
      archive(group,chosen,useAdvice);
    };
    confirm.showModal();
  }
  async function archive(group,chosen,useAdvice){
    const id=++revision;
    saving=true;
    sync();
    status("正在核对索引并归档…");
    let moved=false;
    try {
      const result=await comparison.archive(api,group.guid,files(),chosen.candidate,useAdvice,matches);
      if(!result.count)throw new Error(result.warnings?.join(" · ")||"未归档任何文件，请重新核对索引。");
      moved=true;
      window.dispatchEvent(new CustomEvent("onion:mods-indexed",{detail:{game:group.source.replace(/_mods$/,""),removed:result.count}}));
      if(id!==revision)return;
      const cleared=result.sideloader?.sideloader_cache_deleted?.length;
      notify(["已归档 "+chosen.file,cleared?"已清理 "+cleared+" 个 BepInEx 缓存目录":"",...(result.warnings||[])].filter(Boolean).join(" · "));
      const order=groups.slice(index).concat(groups.slice(0,index));
      await refresh();
      if(id!==revision)return;
      saving=false;
      backButton.disabled=get("cf-close").disabled=false;
      if(!groups.length){back();return}
      const remaining=order.map(old=>groups.find(g=>g.source===old.source && g.guid===old.guid)).find(Boolean);
      select(remaining?groups.indexOf(remaining):0);
    }catch(error){
      if(id!==revision)return;
      saving=false;
      if(moved){
        back();
        get("cf-mod-list").replaceChildren();
        get("cf-mod-summary").textContent="文件已归档，刷新失败，请重新打开卡片。"+message(error);
      }else{
        ready=true;
        sync();
        status(message(error),"warn");
      }
    }
  }
  recommended.onclick=()=>ask(advice.side==="left"?0:1,true);
  get("cf-cancel").onclick=()=>confirm.close();
  backButton.onclick=back;
  prev.onclick=()=>select(index-1);
  next.onclick=()=>select(index+1);
  more.onclick=()=>{expanded=!expanded;sync()};
  repository.onclick=()=>{
    const {guid,source}=groups[index];
    attempt(()=>openRepository({guid,source,fromCard:true}));
  };
  return {active,reset,setRows,summary,trigger,bindMenu,back};
};
