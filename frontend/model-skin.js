// Body and face use separate channels, in wire order:
// micro-normal strength, smoothness, reflection, scatter, rim, MatCap.
export const skinStyles={
  natural:[[36,54,23,46,26,16],[16,42,10,38,16,5]],
  matte:  [[46,24, 7,27,12, 3],[22,20, 4,23, 9,1]],
  dewy:   [[38,72,49,55,37,44],[19,56,24,44,24,14]],
  glossy: [[45,89,75,55,42,80],[22,50,20,45,32,0]]
};
export function skinState(){
  let values,style,enabled,compare,scales;
  function preset(key){
    compare=false;
    enabled=!!skinStyles[key];
    if(enabled){
      style=key;
      values=skinStyles[key].map(row=>row.slice());
      scales=[100,100];
    }
  }
  function reset(){preset("natural");enabled=false;}
  reset();
  return {
    get enabled(){return enabled},
    get comparing(){return compare},
    get style(){return enabled?style:"original"},
    reset,preset,
    enable(on){enabled=on;compare=false},
    toggle(){if(enabled)compare=!compare},
    read(area,index){return values[area][index]},
    scale(area){return scales[area]},
    resize(area,n){
      if(!Number.isFinite(n))return;
      scales[area]=Math.min(250,Math.max(50,n));
      compare=false;
      style="custom";
    },
    scaleFrame(){
      if(!enabled||compare||scales.every(n=>n===100))return null;
      return scales.map(n=>n/100);
    },
    change(area,index,n){
      if(!Number.isFinite(n))return;
      values[area][index]=Math.min(100,Math.max(0,n));
      compare=false;
      style="custom";
    },
    frame(imported=false){
      if(!enabled||compare)return null;
      return [...values[0],...values[1]].map(n=>n/100).concat(Number(imported));
    }
  };
}

export function skinPanel(get,refresh){
  const ui=id=>get("skin-"+id);
  const state=skinState(),areas=[...get("skin").querySelectorAll(".model-skin-target button")];
  const sliders=["detail","smooth","reflect","scatter","rim","cap"].map(ui);
  const scale=ui("scale");
  const enabled=ui("enabled"),style=ui("style"),controls=ui("controls"),compare=ui("compare");
  const use=ui("use"),file=ui("file"),message=ui("message"),info=ui("info");
  let area=0,url="",epoch=0,source=null,loaded=false,uploading=false;
  function sync(){
    enabled.disabled=style.disabled=!url;
    enabled.checked=state.enabled;
    style.value=state.style;
    controls.disabled=compare.disabled=!url||!state.enabled;
    compare.setAttribute("aria-pressed",String(state.comparing));
    compare.textContent=state.comparing?"返回增强":"对比原效果";
    for(const [i,b] of areas.entries())b.setAttribute("aria-pressed",String(area===i));
    sliders.forEach((slider,i)=>slider.value=state.read(area,i));
    scale.value=state.scale(area);
    scale.disabled=state.read(area,0)===0;
    use.disabled=!source||uploading;
    ui("import").disabled=uploading;
    if(!message.hasAttribute("data-error")){
      message.textContent=uploading?"正在读取贴图…":source?"NurutekaSkin · 仅用于身体":"已内置皮肤纹理，可另选 NurutekaSkin。";
    }
  }
  function update(){sync();refresh()}
  async function upload(blob){
    if(!url||!blob||uploading)return;
    const token=++epoch;
    uploading=true;
    message.removeAttribute("data-error");
    sync();
    try{
      if(blob.size>12*1024*1024)throw Error("贴图包不能超过 12 MB。");
      const res=await fetch(url+"&skin",{method:"POST",body:blob,cache:"no-store"});
      if(!res.ok)throw Error((await res.text()).trim()||"无法导入贴图包。");
      if(token!==epoch)return;
      source=blob;loaded=true;use.checked=true;
    }catch(e){
      if(token!==epoch)return;
      if(!loaded)use.checked=false;
      message.setAttribute("data-error","");
      message.textContent=String(e.message||e).slice(0,120);
    }finally{
      if(token===epoch){uploading=false;update()}
    }
  }
  function reset(){
    epoch++;uploading=false;area=0;source=null;loaded=use.checked=false;
    message.removeAttribute("data-error");state.reset();sync();
  }
  function ensureMaps(){
    if(source&&use.checked&&state.enabled&&!loaded)void upload(source);
    sync();
  }
  enabled.oninput=()=>{state.enable(enabled.checked);ensureMaps()};
  style.oninput=()=>{state.preset(style.value);ensureMaps()};
  sliders.forEach((slider,i)=>slider.oninput=()=>{state.change(area,i,slider.valueAsNumber);sync()});
  scale.oninput=()=>{state.resize(area,scale.valueAsNumber);sync()};
  areas.forEach((button,i)=>button.onclick=()=>{area=i;update()});
  compare.onclick=()=>{state.toggle();update()};
  ui("reset").onclick=()=>{reset();refresh()};
  ui("import").onclick=()=>file.click();
  file.onchange=()=>{
    const blob=file.files[0];file.value="";
    void upload(blob);
  };
  use.oninput=()=>{if(state.comparing)state.toggle();ensureMaps()};
  sync();
  return {
    frame:()=>url?state.frame(loaded&&use.checked):null,
    scaleFrame:()=>url&&!scale.parentElement.hidden?state.scaleFrame():null,
    detach(keep){
      epoch++;url="";loaded=false;uploading=false;
      if(!keep)reset();
      info.textContent="等待预览播放器就绪…";
      sync();
    },
    attach(status,endpoint){
      epoch++;uploading=loaded=false;
      url=status?.skinFinish?endpoint:"";
      scale.parentElement.hidden=!status?.skinScale;
      info.textContent=url?"":"当前播放器不支持皮肤增强，请更新预览组件。";
      sync();
      if(url)ensureMaps();
      refresh();
    }
  };
}
