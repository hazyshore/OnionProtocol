// Keep the photograph behind the transparent render surface. The selection
// buffer, motion playback and material edits never see the background.
window.onionModelBackground=(get,refresh)=>{
  const layer=get("scenery"),gallery=get("gallery"),grid=get("scenes");
  const prev=get("scene-prev"),next=get("scene-next"),title=get("scene-name"),status=get("scene-status");
  const entries=[];
  // Session-only compressed images. Outfit changes issue a new model id,
  // but the game resources are unchanged. Never cache UserData URLs.
  const cache=new Map();
  let request,card,current,preferred="",local;
  const names={"04":"教室","05":"教室","06":"室内","08":"房间","09":"房间",
    "10":"街道","11":"街道","12":"蓝天","13":"晚霞","14":"林荫道","15":"林荫道","16":"校门",
    park:"公园",station:"车站",theme_park:"游乐园",ferris_wheel:"摩天轮",
    night_view:"夜景",night_view_late:"深夜",myroom:"房间",myroom_sepia:"房间 · 怀旧"};
  function caption(key){
    const base=key.slice(3).toLowerCase(),time=base.match(/_(no|ev|ni|e|n)$/)?.[1];
    const place=time?base.slice(0,-time.length-1):base;
    const suffix={no:"白天",ev:"黄昏",ni:"夜晚",e:"黄昏",n:"夜晚"}[time];
    return (names[place]||"场景 "+place)+(suffix?" · "+suffix:"");
  }
  function label(){
    title.textContent=current?current.label:"选择背景";
    title.title=title.textContent;
    prev.disabled=next.disabled=entries.length<2;
  }
  function choose(item,manual=true){
    if(!item)return;
    current?.button.setAttribute("aria-pressed","false");
    current=item;
    if(manual)preferred=item.key;
    item.button.setAttribute("aria-pressed","true");
    const rect=item.button.getBoundingClientRect(),area=grid.getBoundingClientRect();
    if(rect.top<area.top)grid.scrollTop+=rect.top-area.top-2;
    else if(rect.bottom>area.bottom)grid.scrollTop+=rect.bottom-area.bottom+2;
    layer.src=item.url;
    layer.hidden=gallery.hidden;
    label();
  }
  function step(n){
    choose(entries[(entries.indexOf(current)+n+entries.length)%entries.length]);
  }
  prev.onclick=()=>step(-1);
  next.onclick=()=>step(1);
  function dispose(item){
    item.button.remove();
    if(item.url.startsWith("blob:"))URL.revokeObjectURL(item.url);
    if(item.thumb)URL.revokeObjectURL(item.thumb);
  }
  function add(key,text,url,thumb){
    const button=document.createElement("button"),img=document.createElement("img");
    const item={key,label:text,url,thumb,button};
    button.type="button";
    button.title=text;
    button.setAttribute("aria-label",text);
    button.setAttribute("aria-pressed","false");
    img.alt="";
    img.loading="lazy";
    img.onerror=()=>{
      const index=entries.indexOf(item);
      if(index<0)return;
      entries.splice(index,1);
      dispose(item);
      if(current===item){
        current=null;
        layer.hidden=true;
        choose(entries[0],false);
      }
      label();
      if(!entries.length)status.textContent="没有可用背景，请选择本地图片。";
    };
    img.src=thumb||url;
    button.append(img);
    button.onclick=()=>choose(item);
    grid.append(button);
    entries.push(item);
    label();
    if(!current||key===preferred)choose(item,false);
    return item;
  }
  function clear(){
    request?.abort();
    request=null;
    current=null;
    layer.hidden=true;
    layer.removeAttribute("src");
    entries.splice(0).forEach(dispose);
    status.textContent="";
    label();
  }
  const readError="背景图片无法读取，请换一张。";
  layer.onerror=()=>{
    if(!layer.hasAttribute("src"))return;
    layer.hidden=true;
    status.textContent=readError;
  };
  layer.onload=()=>{
    if(status.textContent===readError)status.textContent="";
  };
  function appendScene(bundle,data){
    add(bundle+"/"+data.name,caption(data.name),URL.createObjectURL(data.image),URL.createObjectURL(data.thumb));
  }
  function decode(bytes,bundle,signal){
    return new Promise(resolve=>{
      const scenes=[];
      const worker=new Worker("vendor/modthumb/worker.js",{type:"module"});
      const finish=()=>{
        clearTimeout(timer);
        signal.removeEventListener("abort",finish);
        worker.terminate();
        resolve();
      };
      const timer=setTimeout(finish,30000);
      signal.addEventListener("abort",finish,{once:true});
      worker.onerror=finish;
      worker.onmessage=({data})=>{
        if(!data||signal.aborted){
          if(!signal.aborted&&scenes.length)cache.set(bundle,scenes);
          finish();return;
        }
        scenes.push(data);
        appendScene(bundle,data);
      };
      worker.postMessage({mode:"backgrounds",bytes},[bytes]);
    });
  }
  async function scan(){
    clear();
    request=new AbortController();
    const {signal}=request;
    const url="/model/data?asset=background&id="+encodeURIComponent(card.id);
    const source=(kind,name)=>url+"&kind="+kind+"&name="+encodeURIComponent(name);
    status.textContent="正在读取游戏背景…";
    try{
      const list=await (await fetch(url,{signal})).json();
      if(signal.aborted)return;
      for(const name of list.bg)add("bg/"+name,name.replace(/\.[^.]+$/,""),source("bg",name));
      for(const name of list.adv){
        if(signal.aborted)return;
        if(cache.has(name)){
          for(const data of cache.get(name))appendScene(name,data);
          continue;
        }
        const response=await fetch(source("adv",name),{signal});
        if(!response.ok)continue;
        const bytes=await response.arrayBuffer();
        if(signal.aborted)return;
        await decode(bytes,name,signal);
      }
      if(!signal.aborted)status.textContent=entries.length?"":"未找到游戏背景，可选择本地图片。";
    }catch{
      if(!signal.aborted)status.textContent="读取背景失败，可重新扫描或选择本地图片。";
    }
  }
  get("scene-refresh").onclick=()=>{cache.clear();void scan();};
  const mode=get("background"),image=get("local-background"),feedback=get("bg-status");
  const first=get("bg-first"),second=get("bg-second"),angle=get("bg-angle");
  const storage="onion.preview.background.colors.v1";
  const colorPattern=/^#[0-9a-f]{6}$/i;
  const builtins=[
    ["白色","#ffffff"],["黑色","#000000"],["中性灰","#808080"],["深蓝","#091732"],
    ["绿幕","#00ff00"],["雾蓝","#c6e3f4"],["浅粉","#f9d7df"],["暖杏","#f7dfc3"],
    ["晴空","#87c6f7","#f2f9ff"],["晚霞","#ffdfbe","#a59bb7"],["薄暮","#203456","#909fd3"],["樱雾","#badff8","#f8d4e6"]
  ].map(([name,a,b])=>({name,a,b,angle:180}));
  const modes=[...get("bg-modes").children];
  const same=p=>p.a===first.value&&(mode.value==="gradient"?p.b===second.value&&p.angle===+angle.value:!p.b&&mode.value==="solid");
  const paint=p=>p.b?"linear-gradient("+p.angle+"deg,"+p.a+","+p.b+")":p.a;
  const choice=()=>({a:first.value,b:mode.value==="gradient"?second.value:undefined,angle:+angle.value});
  const lightness=hex=>(.2126*parseInt(hex.slice(1,3),16)+.7152*parseInt(hex.slice(3,5),16)+.0722*parseInt(hex.slice(5,7),16))/255;
  let saved=[],fileTicket=0;
  try{
    const data=JSON.parse(localStorage.getItem(storage));
    if(Array.isArray(data))saved=data.filter(p=>p&&typeof p.name==="string"&&p.name.length<=24&&
      colorPattern.test(p.a)&&(!p.b||colorPattern.test(p.b))&&Number.isInteger(p.angle)&&p.angle>=0&&p.angle<=360).slice(0,32);
  }catch{}
  function select(next){
    mode.value=next;
    get("backdrop").parentElement.scrollTop=0;
    feedback.textContent="";
    refresh();
  }
  function use(p){
    first.value=p.a;
    if(p.b){second.value=p.b;angle.value=p.angle;}
    select(p.b?"gradient":"solid");
  }
  const swatches=new Map();
  function swatch(p){
    const button=document.createElement("button");
    button.type="button";button.title=p.name;
    button.setAttribute("aria-label",p.name);
    button.style.background=paint(p);
    button.onclick=()=>use(p);
    swatches.set(button,p);
    return button;
  }
  function presets(){
    swatches.clear();
    get("bg-swatches").replaceChildren(...builtins.map(swatch));
    get("bg-saved").replaceChildren(...saved.map(p=>{
      const row=document.createElement("div"),button=swatch(p),name=document.createElement("button"),del=document.createElement("button");
      name.type=del.type="button";name.textContent=name.title=p.name;name.onclick=button.onclick;
      del.textContent="×";del.title="删除配色 · "+p.name;del.setAttribute("aria-label",del.title);
      del.onclick=()=>store(saved.filter(item=>item!==p),"已删除配色");
      row.append(button,name,del);
      return row;
    }));
  }
  function store(items,text){
    try{localStorage.setItem(storage,JSON.stringify(items));}
    catch{feedback.textContent="无法写入本地配色，请检查存储空间。";return;}
    saved=items;presets();refresh();feedback.textContent=text;
  }
  get("bg-save").onclick=()=>{
    const field=get("bg-name"),name=field.value.trim();
    if(!name){feedback.textContent="请输入配色名称。";field.focus();return;}
    if(saved.some(p=>p.name===name)){feedback.textContent="已有同名配色，请换一个名称。";return;}
    if(saved.length>=32){feedback.textContent="最多保存 32 个配色，请先删除不用的配色。";return;}
    store([{name,...choice()},...saved],"已保存到本机");
    field.value="";
  };
  get("bg-name").onkeydown=e=>{if(e.key==="Enter")get("bg-save").click();};
  presets();
  for(const button of modes)button.onclick=()=>select(button.dataset.bg);
  for(const color of [first,second]){
    const hex=document.getElementById(color.id+"-hex");
    hex.oninput=()=>{
      const value="#"+hex.value.trim().replace(/^#/,"");
      if(colorPattern.test(value)){color.value=value;feedback.textContent="";refresh();}
    };
    hex.onblur=()=>{hex.value=color.value.toUpperCase();};
    hex.onkeydown=e=>{if(e.key==="Enter")hex.blur();};
    color.oninput=()=>{feedback.textContent="";refresh();};
  }
  for(const field of [angle,get("scene-blur"),get("scene-light")])field.oninput=()=>refresh();
  function releaseImage(){
    ++fileTicket;
    if(local)URL.revokeObjectURL(local);
    local=null;image.hidden=true;image.removeAttribute("src");
    window.onionI18n.bind(get("bg-filename"), "model.background_formats", {}, "支持 PNG、JPG、WebP");
  }
  get("scene-file").onclick=()=>{
    const input=document.createElement("input");
    input.type="file";
    input.accept="image/png,image/jpeg,image/webp";
    const ticket=++fileTicket;
    input.onchange=async()=>{
      const file=input.files[0];
      if(!file||ticket!==fileTicket)return;
      if(!input.accept.split(",").includes(file.type)||file.size>64*1024*1024){
        feedback.textContent="请选择 64 MB 以内的 PNG、JPG 或 WebP 图片。";return;
      }
      const test=new Image(),url=URL.createObjectURL(file);
      test.src=url;
      try{await test.decode();}catch{}
      if(ticket!==fileTicket||!test.naturalWidth||test.naturalWidth*test.naturalHeight>32000000){
        URL.revokeObjectURL(url);
        if(ticket===fileTicket)feedback.textContent="图片损坏或超过 3200 万像素。";
        return;
      }
      if(local)URL.revokeObjectURL(local);
      local=url;image.src=url;
      get("bg-filename").textContent=file.name;
      feedback.textContent="";refresh();
    };
    input.click();
  };
  get("bg-reset").onclick=()=>{
    releaseImage();preferred="";clear();
    for(const field of [first,second,angle,get("scene-blur"),get("scene-light")])field.value=field.defaultValue;
    get("bg-name").value="";
    select("auto");
  };
  function update(info){
    const changed=card?.id!==info.id;
    if(card?.game!==info.game)cache.clear();
    if(changed)clear();
    card=info;
    const type=mode.value,photo=type==="image",scene=type==="scene",gradient=type==="gradient",colors=gradient||type==="solid";
    for(const b of modes)b.setAttribute("aria-pressed",String(type===b.dataset.bg));
    gallery.hidden=!scene;
    get("bg-image").hidden=!photo;
    get("bg-adjust").hidden=!(scene||photo);
    get("bg-auto").hidden=type!=="auto";
    get("bg-palette").hidden=photo||scene;
    get("bg-colors").hidden=!colors;
    get("bg-angle-row").hidden=get("bg-second-row").hidden=!gradient;
    const sample=get("bg-sample");
    sample.hidden=photo||scene;
    if(!sample.hidden){
      const preset=choice();
      if(colors)sample.style.background=paint(preset);
      for(const [b,p] of swatches)b.setAttribute("aria-pressed",String(same(p)));
      for(const color of [first,second]){
        const hex=document.getElementById(color.id+"-hex");
        if(document.activeElement!==hex)hex.value=color.value.toUpperCase();
      }
    }
    image.hidden=!photo||!local;
    layer.hidden=!scene||!current;
    if(scene&&!request)void scan();
    if(photo||scene){
      const blur=Number(get("scene-blur").value),target=photo?image:layer;
      target.style.filter="blur("+blur+"px) brightness("+get("scene-light").value+"%)";
      target.style.transform=blur?"scale("+(1+blur/160)+")":"";
      return "scene";
    }
    if(colors){
      const p=choice();
      return {css:paint(p),backdrop:(lightness(p.a)+lightness(p.b||p.a))/2};
    }
    return "auto";
  }
  function stop(){
    clear();releaseImage();cache.clear();
    card=null;preferred="";
    if(mode.value==="image")mode.value="auto";
  }
  return {update,clear,stop};
};
