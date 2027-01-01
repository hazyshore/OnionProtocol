import {fxOption,literalOption,fxError,showFxError} from "./model-fx-i18n.js";
import {atlas,size,parseCube,pngLut} from "./model-lut.js";

const studio=new Map([
  ["Lut_Amount","model.fx.day"],["Lut_TimeSunset1","model.fx.sunset"],["Lut_TimeNight1","model.fx.night"],
  ["Lut_Live_st","model.fx.concert"],["Lut_Vibrance_D","model.fx.vivid"],["Lut_OldPoster2","model.fx.nostalgia"],
  ["Lut_Retro","model.fx.retro"],["Lut_Flat","model.fx.flat"],["Lut_Illust2","model.fx.illustration"],["Lut_Comic","model.fx.manga"],
  ["Lut_Mono","model.fx.mono"],["Lut_Sepia","model.fx.sepia"],["Lut_MonoReverse","model.fx.mono_invert"],["Lut_Invert","model.fx.invert"],
  ["Lut_MonoRed","model.fx.red"],["Lut_MonoBlue","model.fx.blue"],["Lut_MonoGreen","model.fx.green"]
]);
const styles=[
  ["model.fx.japan",1.08,.94,[.035,.024,.02]],["model.fx.pastel",.89,.89,[.08,.065,.071]],
  ["model.fx.clear",1.12,1.04,[.008,.026,.035]],["model.fx.cool",.91,1,[.015,.037,.065]],
  ["model.fx.warmth_style",1.04,1,[.075,.027,-.025]],["model.fx.film",.86,1.15,[.018,.008,-.016],true]
];
function styleMap([,sat,contrast,lift,splitTone=false]){
  return atlas((r,g,b)=>{
    const l=.2126*r+.7152*g+.0722*b;
    const split=splitTone?[.12*l-.06,.025*(1-l),.085-.14*l]:[0,0,0];
    return [r,g,b].map((c,i)=>.5+((c-l)*sat+l-.5)*contrast+lift[i]+split[i]);
  });
}

