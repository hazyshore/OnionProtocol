(() => {
  const get=id=>document.getElementById(id);
  const ui=id=>get("storage-"+id);
  const api=window.onionDesktopApp;
  const groups=[
    ["assets","游戏资源","blue"],["index","索引与数据库","blue"],["cache","可清理缓存","green"],
    ["history","备份与记录","gold"],["app","其他应用数据","violet"]
  ];
  const labels={
    legacyCards:"卡片目录中的旧缓存",stale:"失效卡片缓存",cardIndex:"卡片扫描索引",cardThumbs:"卡片缩略图",modThumbs:"Mod 预览图",
    manifests:"更新检查缓存",packages:"插件下载包",packets:"预览读取缓存",
    browserDB:"卡片索引与标签库",modDB:"Mod 索引与依赖库",legacyMods:"共享 Mod 缩略图",cardMeta:"历史扫描记录",
    archives:"归档文件",logs:"运行日志",records:"清理记录",backups:"Mod 更新备份",downloads:"未完成的下载",
    runtime:"预览运行组件",preferences:"配置与记录",other:"其他文件",cards:"卡片目录中的 PNG",plugins:"已安装插件与资源",mods:"Mod 文件"
  };
  const hints={
    legacyCards:"仅移除已核实的旧索引和缩略图，保留含标签或其他文件的目录",stale:"原文件夹已不存在，保留标签、收藏与数据库",cardIndex:"下次打开卡片文件夹时重新扫描",cardThumbs:"旧版预览图需要重新生成",
    modThumbs:"下次浏览 Mod 时重新生成",manifests:"检查更新时重新获取",packages:"重装插件时需要重新下载",packets:"下次读取模型时重新生成"
  };
  const sum=(rows,field="bytes")=>rows.reduce((a,b)=>a+b[field],0);
  const count=n=>n.toLocaleString("zh-CN")+" 项";
  function size(n){
    const units=["B","KiB","MiB","GiB","TiB","PiB"];
    let i=0;
    while(n>=1024&&i<units.length-1){n/=1024;i++;}
    return Number(n.toFixed(n>=100||i===0?0:n>=10?1:2))+" "+units[i];
  }
  const ratio=(v,total)=>total?v/total:0;
  const percent=x=>x>0&&x<.001?"<0.1%":(x*100).toFixed(1)+"%";
  const elem=(tag,text,css)=>{
    const e=document.createElement(tag);
    if(text!=null)e.textContent=text;
    if(css)e.className=css;
    return e;
  };
  const error=e=>e?.message||String(e);
  let report,selected="",pending=false,cleaning=false,confirming=false;
  const palette=group=>"var(--storage-"+(group==="index"&&ui("assets").checked?"grey":groups.find(g=>g[0]===group)[2])+")";
  function message(text="",isError=false){
    ui("status").textContent=text;
    ui("status").hidden=!text;
    ui("status").dataset.error=String(isError);
  }
  function choose(key){
    selected=selected===key?"":key;
    draw();
    if(key)ui("legend").querySelector('[data-key="'+key+'"]')?.focus({preventScroll:true});
  }
  function draw(){
    const all=report.rows.slice().sort((a,b)=>b.bytes-a.bytes);
    const total=sum(all);
    const parts=groups.map(([id,label])=>({id,label,bytes:sum(all.filter(r=>r.group===id))})).filter(g=>g.id!=="assets"||ui("assets").checked);
    if(!parts.some(g=>g.id===selected))selected="";
    const rows=all.filter(r=>!selected||r.group===selected);
    const current=parts.find(g=>g.id===selected);
    ui("total").firstElementChild.textContent=current?.label||"全部";
    ui("total").lastElementChild.textContent=size(sum(rows));
    const chart=ui("graph"),legend=ui("legend");
    chart.replaceChildren();legend.replaceChildren();
    const circle=(color)=>{
      const c=document.createElementNS("http://www.w3.org/2000/svg","circle");
      for(const [key,value] of Object.entries({cx:110,cy:110,r:96,pathLength:100,transform:"rotate(-90 110 110)",stroke:color,"stroke-width":23}))c.setAttribute(key,value);
      chart.append(c);
      return c;
    };
    if(!total)circle("var(--line)");
    let start=0;
    for(const part of parts){
      const {id,label,bytes}=part;
      const share=ratio(bytes,total);
      if(share){
        const c=circle(palette(id)),arc=100*share;
        const gap=share===1?0:Math.min(.36,arc*.1);
        c.dataset.key=id;
        c.setAttribute("stroke-dasharray",(arc-gap)+" "+(100-arc+gap));
        c.setAttribute("stroke-dashoffset",String(-start-gap/2));
        c.style.opacity=!selected||selected===id?"1":".23";
        c.onclick=()=>choose(id);
        start+=arc;
      }
      const btn=elem("button"),dot=elem("i");
      btn.type="button";btn.dataset.key=id;btn.setAttribute("aria-pressed",String(selected===id));
      dot.style.background=palette(id);
      btn.append(dot,elem("span",label),elem("small",percent(share)),elem("b",size(bytes)));
      btn.onclick=()=>choose(id);
      legend.append(btn);
    }
    const clean=all.filter(r=>r.cleanable);
    const stale=clean.find(r=>r.id==="stale");
    ui("ready").textContent="可清理 "+size(sum(clean))+" · "+count(sum(clean,"count"));
    ui("stale").textContent=stale?"其中 "+size(stale.bytes)+" 来自已失效的卡片目录。":"未发现可确认失效的卡片缓存。";
    if(report.legacyDirs?.length) ui("stale").textContent+=" 在 "+report.legacyDirs.length+" 个卡片目录发现旧缓存，可在「管理缓存」查看。";
    ui("detail-title").textContent=(current?.label||"全部")+"明细";
    ui("summary").textContent=count(sum(rows,"count"))+" · "+size(sum(rows));
    const box=ui("details");box.replaceChildren();
    if(!rows.length)box.append(elem("p","此分类暂无文件。"));
    for(const r of rows){
      const line=elem("div",null,"storage-line");
      const track=elem("div",null,"storage-track"),bar=elem("i");
      const fraction=ratio(r.bytes,rows[0].bytes);
      bar.style.width=(fraction*100)+"%";bar.style.minWidth=r.bytes?"2px":"0";bar.style.background=palette(r.group);
      track.append(bar);
      line.append(elem("span",labels[r.id]||r.id),elem("small",count(r.count)),track,elem("b",size(r.bytes)));
      box.append(line);
    }
    ui("foot").textContent="合并索引按卡片目录计数，清理仅移除所选缓存。优化索引会压缩数据库并保留标签、收藏和评分。"+(report.skipped?" 跳过 "+report.skipped+" 个链接或不可访问的位置。":"");
    ui("result").hidden=false;
  }
  async function analyze(success=""){
    if(pending)return;
    pending=true;
    const assets=ui("assets").checked;
    ui("scope").textContent=assets?"包含已配置的卡片目录 PNG、Mod 文件、插件目录及应用数据。":"统计洋葱协议的本机数据、缓存和更新备份。";
    ui("title").textContent=assets?"应用与游戏资源占用":"应用空间占用";
    ui("assets").disabled=ui("refresh").disabled=ui("manage").disabled=ui("optimize").disabled=true;
    ui("refresh").lastElementChild.textContent="分析中…";
    ui("panel").setAttribute("aria-busy","true");
    message("正在统计文件大小…");
    try{
      if(!api?.StorageAnalyze)throw Error("请从桌面版打开存储空间以读取本机数据。");
      report=await api.StorageAnalyze(assets);
      draw();message(success);
    }catch(e){message((success?success+" ":"")+error(e),true);ui("result").hidden=true;}
    finally{
      pending=false;ui("assets").disabled=ui("refresh").disabled=ui("manage").disabled=ui("optimize").disabled=false;
      ui("refresh").lastElementChild.textContent="重新分析";
      ui("panel").removeAttribute("aria-busy");
    }
  }
  const optimizeDialog=ui("optimize-dialog");
  ui("optimize").hidden=!api?.StorageOptimize;
  ui("optimize").onclick=()=>{
    if(pending||cleaning)return;
    optimizeDialog.returnValue="cancel";
    optimizeDialog.showModal();
  };
  optimizeDialog.onclose=async()=>{
    if(optimizeDialog.returnValue!=="apply"||pending||cleaning)return;
    pending=true;
    ui("assets").disabled=ui("refresh").disabled=ui("manage").disabled=ui("optimize").disabled=true;
    ui("panel").setAttribute("aria-busy","true");
    message("正在检查数据库并合并索引，请勿退出软件…");
    let summary="",failure="";
    try {
      const r=await api.StorageOptimize();
      summary="已优化 "+r.databases+" 个数据库，合并 "+r.merged+" 份索引，移除 "+r.folders+" 个空目录。";
      if(r.reclaimed>0)summary+=" 数据库释放 "+size(r.reclaimed)+"。";
      if(r.skipped)summary+=" 跳过 "+r.skipped+" 个有变化的文件。";
    }catch(e){failure=error(e);}
    finally{pending=false;}
    await analyze(summary);
    if(failure)message(failure,true);
  };
  function switchTab(storage){
    get("settings-general-panel").hidden=storage;
    ui("panel").hidden=!storage;
    ui("general").setAttribute("aria-pressed",String(!storage));
    ui("tab").setAttribute("aria-pressed",String(storage));
    get("repository-settings").scrollTop=0;
    if(storage){selected="";ui("result").hidden=true;void analyze();}
  }
  ui("tab").onclick=ui("shortcut").onclick=()=>switchTab(true);
  ui("general").onclick=()=>switchTab(false);
  window.addEventListener("onion:page",({detail})=>{if(detail!=="settings"&&!ui("panel").hidden)switchTab(false);});
  ui("refresh").onclick=()=>analyze();
  ui("assets").onchange=()=>{selected="";ui("result").hidden=true;void analyze();};
  ui("total").onclick=()=>choose("");
  const dialog=ui("dialog"),options=ui("items");
  const checks=()=>Array.from(options.querySelectorAll("input"));
  const picked=()=>report.rows.filter(r=>checks().some(c=>c.checked&&c.value===r.id));
  function sync(){
    const choices=picked(),all=checks();
    ui("select-all").checked=!!all.length&&choices.length===all.length;
    ui("select-all").indeterminate=choices.length>0&&choices.length<all.length;
    ui("estimate").textContent="预计释放 "+size(sum(choices));
    ui("apply").disabled=!choices.length||cleaning;
    ui("apply").textContent=cleaning?"清理中…":confirming?"确认清理":"清理所选";
    ui("cancel").textContent=confirming?"返回":"取消";
    ui("cancel").disabled=ui("close").disabled=cleaning;
    ui("options").hidden=confirming;
    ui("confirm").hidden=!confirming;
    if(confirming){
      ui("confirm").firstElementChild.textContent="确认清理 "+count(sum(choices,"count"))+"？";
      ui("confirm").lastElementChild.textContent=choices.map(r=>labels[r.id]+" · "+size(r.bytes)).join("\n")+"\n\n仅删除以上缓存。保留卡片、Mod、已安装的插件、标签、收藏、数据库、备份和下载任务。";
    }
  }
  ui("manage").onclick=()=>{
    confirming=false;
    ui("message").textContent="";
    ui("auto").checked=report.auto;
    options.replaceChildren();
    const clean=report.rows.filter(r=>r.cleanable).sort((a,b)=>Number(b.id==="stale")-Number(a.id==="stale")||b.bytes-a.bytes);
    for(const r of clean){
      const label=elem("label"),box=elem("input"),info=elem("span",labels[r.id]);
      box.type="checkbox";box.value=r.id;box.checked=r.id==="stale";
      info.append(elem("small",hints[r.id]));
      label.append(box,info,elem("b",size(r.bytes)));
      options.append(label);
      if(r.id==="legacyCards" && report.legacyDirs?.length){
        const list=elem("details",null,"storage-legacy-paths");
        list.append(elem("summary","查看 "+report.legacyDirs.length+" 个旧缓存位置"));
        for(const path of report.legacyDirs)list.append(elem("div",path));
        options.append(list);
      }
    }
    if(!clean.length)options.append(elem("p","当前没有可清理的缓存。"));
    ui("only-stale").disabled=!clean.some(r=>r.id==="stale");
    ui("select-all").disabled=!clean.length;
    sync();dialog.showModal();
  };
  options.onchange=sync;
  ui("select-all").onchange=e=>{for(const c of checks())c.checked=e.target.checked;sync();};
  ui("only-stale").onclick=()=>{for(const c of checks())c.checked=c.value==="stale";sync();};
  ui("auto").onchange=async e=>{
    const input=e.target;
    input.disabled=true;
    try{await api.StorageAuto(input.checked);report.auto=input.checked;ui("message").textContent="";}
    catch(err){input.checked=report.auto;ui("message").textContent=error(err);}
    finally{input.disabled=false;}
  };
  ui("close").onclick=()=>dialog.close();
  ui("cancel").onclick=()=>{if(confirming){confirming=false;sync();}else dialog.close();};
  dialog.oncancel=e=>{if(cleaning)e.preventDefault();};
  ui("apply").onclick=async()=>{
    if(cleaning||!picked().length)return;
    if(!confirming){confirming=true;sync();ui("cancel").focus();return;}
    cleaning=true;sync();
    try{
      const result=await api.StorageClean(report.token,picked().map(r=>r.id));
      dialog.close();
      await analyze("已清理 "+count(result.count)+"，释放 "+size(result.bytes)+"。"+(result.skipped?" 跳过 "+result.skipped+" 个已变化或被占用的文件。":""));
    }catch(e){ui("message").textContent=error(e);}
    finally{cleaning=false;confirming=false;sync();}
  };
})();
