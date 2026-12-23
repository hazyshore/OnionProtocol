// Internal dragging stays inside the WebView. Sending a Windows file drag
// before the pointer leaves it cancels the DOM drop in the desktop build.
window.createCardDrag = function({page, tree, select, selected, destination, external, start, expand}) {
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
    const row = hit?.closest(".rb-folder-row[data-folder-id]");
    const target = row && page.contains(row) ? row : null;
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
    if (tree.contains(hit)) {
      const rect = tree.getBoundingClientRect();
      const speed = y < rect.top+32 ? -10 : y > rect.bottom-32 ? 10 : 0;
      if (speed) {
        const before = tree.scrollTop;
        tree.scrollTop += speed;
        if (tree.scrollTop !== before) frame=requestAnimationFrame(paint);
      }
    }
    const text = (ctrlKey ? "复制 " : "移动 ") + gesture.ids.length + " 张" +
      (target ? "  ·  " + (target.querySelector(".rb-folder-name")?.textContent || target.firstChild.textContent) : "  ·  拖到文件夹");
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
    if(g.active){
      suppressClick=true;
      setTimeout(()=>{suppressClick=false},0);
    }
  }
  function escape(e) {
    if(e.key==="Escape") {e.preventDefault();e.stopPropagation();stop();}
  }
  function finish(e) {
    const g=gesture;
    if(!g || g.id!==e.pointerId) return;
    if(!g.active){stop();return}
    e.preventDefault();
    const row=document.elementFromPoint(e.clientX,e.clientY)?.closest(".rb-folder-row[data-folder-id]");
    const key=row && page.contains(row) ? row.dataset.folderId : null;
    stop();
    if(key) destination(g.ids,key,e.ctrlKey,e.shiftKey);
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
    if(external && (e.clientX<0 || e.clientX>=innerWidth || e.clientY<0 || e.clientY>=innerHeight)) {
      stop();
      external(g.ids);
      return;
    }
    last=e;
    if(!frame) frame=requestAnimationFrame(paint);
  }
  document.addEventListener("click",e=>{
    if(suppressClick){e.preventDefault();e.stopPropagation()}
  }, true);
  return {
    bind(node,cardForNode) {
      node.draggable=false;
      node.ondragstart=e=>e.preventDefault();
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
