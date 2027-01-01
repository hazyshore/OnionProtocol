import {atlas,size,parseCube,pngLut} from "./model-lut.js";

const studio=new Map([
  ["Lut_Amount","白天"],["Lut_TimeSunset1","黄昏"],["Lut_TimeNight1","夜晚"],
  ["Lut_Live_st","演唱会"],["Lut_Vibrance_D","鲜艳"],["Lut_OldPoster2","怀旧"],
  ["Lut_Retro","复古"],["Lut_Flat","平涂"],["Lut_Illust2","插画"],["Lut_Comic","漫画"],
  ["Lut_Mono","黑白"],["Lut_Sepia","棕褐"],["Lut_MonoReverse","反相黑白"],["Lut_Invert","反相"],
  ["Lut_MonoRed","保留红色"],["Lut_MonoBlue","保留蓝色"],["Lut_MonoGreen","保留绿色"]
]);
const styles=[
  ["日系",1.08,.94,[.035,.024,.02]],["淡彩",.89,.89,[.08,.065,.071]],
  ["清透",1.12,1.04,[.008,.026,.035]],["冷白",.91,1,[.015,.037,.065]],
  ["暖阳",1.04,1,[.075,.027,-.025]],["电影",.86,1.15,[.018,.008,-.016]]
];
function styleMap([name,sat,contrast,lift]){
  return atlas((r,g,b)=>{
    const l=.2126*r+.7152*g+.0722*b;
    const split=name==="电影"?[.12*l-.06,.025*(1-l),.085-.14*l]:[0,0,0];
    return [r,g,b].map((c,i)=>.5+((c-l)*sat+l-.5)*contrast+lift[i]+split[i]);
  });
}

async function readFile(file){
  if(file.size>16*1024*1024)throw Error("文件须小于 16 MB");
  if(/\.cube$/i.test(file.name))return parseCube(await file.text());
  const head=new DataView(await file.slice(0,24).arrayBuffer());
  if(head.byteLength<24||head.getUint32(0)!==0x89504e47||head.getUint32(20)>64||head.getUint32(16)!==head.getUint32(20)**2)
    throw Error("请选择横向 LUT 图，例如 1024 × 32 PNG");
  const bitmap=await createImageBitmap(file,{colorSpaceConversion:"none"});
  try{
    const {width:w,height:h}=bitmap;
    const ctx=new OffscreenCanvas(w,h).getContext("2d");
    ctx.drawImage(bitmap,0,0);
    return pngLut(w,h,ctx.getImageData(0,0,w,h).data);
  }finally{bitmap.close();}
}
async function decode(url,names,signal){
  const response=await fetch(url,{signal});
  if(!response.ok)throw Error("游戏滤镜资源不可用");
  const bytes=await response.arrayBuffer();
  signal.throwIfAborted();
  return new Promise((resolve,reject)=>{
    const worker=new Worker("vendor/modthumb/worker.js",{type:"module"});
    const maps=new Map();
    const finish=()=>{
      clearTimeout(timer);worker.terminate();signal.removeEventListener("abort",finish);
      if(maps.size)resolve(maps);else reject(Error("找不到可用的游戏调色表"));
    };
    const timer=setTimeout(finish,20000);
    signal.addEventListener("abort",finish,{once:true});
    worker.onerror=finish;
    worker.onmessage=({data})=>{
      if(!data)finish();
      else if(data.rgb?.length===size)maps.set(data.name,data.rgb);
    };
    worker.postMessage({mode:"filters",names,bytes},[bytes]);
  });
}

// Presets reference installed game assets. Only manually imported LUTs
// carry pixels so a shared recipe never packages game or zipmod data.
export function readRecipe(text){
  if(typeof text!=="string"||text.length>280000)throw Error("预设码无效");
  const p=JSON.parse(text);
  const valid=x=>typeof x==="string"&&x.length<=1024||x&&typeof x.name==="string"&&x.name.length<=128&&
    typeof x.rgb==="string"&&x.rgb.length===size*4/3&&/^[a-z0-9+/]+$/i.test(x.rgb);
  if(p?.format!=="onion-lut-1"||!valid(p.a)||!valid(p.b)||!p.a||
    ![p.mix,p.strength].every(v=>Number.isInteger(v)&&v>=0&&v<=100))throw Error("预设码无效");
  return p;
}

