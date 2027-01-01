// Catalog IDs are game-specific. Mods can reuse both IDs and asset names.
const stock=["完全平滑的阴影","深色清晰的阴影","深色平滑的阴影","带边界线的阴影","浅色平滑的阴影","浅色清晰的阴影","无阴影",
  "叠加标准阴影","叠加平滑阴影","叠加渐变阴影","叠加环境阴影","叠加不规则阴影","叠加清晰阴影"];
const percent=value=>Math.round(value*1000)/10;
const keyOf=row=>(row.guid||"game").toLowerCase()+"/"+row.id;
export function gameStyle(settings={},globals={}){
  const maps=globals.ramps||[],values=globals.values||{};
  const selected=maps.find(row=>row.texture===globals.textures?._RampG);
  return {key:selected?keyOf(selected):"game/"+(settings.rampId??1),
    shadow:percent(settings.shadowDepth??values._ambientshadowG?.[3]??.26),
    density:percent(settings.lineDepth??(1-(values._LineColorG?.[3]??0))),
    width:percent(settings.lineWidth??values._linewidthG??.307)};
}
export function styleList(ramps,saved){
  const result=[{name:"深色平滑 · 78/96/63",key:"game/2",shadow:78,density:96,width:63},
    {name:"完全平滑 1 · 78/96/63",key:"uppervolta.moreshadowtypes/850",shadow:78,density:96,width:63}];
  for(const item of saved){
    if(typeof item?.name==="string"&&item.name&&[item.shadow,item.density,item.width].every(x=>Number.isFinite(x)&&x>=0&&x<=100))
      result.push({...item,user:true});
  }
  return result.map(row=>({...row,available:ramps.some(r=>keyOf(r)===row.key)}));
}
// Trailer bit 256. The last word selects the high sample count and 2K shadow map.
export function advancedLightFrame({enabled,compare,ao,reach,shadow,size,lift,rim,width,high}){
  if(!enabled||compare||!(ao||shadow||rim))return null;
  const unit=n=>Number.isFinite(n)?Math.max(0,Math.min(1,n)):0;
  return [ao/100,(reach-6)/105,shadow/100,size/100,lift/55,rim/100,(width-.5)/7.5,Number(high)].map(unit);
}

export function advancedLightingPanel(get,refresh){
  const toggle=get("advanced-enabled"),fields=get("advanced-fields"),quality=get("advanced-quality");
  const compare=get("advanced-compare"),note=get("advanced-hint"),main=get("shadows");
  const groups=["ao","pcss","rim"];
  let supported=false,comparing=false;
  const on=name=>get(name+"-enabled").checked&&(name!=="pcss"||main.checked);
  function sync(){
    toggle.disabled=!supported;
    fields.disabled=compare.disabled=!supported||!toggle.checked;
    compare.setAttribute("aria-pressed",String(comparing));
    compare.textContent=comparing?"返回增强":"对比原效果";
    get("pcss-enabled").disabled=!main.checked;
    for(const name of groups){
      const row=get(name+"-enabled").closest("div");
      for(const slider of row.querySelectorAll("input[type=range]"))slider.disabled=!on(name);
    }
    note.textContent=!supported?"需要支持高级光影的 Unity 预览组件。":
      toggle.checked&&!main.checked?"请先在「阴影」中打开投影，才能使用 PCSS。":
      "仅影响本次预览，不写入角色卡或游戏。";
  }
  function reset(){
    toggle.checked=comparing=false;
    quality.value="0";
    for(const field of fields.querySelectorAll("input")){
      if(field.type==="checkbox")field.checked=field.defaultChecked;
      else field.value=field.defaultValue;
    }
    sync();
  }
  get("advanced-light").addEventListener("input",()=>{comparing=false;sync()});
  main.addEventListener("input",sync);
  compare.onclick=()=>{comparing=!comparing;sync();refresh()};
  get("advanced-reset").onclick=()=>{reset();refresh()};
  const val=id=>get(id).valueAsNumber;
  const gain=name=>on(name)?val(name+"-strength"):0;
  return {
    sync,restore(){comparing=false;sync();},
    attach(status){supported=!!status?.advancedLighting;sync()},
    detach(keep){supported=false;if(!keep)reset();else sync()},
    frame(){
      if(!supported||!toggle.checked||comparing)return null;
      return advancedLightFrame({enabled:true,ao:gain("ao"),reach:val("ao-range"),
        shadow:gain("pcss"),size:val("pcss-size"),lift:val("pcss-lift"),
        rim:gain("rim"),width:val("rim-width"),high:quality.value==="1"});
    }
  };
}

