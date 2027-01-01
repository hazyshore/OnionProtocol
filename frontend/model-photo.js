import {fxOption,literalOption,fxError,showFxError} from "./model-fx-i18n.js";
// The final two trailer values (time and mask revision) are supplied by
// the renderer and transport, never by an imported preset.
export function photoFrame(v,mask){
  const mode=v.pattern===4&&!mask?0:v.pattern;
  if(!(v.stars||v.flare||v.fringe||v.grain||v.rays||mode*v.amount||
       v.rim||v.aura||v.holo||v.dissolve))return null;
  const tint=[1,3,5].map(i=>parseInt(v.color.slice(i,i+2),16)/255);
  const values=[v.stars,v.threshold,v.length,v.turn,v.flare,v.fringe,v.grain,v.rays,v.x,v.y,
    Number(v.follow)*100,v.width,mode*100,v.amount,v.scale,v.angle,v.rate,v.rim,v.aura,
    v.holo,v.dissolve,v.edge].map(x=>x/100).concat(tint);
  return {values,mask:mode===4?mask:null};
}

const maskSide=512,maskLength=maskSide**2;
export function projectionPixels(data){
  if(data.length!==maskLength*4)throw fxError("model.fx.mask_size");
  const pixels=new Uint8ClampedArray(maskLength);
  // Texture2D's first row is the bottom of the projected image.
  for(let y=0;y<maskSide;y++)for(let x=0;x<maskSide;x++){
    const i=(y*maskSide+x)*4;
    pixels[(maskSide-y-1)*maskSide+x]=(.2126*data[i]+.7152*data[i+1]+.0722*data[i+2])*data[i+3]/255;
  }
  return new Uint8Array(pixels.buffer);
}
async function loadMask(file){
  if(file.size>12*1024*1024)throw fxError("model.fx.mask_file_size");
  const head=String.fromCharCode(...new Uint8Array(await file.slice(0,12).arrayBuffer()));
  if(!head.startsWith("\x89PNG\r\n\x1a\n")&&!head.startsWith("\xff\xd8\xff")&&
    !(head.startsWith("RIFF")&&head.endsWith("WEBP")))throw fxError("model.fx.mask_formats");
  const bitmap=await createImageBitmap(file);
  try{
    if(bitmap.width*bitmap.height>32*1024*1024)throw fxError("model.fx.resolution_error");
    const ctx=new OffscreenCanvas(maskSide,maskSide).getContext("2d");
    const scale=maskSide/Math.max(bitmap.width,bitmap.height);
    const w=bitmap.width*scale,h=bitmap.height*scale;
    ctx.drawImage(bitmap,(maskSide-w)/2,(maskSide-h)/2,w,h);
    return projectionPixels(ctx.getImageData(0,0,maskSide,maskSide).data);
  }finally{bitmap.close();}
}
function packMask(data){
  if(!data)return null;
  let raw="";
  for(let i=0;i<data.length;i+=8192)raw+=String.fromCharCode(...data.subarray(i,i+8192));
  return btoa(raw);
}
export function parsePhoto(text){
  if(typeof text!=="string"||text.length>1200000)throw fxError("model.fx.bad_setup");
  const data=JSON.parse(text);
  if(data?.format!=="onion-photo-1"||!data.values||typeof data.values!=="object"||
     data.filter!==null&&typeof data.filter!=="string")throw fxError("model.fx.unknown_code");
  if(data.values["photo-pattern"]===4){
    if(typeof data.mask!=="string"||data.mask.length!==4*Math.ceil(maskLength/3))throw fxError("model.fx.mask_missing");
    data.mask=Uint8Array.from(atob(data.mask),v=>v.charCodeAt(0));
    if(data.mask.length!==maskLength)throw fxError("model.fx.mask_short");
  }else data.mask=null;
  return data;
}

const looks={
  sun:{stars:48,flare:36,rays:76,pattern:1,amount:56,angle:56,
    light:{time:26,"soft-enabled":true,"advanced-enabled":true}},
  pond:{stars:35,pattern:3,amount:83,rays:52,rate:54,fringe:12,
    light:{time:84,"soft-enabled":true},particles:"bokeh"},
  forest:{stars:19,rays:82,pattern:2,amount:62,width:78,flare:18,
    light:{time:34,"advanced-enabled":true},particles:"firefly"},
  neon:{stars:41,fringe:38,grain:12,holo:69,aura:75,rim:64,color:"#61daff",
    light:{time:95,"soft-enabled":true},particles:"star"}
};