export function filterPanel(get,refresh){
  const el=k=>get("filter-"+k),a=el("a"),b=el("b"),mix=el("mix"),strength=el("strength");
  const status=el("status"),saved=el("saved"),name=el("name"),compare=el("compare");
  const maps=new Map(),imports=new Map(),mods=new Map(),buttons=new Map();
  const storage="onion.filter.presets.v1";
  let presets=new Map(),game,url,controller,loadTask,serial=0,compared=false,pair,available=true,next=0;
  name.oninput=e=>e.stopPropagation();
  try{presets=new Map(JSON.parse(localStorage.getItem(storage)||"[]"));}catch{}
  function savedOptions(selected=""){
    saved.replaceChildren(new Option("选择预设",""));
    for(const key of presets.keys())saved.add(new Option(key,key));
    saved.value=selected;el("delete").disabled=!selected;
  }
  savedOptions();
  const group=(select,title,entries)=>{
    const opt=document.createElement("optgroup");opt.label=title;
    for(const [key,label] of entries)opt.append(new Option(label,key));
    if(opt.children.length)select.append(opt);
  };
  function options(){
    for(const select of [a,b]){
      const id=select.value;
      select.replaceChildren(new Option(select===a?"默认调色":"不混合",""));
      group(select,"内置风格",styles.map(([label],i)=>["style:"+i,label]));
      group(select,"自定义 LUT",Array.from(imports,([id,x])=>[id,x.name]));
      group(select,game?.toUpperCase()+" · Studio",[...studio].filter(([key])=>maps.has(key)));
      group(select,"已启用的滤镜 Mod",Array.from(mods,([key,x])=>[key,x.name]));
      if([...select.options].some(o=>o.value===id))select.value=id;
    }
    el("count").textContent="游戏 "+(maps.size+mods.size)+" 款";
  }
  function scan(){
    if(!controller||loadTask)return loadTask;
    const {signal}=controller;
    const base=url;
    status.textContent="正在读取游戏滤镜…";
    loadTask=Promise.allSettled([
      decode(base+"&studio",[...studio.keys()],signal).then(data=>{
        if(signal.aborted)return;
        for(const key of studio.keys())if(data.has(key.toLowerCase()))maps.set(key,data.get(key.toLowerCase()));
        options();
      }),
      fetch(base,{signal}).then(r=>r.json()).then(rows=>{
        if(signal.aborted)return;
        for(const row of rows)mods.set("mod:"+JSON.stringify([row.guid,row.bundle,row.asset]),row);
        options();
      })
    ]).then(()=>{
      if(signal.aborted)return;
      if(status.textContent==="正在读取游戏滤镜…")
        status.textContent=maps.size?"支持 .cube 和横向 PNG 调色表。":"未读取到 Studio 调色表，仍可使用内置和导入滤镜。";
    });
    return loadTask;
  }
  async function resolve(key){
    if(!key)throw Error("请先选择主滤镜");
    if(maps.has(key))return maps.get(key);
    if(imports.has(key))return imports.get(key).rgb;
    if(/^style:[0-5]$/.test(key))return styleMap(styles[Number(key.slice(-1))]);
    const mod=mods.get(key);
    if(!mod)throw Error("当前游戏缺少预设所需的滤镜");
    if(mod.rgb)return mod.rgb;
    const group=[...mods.values()].filter(x=>x.guid===mod.guid&&x.bundle===mod.bundle);
    const {signal}=controller;
    const names=[mod.asset,...group.slice(0,127).map(x=>x.asset)];
    const data=await decode(url+"&"+new URLSearchParams({guid:mod.guid,bundle:mod.bundle}),names,signal);
    signal.throwIfAborted();
    // Bound the decoded cache across large mod collections.
    if([...mods.values()].filter(item=>item.rgb).length+data.size>128)
      for(const item of mods.values())delete item.rgb;
    for(const item of group.slice(0,128))item.rgb=data.get(item.asset.toLowerCase());
    mod.rgb=data.get(mod.asset.toLowerCase());
    if(!mod.rgb)throw Error("Mod 中缺少可用的 "+mod.asset+" 调色表");
    return mod.rgb;
  }
  function sync(){
    for(const [i,button] of buttons)button.setAttribute("aria-pressed",String(a.value==="style:"+i));
    compare.setAttribute("aria-pressed",String(compared));
    compare.textContent=compared?"返回滤镜":"对比原色";
    el("save").disabled=el("copy").disabled=compare.disabled=!pair;
    mix.disabled=!b.value;
    strength.disabled=!pair;
  }
  function reset(){
    serial++;pair=null;compared=false;
    a.value=b.value=saved.value=name.value="";
    el("delete").disabled=true;
    mix.value="50";strength.value="100";
    status.textContent="支持 .cube 和横向 PNG 调色表。";
    sync();
  }
  async function select(){
    const ticket=++serial;
    compared=false;
    if(!a.value&&!b.value){reset();refresh();return;}
    if(!available){reset();status.textContent="请更新预览组件以使用滤镜";refresh();return;}
    status.textContent="正在载入滤镜…";
    el("save").disabled=el("copy").disabled=true;
    try{
      const [one,two]=await Promise.all([resolve(a.value),b.value?resolve(b.value):null]);
      if(ticket!==serial)return;
      pair=new Uint8Array(size*2);pair.set(one);pair.set(two||one,size);
      get("post-enabled").checked=true;
      status.textContent="滤镜替代默认调色，其他后期设置保留。";
    }catch(e){
      if(ticket!==serial)return;
      reset();status.textContent=e.message;
    }
    sync();refresh();
  }
  a.onchange=()=>{if(!a.value)b.value="";select();};
  b.onchange=()=>{if(!a.value){a.value=b.value;b.value="";}select();};
  compare.onclick=()=>{compared=!compared;sync();refresh();};
  el("reset").onclick=()=>{reset();refresh();};
  // style:1 remains available as 淡彩 in both selectors and saved recipes.
  // Its former tile is the shortcut to the independent optical glow panel.
  for(const [i,style] of styles.entries()){
    if(i===1)continue;
    const button=document.createElement("button");
    button.type="button";button.textContent=style[0];
    const map=styleMap(style);
    const stops=[[4,6,11],[10,16,20],[24,17,16],[31,27,22]].map(([r,g,b])=>{
      const j=(g*1024+b*32+r)*3;
      return "rgb("+map.slice(j,j+3).join(",")+")";
    });
    button.style.setProperty("--palette","linear-gradient(115deg,"+stops.join(",")+")");
    button.onclick=()=>{a.value="style:"+i;b.value="";select();};
    if(i===0)el("styles").prepend(button);
    else el("styles").append(button);
    buttons.set(i,button);
  }
  function add(name,rgb){
    if(imports.size>=32)throw Error("单次预览最多导入 32 张调色表");
    const key="user:"+(++next);
    imports.set(key,{name,rgb});return key;
  }
  const file=el("file");
  el("import").onclick=()=>file.click();
  file.onchange=async()=>{
    const input=file.files[0];file.value="";
    if(!input)return;
    const ticket=++serial;
    try{
      const data=await readFile(input);
      if(ticket!==serial)return;
      const key=add(input.name.slice(0,128),data);
      options();a.value=key;b.value="";select();
    }catch(e){if(ticket===serial)status.textContent=e.message;}
  };
  function recipe(){
    if(!pair||!a.value)throw Error("请先选择主滤镜");
    function encode(key){
      const item=imports.get(key);
      if(!item)return key;
      let raw="";
      for(let i=0;i<size;i+=8192)raw+=String.fromCharCode(...item.rgb.subarray(i,i+8192));
      return {name:item.name,rgb:btoa(raw)};
    }
    return JSON.stringify({format:"onion-lut-1",a:encode(a.value),b:encode(b.value),mix:+mix.value,strength:+strength.value});
  }
  async function prepare(text){
    if(!text)return reset;
    if(!available)throw Error("滤镜不可用");
    const p=readRecipe(text);
    if([p.a,p.b].some(x=>typeof x==="string"&&x&&!x.startsWith("style:")))await scan();
    const pending=[];
    async function decodeKey(x){
      if(typeof x==="string"){
        if(x&&!maps.has(x)&&!mods.has(x)&&!/^style:[0-5]$/.test(x))throw Error("当前游戏缺少预设所需的滤镜");
        return {key:x,data:x?await resolve(x):null};
      }
      const data=Uint8Array.from(atob(x.rgb),c=>c.charCodeAt(0));
      for(const [key,item] of imports)if(item.name===x.name&&item.rgb.every((v,i)=>v===data[i]))return {key,data};
      const item={name:x.name,data};
      pending.push(item);
      return item;
    }
    const [one,two]=await Promise.all([decodeKey(p.a),decodeKey(p.b)]);
    return ()=>{
      if(imports.size+pending.length>32)throw Error("单次预览最多导入 32 张调色表");
      serial++;
      for(const item of pending)item.key=add(item.name,item.data);
      options();a.value=one.key;b.value=two.key;mix.value=p.mix;strength.value=p.strength;
      pair=new Uint8Array(size*2);pair.set(one.data);pair.set(two.data||one.data,size);
      compared=false;
      status.textContent="滤镜替代默认调色，其他后期设置保留。";
      sync();
    };
  }
  async function restore(text){
    const ticket=++serial;
    try{
      const apply=await prepare(text);
      if(ticket!==serial)return;
      apply();get("post-enabled").checked=true;refresh();
    }catch(e){if(ticket===serial)status.textContent=e instanceof SyntaxError?"预设码无效":e.message;}
  }
  saved.onchange=()=>{
    name.value=saved.value;el("delete").disabled=!saved.value;
    if(saved.value)restore(presets.get(saved.value));
  };
  function save(remove){
    try{
      const key=remove?saved.value:name.value.trim();
      if(!key)throw Error("请输入预设名称");
      const copy=new Map(presets);
      if(remove)copy.delete(key);
      else copy.set(key,recipe());
      if(copy.size>32)throw Error("最多保存 32 份预设");
      localStorage.setItem(storage,JSON.stringify([...copy]));
      presets=copy;savedOptions(remove?"":key);
      if(remove)name.value="";
      status.textContent=remove?"已删除预设":"已保存到本机";
    }catch(e){status.textContent=e.name==="QuotaExceededError"?"存储空间不足，请删除部分预设":e.message;}
  }
  el("save").onclick=()=>save(false);
  el("delete").onclick=()=>save(true);
  el("copy").onclick=async()=>{
    try{
      if(!await window.runtime.ClipboardSetText(recipe()))throw Error("复制失败");
      status.textContent="已复制。游戏滤镜需要对方安装相同资源。";
    }catch(e){status.textContent=e.message;}
  };
  el("paste").onclick=async()=>{
    try{await restore(await window.runtime.ClipboardGetText());}catch{status.textContent="无法读取剪贴板";}
  };
  return {scan,reset,prepare,snapshot:()=>pair&&!compared?recipe():null,supported(value){
      available=value;
      if(!value){reset();status.textContent="请更新预览组件以使用滤镜";}
    },
    current(enabled){return enabled&&available&&!compared&&pair?{pair,mix:b.value?+mix.value/100:0}:null;},
    detach(keep){
      controller?.abort();controller=null;serial++;
      if(!keep){reset();imports.clear();mods.clear();maps.clear();loadTask=null;}
    },
    load(info,keep){
      game=info.game;url="/model/data?asset=filters&id="+encodeURIComponent(info.id);
      controller=new AbortController();available=true;
      if(!keep)reset();
      if(!keep||!maps.size){loadTask=null;options();}
      if(!get("filters").hidden)scan();
    }
  };
}