// Match the five normalized values in UnityComposite. Tint is bipolar in
// the panel, neutral at .5 on the wire. No trailer or blur passes when off.
export function softGlowFrame(values){
  if(!values||values.length!==5||!values.every(Number.isFinite)||values[0]<=0)return null;
  return values.map((v,i)=>Math.max(0,Math.min(1,i===4 ? .5+v/200 : v/100)));
}

export function softGlowPanel(get,refresh){
  const toggle=get("soft-enabled"),fields=get("soft-fields"),compare=get("soft-compare");
  const shortcut=get("filter-soft");
  const post=get("post-enabled"),advanced=get("advanced-enabled"),light=get("soft-light");
  const sliders=[...fields.querySelectorAll("input")],buttons=[...get("soft-styles").children];
  const presets=[[46,34,71,9,8],[64,55,57,46,25],[93,88,32,85,46]];
  const read=()=>sliders.map(input=>input.valueAsNumber);
  let comparing=false,supported=false;
  function sync(){
    const on=supported&&post.checked&&toggle.checked;
    toggle.disabled=shortcut.disabled=!supported;
    if(!on)comparing=false;
    fields.disabled=compare.disabled=!on;
    compare.setAttribute("aria-pressed",String(comparing));
    window.onionI18n.bind(compare,comparing?"model.fx.back_soft":"model.fx.compare");
    light.checked=advanced.checked;
    light.disabled=advanced.disabled;
    const values=read();
    buttons.forEach((button,i)=>{
      button.disabled=!supported;
      button.setAttribute("aria-pressed",String(on&&presets[i].every((v,j)=>values[j]===v)));
    });
    const note=get("soft-note");
    const key=!supported?"model.fx.update_soft":!post.checked?"model.fx.post_off":"model.fx.soft_hint";
    if(note.dataset.hint!==key){
      note.dataset.hint=key;
      window.onionI18n.bind(note,key);
    }
  }
  function reset(){
    toggle.checked=comparing=false;
    for(const input of sliders)input.value=input.defaultValue;
    sync();
  }
  buttons.forEach((button,i)=>button.onclick=()=>{
    post.checked=toggle.checked=true;
    comparing=false;
    sliders.forEach((input,j)=>input.value=presets[i][j]);
    sync();refresh();
  });
  shortcut.onclick=()=>{
    get("effects").querySelector('[aria-controls="model-soft"]').click();
    post.checked=toggle.checked=true;
    comparing=false;
    sync();refresh();
    toggle.focus({preventScroll:true});
  };
  get("soft").addEventListener("input",e=>{
    if(e.target===light){
      advanced.checked=light.checked;
      advanced.dispatchEvent(new Event("input",{bubbles:true}));
      e.stopPropagation();
      return;
    }
    if(toggle.checked)post.checked=true;
    comparing=false;sync();
  });
  compare.onclick=()=>{comparing=!comparing;sync();refresh();};
  get("soft-reset").onclick=()=>{reset();refresh();};
  return {
    restore(){comparing=false;sync();},
    attach(enabled){supported=enabled;sync();},
    detach(keep){supported=false;if(!keep)reset();else sync();},
    frame(){
      sync();
      return !fields.disabled&&!comparing?softGlowFrame(read()):null;
    }
  };
}

