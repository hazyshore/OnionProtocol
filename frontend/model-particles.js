import {fxOption,literalOption,fxError,showFxError} from "./model-fx-i18n.js";
// Integrated travel is independent of clip loops. Changing a velocity
// never multiplies it by the whole elapsed time.
export function particleClock(){
  let fall=0,drift=0,seconds=0,spin=0;
  return {
    advance(settings,dt){
      if(!settings||settings.frozen||!Number.isFinite(dt)||dt<=0)return;
      const delta=Math.min(dt,.1);
      seconds+=delta;
      fall+=delta*settings.speed*1.18;
      drift+=delta*settings.wind*1.22;
      spin+=delta*settings.spin*Math.PI/180;
    },
    frame(p,focus){
      if(!p||!Number.isFinite(focus))return null;
      return [p.density,p.size,p.foreground,p.opacity,fall,drift,seconds,Math.max(.45,Math.min(20,focus)),
        ...p.tint,p.glow,spin,p.flutter,p.flicker,p.angle,p.variance,p.blur];
    }
  };
}

const side=256;
const linear=Float32Array.from({length:256},(_,c)=>c<11?c/3294.6:((c/255+.055)/1.055)**2.4);
// Undo the matte in the input colour space, then premultiply linear RGB
// for correct filtering at transparent edges. Rows are top-down on both
// the source canvas and the D3D render texture's procedural quad.
export function particlePixels(source,mask="alpha"){
  const result=new Uint8ClampedArray(source.length);
  let visible=false;
  for(let i=0;i<source.length;i+=4){
    const r=source[i],g=source[i+1],b=source[i+2];
    const base=mask==="white"?Math.min(r,g,b):0;
    const coverage=mask==="black"?Math.max(r,g,b):255-base;
    const a=coverage*source[i+3]/255;
    if(a<1)continue;
    visible=true;
    for(let j=0;j<3;j++)result[i+j]=linear[Math.round((source[i+j]-base)*255/coverage)]*a;
    result[i+3]=a;
  }
  if(!visible)throw fxError("model.fx.transparent");
  return new Uint8Array(result.buffer);
}

function canvas(){
  const c=document.createElement("canvas");
  c.width=c.height=side;
  return c;
}
function imageData(c){return c.getContext("2d").getImageData(0,0,side,side).data;}
async function decodeSprite(file){
  if(file.size>12*1024*1024)throw fxError("model.fx.sprite_file_size");
  const bytes=new Uint8Array(await file.slice(0,12).arrayBuffer());
  const head=String.fromCharCode(...bytes);
  if(!head.startsWith("\x89PNG\r\n\x1a\n")&&!head.startsWith("\xff\xd8\xff")&&
    !(head.startsWith("RIFF")&&head.endsWith("WEBP")))throw fxError("model.fx.sprite_types");
  const bitmap=await createImageBitmap(file);
  try{
    if(bitmap.width*bitmap.height>32*1024*1024)throw fxError("model.fx.sprite_resolution");
    const result=canvas(),ctx=result.getContext("2d");
    const k=(side-4)/Math.max(bitmap.width,bitmap.height);
    const w=bitmap.width*k,h=bitmap.height*k;
    ctx.imageSmoothingQuality="high";
    ctx.drawImage(bitmap,(side-w)/2,(side-h)/2,w,h);
    return result;
  }finally{bitmap.close();}
}

