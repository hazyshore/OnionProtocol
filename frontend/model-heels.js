import {highHeel} from "./model-shoe-fit.js";

// Stiletto uses local X rotations in degrees and a vertical offset in metres.
// Keep the imported values at full precision until the user edits that field.
const fields=[
  ["leg","抬跟角度",-90,90,"°"],
  ["ankle","脚踝旋转",-90,90,"°"],
  ["toes","脚尖旋转",-90,90,"°"],
  ["height","整体抬高",-10,50,"cm"]
];
const factor=key=>key==="height"?100:1;
export function shoeKey(game,part){
  if(part?.role!=="clothes"||![7,8].includes(part.partIndex)||!part.asset)return null;
  return "onion.preview.shoe.v1:"+JSON.stringify([game,part.partIndex,part.guid||"",part.slot,part.asset]);
}
export function shoeValues(input){
  const result={};
  for(const [key,,min,max] of fields){
    const v=input?.[key];
    if(!Number.isFinite(v)||v<min/factor(key)||v>max/factor(key))return null;
    result[key]=v;
  }
  return result;
}

export function initialShoePose(profile,saved,fit){
  const base=shoeValues(profile),local=shoeValues(saved);
  const original=base??{leg:0,ankle:0,toes:0,height:0};
  const target=base??shoeValues(fit)??original;
  return {base:original,target,values:local??{...target},mode:local?"manual":"auto",remembered:!!local};
}

export function heelPanel(get,apply,focus){
  const panel=get("heels"),remember=get("heel-remember"),reset=get("heel-reset");
  const closeup=get("heel-view"),preset=get("heel-preset"),note=get("heel-note");
  const auto=get("heel-auto");
  let key,slot,base,values,profile,mode,target,frame=0,visible=true,failed=false;
  const rows=fields.map(([id,title,min,max,unit])=>{
    const row=document.createElement("div"),label=document.createElement("label");
    const range=document.createElement("input"),number=document.createElement("input"),suffix=document.createElement("small");
    range.type="range";number.type="number";range.id="model-heel-"+id;
    number.id=range.id+"-number";label.htmlFor=range.id;label.textContent=title;suffix.textContent=unit;
    for(const input of [range,number]){
      Object.assign(input,{min,max,step:.1});
      input.setAttribute("aria-label",title+"（"+unit+"）");
      input.oninput=()=>{
        const n=input.valueAsNumber;
        if(!Number.isFinite(n)||n<min||n>max)return;
        mode="manual";
        values[id]=Math.round(n*10)/(10*factor(id));
        sync(input);
        if(!frame)frame=requestAnimationFrame(()=>{frame=0;send();});
      };
      input.onchange=()=>{sync();if(remember.checked)store();};
    }
    row.append(label,range,number,suffix);
    get("heel-fields").append(row);
    return {id,range,number,unit};
  });
  function changed(){return rows.some(({id})=>values[id]!==base[id]);}
  function sync(editing){
    for(const {id,range,number,unit} of rows){
      const display=String(Math.round(values[id]*factor(id)*10)/10);
      if(range!==editing)range.value=display;
      if(number!==editing)number.value=display;
      range.setAttribute("aria-valuetext",display+unit);
      range.disabled=number.disabled=!visible;
    }
    auto.disabled=preset.disabled=!visible;
    auto.setAttribute("aria-pressed",String(mode==="auto"));
    preset.setAttribute("aria-pressed",String(mode==="preset"));
    reset.disabled=!changed()&&!remember.checked;
    const source=remember.checked?"已记住":mode==="preset"?"高跟预设":!changed()?(profile?"Stiletto":"原姿"):
      mode==="auto"?"自动适配":"手动微调";
    get("heel-source").textContent=(slot===7?"室内鞋":"室外鞋")+" · "+source;
    reset.textContent=profile?"恢复默认":"恢复原姿";
    note.textContent=failed?"无法保存到本机，本次调整仍然有效。":
      !visible?"鞋子已隐藏，穿上后恢复调整。":
      mode!=="auto"?"可继续微调，点「自动适配」返回推荐值。":
      profile?"已沿用 Stiletto 鞋型配置，可直接微调。":
      changed()?"已按鞋底形状调整双脚，可直接微调。":"未找到更合适的角度，保留原姿。";
  }
  function send(){apply(changed()?{...values,slot}:null);}
  function store(){
    if(!key)return;
    try{
      if(remember.checked)localStorage.setItem(key,JSON.stringify(values));
      else localStorage.removeItem(key);
      failed=false;
    }catch{remember.checked=false;failed=true;}
    sync();
  }
  function setFocus(on){
    if(on===(closeup.getAttribute("aria-pressed")==="true"))return;
    closeup.setAttribute("aria-pressed",String(on));
    closeup.textContent=on?"返回原视角":"侧看脚部";
    focus(on);
  }
  closeup.onclick=()=>setFocus(closeup.getAttribute("aria-pressed")!=="true");
  panel.ontoggle=()=>{if(!panel.open)setFocus(false);};
  panel.ontransitionend=e=>{
    if(e.target===panel&&e.propertyName==="height"&&panel.open)
      panel.scrollIntoView({block:"nearest"});
  };
  remember.onchange=store;
  function choose(next,pose){
    mode=next;values={...pose};
    sync();send();
    if(remember.checked)store();
  }
  auto.onclick=()=>choose("auto",target);
  preset.onclick=()=>choose("preset",highHeel);
  reset.onclick=()=>{
    remember.checked=false;store();choose("manual",base);
  };
  return {
    leave(){setFocus(false);},
    clear(){
      cancelAnimationFrame(frame);frame=0;
      panel.hidden=true;setFocus(false);key=null;
    },
    load(viewer,status){
      slot=status?.shoeSlot;
      const {info,meshes}=viewer.renderInputs;
      const part=meshes.find(m=>m.userData.previewPart?.role==="clothes"&&m.userData.previewPart.partIndex===slot)?.userData.previewPart;
      if(![7,8].includes(slot)||!part)return;
      key=shoeKey(info.game,part);
      let saved;
      try{if(key)saved=JSON.parse(localStorage.getItem(key));}catch{}
      const initial=initialShoePose(info.heel,saved,viewer.renderInputs.autoHeel);
      ({base,values,mode,target}=initial);
      profile=!!info.heel;failed=false;
      remember.disabled=!key;remember.checked=initial.remembered;
      get("heel-source").title=info.heel?.name||part.asset||"";
      visible=viewer.parts.state("shoes")!=="false";
      panel.hidden=false;sync();
      if(changed())send();
    },
    visibility(show){
      if(!panel.hidden&&visible!==show){visible=show;sync();}
    }
  };
}