export function lightingPanel(get,refresh){
  const ramp=get("ramp"),preset=get("toon-preset"),note=get("toon-note"),name=get("toon-name"),remove=get("toon-delete");
  const fields={shadow:get("shadow-depth"),density:get("line-depth"),width:get("line")};
  const hint="仅影响预览，不改写游戏设置或角色卡。";
  let storage,defaults,ramps=[],saved=[],styles=[];
  function read(){
    return {key:ramp.value,shadow:+fields.shadow.value,density:+fields.density.value,width:+fields.width.value};
  }
  function apply(style){
    ramp.value=style.key;
    for(const [k,input] of Object.entries(fields))input.value=style[k];
    sync();
  }
  function sync(){
    const state=read(),matches=s=>Object.keys(state).every(k=>state[k]===s[k]);
    const index=styles.findIndex(s=>s.user&&matches(s));
    preset.value=matches(defaults)?"game":index>=0?String(index):String(styles.findIndex(matches));
    remove.disabled=!styles[preset.value]?.user;
    note.textContent=hint;
    ramp.title=ramp.selectedOptions[0]?.title||ramp.selectedOptions[0]?.text||"";
  }
  function menu(){
    styles=styleList(ramps,saved);
    const custom=new Option("自定义","-1");custom.disabled=true;
    preset.replaceChildren(new Option("游戏设置","game"),custom);
    styles.forEach((s,i)=>{
      const option=new Option(s.name+(s.available?"":"（未安装）"),String(i));
      option.disabled=!s.available;
      preset.add(option);
    });
  }
  function reset(){
    apply(defaults);
    preset.value="game";remove.disabled=true;
  }
  function load(info,globals,keep){
    const nextStorage="onion.lighting.v1."+info.game;
    const last=storage===nextStorage&&(keep||preset.value!=="game")?read():null;
    storage=nextStorage;
    try{saved=JSON.parse(localStorage.getItem(storage));}catch{saved=[];}
    if(!Array.isArray(saved))saved=[];
    ramps=globals?.ramps||[];
    defaults=gameStyle(info.graphics||{},globals);
    ramp.replaceChildren();
    for(const row of ramps){
      const option=new Option(row.guid?row.name:stock[row.id]||row.name,keyOf(row));
      option.title=row.name+" · "+(row.guid||info.game.toUpperCase())+" · "+row.id;
      ramp.add(option);
    }
    ramp.disabled=!ramps.length;
    if(!ramps.length)ramp.add(new Option("游戏设置",defaults.key));
    menu();
    if(last&&ramps.some(r=>keyOf(r)===last.key))apply(last);
    else{
      reset();
      if(last)note.textContent="上次选择的阴影不可用，已恢复游戏设置。";
    }
    if(!keep)name.value="";
    if(info.graphics?.rampId!=null&&!defaults.key.endsWith("/"+info.graphics.rampId))
      note.textContent="游戏指定的阴影不可用，已改用本机可用的阴影。";
  }
  function store(list){
    try{localStorage.setItem(storage,JSON.stringify(list));}
    catch{note.textContent="无法保存，请检查本地存储。";return false;}
    saved=list;menu();sync();return true;
  }
  preset.oninput=()=>{
    const item=styles[preset.value];
    if(preset.value==="game")reset();
    else if(item?.available){
      const chosen=preset.value;
      apply(item);
      preset.value=chosen;remove.disabled=!item.user;
    }
  };
  for(const field of [ramp,...Object.values(fields)])field.addEventListener("input",sync);
  get("toon-reset").onclick=()=>{reset();refresh();};
  get("toon-save").onclick=()=>{
    const title=name.value.trim();
    if(!title){note.textContent="请输入预设名称。";name.focus();return;}
    if(styles.some(s=>s.name===title)){note.textContent="已有同名预设，请换个名称。";return;}
    if(store([...saved,{name:title,...read()}])){
      name.value="";preset.value=String(styles.length-1);remove.disabled=false;
      note.textContent="已保存到本机。";
    }
  };
  remove.onclick=()=>{
    const item=styles[preset.value];
    if(item?.user&&store(saved.filter(s=>s?.name!==item.name)))note.textContent="已删除预设，当前画面保持不变。";
  };
  return {load,reset,get original(){return defaults;},
    frame:original=>original?{ramp:ramps.findIndex(r=>keyOf(r)===defaults.key),
      lineWidth:defaults.width/100,lineDepth:defaults.density/100}:
      {ramp:ramp.disabled?-1:ramp.selectedIndex,lineWidth:+fields.width.value/100,lineDepth:+fields.density.value/100}};
}