// Draw each built-in once and use the exact same upload path as a user image.
function artwork(kind){
  const c=canvas(),ctx=c.getContext("2d");
  ctx.translate(128,128);
  function shape(path,colors){
    const ramp=ctx.createLinearGradient(-46,-86,46,98);
    colors.forEach((color,i)=>ramp.addColorStop(i/(colors.length-1),color));
    ctx.fillStyle=ramp;ctx.fill(new Path2D(path));
  }
  function light(stops){
    const ramp=ctx.createRadialGradient(0,0,0,0,0,123);
    for(const [at,color] of stops)ramp.addColorStop(at,color);
    ctx.fillStyle=ramp;ctx.fillRect(-128,-128,256,256);
  }
  if(kind==="petal"){
    shape("M0 -61 C-22 -147 -92 -90 -83 -20 Q-75 56 11 111 Q93 39 79 -44 C68 -124 16 -126 0 -61",["#fff5f8","#ffbad6","#e56095"]);
    shape("M-62 -62 Q-55 16 10 100 Q-32 22 -62 -62",["#fff8","#fff0"]);
  }else if(kind==="leaf"){
    shape("M-6 102 Q-38 61 -105 44 L-68 21 L-108 -40 L-45 -28 L-51 -81 L-18 -58 L12 -117 L37 -50 L76 -75 L61 -19 L116 -38 L80 20 L99 44 Q48 40 9 72 L5 112Z",["#ffdb74","#fa7138","#a51817"]);
    ctx.strokeStyle="#fff5adbc";ctx.lineWidth=4;
    ctx.stroke(new Path2D("M0 107 L10 -95 M4 34 L-88 -28 M3 43 L91 -17 M5 5 L-39 -60 M5 12 L61 -54"));
  }else if(kind==="firefly"){
    light([[0,"#fff"],[.12,"#fffed6"],[.23,"#ffef7cc7"],[.50,"#ffbe3844"],[1,"#ffbd2500"]]);
  }else if(kind==="star"){
    light([[0,"#fff"],[.25,"#e6eeffc9"],[1,"#dbeaff00"]]);
    shape("M0 -124 Q6 -7 94 0 Q5 5 0 124 Q-5 5 -94 0 Q-6 -7 0 -124",["#ecfaff","#ffffff","#a9d3ff"]);
  }else if(kind==="heart"){
    shape("M0 103 C-196 -25 -79 -147 0 -63 C78 -147 195 -25 0 103",["#ffcbd9","#ff648a","#dc276a"]);
    shape("M-82 -27 Q-74 -84 -33 -69 Q-58 -62 -82 -27",["#fff","#fff3"]);
  }else if(kind==="bokeh"){
    light([[0,"#fff7dc66"],[.78,"#fff6e583"],[.87,"#fff4dcaa"],[1,"#ffebdc00"]]);
  }
  return c;
}

const defaults={density:47,size:55,speed:38,wind:17,front:68,opacity:95,direction:1,color:"#ffffff",
  glow:0,flicker:34,flutter:50,spin:55,angle:100,variance:100,blur:100};
const styles=[
  ["light","model.fx.light_snow",{density:19,size:32,speed:23,wind:4,front:45,opacity:86}],
  ["snow","model.fx.snow",{}],
  ["storm","model.fx.storm",{density:92,size:74,speed:66,wind:-42,front:85,opacity:100}],
  ["petal","model.fx.petal",{density:24,size:58,speed:21,wind:19,flutter:85,spin:85,blur:27,flicker:9}],
  ["leaf","model.fx.leaf",{density:14,size:64,speed:29,wind:-25,spin:-95,flutter:89,blur:30,flicker:8}],
  ["firefly","model.fx.firefly",{density:28,size:50,direction:-1,speed:6,wind:2,spin:0,glow:82,flicker:98,flutter:76,blur:20}],
  ["star","model.fx.sparkle",{density:20,size:54,direction:0,wind:0,spin:10,angle:9,glow:68,flicker:98,flutter:10,blur:14}],
  ["heart","model.fx.heart",{density:15,size:57,direction:-1,speed:13,wind:5,spin:0,angle:0,flutter:46,blur:22,flicker:9}],
  ["bokeh","model.fx.bokeh",{density:17,size:91,direction:-1,speed:4,wind:0,glow:27,flicker:68,flutter:29,spin:0,opacity:65}]
];
const customDefaults={...defaults,density:19,size:65,angle:0,spin:0,blur:14,flicker:0,opacity:100};

