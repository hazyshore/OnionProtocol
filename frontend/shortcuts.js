// The same definitions resolve keyboard events, label controls and populate
// the help dialog. Game/plugin bindings have their own independent recorder.
(() => {
  const get = id => document.getElementById(id);
  const shell=get("app-shell"), guide=get("sk-guide"), search=get("sk-search");
  const list=get("sk-items"), board=get("sk-board"), tip=get("sk-tip"), status=get("sk-status");
  const labels={
    global:"通用", cards:"卡片浏览器", tabs:"标签页与窗口", tags:"快捷标签", preview:"卡片预览", image:"大图预览",
    model:"角色预览", material:"材质编辑", editor:"角色卡编辑", repository:"Mod 仓库",
    completion:"Mod 缺失补全", logs:"运行日志", launcher:"游戏启动台", unpack:"解包 / 打包",
    share:"分享整理导入", plugins:"插件管理器", upgrade:"Mod 升级", scenes:"场景卡工具", settings:"软件设置", about:"关于"
  };
  // A command can be available in several contexts. Tabs only exist in the
  // gallery, while tagging works in both the gallery and the focus dialog.
  const scopes={tabs:["cards"],tags:["cards","preview"],material:["model"]};
  const commands=[];
  function define(group,id,name,key,selector="",note="",fixed=false) {
    commands.push({id,group,name,key,selector,note,fixed,contexts:scopes[group]||[group]});
  }
  define("global","guide","快捷键指南","F1","#sk-open","在任意页面打开或关闭",true);
  define("cards","find","搜索当前列表","Ctrl+F","#search");
  define("cards","spot","全库搜索","Ctrl+K","#rb-spot-open","搜索卡片、分类与文件夹");
  define("cards","all","全选","Ctrl+A","#rb-select-all","选中全部筛选结果");
  define("cards","copy","复制","Ctrl+C","#rb-context-copy","卡片或选中的文件夹");
  define("cards","cut","剪切","Ctrl+X","#rb-context-cut");
  define("cards","paste","粘贴","Ctrl+V","#rb-context-paste");
  define("cards","pageUp","上一页","PageUp","#rb-page-up");
  define("cards","pageDown","下一页","PageDown","#rb-page-down");
  define("cards","image","打开大图","Space","#rb-context-preview","选中卡片后使用");
  define("cards","sideMove","侧栏浏览时切换卡片","← / → / ↑ / ↓","","左右逐张切换，上下切换到相邻行",true);
  define("tabs","newTab","新建标签页","Ctrl+T","#rb-new-tab");
  define("tabs","closeTab","关闭标签页","Ctrl+W",".rb-tab-close,[data-tab-command=close]");
  define("tabs","restoreTab","重新打开关闭的标签页","Ctrl+Shift+T","[data-tab-command=restore]");
  define("tabs","newWindow","在独立窗口打开","Ctrl+N","#rb-new-window");
  define("tabs","nextTab","下一个标签页","Ctrl+Tab");
  define("tabs","prevTab","上一个标签页","Ctrl+Shift+Tab");
  define("tabs","tabNumber","跳到指定标签页","Ctrl+1–9","","9 跳到最后一个标签页",true);
  define("tags","tag","打标签","T","#rt-quick,#rb-tag-card,#rb-tag-selected,#cf-tag,#rt-context");
  define("tags","tagUndo","撤销打标签","Ctrl+Z","#rt-undo");
  define("tags","tagNumber","切换数字标签","1–9","","在快捷标签面板中使用，可在「键位」中指定标签",true);
  define("preview","rateCard","给当前卡片评分","1–5","#cf-rating","关闭快捷标签面板后使用，点击当前星级可清除评分",true);
  define("preview","prevCard","上一张卡片","ArrowLeft","#cf-prev");
  define("preview","nextCard","下一张卡片","ArrowRight","#cf-next");
  define("preview","closePreview","关闭面板或预览","Escape","#cf-close,#rt-close","先关闭快捷标签面板",true);
  define("image","imagePrev","上一张图片","ArrowLeft","#rb-prev");
  define("image","imageNext","下一张图片","ArrowRight","#rb-next");
  define("image","imageClose","关闭大图","Space","","也可按 Esc 关闭");
  define("model","pause","暂停或继续播放","Space","#model-pause");
  define("model","clean","显示或隐藏控件","H","#model-focus");
  define("model","modelPrev","上一个角色","ArrowLeft","#model-prev-card","批量打开角色卡时");
  define("model","modelNext","下一个角色","ArrowRight","#model-next-card","批量打开角色卡时");
  define("model","exitClean","退出精简视图或收起面板","Escape","","",true);
  define("material","hideObject","隐藏选中对象","Delete","#me-hide");
  define("material","undoMaterial","撤销材质修改","Ctrl+Z","#me-undo");
  define("material","redoMaterial","重做材质修改","Ctrl+Y","#me-redo");
  define("material","redoAlt","重做材质修改（备用）","Ctrl+Shift+Z");
  define("repository","modFind","搜索 Mod","Ctrl+K","#mod-search,.mod-search-shortcut");
  define("logs","logFind","搜索日志","Ctrl+F","#logs-search");
  define("logs","logAll","全选日志原文","Ctrl+A","#logs-console","先聚焦原文区域");
  define("logs","logNext","下一处匹配","Enter","#logs-next-match","在日志搜索框中",true);
  define("logs","logPrev","上一处匹配","Shift+Enter","#logs-previous-match","在日志搜索框中",true);
  define("logs","logMove","选择相邻记录","ArrowUp / ArrowDown","","聚焦日志记录时",true);
  define("completion","queueMove","选择相邻检查项","ArrowUp / ArrowDown","","聚焦检查表格时",true);
  define("editor","cropMove","移动裁剪框","← ↑ ↓ →","","更换预览图时，先聚焦裁剪区",true);
  define("editor","textureZoom","缩放贴图","＋ / −","","聚焦贴图预览时",true);
  define("editor","queueOpen","载入队列中的角色卡","Enter","","聚焦卡片队列时",true);
  define("editor","chooseRow","切换队列中的角色卡","↑ ↓","","聚焦卡片队列时",true);
  define("repository","modOpen","打开 Mod 详情","Enter / Space","","聚焦 Mod 列表行时",true);
  define("repository","modRows","切换列表行","↑ ↓","","聚焦 Mod 列表行时",true);
  define("plugins","pluginOpen","打开插件条目","Enter / Space","","聚焦插件列表行时",true);
  define("upgrade","sourceAdd","添加下载源","Enter","","在下载源地址框中",true);
  define("unpack","archiveStart","长按开始任务","Enter / Space","[data-archive-start]","聚焦开始按钮后按住",true);
  for(const group of ["share","scenes","editor","unpack","plugins"]){
    define(group,group+"Tabs","切换页签","← →","","聚焦页签时，Home / End 跳到首尾",true);
  }
  const mouse=[
    ["cards","沉浸预览","侧栏关闭时单击卡片，开启时双击卡片"],
    ["cards","查看侧栏详情","打开右侧详情栏后单击卡片"],
    ["cards","启动时打开侧栏","单击侧栏右上角图钉"],
    ["cards","追加或取消选择","Ctrl + 单击"],["cards","连续选择","Shift + 单击"],["cards","框选卡片","在空白处拖动"],
    ["cards","新标签页打开文件夹","中键单击文件夹"],["cards","给卡片打标签","拖到左侧标签"],
    ["cards","移动或复制卡片","拖到文件夹或文件夹标签页"],["cards","在游戏或工作室读取卡片","拖到已启用 Drag & Drop 的游戏或工作室画面"],
    ["tabs","调整标签页顺序","左右拖动标签页"],["tabs","拆分或合并窗口","拖出标签栏或拖入另一窗口"],["tabs","关闭标签页","中键单击标签页"],
    ["preview","调整卡片倾斜","在窗口内移动鼠标"],["preview","退出预览","单击空白区域"],["preview","整理卡片","将预览图拖到文件夹或标签"],
    ["tags","指定数字键","右键单击快捷面板中的标签"],["tags","补齐部分已有的标签","单击虚线标签"],
    ["unpack","添加到任务队列","把文件或文件夹拖入队列"],["unpack","开始处理","长按开始按钮"],
    ["scenes","载入场景卡","拖入场景 PNG"],["completion","加入检查队列","拖入卡片或文件夹"],
    ["model","旋转视角","左键拖动"],["model","调整镜头高度","右键拖动或 Shift + 拖动"],["model","缩放视角","滚动滚轮"],
    ["model","跨面板选取对象","Ctrl + 单击模型"],["editor","调整预览图裁剪位置","拖动裁剪框"],["editor","移动贴图预览","按住左键拖动"]
  ];
  const byID=new Map(commands.map(c=>[c.id,c]));
  const pretty={Space:"空格",Escape:"Esc",ArrowLeft:"←",ArrowRight:"→",ArrowUp:"↑",ArrowDown:"↓",PageUp:"PgUp",PageDown:"PgDn",Delete:"Del",Backspace:"退格"};
  const storageKey="onion.app.shortcutPreferences.v1";
  let prefs, shortcuts, active="cards", view="current", recording, resetting=false, selectedKey="";
  function signature(e) {
    if (e.isComposing || e.key==="Process" || e.key==="Dead" || e.getModifierState?.("AltGraph")) return "";
    let key=e.key;
    if (/^Key[A-Z]$/.test(e.code))key=e.code.slice(3);
    else if (/^Digit[0-9]$/.test(e.code))key=e.code.slice(5);
    else if(key===" ")key="Space";
    else if(key?.length===1)key=key.toUpperCase();
    if(!key||["Shift","Control","Alt","Meta"].includes(key))return "";
    return [e.ctrlKey||e.metaKey?"Ctrl":"",e.altKey?"Alt":"",e.shiftKey?"Shift":"",key].filter(Boolean).join("+");
  }
  const keyFor=c=>prefs.keys[c.id]||c.key;
  function parts(c){
    const all=keyFor(c).split(/[+ /]+/);
    if(all.includes("1–9"))all.push(...Array.from("123456789"));
    return all.map(key=>({ "←":"ArrowLeft","→":"ArrowRight","↑":"ArrowUp","↓":"ArrowDown" }[key]||key));
  }
  const keyName = key => window.onionI18n.text(pretty[key] || key);
  const display=key=>key.split("+").map(keyName).join("+");
  function conflict(c,key,keys=prefs.keys){
    return commands.find(other=>other!==c && (other.group==="global" || other.contexts.some(scope=>c.contexts.includes(scope))) &&
      (keys[other.id]||other.key)===key);
  }
  const validKey=key=>/^(Ctrl\+)?(Alt\+)?(Shift\+)?([A-Z0-9]|F[1-9]|F1[0-2]|Space|Delete|Home|End|Insert|PageUp|PageDown|ArrowLeft|ArrowRight|ArrowUp|ArrowDown|Tab)$/.test(key)
    && !["Tab","Shift+Tab","Alt+Tab","Alt+F4","Ctrl+Alt+Delete","Ctrl+Shift+Escape","Ctrl+R","Ctrl+Shift+R","F5","F11","F12"].includes(key);
  function invalid(c,key){
    if(!validKey(key))return "该组合不可用。请使用字母、数字、方向键或功能键，可搭配 Ctrl、Shift、Alt";
    if(c.contexts.includes("cards")&&/^(Ctrl\+)?[1-9]$/.test(key)||c.contexts.includes("preview")&&/^[1-9]$/.test(key))return "数字键已用于标签或标签页";
    if(c.contexts.includes("cards")&&["ArrowLeft","ArrowRight"].includes(key))return "左右方向键用于标签页导航";
    if(c.contexts.some(g=>["logs","repository","model"].includes(g))&&["ArrowUp","ArrowDown","Home","End"].includes(key))return "此按键用于列表导航";
    if(key.endsWith("+Tab")&&!["Ctrl+Tab","Ctrl+Shift+Tab"].includes(key))return "此组合由系统使用";
    return "";
  }
  function load(){
    let stored;
    try{stored=JSON.parse(localStorage.getItem(storageKey))}catch{}
    prefs={keys:{},hints:stored?.hints!==false,hover:stored?.hover!==false};
    for(const c of commands){
      const key=stored?.keys?.[c.id];
      if(!c.fixed&&typeof key==="string"&&!invalid(c,key))prefs.keys[c.id]=key;
    }
    // A newly added default can invalidate previously saved combinations.
    while(true){
      const invalidated=commands.find(c=>prefs.keys[c.id]&&conflict(c,keyFor(c)));
      if(!invalidated)break;
      delete prefs.keys[invalidated.id];
    }
  }
  function action(e,scope){
    if(e.defaultPrevented||e.isComposing)return "";
    const key=signature(e);
    if(!key)return "";
    const match=shortcuts.get(scope)?.get(key)||"";
    const editable=e.target?.closest?.("input,textarea,select,[contenteditable]");
    if(editable?.id==="rt-input" && !editable.value && (match==="tagUndo" || ["ArrowLeft","ArrowRight"].includes(key)))return match;
    if(editable && (!e.ctrlKey&&!e.metaKey&&!e.altKey || ["Ctrl+C","Ctrl+V","Ctrl+X","Ctrl+A","Ctrl+Z","Ctrl+Y","Ctrl+Shift+Z"].includes(key)))return "";
    return match;
  }
  const textFor=id=>display(keyFor(byID.get(id)));
  window.onionKeys={action,text:textFor};
  function node(tag,cls,text){
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    if(text!==undefined)el.textContent=text;
    return el;
  }
  function caps(key){
    const group=node("span","sk-caps");
    for(const k of key.split("+"))group.append(node("kbd","",k.split(" / ").map(keyName).join(" / ")));
    return group;
  }
  function save(next){
    try {localStorage.setItem(storageKey,JSON.stringify(next))}
    catch {status.textContent=get("sk-pref-status").textContent="无法保存快捷键设置";return false}
    prefs=next;
    apply();
    return true;
  }


  const footer=node("div","sk-hints");
  const hintButton=node("button","sk-help");
  hintButton.type="button";
  hintButton.onclick=()=>openGuide("current");
  footer.append(hintButton);
  shell.append(footer);
  function current(){
    if(get("rb-focus").open)return "preview";
    if(get("rb-lightbox").open)return "image";
    if(get("logs-task-dialog").open)return "logs";
    return shell.dataset.activeModule||"cards";
  }
  function updateHints(){
    const scope=current();
    const inFocus=scope==="preview"||scope==="image";
    // Keep the model canvas at full height, including when H toggles controls.
    const anchor=!inFocus&&shell.dataset.activeModule==="model"?get("sk-open"):null;
    const host=inFocus?get(scope==="preview"?"rb-focus":"rb-lightbox"):anchor?.parentElement||shell;
    if(footer.parentElement!==host)host.insertBefore(footer,anchor);
    const items=[];
    const add=(id,label)=>items.push([keyFor(byID.get(id)),label]);
    if(scope==="cards"){
      const selected=!get("rb-selected-count").hidden;
      if(!get("rt-panel").hidden){
        items.push(["1–9","打标签"]);
        if(!get("rt-undo").disabled)add("tagUndo","撤销");
        items.push(["Escape","收起"]);
      }else if(!get("grid").hidden){
        if(get("inspector").classList.contains("is-open") && get("rb-selection-tools").hidden)items.push(["← / →","切卡"]);
        if(get("scan-notice").hidden && get("rb-empty").hidden)add("all","全选");
        if(selected)add("tag","打标签");
        if(selected&&get("rb-selection-tools").hidden)add("image","大图");
        if(!selected)add("spot","全库搜索");
        add("newTab","新标签页");
      }
    }else if(scope==="preview" && get("rb-focus").hasAttribute("data-comparing")){
      items.push(["Escape","返回预览"]);
    }else if(scope==="preview"){
      if(!get("cf-prev").disabled)add("prevCard","上一张");
      if(!get("cf-next").disabled)add("nextCard","下一张");
      add("tag","打标签");
      items.push(get("rt-panel").hidden?["1–5","评分"]:["1–9","数字标签"],["Escape",get("rt-panel").hidden?"关闭":"收起"]);
    }else if(scope==="image"){
      if(!get("rb-prev").disabled)add("imagePrev","上一张");
      if(!get("rb-next").disabled)add("imageNext","下一张");
      add("imageClose","关闭");
    }else if(scope==="model"&&!get("model-focus").hidden){
      if(!get("model-pause").disabled)add("pause",get("model-pause").textContent.trim());
      add("clean","隐藏控件");
      if(!get("model-batch").hidden){add("modelPrev","上一个角色");add("modelNext","下一个角色")}
    }else if(scope==="repository")add("modFind","搜索 Mod");
    else if(scope==="logs"){
      add("logFind","搜索日志");
      if(get("logs-search").value){add("logPrev","上一处");add("logNext","下一处")}
    }else if(scope==="completion"&&get("completion-page").querySelector("tbody tr"))items.push(["↑ ↓","切换检查项"]);
    else if(scope==="editor"&&get("editor-viewer-scroll")?.getClientRects().length)items.push(["＋ / −","缩放贴图"]);
    const hide=!prefs.hints||!items.length||scope==="model"&&get("model-page").hasAttribute("data-clean");
    footer.hidden=hide;
    shell.classList.toggle("sk-has-hints",!hide&&!anchor);
    if(hide)return;
    items.push(["F1","快捷键指南"]);
    const signature=JSON.stringify(items);
    if(hintButton.dataset.signature===signature)return;
    hintButton.dataset.signature=signature;
    hintButton.replaceChildren(...items.map(([key,name])=>{
      const item=node("span","sk-hint");
      item.append(caps(key),name);
      return item;
    }));
  }
  const observed=new MutationObserver(updateHints);
  observed.observe(get("inspector"),{attributes:true,attributeFilter:["class"]});
  for(const id of ["rb-focus","rb-lightbox","rb-prev","rb-next","cf-prev","cf-next","rt-panel","rt-undo","rb-selected-count",
      "grid","rb-selection-tools","scan-notice","rb-empty","model-focus","model-pause","model-batch","model-page","logs-task-dialog","editor-viewer-scroll"]){
    const el=get(id);
    if(el)observed.observe(el,{attributes:true,attributeFilter:["hidden","open","disabled","data-clean","data-comparing"],childList:id==="model-pause"});
  }
  for(const id of ["logs-matches","logs-clear-query","editor-texture-dialog"]) {
    const el=get(id);
    if(el)observed.observe(el,{attributes:true,attributeFilter:["hidden","open"]});
  }
  get("logs-search").addEventListener("input",updateHints);
  window.addEventListener("onion:page",updateHints);
  function apply(){
    shortcuts=new Map();
    for(const cmd of commands){
      const key=keyFor(cmd);
      for(const scope of cmd.contexts){
        if(!shortcuts.has(scope))shortcuts.set(scope,new Map());
        shortcuts.get(scope).set(key,cmd.id);
      }
      if(!cmd.selector)continue;
      for(const el of document.querySelectorAll(cmd.selector)){
        decorate(el,cmd);
        if(el.id==="rb-spot-open"||el.matches(".mod-search-shortcut"))el.textContent=display(key).replaceAll("+"," ");
      }
    }
    get("rb-spot-open").classList.toggle("sk-wide",textFor("spot").length>8);
    get("rt-quick").querySelector("kbd").textContent=textFor("tag");
    const message=get("rt-message");
    message.dataset.skTip=window.onionI18n.t("shortcuts.tag_tip",{undo:textFor("tagUndo")}, "按数字键打标签 · {undo} 撤销");
    message.dataset.skPreview=window.onionI18n.t("shortcuts.tag_preview",{prev:textFor("prevCard"),next:textFor("nextCard")}, "1–9 打标签 · {prev} {next} 切换卡片");
    get("sk-hints").checked=prefs.hints;
    get("sk-hover").checked=prefs.hover;
    hideTip();
    updateHints();
  }
  function decorate(el,c){
    el.dataset.skId=c.id;
    el.setAttribute("aria-keyshortcuts",keyFor(c).replace("Ctrl","Control").replace(" / "," "));
    if(el.closest("#rb-context-menu,#rb-tab-menu"))el.dataset.skKey=textFor(c.id);
  }
  window.onionKeys.decorate=(el,id)=>decorate(el,byID.get(id));
  // Opt in only controls with registered shortcuts. The gallery has a
  // virtualized, frequently recycled DOM, so no document-wide observer.
  let hoverTarget, timer, oldTitle;
  function hideTip(){
    clearTimeout(timer);
    if(tip.matches(":popover-open"))tip.hidePopover();
    if(hoverTarget&&oldTitle&&!hoverTarget.hasAttribute("title"))hoverTarget.title=oldTitle;
    hoverTarget=null;oldTitle=null;
  }
  document.addEventListener("pointerover",e=>{
    if(!prefs.hover||e.pointerType==="touch"||e.buttons||guide.open)return;
    const el=e.target.closest?.("[data-sk-id]");
    if(!el||el===hoverTarget)return;
    hideTip();
    const c=byID.get(el.dataset.skId);
    if(!c)return;
    hoverTarget=el;
    oldTitle=el.getAttribute("title");
    if(oldTitle)el.removeAttribute("title");
    timer=setTimeout(()=>{
      if(!el.isConnected||!el.matches(":hover")||!el.getClientRects().length)return hideTip();
      const rect=el.getBoundingClientRect();
      const label=el.getAttribute("aria-label")||oldTitle||c.name;
      tip.replaceChildren(node("span","",label),caps(keyFor(c)));
      tip.showPopover();
      const left=Math.min(innerWidth-tip.offsetWidth-8,rect.left+(rect.width-tip.offsetWidth)/2);
      const top=rect.bottom+tip.offsetHeight+10<=innerHeight?rect.bottom+7:rect.top-tip.offsetHeight-7;
      tip.style.left=Math.max(8,left)+"px";
      tip.style.top=Math.max(6,top)+"px";
    },390);
  },true);
  document.addEventListener("pointerout",e=>{if(hoverTarget&&!hoverTarget.contains(e.relatedTarget))hideTip()},true);
  for(const type of ["blur","resize","pointerdown","scroll","keydown"])window.addEventListener(type,hideTip,true);

  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const nav=guide.querySelector("nav"), tabs=[...nav.querySelectorAll("[data-sk-view]")];
  const easing="cubic-bezier(.2,.8,.25,1)";
  function alignTab(){
    if(!guide.open || reduced.matches)return;
    const tab=nav.querySelector("[aria-pressed=true]");
    if(!tab)return;
    // Measure in layout pixels, independent of the dialog's opening scale.
    const {offsetLeft:x,offsetTop:y,offsetWidth:w,offsetHeight:h}=tab;
    for(const [name,value] of Object.entries({x,y,w,h}))nav.style.setProperty("--sk-"+name,value+"px");
    nav.toggleAttribute("data-slider",true);
  }
  const tabSizes=new ResizeObserver(alignTab);
  for(const element of [nav,...tabs])tabSizes.observe(element);
  function enter(element,x,y,duration,delay=0,opacity=0){
    element.animate([{opacity,transform:`translate(${x}px,${y}px)`},{opacity:1,transform:"none"}],
      {duration,delay,easing,fill:"backwards"});
  }
  function visibleItems(){
    const bounds=list.getBoundingClientRect(), items=new Map();
    for(const item of list.querySelectorAll("h3,.sk-row,.sk-empty")){
      const rect=item.getBoundingClientRect();
      if(rect.top>=bounds.bottom || items.size>=12)break;
      if(rect.bottom>bounds.top)items.set(item,rect.top-bounds.top);
    }
    return items;
  }
  function reveal(direction){
    if(reduced.matches)return;
    if(!board.hidden){
      [...board.children].forEach((line,i)=>enter(line,0,-6,175,i*18));
    }
    // Bound the number of animated layers even in the all-shortcuts view.
    let i=0;
    for(const row of visibleItems().keys()){
      enter(row,direction*12,direction?0:7,185,24+i++*13);
    }
  }
  function filterResults(){
    if(reduced.matches){render();return}
    const offsets=new Map();
    for(const [row,y] of visibleItems())offsets.set(row.dataset.skItem,y);
    render();
    // Retained matches settle into position without flashing on every key.
    for(const [row,y] of visibleItems()){
      const from=offsets.get(row.dataset.skItem);
      if(from==null)enter(row,0,4,135,0,.55);
      else if(Math.abs(from-y)>1)enter(row,0,Math.max(-12,Math.min(12,from-y)),155,0,1);
    }
  }
  reduced.addEventListener("change",()=>{
    if(reduced.matches){
      nav.removeAttribute("data-slider");
      for(const a of guide.getAnimations({subtree:true}))a.cancel();
    }else alignTab();
  });

  const rows=[
    "Escape F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12",
    "1 2 3 4 5 6 7 8 9 0 Backspace Delete",
    "Tab Q W E R T Y U I O P Home End",
    "A S D F G H J K L Enter PageUp PageDown",
    "Shift Z X C V B N M ArrowUp Insert",
    "Ctrl Alt Space ArrowLeft ArrowDown ArrowRight"
  ];
  const keyButtons=new Map();
  for(const row of rows){
    const line=node("div","sk-keyline");
    for(const key of row.split(" ")){
      const button=node("button","sk-key",pretty[key]||key);
      button.type="button";
      button.title=key;
      button.dataset.key=key;
      keyButtons.set(key,button);
      button.onclick=()=>{
        if(recording)return;
        selectedKey=selectedKey===key?"":key;
        search.value="";
        filterResults();
      };
      line.append(button);
    }
    board.append(line);
  }
  function markBoard(items,focusKey=""){
    const keys=items.flatMap(parts);
    const highlight=focusKey.split("+");
    for(const [key,btn] of keyButtons){
      btn.classList.toggle("sk-used",keys.includes(key));
      btn.classList.toggle("sk-lit",highlight.includes(key));
      btn.setAttribute("aria-pressed",String(selectedKey===key));
    }
  }
  function message(value,error=false){
    for(const a of status.getAnimations())a.cancel();
    status.textContent=value;
    status.classList.toggle("sk-error",error);
    if(error && !reduced.matches){
      status.animate([0,-4,3,-2,0].map(x=>({transform:`translateX(${x}px)`})),{duration:230,easing:"ease-out"});
    }
  }
  function prompt(){
    if(resetting)return "确定恢复所有软件快捷键？游戏和标签数字键位将保持不变。";
    if(recording)return window.onionI18n.t("shortcuts.record",{name:localized(recording.name)},"正在设置「{name}」，请按下新组合键。Esc 取消");
    if(view==="manage")return selectedKey?"正在筛选 "+(pretty[selectedKey]||selectedKey)+"，再次点击取消":"点击右侧键帽改键，点击键盘筛选功能";
    return "按 F1 或 Esc 关闭指南";
  }
  const localized = window.onionI18n.text;
  const clean=s=>s.toLowerCase().replace(/[\s+]/g,"");
  function render(keepScroll=false){
    const top=keepScroll?list.scrollTop:0;
    const manage=view==="manage";
    board.hidden=!manage;
    get("sk-reset").hidden=!manage||!!recording;
    get("sk-reset").textContent=resetting?"确认恢复":"恢复默认键位";
    get("sk-cancel").hidden=!recording&&!resetting;
    for(const button of tabs)button.setAttribute("aria-pressed",String(button.dataset.skView===view));
    const q=clean(search.value);
    const match=(...args)=>args.some(s=>clean(s).includes(q) || clean(localized(s)).includes(q));
    const visible=commands.filter(c=>{
      if(view==="current" && c.group!=="global"&&!c.contexts.includes(active))return false;
      if(selectedKey&&!parts(c).includes(selectedKey))return false;
      return match(c.name,c.note,labels[c.group],keyFor(c),display(keyFor(c)));
    });
    if(manage)markBoard(visible,recording?keyFor(recording):"");
    const sections=new Map();
    function add(group,name,key,note,cmd){
      if(!sections.has(group)){
        const section=node("section","sk-group");
        const heading=node("h3","",labels[group]);
        heading.dataset.skItem="group-"+group;
        section.append(heading);
        sections.set(group,section);
      }
      const row=node("div","sk-row");
      row.dataset.skItem=cmd?.id||group+"-"+name;
      const info=node("div","sk-info");
      info.append(node("strong","",name));
      if(note)info.append(node("small","",note));
      row.append(info);
      if(!cmd)row.append(node("span","sk-gesture",key));
      else if(!manage||cmd.fixed){
        const keycaps=caps(key);
        if(manage&&cmd.fixed)keycaps.title="固定操作";
        row.append(keycaps);
      }
      else{
        const button=node("button","sk-assign");
        button.dataset.action=cmd.id;
        button.setAttribute("aria-label",window.onionI18n.t("shortcuts.change",{name:localized(name)},"修改 {name}"));
        if(recording===cmd){
          button.classList.add("sk-listening");
          button.textContent="请按键…";
        }else button.append(caps(key));
        button.onclick=()=>{
          recording=cmd;resetting=false;render(true);
          list.querySelector(".sk-listening")?.focus({preventScroll:true});
        };
        if(key!==cmd.key){
          const reset=node("button","sk-revert","还原");
          reset.title="恢复 "+display(cmd.key);
          reset.onclick=()=>assign(cmd,cmd.key);
          row.append(reset);
        }
        row.append(button);
        row.onpointerenter=()=>{if(!recording)markBoard(visible,key)};
        row.onpointerleave=()=>{if(!recording)markBoard(visible)};
      }
      sections.get(group).append(row);
    }
    if(view==="mouse"){
      for(const [group,name,gesture] of mouse)if(match(labels[group],name,gesture))add(group,name,gesture);
    }else for(const c of visible)add(c.group,c.name,keyFor(c),c.note,c);
    if(view==="current" && visible.length===1 && !q) {
      const name=labels[active]||"此页面";
      sections.set("empty",node("p","sk-empty",window.onionI18n.t("shortcuts.other",{name:localized(name)},"{name}目前使用通用快捷键。")));
    }
    list.replaceChildren(...sections.values());
    if(!sections.size)list.append(node("p","sk-empty","没有匹配的操作，试试其他名称或按键"));
    list.scrollTop=top;
    message(prompt());
  }

  function assign(cmd,key){
    const problem=invalid(cmd,key);
    if(problem){message(problem,true);return}
    const other=conflict(cmd,key);
    if(other){message(window.onionI18n.t("shortcuts.conflict",{key:display(key),name:localized(labels[other.group])+" · "+localized(other.name)},"{key} 已用于「{name}」，请换一个组合键"),true);return}
    const keys={...prefs.keys};
    if(key===cmd.key)delete keys[cmd.id];else keys[cmd.id]=key;
    if(!save({...prefs,keys}))return;
    recording=null;
    selectedKey="";
    render(true);
    list.querySelector(`[data-action="${cmd.id}"]`)?.classList.add("sk-assigned");
    message(window.onionI18n.t("shortcuts.assigned",{name:localized(cmd.name),key:display(key)},"{name} 已设为 {key}"));
  }
  function switchView(next){
    const before=tabs.findIndex(t=>t.dataset.skView===view);
    view=next;selectedKey="";recording=null;resetting=false;
    search.value="";
    render();
    if(guide.open){
      alignTab();
      const direction=Math.sign(tabs.findIndex(t=>t.dataset.skView===view)-before);
      if(direction)reveal(direction);
    }
  }
  function openGuide(next){
    active=current();
    get("sk-page").textContent=labels[active]||"洋葱协议";
    switchView(next);
    if(!guide.open){
      nav.removeAttribute("data-slider");
      guide.showModal();
      alignTab();
      reveal(0);
    }
    search.focus();
  }
  get("sk-open").onclick=()=>openGuide("current");
  get("sk-close").onclick=()=>guide.close();
  get("sk-manage").onclick=()=>openGuide("manage");
  for(const id of ["hints","hover"]){
    const box=get("sk-"+id);
    box.onchange=()=>{
      if(!save({...prefs,[id]:box.checked}))box.checked=prefs[id];
      else get("sk-pref-status").textContent="";
    };
  }
  for(const btn of tabs)btn.onclick=()=>switchView(btn.dataset.skView);
  search.oninput=()=>{
    selectedKey="";recording=null;resetting=false;
    filterResults();
  };
  search.onfocus=()=>{if(recording||resetting){recording=null;resetting=false;render(true)}};
  get("sk-cancel").onclick=()=>{recording=null;resetting=false;render(true)};
  get("sk-reset").onclick=()=>{
    if(!resetting){resetting=true;render(true);return}
    if(save({...prefs,keys:{}})){switchView("manage");message("已恢复默认键位")}
  };
  guide.addEventListener("close",()=>{if(!guide.open){recording=null;resetting=false}});
  guide.addEventListener("click",e=>{
    if(e.target!==guide)return;
    const r=guide.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)guide.close();
  });
  window.addEventListener("keydown",e=>{
    if(e.isComposing||e.key==="Process"||(get("gl-editor")?.open&&get("gl-record")?.getAttribute("aria-pressed")==="true"))return;
    if(guide.open){
      e.stopImmediatePropagation();
      if(!recording&&signature(e)==="Ctrl+F"){
        e.preventDefault();
        search.focus();search.select();
        return;
      }
      if(e.key==="Escape"){
        e.preventDefault();
        if(recording||resetting)get("sk-cancel").click();
        else guide.close();
        return;
      }
      if(recording){
        e.preventDefault();
        if(e.repeat)return;
        if(!reduced.matches){
          const name=e.key==="Control"?"Ctrl":signature(e).split("+").pop()||e.key;
          keyButtons.get(name)?.animate([
            {transform:"translateY(2px) scale(.93)",backgroundColor:"var(--accent-dark)",color:"var(--on-accent)"},
            {transform:"none"}
          ],{duration:260,easing});
        }
        if(e.metaKey){message("请使用 Ctrl、Shift 或 Alt 组合键",true);return}
        const key=signature(e);
        if(key)assign(recording,key);
        return;
      }
    }
    if(signature(e)==="F1"){
      e.preventDefault();e.stopImmediatePropagation();
      if(!e.repeat){if(guide.open)guide.close();else openGuide("current")}
    }
  },true);
  window.addEventListener("storage",e=>{
    if(e.key!==storageKey&&e.key!==null)return;
    load();apply();
    if(guide.open)render(true);
  });
  window.addEventListener("onion:locale", () => {
    delete hintButton.dataset.signature;
    apply();
    if (guide.open) render(true);
  });
  load();
  apply();
})();
