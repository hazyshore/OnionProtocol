// One preview instance for the entire library. No per-tile transformations
// or dependency lookups are needed while the virtual grid scrolls.
window.createCardFocus = function({get,api,media,formatBytes,cardPath,filename,kinds,drag,run,position,step,copy,tell,cardTile,openRepository,ratings,networkScope}) {
  const dialog=get("rb-focus"), hero=get("rb-hero"), fly=dialog.querySelector(".cf-fly");
  const image=get("cf-image");
  const depth=window.createCardDepth({get,image});
  const modList=get("cf-mod-list");
  const sideSummary=get("rb-side-summary");
  let sideCard=null, sidePending=false;
  const sendMenu=get("rb-send-menu"), sendHome=sendMenu.previousElementSibling;
  function hideSendMenu(){
    if(dialog.contains(sendMenu) && sendMenu.matches(":popover-open"))sendMenu.hidePopover();
  }
  dialog.addEventListener("scroll",()=>{
    if(!sendMenu.matches(":popover-open"))return;
    const box=get("cf-send").getBoundingClientRect();
    if(box.bottom<=0 || box.top>=innerHeight || !CSS.supports("position-area","bottom"))hideSendMenu();
  });
  window.addEventListener("resize",hideSendMenu);
  async function refresh(){
    stopReading();
    const token=active=serial;
    try {
      const info=await api.CardBrowserFocus(current.id,token);
      if(token===serial && dialog.open)drawDependencies(info);
    } finally { if(active===token)active=0; }
  }
  const comparison=window.createCardModComparison({get,api,formatBytes,copy,openRepository,resetTilt,refresh});
  const supply=window.createCardModImport({get,api,formatBytes,refresh});
  const network=window.createCardNetwork({get,api,media,networkScope});
  get("cf-network").onclick=()=>{
    if(!current || comparison.active() || supply.open())return;
    hideSendMenu();
    resetTilt();
    network.open(current);
  };
  const states={duplicate:"重复 GUID",missing:"缺失",disabled:"已禁用",repository:"仓库有",installed:"已安装",unknown:"待核对"};
  const priority=Object.keys(states);
  let current=null, serial=0, timer, active=0, motion=0, rotationX=0, rotationY=0, targetX=0, targetY=0;
  let originClick=null, lastFrame=0;
  const stars=ratings.create(()=>current,get("cf-rating-stars"));
  const text=(id,value)=>{get("cf-"+id).textContent=value};
  function tick(now) {
    motion=0;
    const fraction=1-Math.exp(-Math.min(64,now-lastFrame)/60);
    lastFrame=now;
    rotationX+=(targetX-rotationX)*fraction;
    rotationY+=(targetY-rotationY)*fraction;
    const rest=Math.abs(targetX-rotationX)+Math.abs(targetY-rotationY)<.002;
    if(rest){rotationX=targetX;rotationY=targetY}
    hero.style.transform="rotateX("+(-rotationY*9)+"deg) rotateY("+(rotationX*12)+"deg)";
    depth.draw(rotationX,rotationY);
    if(!rest)motion=requestAnimationFrame(tick);
  }
  function aim(x,y){
    targetX=x;targetY=y;
    if(!motion){lastFrame=performance.now()-12;motion=requestAnimationFrame(tick)}
  }
  function resetTilt(){
    cancelAnimationFrame(motion);
    motion=targetX=targetY=rotationX=rotationY=0;
    hero.style.removeProperty("transform");
    depth.draw(0,0);
  }
  // The full-screen dialog includes the side panels, toolbar and backdrop.
  const axis=(value,size)=>Math.max(-1,Math.min(1,2*value/Math.max(1,size)-1));
  const tracking=()=>dialog.open && !comparison.active() && !supply.open() && !dialog.classList.contains("cf-dismissing");
  dialog.addEventListener("pointermove",e=>{
    if(e.pointerType==="touch" || e.buttons || !tracking())return;
    aim(axis(e.clientX,innerWidth),axis(e.clientY,innerHeight));
  },{capture:true,passive:true});
  function centerTilt(){if(tracking())aim(0,0)}
  dialog.onpointerleave=centerTilt;
  dialog.onpointercancel=centerTilt;
  window.addEventListener("blur",centerTilt);
  window.addEventListener("resize",resetTilt);
  drag.bind(hero,()=>current);

  function stopReading(){
    clearTimeout(timer);
    serial++;
    if(active) {
      const previous=active;
      active=0;
      void api?.CancelCardBrowserFocus?.(previous)?.catch?.(()=>{});
    }
  }
  function describeDependencies(info){
    const rows=info.mods||[], counts={};
    for(const row of rows)counts[row.state]=(counts[row.state]||0)+1;
    const summary=priority.filter(k=>counts[k]).map(k=>states[k]+" "+counts[k]);
    if(info.shaderCount)summary.push("着色器 "+info.shaderCount);
    if(rows.length && !info.indexed)summary.push("游戏目录尚无索引");
    return {rows,counts,summary};
  }
  function reportSide(info){
    const {rows,summary}=describeDependencies(info);
    sideSummary.textContent=rows.length?["共 "+rows.length+" 项",...summary].join(" · "):summary.join(" · ")||"未检测到 MOD 依赖";
    sidePending=false;
  }
  function drawDependencies(info){
    network.describe(info.mods||[]);
    if(sideCard?.id===current?.id)reportSide(info);
    if(info.title){
      text("name",info.title);
      get("cf-name").title=info.title;
      text("subtitle",[info.nickname,filename(current)].filter(Boolean).join(" · "));
    }
    const {rows,counts,summary}=describeDependencies(info);
    text("mod-count",rows.length);
    rows.sort((a,b)=>priority.indexOf(a.state)-priority.indexOf(b.state));
    modList.replaceChildren();
    comparison.setRows(rows);
    supply.bind(info);
    text("mod-summary",summary.join(" · ") || "未检测到 MOD 依赖");
    if(counts.duplicate)comparison.summary(get("cf-mod-summary"),summary);
    let offset=0;
    function more(){
      const frag=document.createDocumentFragment();
      for(const row of rows.slice(offset,offset+25)){
        const detail=document.createElement("details"), head=document.createElement("summary");
        const name=document.createElement("span"), status=document.createElement("small");
        const packs=row.packages||[];
        detail.dataset.state=row.state;
        detail.dataset.guid=row.guid;
        name.textContent=packs[0]?.name || row.guid;
        name.dataset.onionLiteral="";
        name.title=row.guid;
        status.textContent=states[row.state]||"待核对";
        head.append(name,comparison.trigger(row) || status);
        supply.label(row,status);
        const guid=document.createElement("p");
        guid.textContent=row.resolvedGUID?row.guid+" → "+row.resolvedGUID:row.guid;
        guid.dataset.onionLiteral="";
        detail.append(head,guid);
        for(const pack of packs){
          const btn=document.createElement("button");
          btn.type="button";
          btn.title="打开所在文件夹 · "+pack.folder;
          btn.textContent=[pack.file,pack.version,!pack.enabled&&"已禁用"].filter(Boolean).join(" · ");
          if(pack.thumbnail){
            detail.addEventListener("toggle",()=>{
              if(!detail.open || btn.querySelector("img"))return;
              const icon=new Image();
              icon.alt="";
              icon.decoding="async";
              icon.onerror=()=>icon.remove();
              icon.src="/mods/thumb/"+encodeURIComponent(pack.thumbnail);
              btn.prepend(icon);
            });
          }
          btn.disabled=!api?.ShareOpenFolder;
          btn.onclick=()=>run(()=>api.ShareOpenFolder(pack.folder));
          comparison.bindMenu(btn,row,pack);
          detail.append(btn);
        }
        frag.append(detail);
      }
      offset+=25;
      if(offset<rows.length){
        const btn=document.createElement("button");
        btn.type="button";btn.textContent="显示更多（剩余 "+(rows.length-offset)+"）";
        btn.onclick=()=>{btn.remove();more()};
        frag.append(btn);
      }
      modList.append(frag);
    }
    more();
  }
  // Each window has one native dependency reader. While the full preview
  // is open it supplies the sidebar too, including after a Mod archive.
  function sidebar(card){
    if(sideCard?.id===card?.id)return;
    sideCard=card;
    sidePending=!!card;
    sideSummary.textContent=card?"正在读取依赖…":"";
    if(!dialog.open){
      stopReading();
      if(card)read(card,true);
    }
  }
  function read(card,side=false){
    const token=++serial;
    const valid=()=>token===serial && (side?!dialog.open && sideCard?.id===card.id:dialog.open);
    const fail=message=>{
      if(!side){text("mod-summary",message);supply.failed(message)}
      if(sideCard?.id===card.id){sideSummary.textContent=message;sidePending=false}
    };
    timer=setTimeout(async()=>{
      if(!valid())return;
      if(!api?.CardBrowserFocus){fail("可发送到 MOD 缺失补全检查");return}
      active=token;
      try {
        const report=await api.CardBrowserFocus(card.id,token);
        if(valid())side?reportSide(report):drawDependencies(report);
      }catch(err){
        if(valid())fail(err?.message||String(err));
      }finally{if(active===token)active=0}
    },side?260:180);
  }
  function sync(card){
    ratings.paint(stars,card);
    const pos=position(card);
    if(!pos)return;
    text("index",(pos.index+1).toLocaleString()+" / "+pos.total.toLocaleString());
    get("cf-prev").disabled=pos.index===0;
    get("cf-next").disabled=pos.index===pos.total-1;
    const starred=card.tags?.includes("收藏")||false;
    get("cf-star").setAttribute("aria-pressed",String(starred));
    get("cf-star").title=starred?"取消收藏":"收藏卡片";
    get("cf-tags").replaceChildren(...(card.tags||[]).map(tag=>{
      const chip=document.createElement("span");
      chip.textContent=tag;
      return chip;
    }));
  }
  function offsetTo(tile,frame){
    const dx=tile.x+tile.width/2-frame.x-frame.width/2;
    const dy=tile.y+tile.height/2-frame.y-frame.height/2;
    return `translate(${dx}px,${dy}px) scale(${Math.min(tile.width/frame.width,tile.height/frame.height)})`;
  }
  function open(card,tile,event,direction=0){
    if(dialog.classList.contains("cf-dismissing"))return;
    network.close();
    network.describe([]);
    const from=tile?.querySelector(".rb-tile-art")?.getBoundingClientRect();
    const entering=!dialog.open;
    // The modal makes controls outside it inert. Bring the existing menu
    // along so both entry points share visibility rules and queue handlers.
    if(entering)get("cf-send").after(sendMenu);
    else hideSendMenu();
    supply.reset();
    comparison.reset();
    stopReading();
    resetTilt();
    current=card;
    originClick=event?.detail===1?{x:event.clientX,y:event.clientY,t:performance.now()}:null;
    dialog.toggleAttribute("data-wide",card.width>card.height);
    text("name",card.name);
    get("cf-name").title=card.name;
    text("subtitle","");
    text("kind",kinds[card.kind]);
    text("game",card.game?.toUpperCase()||"");
    get("cf-game").hidden=!card.game;
    text("dim",card.width+" × "+card.height+" px");
    text("size",formatBytes(card.bytes));
    text("date",new Date(card.modified).toLocaleString("sv-SE").slice(0,16));
    const path=cardPath(card).slice(0,-filename(card).length-1);
    text("path",path);get("cf-path").title=path;
    get("cf-model").hidden=card.kind!=="character"||!get("model-page");
    get("cf-edit").hidden=card.kind!=="character";
    get("cf-scene").hidden=card.kind!=="scene";
    text("mod-count","");
    text("mod-summary","正在读取依赖…");
    modList.replaceChildren();
    get("cf-error").hidden=true;
    image.alt=card.name;
    image.src=media("preview",card);
    image.hidden=false;
    depth.open(card);
    sync(card);
    for(const a of fly.getAnimations())a.cancel();
    if(entering)dialog.showModal();
    dialog.scrollTop=0;
    const dest=fly.getBoundingClientRect();
    const start=from && entering ? offsetTo(from,dest) :
      `perspective(1000px) translateX(${direction*12}%) rotateY(${direction*9}deg) scale(.965)`;
    fly.animate([{transform:start,opacity:entering ? .88 : .6},{transform:"none",opacity:1}],
      {duration:entering?320:225,easing:"cubic-bezier(.18,.8,.2,1)"});
    if(direction){
      for(const panel of dialog.querySelectorAll(".cf-side")){
        for(const animation of panel.getAnimations())animation.cancel();
        panel.animate([{transform:`translateX(${direction*9}px)`,opacity:.72},{transform:"none",opacity:1}],
          {duration:180,easing:"ease-out"});
      }
    }
    read(card);
  }
  image.onerror=()=>{if(dialog.open && image.hasAttribute("src")){image.hidden=true;get("cf-error").hidden=false}};
  function close(){
    network.close();
    supply.reset();
    hideSendMenu();
    if(dialog.contains(sendMenu))sendHome.after(sendMenu);
    comparison.reset();
    if(dialog.open)dialog.close();
    dialog.classList.remove("cf-dismissing");
    for(const animation of fly.getAnimations()){
      animation.onfinish=null;
      animation.cancel();
    }
    stopReading();
    depth.close();
    resetTilt();
    current=null;
    image.removeAttribute("src");
    modList.replaceChildren();
    if(sideCard && sidePending && !get("cards-page").hidden)read(sideCard,true);
  }
  // Return to the current tile, not the tile that first opened the viewer.
  // Drag, navigation and file commands still use the immediate close path.
  function dismiss(){
    if(comparison.active()){comparison.back();return}
    if(!current || !dialog.open){close();return}
    if(dialog.classList.contains("cf-dismissing"))return;
    const tile=cardTile(current.id)?.querySelector(".rb-tile-art")?.getBoundingClientRect();
    const visible=tile?.width && tile.bottom>0 && tile.top<innerHeight;
    const start=getComputedStyle(fly).transform;
    for(const animation of fly.getAnimations())animation.cancel();
    const end=visible ? offsetTo(tile,fly.getBoundingClientRect()) : "scale(.93)";
    stopReading();
    resetTilt();
    dialog.classList.add("cf-dismissing");
    const exit=fly.animate([{transform:start,opacity:1},{transform:end,opacity:visible ? .85 : 0}],
      {duration:190,easing:"cubic-bezier(.4,0,.2,1)",fill:"forwards"});
    exit.onfinish=close;
  }
  dialog.addEventListener("close",()=>{if(!dialog.open && current)close()});
  dialog.addEventListener("cancel",event=>{event.preventDefault();dismiss()});
  get("cf-close").onclick=dismiss;
  get("cf-prev").onclick=()=>run(()=>step(-1));
  get("cf-next").onclick=()=>run(()=>step(1));
  dialog.onclick=e=>{
    if(e.target.closest("button, .cf-fly, .cf-box, .cf-navigation, #cf-compare, #cf-confirm, #cf-pack-menu, #cf-import-review"))return;
    // A second click can land on the backdrop while the card flies in.
    if(originClick && performance.now()-originClick.t<400 && Math.hypot(originClick.x-e.clientX,originClick.y-e.clientY)<8)return;
    dismiss();
  };
  dialog.onkeydown=e=>{
    if(comparison.active() || supply.open()){e.stopPropagation();return}
    if(dialog.classList.contains("cf-dismissing")){e.preventDefault();return}
    if(e.target.closest("#rt-panel") || e.target.matches("input[type=range]"))return;
    if(current && get("rt-panel").hidden && !e.isComposing && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && /^[1-5]$/.test(e.key)){
      e.preventDefault();e.stopPropagation();
      if(!e.repeat)ratings.rate(current,Number(e.key));
      return;
    }
    const action=window.onionKeys.action(e,"preview");
    if(action==="prevCard"||action==="nextCard"){
      e.preventDefault();
      e.stopPropagation();
      void run(()=>step(action==="prevCard"?-1:1));
    }else if(e.code==="Space" && (e.target===dialog || e.target===get("cf-close"))){
      e.preventDefault();e.stopPropagation();
    }
  };
  for(const [name,button] of Object.entries({
    model:"rb-model",edit:"rb-edit-card",scene:"send-card-to-scene",import:"rb-import",
    delete:"rb-context-delete",locate:"rb-locate",folder:"rb-open-folder",
    check:"rb-send-mods"
  })){
    get("cf-"+name).onclick=()=>{
      if(!current)return;
      close();
      get(button).click();
    };
  }
  get("cf-copy").onclick=()=>run(async()=>{
    await copy(cardPath(current));
    close();tell("已复制卡片路径");
  });
  return {
    open,close,sidebar,
    dropMods(paths){
      if(get("rb-network").open)return true;
      if(!dialog.open)return false;
      if(!comparison.active() && !dialog.classList.contains("cf-dismissing"))supply.drop(paths);
      return true;
    },
    syncSelection(card){
      if(!dialog.open)return;
      if(!card || current?.id!==card.id)close();
      else { current=card;sync(card); }
    }
  };
};