export function particlePanel(get,refresh){
  const el=id=>get("particles-"+id);
  const toggle=el("enabled"),fields=el("fields"),freeze=el("freeze"),note=el("note");
  const custom=el("custom"),mask=el("mask"),file=el("file"),saved=el("saved"),name=el("name");
  const keys=Object.keys(defaults),buttons=new Map(),sprites=new Map();
  const storage="onion.particles.v1";
  let supported=false,kind="snow",imported=null,sprite=null,serial=0,presets=new Map();
  try{presets=new Map(JSON.parse(localStorage.getItem(storage)||"[]"));}catch{}
  const read=()=>Object.fromEntries(keys.map(k=>[k,k==="color"?el(k).value:+el(k).value]));
  const set=values=>{for(const k of keys)el(k).value=values[k];};
  function preview(button,source){
    const icon=button.querySelector("canvas"),ctx=icon.getContext("2d");
    ctx.clearRect(0,0,64,64);
    if(source)ctx.drawImage(source,0,0,64,64);
  }
  window.addEventListener("onion:locale",()=>{
    if(!imported)custom.title=window.onionI18n.t("model.fx.use_texture");
  });
  function menu(selected=""){
    saved.replaceChildren(fxOption("","model.fx.choose_preset"));
    for(const id of presets.keys())saved.add(literalOption(id));
    saved.value=selected;el("delete").disabled=!selected;
  }
  function sync(){
    const on=supported&&toggle.checked;
    toggle.disabled=el("import").disabled=!supported;
    fields.disabled=freeze.disabled=el("save").disabled=!on;
    saved.disabled=!supported;
    el("speed").disabled=el("direction").value==="0";
    window.onionI18n.bind(freeze,freeze.getAttribute("aria-pressed")==="true"?"model.fx.resume":"model.fx.freeze");
    custom.disabled=!supported||!imported;
    custom.setAttribute("aria-pressed",String(on&&kind==="custom"));
    el("mask-row").hidden=kind!=="custom";
    for(const [id,button] of buttons){
      button.disabled=!supported;
      button.setAttribute("aria-pressed",String(on&&kind===id));
    }
  }
  function hint(){
    window.onionI18n.bind(note,!supported?"model.fx.update_particles":
      kind==="custom"?"model.fx.sprite_hint":
      "model.fx.sprite_formats");
  }
  function install(id,values,texture,mode="alpha",redraw=true){
    const pixels=id==="custom"?particlePixels(imageData(texture.canvas),mode):sprites.get(id)||null;
    kind=id;sprite=pixels;
    if(id==="custom"){
      imported=texture;mask.value=mode;
      custom.dataset.onionLiteral="";
      custom.querySelector("span").textContent=texture.name;
      custom.removeAttribute("data-i18n-title");
      custom.title=texture.name;
      preview(custom,texture.canvas);
    }
    toggle.checked=true;
    set(values);hint();sync();if(redraw)refresh();
  }
  function choose(id,values){
    serial++;
    saved.value=name.value="";el("delete").disabled=true;
    install(id,values,id==="custom"?imported:null,id==="custom"?mask.value:"alpha");
  }
  for(const [i,[id,label,settings]] of styles.entries()){
    const button=document.createElement("button");
    button.type="button";
    if(i>=3){
      const art=artwork(id),icon=document.createElement("canvas");
      icon.width=icon.height=64;button.append(icon);
      preview(button,art);sprites.set(id,particlePixels(imageData(art)));
    }
    const caption=document.createElement("span");
    window.onionI18n.bind(caption,label);
    button.append(caption);
    button.onclick=()=>choose(id,{...defaults,...settings});
    el("styles").append(button);buttons.set(id,button);
  }
  function reset(){
    serial++;
    toggle.checked=false;
    kind="snow";sprite=null;
    freeze.setAttribute("aria-pressed","false");
    set(defaults);name.value="";menu();hint();sync();
  }
  get("photo-atmosphere").addEventListener("input",e=>{
    if(e.target===name||e.target===file||e.target===saved||e.target===mask){
      e.stopPropagation();return;
    }
    sync();
  });
  el("reset").onclick=()=>{reset();refresh();};
  freeze.onclick=()=>{
    freeze.setAttribute("aria-pressed",String(freeze.getAttribute("aria-pressed")!=="true"));
    sync();refresh();
  };
  custom.onclick=()=>choose("custom",customDefaults);
  el("import").onclick=()=>file.click();
  file.onchange=async()=>{
    const input=file.files[0];file.value="";
    if(!input)return;
    const ticket=++serial;
    try{
      const c=await decodeSprite(input);
      if(ticket!==serial)return;
      const values=kind==="custom"?read():customDefaults;
      install("custom",values,{canvas:c,name:input.name.slice(0,128)});
      name.value=saved.value="";el("delete").disabled=true;
    }catch(e){if(ticket===serial)showFxError(note,e.message?e:fxError("model.fx.sprite_read"));}
  };
  mask.onchange=()=>{
    try{install("custom",read(),imported,mask.value);}
    catch(e){mask.value="alpha";install("custom",read(),imported);showFxError(note,e);}
  };
  function store(remove){
    const key=remove?saved.value:name.value.trim();
    if(!key){window.onionI18n.bind(note,"model.fx.need_preset");name.focus();return;}
    const list=new Map(presets);
    if(remove)list.delete(key);
    else list.set(key,snapshot());
    if(list.size>24){window.onionI18n.bind(note,"model.fx.particle_limit");return;}
    try{localStorage.setItem(storage,JSON.stringify([...list]));}
    catch{window.onionI18n.bind(note,"model.fx.preset_space");return;}
    presets=list;menu(remove?"":key);
    if(remove)name.value="";
    window.onionI18n.bind(note,remove?"model.fx.preset_removed":"model.fx.saved");
  }
  el("save").onclick=()=>store(false);
  el("delete").onclick=()=>store(true);
  function snapshot(){
    if(!toggle.checked)return null;
    return {kind,values:read(),texture:kind==="custom"?
      {name:imported.name,mask:mask.value,png:imported.canvas.toDataURL("image/png")}:null};
  }
  async function prepare(p){
    if(!p)return reset;
    if(!supported||!buttons.has(p.kind)&&p.kind!=="custom")throw fxError("model.fx.particle_unavailable");
    const values={...defaults,...p.values};
    for(const key of keys){
      const v=values[key],input=el(key);
      if(key==="color"?typeof v!=="string"||!/^#[a-f0-9]{6}$/i.test(v):
        !Number.isFinite(v)||(key==="direction"?![-1,0,1].includes(v):v<+input.min||v>+input.max))
        throw fxError("model.fx.particle_values");
    }
    let texture=null;
    if(p.kind==="custom"){
      const {name,png,mask}=p.texture;
      if(typeof name!=="string"||name.length>128||typeof png!=="string"||png.length>420000||
        !png.startsWith("data:image/png;base64,")||!["alpha","black","white"].includes(mask))throw fxError("model.fx.particle_texture");
      const raw=Uint8Array.from(atob(png.slice(22)),ch=>ch.charCodeAt(0));
      const header=new DataView(raw.buffer);
      if(header.getUint32(0)!==0x89504e47||header.getUint32(16)!==side||header.getUint32(20)!==side)throw fxError("model.fx.particle_dimensions");
      const bitmap=await createImageBitmap(new Blob([raw],{type:"image/png"}));
      const c=canvas();c.getContext("2d").drawImage(bitmap,0,0);bitmap.close();
      particlePixels(imageData(c),mask);
      texture={name,canvas:c};
    }
    return ()=>{
      serial++;
      freeze.setAttribute("aria-pressed","false");
      install(p.kind,values,texture,p.texture?.mask,false);
    };
  }
  saved.onchange=async()=>{
    const ticket=++serial;
    name.value=saved.value;el("delete").disabled=!saved.value;
    if(!saved.value)return;
    try{
      const apply=await prepare(presets.get(saved.value));
      if(ticket===serial){apply();refresh();}
    }catch{if(ticket===serial)window.onionI18n.bind(note,"model.fx.bad_preset");}
  };
  menu();sync();
  return {
    snapshot,prepare,
    builtin(id){
      const style=styles.find(s=>s[0]===id);
      return style?{kind:id,values:{...defaults,...style[2]}}:null;
    },
    attach(value){supported=!!value;sync();hint();},
    detach(keep){
      serial++;supported=false;
      if(!keep){
        imported=null;preview(custom,null);
        delete custom.dataset.onionLiteral;
        window.onionI18n.bind(custom.querySelector("span"),"model.fx.custom_sprite");
        custom.dataset.i18nTitle="model.fx.use_texture";
        custom.title=window.onionI18n.t("model.fx.use_texture");
        reset();
      }else sync();
    },
    settings(){
      if(!supported||!toggle.checked)return null;
      const v=read();
      if(!v.density||!v.opacity)return null;
      return {sprite,density:v.density/100,size:v.size/100,foreground:v.front/100,opacity:v.opacity/100,
        speed:v.speed*v.direction/100,wind:v.wind/100,frozen:freeze.getAttribute("aria-pressed")==="true",
        tint:[1,3,5].map(i=>parseInt(v.color.slice(i,i+2),16)/255),glow:v.glow/100,
        spin:v.spin,flutter:v.flutter/100,flicker:v.flicker/100,angle:v.angle/100,variance:v.variance/100,blur:v.blur/100};
    }
  };
}