export function photoPanel(get,refresh,{particles,filters,soft,advanced}){
  const el=k=>get("photo-"+k),nav=el("nav"),main=get("particles"),pattern=el("pattern");
  const maskOption=pattern.querySelector('[value="4"]'),note=el("mask-note");
  const compare=el("compare"),saved=el("saved"),name=el("name"),message=el("message");
  const tabs=[...nav.children],groups=["lens","light","actor"];
  const inputs=container=>[...container.querySelectorAll('input:not([type=file]),select')];
  const fx=groups.flatMap(k=>inputs(el(k)));
  const linked=["post","advanced-light","soft","light-controls"].flatMap(k=>inputs(get(k)))
    .filter(f=>f.id!=="model-soft-light");
  const fields=[...fx,...linked,...["shadows","shadow-depth","skin-shadow","shadow-tone","softness","line","line-depth"].map(get)];
  const read=f=>f.type==="checkbox"?f.checked:f.type==="color"?f.value:+f.value;
  const write=(f,v)=>{if(f.type==="checkbox")f.checked=v;else f.value=v;};
  const defaults=f=>f.type==="checkbox"?f.defaultChecked:f.type==="color"?f.defaultValue:
    f.tagName==="SELECT"?+f.options[0].value:+f.defaultValue;
  const collect=(list,offset,fn=read)=>Object.fromEntries(list.map(f=>[f.id.slice(offset),fn(f)]));
  const storage="onion.photo.v1";
  let library=new Map(),current="atmosphere",available=false,serial=0,mask=null,comparing=false;
  try{library=new Map(JSON.parse(localStorage.getItem(storage)||"[]"));}catch{}
  function menu(selected=""){
    saved.replaceChildren(fxOption("","model.fx.choose_setup"));
    for(const key of library.keys())saved.add(literalOption(key));
    saved.value=selected;el("delete").disabled=!selected;
  }
  function sync(){
    const atmosphere=current==="atmosphere",presets=current==="presets";
    for(const tab of tabs){
      const id=tab.dataset.fx;
      tab.setAttribute("aria-pressed",String(id===current));
      el(id).hidden=id!==current;
      if(id!=="atmosphere")el(id).disabled=!available;
    }
    get("particles-freeze").hidden=get("particles-reset").hidden=!atmosphere;
    el("reset").hidden=compare.hidden=atmosphere;
    el("reset").disabled=compare.disabled=!available;
    window.onionI18n.bind(el("reset"),presets?"model.fx.reset_setup":"model.fx.reset_tab");
    compare.setAttribute("aria-pressed",String(comparing));
    window.onionI18n.bind(compare,comparing?"model.fx.back_fx":"model.fx.compare");
    el("unavailable").hidden=atmosphere||available;
    maskOption.disabled=!mask;
    for(const id of ["scale","amount","angle"])el(id).disabled=!+pattern.value;
  }
  for(const tab of tabs)tab.onclick=()=>{
    current=tab.dataset.fx;
    comparing=false;sync();
    main.parentElement.scrollTop=0;
    refresh();
  };
  compare.onclick=()=>{comparing=!comparing;sync();refresh();};
  main.addEventListener("input",event=>{
    if(event.target===name||event.target===saved||event.target===el("file")){event.stopPropagation();return;}
    serial++;
    if(fx.includes(event.target)){comparing=false;sync();}
  });
  el("import").onclick=()=>el("file").click();
  el("file").onchange=async()=>{
    const file=el("file").files[0];el("file").value="";
    if(!file)return;
    const ticket=++serial;
    try{
      const data=await loadMask(file);
      if(ticket!==serial)return;
      mask=data;maskOption.disabled=false;pattern.value="4";comparing=false;
      window.onionI18n.bind(note,"model.fx.mask_file",{file:file.name});
      sync();refresh();
    }catch(e){if(ticket===serial)showFxError(note,e);}
  };
  function snapshot(){
    return JSON.stringify({format:"onion-photo-1",values:collect(fields,6),
      mask:packMask(+pattern.value===4?mask:null),particles:particles.snapshot(),filter:filters.snapshot()});
  }
  function validate(values){
    for(const f of fields){
      const v=values[f.id.slice(6)];
      const ok=f.type==="checkbox"?typeof v==="boolean":
        f.type==="color"?typeof v==="string"&&/^#[a-f0-9]{6}$/i.test(v):
        f.tagName==="SELECT"?[...f.options].some(o=>+o.value===v):
        Number.isFinite(v)&&v>=+f.min&&v<=+f.max;
      if(!ok)throw fxError("model.fx.bad_values");
    }
  }
  // Decode all resources before mutating controls. A missing mod or corrupt
  // image must leave the active shot intact, including the current LUT pair.
  async function apply(data){
    const ticket=++serial;
    validate(data.values);
    const [setParticles,setFilter]=await Promise.all([particles.prepare(data.particles),filters.prepare(data.filter)]);
    if(ticket!==serial)return;
    setFilter();setParticles();
    if(data.mask){mask=data.mask;window.onionI18n.bind(note,"model.fx.included_mask");}
    for(const f of fields)write(f,data.values[f.id.slice(6)]);
    advanced.restore();soft.restore();
    comparing=false;sync();refresh();
    window.onionI18n.bind(message,"model.fx.applied");
  }
  function fail(e){showFxError(message,e instanceof SyntaxError?fxError("model.fx.bad_format"):e);}
  function builtin(look){
    const values=collect(fields,6,defaults);
    const {light,particles:id,...settings}=look;
    Object.assign(values,light);
    for(const [k,v] of Object.entries(settings))values["photo-"+k]=v;
    name.value="";menu();
    apply({values,particles:particles.builtin(id)}).catch(fail);
  }
  for(const button of el("looks").children)button.onclick=()=>builtin(looks[button.dataset.look]);
  el("reset").onclick=()=>{
    if(current==="presets"){builtin({});return;}
    serial++;comparing=false;
    for(const f of inputs(el(current)))write(f,defaults(f));
    sync();refresh();
  };
  function save(remove){
    const key=remove?saved.value:name.value.trim();
    if(!key){window.onionI18n.bind(message,"model.fx.need_setup");return;}
    try{
      const next=new Map(library);
      if(remove)next.delete(key);else next.set(key,snapshot());
      if(next.size>24)throw fxError("model.fx.setup_limit");
      localStorage.setItem(storage,JSON.stringify([...next]));
      library=next;menu(remove?"":key);
      if(remove)name.value="";
      window.onionI18n.bind(message,remove?"model.fx.photo_deleted":"model.fx.saved");
    }catch(e){if(e.name==="QuotaExceededError")window.onionI18n.bind(message,"model.fx.setup_space");else fail(e);}
  }
  el("save").onclick=()=>save(false);
  el("delete").onclick=()=>save(true);
  saved.onchange=()=>{
    name.value=saved.value;el("delete").disabled=!saved.value;
    if(!saved.value)return;
    try{apply(parsePhoto(library.get(saved.value))).catch(fail);}catch(e){fail(e);}
  };
  el("copy").onclick=async()=>{
    try{
      if(!await window.runtime.ClipboardSetText(snapshot()))throw fxError("model.fx.copy_error");
      window.onionI18n.bind(message,"model.fx.photo_copied");
    }catch(e){fail(e);}
  };
  el("paste").onclick=async()=>{
    const request=serial;
    try{
      const text=await window.runtime.ClipboardGetText();
      if(request===serial)await apply(parsePhoto(text));
    }catch(e){fail(e);}
  };
  menu();sync();
  return {
    attach(supported){available=!!supported;sync();},
    detach(keep){
      serial++;available=comparing=false;
      if(!keep){
        current="atmosphere";mask=null;window.onionI18n.bind(note,"model.fx.mask_hint");
        for(const f of fx)write(f,defaults(f));
        name.value="";menu();
      }
      sync();
    },
    frame(){return available&&!comparing?photoFrame(collect(fx,12),mask):null;}
  };
}