async function readFile(file){
  if(file.size>16*1024*1024)throw fxError("model.fx.lut_file_size");
  if(/\.cube$/i.test(file.name))return parseCube(await file.text());
  const head=new DataView(await file.slice(0,24).arrayBuffer());
  if(head.byteLength<24||head.getUint32(0)!==0x89504e47||head.getUint32(20)>64||head.getUint32(16)!==head.getUint32(20)**2)
    throw fxError("model.fx.png_layout");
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
  if(!response.ok)throw fxError("model.fx.filter_resource");
  const bytes=await response.arrayBuffer();
  signal.throwIfAborted();
  return new Promise((resolve,reject)=>{
    const worker=new Worker("vendor/modthumb/worker.js",{type:"module"});
    const maps=new Map();
    const finish=()=>{
      clearTimeout(timer);worker.terminate();signal.removeEventListener("abort",finish);
      if(maps.size)resolve(maps);else reject(fxError("model.fx.lut_missing"));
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
  if(typeof text!=="string"||text.length>280000)throw fxError("model.fx.bad_preset_code");
  const p=JSON.parse(text);
  const valid=x=>typeof x==="string"&&x.length<=1024||x&&typeof x.name==="string"&&x.name.length<=128&&
    typeof x.rgb==="string"&&x.rgb.length===size*4/3&&/^[a-z0-9+/]+$/i.test(x.rgb);
  if(p?.format!=="onion-lut-1"||!valid(p.a)||!valid(p.b)||!p.a||
    ![p.mix,p.strength].every(v=>Number.isInteger(v)&&v>=0&&v<=100))throw fxError("model.fx.bad_preset_code");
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
    saved.replaceChildren(fxOption("","model.fx.choose_preset"));
    for(const key of presets.keys())saved.add(literalOption(key));
    saved.value=selected;el("delete").disabled=!selected;
  }
  savedOptions();
  const group=(select,title,entries,literal=false)=>{
    const opt=document.createElement("optgroup");
    if(title.startsWith("model.fx.")){
      opt.dataset.labelKey=title;
      opt.label=window.onionI18n.t(title);
    }else opt.label=title;
    for(const [key,label] of entries)opt.append(literal?literalOption(key,label):fxOption(key,label));
    if(opt.children.length)select.append(opt);
  };
  window.addEventListener("onion:locale",()=>{
    for(const select of [a,b])for(const group of select.querySelectorAll("optgroup[data-label-key]"))
      group.label=window.onionI18n.t(group.dataset.labelKey);
  });
  function options(){
    for(const select of [a,b]){
      const id=select.value;
      select.replaceChildren(fxOption("",select===a?"model.fx.default_grade":"model.fx.no_mix"));
      group(select,"model.fx.builtin",styles.map(([label],i)=>["style:"+i,label]));
      group(select,"model.fx.custom_lut",Array.from(imports,([id,x])=>[id,x.name]),true);
      group(select,game?.toUpperCase()+" · Studio",[...studio].filter(([key])=>maps.has(key)));
      group(select,"model.fx.mod_filters",Array.from(mods,([key,x])=>[key,x.name]),true);
      if([...select.options].some(o=>o.value===id))select.value=id;
    }
    window.onionI18n.bind(el("count"),"model.fx.count",{count:maps.size+mods.size});
  }
  function scan(){
    if(!controller||loadTask)return loadTask;
    const {signal}=controller;
    const base=url;
    const scanning=serial;
    window.onionI18n.bind(status,"model.fx.scanning");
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
      if(scanning===serial)
        window.onionI18n.bind(status,maps.size?"model.fx.formats":"model.fx.studio_missing");
    });
    return loadTask;
  }
  async function resolve(key){
    if(!key)throw fxError("model.fx.need_primary");
    if(maps.has(key))return maps.get(key);
    if(imports.has(key))return imports.get(key).rgb;
    if(/^style:[0-5]$/.test(key))return styleMap(styles[Number(key.slice(-1))]);
    const mod=mods.get(key);
    if(!mod)throw fxError("model.fx.missing_filter");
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
    if(!mod.rgb)throw fxError("model.fx.mod_missing",{asset:mod.asset});
    return mod.rgb;
  }
  function sync(){
    for(const [i,button] of buttons)button.setAttribute("aria-pressed",String(a.value==="style:"+i));
    compare.setAttribute("aria-pressed",String(compared));
    window.onionI18n.bind(compare,compared?"model.fx.back_filters":"model.fx.compare_color");
    el("save").disabled=el("copy").disabled=compare.disabled=!pair;
    mix.disabled=!b.value;
    strength.disabled=!pair;
  }
  function reset(){
    serial++;pair=null;compared=false;
    a.value=b.value=saved.value=name.value="";
    el("delete").disabled=true;
    mix.value="50";strength.value="100";
    window.onionI18n.bind(status,"model.fx.formats");
    sync();
  }
  async function select(){
    const ticket=++serial;
    compared=false;
    if(!a.value&&!b.value){reset();refresh();return;}
    if(!available){reset();window.onionI18n.bind(status,"model.fx.update_filters");refresh();return;}
    window.onionI18n.bind(status,"model.fx.loading");
    el("save").disabled=el("copy").disabled=true;
    try{
      const [one,two]=await Promise.all([resolve(a.value),b.value?resolve(b.value):null]);
      if(ticket!==serial)return;
      pair=new Uint8Array(size*2);pair.set(one);pair.set(two||one,size);
      get("post-enabled").checked=true;
      window.onionI18n.bind(status,"model.fx.active");
    }catch(e){
      if(ticket!==serial)return;
      reset();showFxError(status,e);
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
    button.type="button";window.onionI18n.bind(button,style[0]);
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
    if(imports.size>=32)throw fxError("model.fx.lut_limit");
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
    }catch(e){if(ticket===serial)showFxError(status,e);}
  };
  function recipe(){
    if(!pair||!a.value)throw fxError("model.fx.need_primary");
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
    if(!available)throw fxError("model.fx.unavailable");
    const p=readRecipe(text);
    if([p.a,p.b].some(x=>typeof x==="string"&&x&&!x.startsWith("style:")))await scan();
    const pending=[];
    async function decodeKey(x){
      if(typeof x==="string"){
        if(x&&!maps.has(x)&&!mods.has(x)&&!/^style:[0-5]$/.test(x))throw fxError("model.fx.missing_filter");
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
      if(imports.size+pending.length>32)throw fxError("model.fx.lut_limit");
      serial++;
      for(const item of pending)item.key=add(item.name,item.data);
      options();a.value=one.key;b.value=two.key;mix.value=p.mix;strength.value=p.strength;
      pair=new Uint8Array(size*2);pair.set(one.data);pair.set(two.data||one.data,size);
      compared=false;
      window.onionI18n.bind(status,"model.fx.active");
      sync();
    };
  }
  async function restore(text){
    const ticket=++serial;
    try{
      const apply=await prepare(text);
      if(ticket!==serial)return;
      apply();get("post-enabled").checked=true;refresh();
    }catch(e){if(ticket===serial)showFxError(status,e instanceof SyntaxError?fxError("model.fx.bad_preset_code"):e);}
  }
  saved.onchange=()=>{
    name.value=saved.value;el("delete").disabled=!saved.value;
    if(saved.value)restore(presets.get(saved.value));
  };
  function save(remove){
    try{
      const key=remove?saved.value:name.value.trim();
      if(!key)throw fxError("model.fx.need_preset");
      const copy=new Map(presets);
      if(remove)copy.delete(key);
      else copy.set(key,recipe());
      if(copy.size>32)throw fxError("model.fx.preset_limit");
      localStorage.setItem(storage,JSON.stringify([...copy]));
      presets=copy;savedOptions(remove?"":key);
      if(remove)name.value="";
      window.onionI18n.bind(status,remove?"model.fx.preset_deleted":"model.fx.saved");
    }catch(e){showFxError(status,e.name==="QuotaExceededError"?fxError("model.fx.no_space"):e);}
  }
  el("save").onclick=()=>save(false);
  el("delete").onclick=()=>save(true);
  el("copy").onclick=async()=>{
    try{
      if(!await window.runtime.ClipboardSetText(recipe()))throw fxError("model.fx.copy_error");
      window.onionI18n.bind(status,"model.fx.filter_copied");
    }catch(e){showFxError(status,e);}
  };
  el("paste").onclick=async()=>{
    try{await restore(await window.runtime.ClipboardGetText());}catch{window.onionI18n.bind(status,"model.fx.clipboard_error");}
  };
  return {scan,reset,prepare,snapshot:()=>pair&&!compared?recipe():null,supported(value){
      available=value;
      if(!value){reset();window.onionI18n.bind(status,"model.fx.update_filters");}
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
