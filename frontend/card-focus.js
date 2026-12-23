// One preview instance for the entire library. No per-tile transformations
// or dependency lookups are needed while the virtual grid scrolls.
window.createCardFocus = function({get,api,media,formatBytes,cardPath,filename,kinds,drag,run,showImage,position,step,copy,tell,cardTile}) {
  const dialog=get("rb-focus"), hero=get("rb-hero"), fly=dialog.querySelector(".cf-fly");
  const image=get("cf-image");
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const depth=window.createCardDepth({get,image,reduced});
  const modList=get("cf-mod-list");
  const states={duplicate:"重复 GUID",missing:"未匹配",disabled:"已禁用",repository:"仓库有",installed:"已安装",unknown:"待核对"};
  const priority=Object.keys(states);
  let current=null, serial=0, timer, active=0, motion=0, rect, rotationX=0, rotationY=0, targetX=0, targetY=0;
  let originClick=null, lastFrame=0;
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
    rect=null;
    hero.style.removeProperty("transform");
    depth.draw(0,0);
  }
  fly.onpointerenter=()=>{rect ||= fly.getBoundingClientRect()};
  fly.onpointermove=e=>{
    if(reduced.matches || e.pointerType==="touch" || e.buttons || !dialog.open)return;
    rect ||= fly.getBoundingClientRect();
    const axis=value=>Math.max(-1,Math.min(1,value*2-1));
    aim(axis((e.clientX-rect.left)/rect.width),axis((e.clientY-rect.top)/rect.height));
  };
  fly.onpointerleave=()=>{if(dialog.open && !reduced.matches)aim(0,0)};
  reduced.addEventListener("change",resetTilt);
  window.addEventListener("resize",resetTilt);
  dialog.onscroll=()=>{rect=null};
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
  function drawDependencies(info){
    if(info.title){
      text("name",info.title);
      get("cf-name").title=info.title;
      text("subtitle",[info.nickname,filename(current)].filter(Boolean).join(" · "));
    }
    const rows=info.mods||[];
    text("mod-count",rows.length);
    const counts={};
    for(const row of rows)counts[row.state]=(counts[row.state]||0)+1;
    rows.sort((a,b)=>priority.indexOf(a.state)-priority.indexOf(b.state));
    const summary=priority.filter(k=>counts[k]).map(k=>states[k]+" "+counts[k]);
    if(info.shaderCount)summary.push("着色器 "+info.shaderCount);
    if(rows.length && !info.indexed)summary.push("游戏目录尚无索引");
    text("mod-summary",summary.join(" · ") || "未检测到 MOD 依赖");
    let offset=0;
    function more(){
      const frag=document.createDocumentFragment();
      for(const row of rows.slice(offset,offset+25)){
        const detail=document.createElement("details"), head=document.createElement("summary");
        const name=document.createElement("span"), status=document.createElement("small");
        const packs=row.packages||[];
        detail.dataset.state=row.state;
        name.textContent=packs[0]?.name || row.guid;
        name.dataset.onionLiteral="";
        name.title=row.guid;
        status.textContent=states[row.state]||"待核对";
        head.append(name,status);
        const guid=document.createElement("p");
        guid.textContent=row.guid;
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
  function read(card){
    const token=++serial;
    timer=setTimeout(async()=>{
      if(token!==serial || !dialog.open)return;
      if(!api?.CardBrowserFocus){text("mod-summary","可发送到 MOD 缺失补全检查");return}
      active=token;
      try {
        const report=await api.CardBrowserFocus(card.id,token);
        if(token===serial && dialog.open)drawDependencies(report);
      }catch(err){
        if(token===serial && dialog.open)text("mod-summary",err?.message||String(err));
      }finally{if(active===token)active=0}
    },180);
  }
  function sync(card){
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
    const from=tile?.querySelector(".rb-tile-art")?.getBoundingClientRect();
    const entering=!dialog.open;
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
    if(!reduced.matches){
      const dest=fly.getBoundingClientRect();
      rect=dest;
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
    }
    read(card);
  }
  image.onerror=()=>{if(dialog.open && image.hasAttribute("src")){image.hidden=true;get("cf-error").hidden=false}};
  function close(){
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
  }
  // Return to the current tile, not the tile that first opened the viewer.
  // Drag, navigation and file commands still use the immediate close path.
  function dismiss(){
    if(reduced.matches || !current || !dialog.open){close();return}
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
  function zoom(){if(current)showImage(current)}
  get("cf-zoom").onclick=zoom;
  hero.onclick=zoom;
  get("cf-prev").onclick=()=>run(()=>step(-1));
  get("cf-next").onclick=()=>run(()=>step(1));
  dialog.onclick=e=>{
    if(!e.target.closest("button, .cf-box, .cf-navigation")){
      if(originClick && performance.now()-originClick.t<400 && Math.hypot(originClick.x-e.clientX,originClick.y-e.clientY)<8)zoom();
      else dismiss();
    }
  };
  dialog.onkeydown=e=>{
    if(dialog.classList.contains("cf-dismissing")){e.preventDefault();return}
    if(e.target.matches("input[type=range]"))return;
    if (e.key==="ArrowLeft"||e.key==="ArrowRight"){
      e.preventDefault();
      e.stopPropagation();
      void run(()=>step(e.key==="ArrowLeft"?-1:1));
    }else if(e.code==="Space" && !e.repeat && (e.target===dialog || e.target===get("cf-close") || e.target===hero)){
      e.preventDefault();e.stopPropagation();zoom();
    }
  };
  for(const [name,button] of Object.entries({
    model:"rb-model",edit:"rb-edit-card",scene:"send-card-to-scene",import:"rb-import",
    delete:"rb-context-delete",locate:"rb-locate",folder:"rb-open-folder",
    check:"rb-send-mods",star:"rb-fav-selected",tag:"rb-tag-card"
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
    open,close,
    syncSelection(card){
      if(!dialog.open)return;
      if(!card || current?.id!==card.id)close();
      else { current=card;sync(card); }
    }
  };
};
