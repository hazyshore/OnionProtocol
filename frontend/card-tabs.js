// Inactive tabs own only navigation state and selected IDs. The virtual grid,
// decoded image budget and catalog are shared by every tab in this window.
window.createCardTabs = function({get, api, capture, restore, run, tell, action}) {
  const strip = get("rb-tabs"), menu = get("rb-tab-menu"), page = get("cards-page");
  const child = window.onionCardWindow;
  const tabs = [], closed = [];
  let active, menuTab, moving, drag;
  const canRoute = !!api?.CardWindowRoute;

  function title(state) {
    return state.title || "全部卡片";
  }
  function label(tab, state) {
    const {t, text:translate} = window.onionI18n;
    const literal = state.folder || state.filter?.startsWith("tag:");
    const caption = literal ? title(state) : translate(title(state));
    const text = state.search?.trim() || caption;
    tab.displayState = {title:title(state), search:state.search, folder:state.folder, filter:state.filter};
    if (tab.label.textContent !== text) tab.label.textContent = text;
    tab.button.title = [caption,state.search,state.folder].filter(Boolean).join(" · ");
    tab.close.setAttribute("aria-label", t("cards.close_tab", {name:text}, "关闭标签页「{name}」"));
    if (state.folder) tab.node.dataset.folderId = state.folder;
    else delete tab.node.dataset.folderId;
    if (child && tab === active) window.runtime?.WindowSetTitle?.(text + " · " + translate("卡片浏览器"));
  }
  window.addEventListener("onion:locale", () => {
    for (const tab of tabs) label(tab, tab.displayState || tab.state);
  });
  function sync(state) {
    if (active) label(active,state);
  }
  function snapshot(tab) {
    return tab === active && !tab.loading ? capture() : tab.state;
  }
  async function activate(tab) {
    if (tab === active || !tabs.includes(tab)) return;
    if (active) {
      active.state = snapshot(active);
      active.node.classList.remove("current");
      active.button.setAttribute("aria-selected","false");
      active.button.tabIndex = -1;
    }
    active = tab;
    tab.node.classList.add("current");
    tab.button.setAttribute("aria-selected","true");
    tab.button.tabIndex = 0;
    tab.node.scrollIntoView({block:"nearest",inline:"nearest"});
    label(tab,tab.state);
    const token = tab.loading = {};
    try { await restore(tab.state); }
    finally { if (token === tab.loading) tab.loading = null; }
  }
  function create(state={}, initial=false) {
    const node=document.createElement("div");
    node.className="rb-tab";
    node.innerHTML='<button type="button" role="tab" aria-controls="cards-page"><svg class="rb-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></svg><span data-onion-literal></span></button><button type="button" class="rb-tab-close" title="关闭标签页"><svg class="rb-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7m0-7-7 7"/></svg></button>';
    const button=node.firstElementChild, close=node.lastElementChild;
    button.dataset.onionLiteral = "";
    window.onionKeys.decorate(close,"closeTab");
    const tab={node,button,close,label:button.lastElementChild,state};
    tabs.push(tab);
    strip.append(node);
    button.onclick=()=>run(()=>activate(tab));
    close.onclick=()=>run(()=>remove(tab));
    node.onauxclick=e=>{if(e.button===1){e.preventDefault();run(()=>remove(tab))}};
    node.oncontextmenu=e=>{e.preventDefault();openMenu(tab,e.clientX,e.clientY)};
    button.onpointerdown=e=>begin(e,tab);
    if (!initial) return activate(tab);
    active=tab;
    node.classList.add("current");
    button.setAttribute("aria-selected","true");
    label(tab,state);
  }
  async function remove(tab, remember=true) {
    const i=tabs.indexOf(tab);
    if (i<0) return;
    if (remember) {
      closed.unshift(snapshot(tab));
      if(closed.length>5)closed.pop();
    }
    tabs.splice(i,1);
    tab.node.remove();
    if (tab!==active) return;
    active=null;
    if (!tabs.length) {
      if (child) return window.runtime.Quit();
      return create();
    }
    return activate(tabs[Math.min(i,tabs.length-1)]);
  }

  async function route(tab,mode,state=snapshot(tab)) {
    if (!canRoute) {tell("请在桌面版中打开独立窗口");return}
    if (moving) return;
    moving = tab;
    tab.node.setAttribute("aria-busy","true");
    try {
      await api.CardWindowRoute(mode==="detach"?"new":mode,JSON.stringify(state));
      if (mode!=="new" && tabs.includes(tab)) {
        const current=snapshot(tab);
        if (current.folder===state.folder && current.search===state.search && current.filter===state.filter) {
          await remove(tab,false);
        }
      }
    } finally {
      tab.node.removeAttribute("aria-busy");
      moving=null;
    }
  }
  function openMenu(tab,x,y) {
    menuTab=tab;
    for (const btn of menu.children) {
      const cmd=btn.dataset.tabCommand;
      btn.hidden=cmd==="attach"&&!child || cmd==="detach"&&!canRoute;
      btn.disabled=cmd==="restore"&&!closed.length || cmd==="others"&&tabs.length===1;
    }
    menu.showPopover();
    menu.style.left=Math.max(4,Math.min(x,innerWidth-menu.offsetWidth-6))+"px";
    menu.style.top=Math.max(4,Math.min(y,innerHeight-menu.offsetHeight-6))+"px";
  }
  function reopen(){if(closed.length)return create(closed.shift())}
  menu.onclick=e=>run(async()=>{
    const cmd=e.target.closest("button")?.dataset.tabCommand, tab=menuTab;
    if(!cmd||!tabs.includes(tab))return;
    menu.hidePopover();
    if(cmd==="copy")return create(snapshot(tab));
    if(cmd==="restore")return reopen();
    if(cmd==="close")return remove(tab);
    if(cmd==="others"){
      await activate(tab);
      for(const other of [...tabs])if(other!==tab)await remove(other);
      return;
    }
    return route(tab,cmd);
  });
  get("rb-tab-menu-open").onclick=e=>{
    const rect=e.currentTarget.getBoundingClientRect();
    openMenu(active,rect.right-190,rect.bottom+4);
  };
  get("rb-new-tab").onclick=()=>run(()=>create());
  get("rb-new-window").onclick=()=>run(()=>route(active,"new"));
  get("rb-new-window").hidden=!canRoute;
  strip.onwheel=e=>{if(strip.scrollWidth>strip.clientWidth){e.preventDefault();strip.scrollLeft+=e.deltaY||e.deltaX}};
  if(child){
    for (const id of ["pin","compact"]) {
      const button=get("rb-window-"+id);
      button.hidden=false;
      button.onclick=()=>{
        const enabled=button.getAttribute("aria-pressed")!=="true";
        if(id==="pin")window.runtime.WindowSetAlwaysOnTop(enabled);
        else document.documentElement.classList.toggle("rb-compact",enabled);
        button.setAttribute("aria-pressed",String(enabled));
      };
    }
  }

  function begin(e,tab) {
    if(e.button!==0||!e.isPrimary||drag||moving)return;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,tab};
    tab.button.setPointerCapture(e.pointerId);
  }
  function end(){
    if (!drag)return;
    const d=drag;
    drag=null;
    d.tab.node.classList.remove("dragging");
    d.target?.node.classList.remove("before","after");
    d.ghost?.remove();
    if(d.tab.button.hasPointerCapture(d.id))d.tab.button.releasePointerCapture(d.id);
    return d;
  }
  strip.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    if(!(e.buttons&1)){end();return}
    if(!drag.ghost){
      if(Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<7)return;
      drag.tab.node.classList.add("dragging");
      drag.ghost=document.createElement("div");
      drag.ghost.className="rb-tab-ghost";
      drag.ghost.textContent=drag.tab.label.textContent;
      document.body.append(drag.ghost);
    }
    drag.ghost.style.left=e.clientX+10+"px";
    drag.ghost.style.top=e.clientY+12+"px";
    drag.target?.node.classList.remove("before","after");
    const node=document.elementFromPoint(e.clientX,e.clientY)?.closest(".rb-tab");
    drag.target=tabs.find(t=>t.node===node&&t!==drag.tab);
    if(drag.target){
      const rect=node.getBoundingClientRect();
      drag.after=e.clientX>rect.left+rect.width/2;
      node.classList.add(drag.after?"after":"before");
    }
  };
  strip.onpointerup=e=>{
    if(drag?.id!==e.pointerId)return;
    const d=end();
    if(!d.ghost)return;
    e.preventDefault();
    const suppress=event=>{event.preventDefault();event.stopImmediatePropagation()};
    strip.addEventListener("click",suppress,true);
    setTimeout(()=>strip.removeEventListener("click",suppress,true),0);
    if(e.clientX<0||e.clientY<0||e.clientX>=innerWidth||e.clientY>=innerHeight){
      void run(()=>route(d.tab,"drag"));
    }else if(e.clientY>get("card-browser-titlebar").getBoundingClientRect().bottom+55 && canRoute){
      void run(()=>route(d.tab,"detach"));
    }else if(d.target){
      tabs.splice(tabs.indexOf(d.tab),1);
      const i=tabs.indexOf(d.target)+Number(d.after);
      tabs.splice(i,0,d.tab);
      strip.insertBefore(d.tab.node,tabs[i+1]?.node||null);
    }
  };
  strip.onlostpointercapture=strip.onpointercancel=end;
  window.addEventListener("blur",end);
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&drag){e.preventDefault();e.stopImmediatePropagation();end();return}
    if(page.hidden||e.isComposing||document.querySelector("dialog[open]"))return;
    const index=tabs.indexOf(active), key=e.key.toLowerCase();
    let fn;
    const cycle=delta=>async()=>{
      await activate(tabs[(index+delta+tabs.length)%tabs.length]);
      active.button.focus();
    };
    const action=window.onionKeys.action(e,"cards");
    if(action==="newTab")fn=()=>create();
    else if(action==="restoreTab")fn=reopen;
    else if(action==="closeTab")fn=()=>remove(active);
    else if(action==="newWindow")fn=()=>route(active,"new");
    else if(action==="prevTab"||action==="nextTab")fn=cycle(action==="prevTab"?-1:1);
    else if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&/^[1-9]$/.test(key))fn=()=>activate(tabs[key==="9"?tabs.length-1:Number(key)-1]);
    else if(!e.ctrlKey&&!e.metaKey&&!e.altKey&&strip.contains(e.target)&&["arrowleft","arrowright"].includes(key))fn=cycle(key==="arrowleft"?-1:1);
    if(fn){
      e.preventDefault();e.stopImmediatePropagation();
      if(!e.repeat||action==="prevTab"||action==="nextTab")void run(fn);
    }
  },true);

  function folderTab(folder,standalone=false){
    const state={folder,title:folder.split(/[|\\/]/).filter(s=>s&&s!==".").pop(),density:get("rb-density").value,recursive:get("rb-recursive").getAttribute("aria-pressed")==="true"};
    return standalone?route(active,"new",state):create(state);
  }
  page.addEventListener("mousedown",e=>{
    if(e.button===1&&e.target.closest(".rb-folder-row[data-folder-id]"))e.preventDefault();
  });
  page.addEventListener("auxclick",e=>{
    const row=e.target.closest(".rb-folder-row[data-folder-id]");
    if(e.button===1&&row){e.preventDefault();void run(()=>folderTab(row.dataset.folderId))}
  });
  create({},true);
  window.runtime?.EventsOn?.("card-window-action",(name,raw)=>run(async()=>{
    const state=JSON.parse(raw);
    if(name==="tab"){
      if(page.hidden)get("module-navigation").querySelector('[data-module="cards"]').click();
      await create(state);
    }else await action(name,state);
  }));
  return {sync,folderTab};
};
