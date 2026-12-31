(() => {
  const get=id=>document.getElementById("model-"+id);
  const api=window.onionDesktopApp;
  const tabs=[...get("tabs").querySelectorAll("button")];
  const mmdTab=get("tab-mmd"),launchers=[...tabs,mmdTab];
  const button=(text,handler)=>{
    const b=document.createElement("button");
    b.type="button";b.textContent=text;b.onclick=handler;
    return b;
  };
  const face={eye:"def",mouth:"def"};
  let current=null, effects, wear, trial, layout, model, opening=false;
  let folder="", library=null, number=0, scan=0, imageBatch=0;
  const pageSize=12;
  const urls=[];
  const panel=get("panel"),page=get("page");
  const tabName=()=>panel.inert?"":page.dataset.panel;
  let drawerAnimation;
  // One moving highlight per group. Read local offsets so a transforming
  // parent drawer does not distort the indicator or move its hit targets.
  function followSelection(group,attribute="aria-pressed"){
    const buttons=[...group.querySelectorAll(":scope > button:not(#model-compare)")];
    function update(){
      const selected=buttons.find(b=>b.getAttribute(attribute)==="true");
      if(!selected){group.classList.remove("model-highlight");return;}
      if(!selected.offsetWidth)return;
      const {offsetLeft:x,offsetTop:y,offsetWidth:w,offsetHeight:h}=selected;
      group.style.setProperty("--tab-pos",x+"px "+y+"px");
      group.style.setProperty("--tab-width",w+"px");
      group.style.setProperty("--tab-height",h+"px");
      group.classList.add("model-highlight");
    }
    const changes=new MutationObserver(update),size=new ResizeObserver(update);
    for(const button of buttons){
      changes.observe(button,{attributes:true,attributeFilter:[attribute]});
      size.observe(button);
    }
  }
  followSelection(get("tabs"),"aria-expanded");
  for(const group of page.querySelectorAll("#model-plugin-tabs,.plugin-filters,.model-effects-nav"))
    followSelection(group);
  const layerIcons=[
    ["top","上衣","M8 4 3 7l2 5 3-1v9h8v-9l3 1 2-5-5-3a4 4 0 0 1-8 0Z"],
    ["jacket","外套","M8 3h8l4 4 1 12h-4l-1-8v10H8V11l-1 8H3L4 7Zm0 0 4 8 4-8m-4 8v10"],
    ["decoration","领饰","M10 10 4 6q-2 6 0 12l6-4m4-4 6-4q2 6 0 12l-6-4m-4-4h4v4h-4Z"],
    ["bottom","下装","M7 4h10l1 4 3 11a31 31 0 0 1-18 0L6 8Zm-1 4h12m-8 1L8 20m6-11 2 11"],
    ["inner","内搭","M6 3h3v4a3 3 0 0 0 6 0V3h3v5l2 4v8H4v-8l2-4Z"],
    ["shorts","底裤","M4 5h16l1 13-7 1-2-6-2 6-7-1Zm0 4h16"],
    ["gloves","手套","M8 20v-2l-5-7q0-3 4 0V5q1-2 3 0v5-7q1-2 3 0v7-6q2-2 3 0v7-4q2-2 3 0v6l-2 5v2ZM8 17h9"],
    ["tights","裤袜","M6 3h12l-1 18h-3l-2-11-2 11H7ZM6 7h12"],
    ["socks","袜子","M11 3h7v12l-7 6a4 4 0 0 1-5-6l5-4Zm0 4h7m-4 9q0-4 4-4"],
    ["shoes","鞋子","M3 17v-6l2-3q3 3 6 0l4 4 5 2q2 1 1 4H4Z M3 15h18m-7-4-2 2"],
    ["hair","发型","M4 19V11a8 8 0 0 1 16 0v8l-4 1v-7q-4-1-6-6 0 4-3 6v7Z"],
    ["accessories","配件","M5 9h14l2 11H3Zm4 1V7a3 3 0 1 1 6 0v3m-4 4h2"]
  ];
  for (const [key,title,path] of layerIcons) {
    const b=button(title,()=>{model.parts.toggle(key);effects();});
    b.dataset.part=key;
    const icon=document.createElementNS("http://www.w3.org/2000/svg","svg");
    const line=document.createElementNS(icon.namespaceURI,"path");
    icon.setAttribute("viewBox","0 0 24 24");icon.setAttribute("aria-hidden","true");
    line.setAttribute("d",path);icon.append(line);b.prepend(icon);
    get("layer-buttons").append(b);
  }
  function updateParts() {
    if (!model) return;
    let count=0,shown=0;
    for (const b of get("layer-buttons").children) {
      const state=model.parts.state(b.dataset.part);
      b.disabled=state===null;
      b.setAttribute("aria-pressed",state||"false");
      b.title=b.textContent+" · "+(state===null?"此方案无独立部件":state==="mixed"?"部分显示":state==="true"?"点击隐藏":"点击显示");
      if (state!==null) count++;
      if (state==="true"||state==="mixed") shown++;
    }
    get("layer-count").textContent="已显示 "+shown+" / "+count+" 组";
    get("hair").checked=model.hairMeshes.some(m=>m.visible);
    const headwear=get("trial-headwear");
    headwear.checked=model.trialHeadwear.some(m=>m.visible);
    headwear.indeterminate=headwear.checked&&model.trialHeadwear.some(m=>!m.visible);
    for (const box of get("parts").querySelectorAll("input")) {
      box.checked=model.accessories.get(Number(box.dataset.index)).objects.some(m=>m.visible);
    }
  }
  get("layer-reset").onclick=()=>{model.parts.reset();effects();};
  function notice(message="") {
    get("notice").hidden=!message;
    get("notice").textContent=message;
  }
  function tab(name) {
    if(name==="wear"&&current&&!opening&&!page.hasAttribute("data-unity-pending"))preload(current,true);
    const animate=current&&!page.hidden&&!page.hasAttribute("data-clean");
    const before=animate&&!panel.hidden?panel.getBoundingClientRect():null;
    const opacity=before?getComputedStyle(panel).opacity:"0";
    drawerAnimation?.cancel();
    drawerAnimation=null;
    panel.inert=!name;
    if(name){
      page.dataset.panel=name;
      panel.hidden=false;
    }
    if (name) for(const drawer of get("utilities").querySelectorAll(".model-effects[open]"))drawer.open=false;
    // Keep one transport and clock for both the action library and MMD.
    if(name==="mmd")get("mmd").insertBefore(get("playback"),get("mmd").querySelector(".mmd-locked-note"));
    if(name==="actions")get("actions").insertBefore(get("playback"),get("search"));
    for (const t of launchers) {
      const selected=t.id==="model-tab-"+name;
      t.setAttribute("aria-expanded",String(selected));
      if (selected) get("panel-title").textContent=t.getAttribute("aria-label")||t.textContent.trim();
      if(name)document.getElementById(t.getAttribute("aria-controls")).hidden=!selected;
    }
    function finish(){
      drawerAnimation=null;
      if(name)return;
      panel.hidden=true;
      page.dataset.panel="";
      for(const pane of panel.querySelectorAll(":scope > .model-pane"))pane.hidden=true;
    }
    if(animate&&(name||before)){
      // Measure the previous visual bounds, including any unfinished transition.
      // Lay out the new content once and animate from the previous right edge.
      const rect=panel.getBoundingClientRect();
      const dx=before?before.right-rect.right:24;
      const scale=before?.width&&rect.width?before.width/rect.width:1;
      const animation=panel.animate([
        {opacity,transform:"translateX("+dx+"px) scaleX("+scale+")"},
        {opacity:name?1:0,transform:name?"none":"translateX(24px)"}
      ],{duration:name?250:185,easing:name?"cubic-bezier(.2,.75,.25,1)":"ease-in-out",fill:"both"});
      drawerAnimation=animation;
      animation.onfinish=()=>{if(drawerAnimation===animation){finish();animation.cancel();}};
    }else{
      finish();
    }
    if (name==="closet" && current && !library) void refresh();
    if (current) layout(name);
  }
  function closePanel(restoreFocus=false) {
    const name=tabName();
    if (!name) return;
    tab("");
    if (restoreFocus) get("tab-"+name).focus({preventScroll:true});
  }
  get("panel-close").onclick=()=>closePanel(true);
  for (const [index,t] of launchers.entries()) {
    t.onclick=()=>{
      const name=t.id.slice("model-tab-".length);
      tab(name===tabName()?"":name);
    };
    if(t===mmdTab)continue;
    t.onkeydown=e=>{
      const next=({ArrowUp:index-1,ArrowDown:index+1,Home:0,End:tabs.length-1})[e.key];
      if (next==null) return;
      e.preventDefault();
      const target=tabs[(next+tabs.length)%tabs.length];
      target.focus();
    };
  }
  function faceGrid(kind) {
    const grid=get(kind+"-grid"),options=model.faceOptions(kind);
    const chosen=options.find(o=>o.key===face[kind])||options[0];
    face[kind]=chosen.key;
    function mark(option){
      get(kind+"-label").textContent=option.label;
      for (const b of grid.children) b.setAttribute("aria-pressed",String(option.key===b.dataset.key));
    }
    grid.replaceChildren();
    for(const option of options) {
      const b=button(String(option.index),()=>{
        face[kind]=option.key;
        if (kind==="mouth") get("mouth-open").value=option.hasOpen?(option.key==="def"?0:65):0;
        if (kind==="eye") get("face-eyes").value=get("eyes").value=option.hasOpen||option.key==="def"?100:0;
        mark(option);
        effects();
      });
      b.dataset.key=option.key;
      b.title=option.index+" · "+option.label;
      b.setAttribute("aria-label",b.title);
      grid.append(b);
    }
    mark(chosen);
  }
  function resetFace(){
    face.eye=model?.initialEye||"def";face.mouth="def";
    get("face-eyes").value=get("eyes").value;
    get("mouth-open").value=0;
  }
  get("face-reset").onclick=()=>{
    get("eyes").value=get("eyes").defaultValue;
    resetFace();
    faceGrid("eye");faceGrid("mouth");effects();
  };
  get("face-eyes").oninput=e=>{get("eyes").value=e.target.value;effects();};
  get("mouth-open").oninput=()=>effects();
  // Discrete reader milestones. A cached packet still needs a Unity scene
  // when selected, so keep the check mark distinct from the active dot.
  const stages=["等待预加载","读取衣装","匹配 Mod","加载资源","校验资源","已预加载","正在切换","组装模型","准备画面"];
  let pollTimer,preloadGeneration=0;
  function cancelPoll(){
    clearTimeout(pollTimer);
    ++preloadGeneration;
  }
  function outfitStage(i,step){
    const b=get("outfits").children[i];
    if(!b||b.dataset.stage===String(step))return;
    const bar=b.querySelector("progress"),label=b.children[1].textContent;
    b.dataset.stage=step;
    const loading=step>0&&step!==5;
    const text=step===-2?"当前衣装":stages[step]||"点击加载";
    b.title=label+" · "+text;
    b.setAttribute("aria-description",text);
    b.setAttribute("aria-busy",String(loading));
    bar.hidden=!loading;
    if(loading){
      bar.setAttribute("aria-label",label+" · "+text);
      if(step===6)bar.removeAttribute("value");
      else bar.value=step===8?4.5:step===7?4:step;
    }
  }
  function preload(info,now=false){
    cancelPoll();
    if(!info||info!==current||opening||info.trialName)return;
    outfitStage(info.outfit,-2);
    if(info.outfits<2||!api?.ModelPreloadOutfits)return;
    const generation=preloadGeneration;
    const valid=()=>generation===preloadGeneration&&info===current&&!opening&&!page.hidden;
    async function poll(){
      if(!valid())return;
      let state;
      try{state=await api.ModelPreloadOutfits(info.id);}catch{state=null;}
      if(!valid())return;
      for(let i=0;i<info.outfits;i++){
        if(i===info.outfit)continue;
        const stage=state?.stages?.[i]??-1;
        outfitStage(i,stage===0&&!state?.pending?-1:stage);
      }
      if(state?.pending)pollTimer=setTimeout(poll,220);
    }
    // Give rapid card changes priority over speculative wardrobe reads.
    // A direct outfit click still starts its foreground read immediately.
    if(now)poll();
    else pollTimer=setTimeout(poll,tabName()==="wear"?500:750);
  }
  function outfits(info) {
    get("count").textContent=(info.outfit+1)+" / "+info.outfits;
    get("outfits").replaceChildren();
    for (let i=0;i<info.outfits;i++) {
      const name=info.outfitNames?.[i]||"方案 "+(i+1);
      const b=button("",()=>{if(i!==info.outfit||info.trialName)wear(i);});
      const index=document.createElement("span"), label=document.createElement("span");
      index.textContent=String(i+1).padStart(2,"0");label.textContent=name;
      b.title=name;b.append(index,label);
      b.setAttribute("aria-pressed",String(!info.trialName&&i===info.outfit));
      if (i===info.savedOutfit||info.objImport?.outfits?.includes(i)) {
        const tag=document.createElement("small");
        tag.textContent=[i===info.savedOutfit?"存档":"",info.objImport?.outfits?.includes(i)?"OBJ":""].filter(Boolean).join(" · ");
        b.append(tag);
      }
      const bar=document.createElement("progress");
      bar.max=5;bar.hidden=true;
      b.append(bar);
      get("outfits").append(b);
    }
    get("trial").hidden=!info.trialName;
    get("trial-name").textContent=info.trialName||"";
    get("assemble-trial").disabled=!info.editableTrial;
    get("hair-choice").hidden=!model.hairMeshes.length;
    get("hair").checked=model.hairMeshes.some(m=>m.visible);
    get("hair").onchange=e=>{
      for (const m of model.hairMeshes) m.visible=e.target.checked;
      effects();
    };
    get("headwear-choice").hidden=!model.trialHeadwear.length;
    const headwear=get("trial-headwear");
    headwear.indeterminate=false;
    headwear.checked=model.trialHeadwear.some(m=>m.visible);
    headwear.onchange=()=>{
      for(const m of model.trialHeadwear)m.visible=headwear.checked;
      effects();
    };
    get("restore").onclick=()=>wear(info.outfit);
    get("parts").replaceChildren();
    get("accessories").hidden=!model.accessories.size;
    for (const [i,part] of model.accessories) {
      const label=document.createElement("label"), check=document.createElement("input");
      check.type="checkbox";check.checked=true;
      check.dataset.index=i;
      check.onchange=()=>{
        for(const m of part.objects) m.visible=check.checked;
        effects();
      };
      label.title=part.label;
      label.append(check,document.createTextNode((i+1)+" · "+part.label));
      get("parts").append(label);
    }
  }

  function clearImages() {
    imageBatch++;
    for (const url of urls) URL.revokeObjectURL(url);
    urls.length=0;
    get("grid").replaceChildren();
  }
  async function thumbnails(entries,batch){
    while(entries.length&&batch===imageBatch){
      const [img,path]=entries.shift();
      try {
        const data=await api.ShareCardThumbnail(path);
        if (!data||batch!==imageBatch) continue;
        const bytes=typeof data==="string"?Uint8Array.from(atob(data),c=>c.charCodeAt(0)):new Uint8Array(data);
        const url=URL.createObjectURL(new Blob([bytes],{type:"image/png"}));
        urls.push(url);
        img.src=url;
      } catch { /* The filename remains selectable if a thumbnail is damaged. */ }
    }
  }
  function paint(){
    clearImages();
    const q=get("query").value.trim().toLowerCase();
    const subfolder=get("subfolder").value;
    const cards=(library?.cards||[]).filter(c=>(!subfolder||subfolder===c.folder)&&(c.name+" "+c.folder).toLowerCase().includes(q));
    cards.sort((a,b)=>(get("order").value==="recent" ? b.modified-a.modified : 0)||a.name.localeCompare(b.name,"zh-CN",{numeric:true}));
    const pages=Math.max(1,Math.ceil(cards.length/pageSize));
    number=Math.max(0,Math.min(pages-1,number));
    get("pages").hidden=pages<2;
    get("number").textContent=(number+1)+" / "+pages;
    get("prev").disabled=number===0;
    get("next").disabled=number>=pages-1;
    get("wardrobe-count").textContent=cards.length+" 张";
    const entries=[];
    for (const c of cards.slice(number*pageSize,(number+1)*pageSize)) {
      const img=document.createElement("img"),title=document.createElement("span");
      const b=button("",()=>trial(c.path));
      img.alt="";title.textContent=c.name;b.title=c.path;
      b.append(img,title);get("grid").append(b);
      entries.push([img,c.path]);
    }
    if (!entries.length) {
      const p=document.createElement("p");
      p.textContent=q?"未找到匹配的服装卡":"目录中没有服装卡，可选择其他目录或拖入服装卡 PNG。";
      get("grid").append(p);
    }
    for(let i=0;i<3;i++) void thumbnails(entries,imageBatch);
  }
  async function refresh() {
    const serial=++scan;
    clearImages();
    library=null;number=0;
    get("subfolder").hidden=true;
    get("subfolder").replaceChildren(new Option("所有文件夹",""));
    get("wardrobe-count").textContent="读取中…";
    get("pages").hidden=true;
    const source=get("library").value;
    try {
      const result=await api.ModelWardrobe(source==="folder"?current.game:source,source==="folder"?folder:"");
      if (serial!==scan) return;
      library=result;
      get("folder-name").textContent=get("folder-name").title=result.root;
      const folders=[...new Set(result.cards.map(c=>c.folder))].sort();
      for(const name of folders) get("subfolder").add(new Option(name==="."?"根目录":name,name));
      get("subfolder").hidden=folders.length<2;
      paint();
    } catch(e) {
      if (serial===scan) {get("folder-name").textContent=String(e);paint();}
    }
  }
  get("query").oninput=get("order").onchange=get("subfolder").onchange=()=>{number=0;paint();};
  get("prev").onclick=()=>{number--;paint();};
  get("next").onclick=()=>{number++;paint();};
  get("library").onchange=()=>{get("query").value="";void refresh();};
  get("folder").onclick=async()=>{
    try {
      const selected=await api.ShareChooseFolder("选择服装卡目录");
      if (!selected||!current) return;
      folder=selected;
      const select=get("library");
      if (!select.querySelector('[value="folder"]')) select.add(new Option("自选目录","folder"));
      select.value="folder";select.onchange();
    } catch(e) {notice(String(e));}
  };
  get("file").onclick=async()=>{
    try {
      const selected=await api.ModelChooseCoordinate();
      if (selected&&current) trial(selected);
    } catch(e) {notice(String(e));}
  };
  function busy(on,progressOnButton=false) {
    if(on){
      cancelPoll();
      Array.from(get("outfits").children).forEach((b,i)=>{
        if(b.getAttribute("aria-busy")==="true")outfitStage(i,0);
      });
    }
    opening=on;
    get("loading").hidden=!on||!current||progressOnButton;
    for(const pane of get("page").querySelectorAll(".model-pane")) pane.inert=on;
    for (const t of launchers) t.disabled=on||!current||t.hasAttribute("data-mmd-locked");
  }
  function clear(){
    cancelPoll();
    scan++;clearImages();library=null;
    current=model=null;
    window.onionI18n.bind(get("outfits"), "model.empty_outfits", {}, "载入角色卡后显示衣装方案");
    get("count").textContent="";
    for(const key of ["accessories","trial","footwear"]) get(key).hidden=true;
    tab("");busy(false);notice();
  }
  function load(info,viewer,keep){
    current=info;model=viewer;
    if (!keep) {
      resetFace();tab("");
      get("library").value=info.game;get("query").value="";
    }
    outfits(info);
    faceGrid("eye");faceGrid("mouth");
    get("face-eyes").disabled=!viewer.hasEyelids;
    get("mouth-open").disabled=viewer.faceOptions("mouth").length<2;
    get("face-eyes").value=get("eyes").value;
    busy(false);
    if (tabName()==="closet" && !get("closet").hasAttribute("data-compose")) tab("wear");
  }
  window.onionModelControls={face,load,clear,notice,busy,preload,outfitStage,updateParts,closePanel,
    refreshWardrobe(){if(current)void refresh()},
    inspect(){if(!opening&&current&&tabName()!=="material")tab("material");},
    init(callbacks){
    ({effects,wear,trial,layout}=callbacks);
    clear();
  },drop(file,kind){
    if(kind==="character"||(!kind&&tabName()!=="closet"))return false;
    if(!current){
      if(kind!=="coordinate")return false;
      notice("请先打开角色卡，再拖入服装卡试穿。");
      return true;
    }
    if (!opening) trial(file);
    return true;
  }};
})();
