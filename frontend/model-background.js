// Keep the photograph behind the transparent render surface. The selection
// buffer, motion playback and material edits never see the background.
window.onionModelBackground=get=>{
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
    if(local)add("local",local.name,URL.createObjectURL(local));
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
  get("scene-file").onclick=()=>{
    const input=document.createElement("input");
    input.type="file";
    input.accept="image/png,image/jpeg,image/webp";
    const signal=request.signal;
    input.onchange=async()=>{
      const file=input.files[0];
      if(!file||signal.aborted)return;
      if(!input.accept.split(",").includes(file.type)||file.size>64*1024*1024){
        status.textContent="请选择 64 MB 以内的 PNG、JPG 或 WebP 图片。";return;
      }
      const test=new Image(),url=URL.createObjectURL(file);
      test.src=url;
      try{await test.decode();}catch{}
      if(signal.aborted||!test.naturalWidth||test.naturalWidth*test.naturalHeight>32000000){
        URL.revokeObjectURL(url);
        if(!signal.aborted)status.textContent="图片损坏或超过 3200 万像素。";
        return;
      }
      const old=entries.findIndex(item=>item.key==="local");
      if(old>=0)dispose(entries.splice(old,1)[0]);
      local=file;
      choose(add("local",file.name,url));
      status.textContent="";
    };
    input.click();
  };
  function update(info){
    const changed=card?.id!==info.id;
    if(card?.game!==info.game)cache.clear();
    card=info;
    gallery.hidden=get("background").value!=="scene";
    if(gallery.hidden){
      layer.hidden=true;
      if(changed)clear();
      return;
    }
    if(!request||changed)void scan();
    const blur=Number(get("scene-blur").value);
    layer.style.filter="blur("+blur+"px) brightness("+get("scene-light").value+"%)";
    layer.style.transform=blur?"scale("+(1+blur/160)+")":"";
    layer.hidden=!current;
  }
  function stop(){
    clear();
    cache.clear();
    local=card=null;
    preferred="";
  }
  return {update,clear,stop};
};
