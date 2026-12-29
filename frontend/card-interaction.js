// Internal dragging stays inside the WebView. Sending a Windows file drag
// before the pointer leaves it cancels the DOM drop in the desktop build.
window.createCardDrag = function({page, tree, select, selected, destination, tag, external, start, expand, transferLimit, tell}) {
  let gesture, timer, frame, hover, ghost, last, suppressClick = false;
  const clearHover = () => {
    clearTimeout(timer);
    hover?.classList.remove("rb-drop-active");
    hover = null;
  };
  function paint() {
    frame = 0;
    if (!gesture?.active) return;
    const {clientX:x, clientY:y, ctrlKey} = last;
    const hit = document.elementFromPoint(x,y);
    const row = hit?.closest(".rb-folder-row[data-folder-id], .rb-tab[data-folder-id], [data-tag-drop]");
    const target = row && (page.contains(row)||row.closest("#rb-tabs")) ? row : null;
    if (target !== hover) {
      clearHover();
      hover = target;
      if (hover) {
        hover.classList.add("rb-drop-active");
        const key = hover.dataset.folderId;
        if (hover.querySelector('.rb-folder-arrow[aria-expanded="false"]:enabled')) {
          timer = setTimeout(() => {
            if (!gesture?.active) return;
            expand(key);
            if (!frame) frame=requestAnimationFrame(paint);
          }, 560);
        }
      }
    }
    const scroller = hit?.closest("#rt-choices") || tree;
    if (scroller.contains(hit)) {
      const rect = scroller.getBoundingClientRect();
      const speed = y < rect.top+32 ? -10 : y > rect.bottom-32 ? 10 : 0;
      if (speed) {
        const before = scroller.scrollTop;
        scroller.scrollTop += speed;
        if (scroller.scrollTop !== before) frame=requestAnimationFrame(paint);
      }
    }
    const gameCard = external && gesture.ids.length===1;
    const text = target?.dataset.tagDrop ? "为 "+gesture.ids.length+" 张添加「"+target.dataset.tagDrop+"」" :
      gesture.ids.length>transferLimit ? "仅可拖到标签 · "+gesture.ids.length+" 张" :
      !target && gameCard ? (gesture.card.kind==="scene" ? "拖到工作室读取" : "拖到游戏或工作室读取") + "，拖到文件夹分类" :
      (ctrlKey ? "复制 " : "移动 ") + gesture.ids.length + " 张" +
      (target ? "  ·  " + (target.querySelector(".rb-folder-name, [role=tab] span")?.textContent || target.firstChild.textContent) : "  ·  拖到文件夹");
    if (ghost.lastChild.textContent !== text) ghost.lastChild.textContent = text;
    ghost.style.transform = 'translate3d('+Math.max(0,Math.min(x+14,innerWidth-235))+'px,'+Math.max(0,Math.min(y+14,innerHeight-78))+'px,0)';
    ghost.classList.toggle("has-target",!!target);
  }
  function stop() {
    const g=gesture;
    if (!g) return;
    gesture=null;
    clearHover();
    cancelAnimationFrame(frame);
    frame=0;
    ghost?.remove();
    ghost=null;
    page.classList.remove("rb-dragging");
    if(page.hasPointerCapture(g.id)) page.releasePointerCapture(g.id);
    window.removeEventListener("pointermove",move,true);
    window.removeEventListener("pointerup",finish,true);
    window.removeEventListener("pointercancel",stop,true);
    window.removeEventListener("blur",stop);
    document.removeEventListener("keydown",escape,true);
    if(g.active) suppressClick=true;
  }
  function escape(e) {
    if(e.key==="Escape") {e.preventDefault();e.stopPropagation();stop();}
  }
  function handOff(e,g) {
    if(!external || (e.clientX>=0 && e.clientX<innerWidth && e.clientY>=0 && e.clientY<innerHeight))return false;
    stop();
    if(g.ids.length>transferLimit)tell("超过 4,096 张仅支持拖到标签。");
    else external(g.ids);
    return true;
  }
  function finish(e) {
    const g=gesture;
    if(!g || g.id!==e.pointerId) return;
    if(!g.active){stop();return}
    e.preventDefault();
    // WebView2 can coalesce the last mouse move into the release.
    if(handOff(e,g))return;
    const row=document.elementFromPoint(e.clientX,e.clientY)?.closest(".rb-folder-row[data-folder-id], .rb-tab[data-folder-id], [data-tag-drop]");
    const key=row && (page.contains(row)||row.closest("#rb-tabs")) ? row.dataset.folderId : null;
    stop();
    if(row?.dataset.tagDrop) tag(g.ids,row.dataset.tagDrop);
    else if(g.ids.length>transferLimit) tell("超过 4,096 张仅支持拖到标签。");
    else if(key) destination(g.ids,key,e.ctrlKey,e.shiftKey);
  }
  function move(e) {
    const g=gesture;
    if (!g || g.id!==e.pointerId) return;
    if (!(e.buttons&1)) {stop();return}
    if (!g.active) {
      if (Math.hypot(e.clientX-g.x,e.clientY-g.y)<6) return;
      g.active=true;
      if(!selected.has(g.card.id)) select(g.card);
      g.ids=Array.from(selected.keys());
      if(!g.ids.length){stop();return}
      start();
      if(!gesture) return;
      page.setPointerCapture(g.id);
      page.classList.add("rb-dragging");
      ghost=document.createElement("div");
      ghost.className="rb-drag-ghost";
      const img=document.createElement("img");
      img.src="/media/tile/"+encodeURIComponent(g.card.id);
      img.alt="";
      ghost.append(img,document.createElement("span"));
      document.body.append(ghost);
    }
    if(handOff(e,g))return;
    last=e;
    if(!frame) frame=requestAnimationFrame(paint);
  }
  // A native handoff can end the DOM drag long before mouseup. Returning
  // to the original tile must not open its preview on release.
  document.addEventListener("pointerdown",()=>{suppressClick=false},true);
  document.addEventListener("click",e=>{
    if(suppressClick && e.detail){e.preventDefault();e.stopPropagation()}
  }, true);
  return {
    bind(node,cardForNode) {
      node.draggable=false;
      node.ondragstart=e=>e.preventDefault();
      // A captured move outside the WebView can leave Wails' last resize
      // edge set until the next mousemove. A press on a card belongs to
      // the card, even if the pointer came straight back from the game.
      node.onmousedown=e=>{
        if(e.button===0 && gesture) e.stopPropagation();
      };
      node.onpointerdown=e=>{
        if(!e.isPrimary || e.button!==0 || e.pointerType==="touch" || gesture) return;
        const card=cardForNode();
        if(!card)return;
        gesture={id:e.pointerId,x:e.clientX,y:e.clientY,card,active:false};
        window.addEventListener("pointermove",move,true);
        window.addEventListener("pointerup",finish,true);
        window.addEventListener("pointercancel",stop,true);
        window.addEventListener("blur",stop);
        document.addEventListener("keydown",escape,true);
      };
    },
    stop
  };
};
