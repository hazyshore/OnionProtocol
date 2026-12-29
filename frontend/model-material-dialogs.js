const clamp=(v,min=0,max=1)=>Math.max(min,Math.min(max,v));
const degrees=angle=>(angle%360+360)%360;
const round=v=>Number(v.toFixed(5));

// Keep HDR gain separate from the 0..1 wheel. Changing alpha must never
// quantize the RGB channels or clamp a shader's out-of-range values.
export function splitColor([r,g,b,a]){
  const stops=Math.ceil(Math.log2(Math.max(1,r,g,b)));
  return {channels:[r/2**stops,g/2**stops,b/2**stops,a],stops};
}
export function joinColor([r,g,b,a],stops){
  return [r*2**stops,g*2**stops,b*2**stops,a];
}
export function toHSV(rgb,previousHue=0){
  const [r,g,b]=rgb.map(n=>clamp(n)),v=Math.max(r,g,b),d=v-Math.min(r,g,b);
  if(!d)return [previousHue,0,v];
  const h=v===r?(g-b)/d:v===g?2+(b-r)/d:4+(r-g)/d;
  return [degrees(60*h),d/v,v];
}
export function fromHSV(h,s,v){
  const channel=n=>{
    const k=(n+h/60)%6;
    return v*(1-s*clamp(Math.min(k,4-k)));
  };
  return [channel(5),channel(3),channel(1)];
}
const cssColor=([r,g,b,a])=>"rgb("+[r,g,b].map(n=>n*255).join(" ")+" / "+a+")";
export function paintChip(button,value){
  const tint=cssColor(value);
  if(button.style.getPropertyValue("--tint")===tint)return;
  button.style.setProperty("--tint",tint);
  button.textContent=value.slice(0,3).some(n=>n>1)?"HDR":"";
}
function make(tag,cls="",text=""){
  const el=document.createElement(tag);
  el.className=cls;el.textContent=text;
  return el;
}
function action(text,click,title=text){
  const button=make("button","",text);
  button.type="button";button.title=title;button.setAttribute("aria-label",title);
  button.onclick=click;return button;
}
function input(type,label){
  const field=make("input");
  field.type=type;field.setAttribute("aria-label",label);
  return field;
}
function drag(el,start,move){
  el.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return;
    // Pointer capture suppresses the usual focus change. Commit typed HEX
    // before the first wheel sample so blur cannot overwrite the gesture.
    if(document.activeElement?.matches(".me-popup input"))document.activeElement.blur();
    if(start(e)===false)return;
    el.setPointerCapture(e.pointerId);
    e.preventDefault();
  };
  el.onpointermove=e=>{if(el.hasPointerCapture(e.pointerId))move(e);};
}
function panel(anchor,label,cls){
  const dialog=make("dialog","me-popup "+cls),head=make("header"),body=make("div","me-popup-body");
  dialog.setAttribute("aria-label",label);
  const close=action("×",()=>dialog.close(),"关闭");
  close.autofocus=true;
  head.append(make("strong","",label),close);
  dialog.append(head,body);
  document.body.append(dialog);
  function show(){
    dialog.showModal();
    const rect=anchor.getBoundingClientRect();
    const left=anchor.closest("#me-scroll")?.getBoundingClientRect().left??rect.left;
    let dx,dy;
    function position(x,y){
      dialog.style.left=clamp(x,8,innerWidth-dialog.offsetWidth-8)+"px";
      dialog.style.top=clamp(y,8,innerHeight-dialog.offsetHeight-8)+"px";
    }
    position(left-dialog.offsetWidth-8,rect.top-dialog.offsetHeight/2);
    drag(head,e=>{
      if(close.contains(e.target))return false;
      dx=e.clientX-dialog.offsetLeft;dy=e.clientY-dialog.offsetTop;
    },e=>position(e.clientX-dx,e.clientY-dy));
    const resize=()=>position(dialog.offsetLeft,dialog.offsetTop);
    window.addEventListener("resize",resize);
    dialog.addEventListener("close",()=>{
      window.removeEventListener("resize",resize);
      dialog.remove();
    },{once:true});
    dialog.onclick=e=>{
      if(e.target!==dialog)return;
      const r=dialog.getBoundingClientRect();
      if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
    };
    return dialog;
  }
  return {dialog,body,show};
}

export function colorDialog(anchor,label,initial,hex,apply){
  const {dialog,body,show}=panel(anchor,label+" · 调色板","me-palette");
  let {channels,stops}=splitColor(initial);
  let [h,s,v]=toHSV(channels);
  const tools=make("div","me-color-tools"),code=input("text","HEX");
  code.maxLength=7;code.spellcheck=false;
  const original=action("",()=>{({channels,stops}=splitColor(initial));update();},"恢复打开时的颜色");
  original.className="me-chip";paintChip(original,initial);
  const sample=make("div","me-chip");
  sample.title="当前颜色";
  tools.append(original,sample,code);
  function parse(text){
    if(!/^#?[\da-f]{6}$/i.test(text))return;
    channels=[...text.replace("#","").match(/../g).map(x=>parseInt(x,16)/255),channels[3]];
    update();
  }
  code.onchange=()=>{parse(code.value.trim());code.value=hex(channels);};
  code.onkeydown=e=>{if(e.key==="Enter")code.blur();};
  if(window.EyeDropper){
    const dropper=action("取色",async()=>{
      try{
        const result=await new EyeDropper().open();
        if(dialog.open)parse(result.sRGBHex);
      }catch(e){if(e.name!=="AbortError")dropper.textContent="不可用";}
    },"从屏幕取色");
    tools.append(dropper);
  }
  const wheel=make("div","me-wheel"),ring=make("div","me-ring"),square=make("div","me-sv");
  const huePin=make("i"),svPin=make("i");
  square.append(svPin);wheel.append(ring,huePin,square);
  const rows=make("div","me-levels");
  const fields=[..."RGBA","强度"].map((name,i)=>{
    const line=make("div","me-level"),bar=input("range",name+" 滑块"),box=input("number",name);
    const gain=i===4;
    if(gain)line.title="HDR 强度每增加 1，RGB 数值翻倍，透明度不变";
    bar.min=box.min=gain?-10:0;
    bar.max=box.max=gain?Math.max(10,stops):255;
    bar.step=gain?0.05:1;box.step=gain?"any":1;
    function set(n){
      if(gain)stops=n;
      else channels[i]=n/255;
      update(false,i<3);
    }
    bar.oninput=()=>set(bar.valueAsNumber);
    box.oninput=()=>{if(box.validity.valid&&Number.isFinite(box.valueAsNumber))set(box.valueAsNumber);};
    box.onchange=()=>box.value=gain?round(stops):Math.round(clamp(channels[i])*255);
    line.append(make("span","",name),bar,box);rows.append(line);
    return {bar,box};
  });
  function update(wheelChange=false,recalculate=true){
    if(wheelChange)channels=[...fromHSV(h,s,v),channels[3]];
    else if(recalculate)[h,s,v]=toHSV(channels,h);
    const value=joinColor(channels,stops);
    paintChip(sample,value);
    if(document.activeElement!==code)code.value=hex(channels);
    const rad=h*Math.PI/180;
    huePin.style.left=50+44*Math.cos(rad)+"%";
    huePin.style.top=50-44*Math.sin(rad)+"%";
    square.style.backgroundColor="hsl("+h+" 100% 50%)";
    svPin.style.left=s*100+"%";svPin.style.top=(1-v)*100+"%";
    fields.forEach(({bar,box},i)=>{
      const n=i===4?round(stops):Math.round(clamp(channels[i])*255);
      bar.value=n;
      if(document.activeElement!==box)box.value=n;
      if(i===4)return;
      const color=[...channels];color[3]=1;
      color[i]=0;const start=cssColor(color);color[i]=1;
      bar.style.setProperty("--track","linear-gradient(to right,"+start+","+cssColor(color)+")");
    });
    if(dialog.open)apply(value);
  }
  function hue(e){
    const rect=wheel.getBoundingClientRect();
    const x=e.clientX-rect.left-rect.width/2,y=rect.top+rect.height/2-e.clientY;
    if(e.type==="pointerdown"&&Math.hypot(x,y)<rect.width*.375)return false;
    h=degrees(Math.atan2(y,x)*180/Math.PI);update(true);
  }
  function saturation(e){
    const rect=square.getBoundingClientRect();
    s=clamp((e.clientX-rect.left)/rect.width);v=clamp(1-(e.clientY-rect.top)/rect.height);update(true);
  }
  drag(ring,hue,hue);drag(square,saturation,saturation);
  body.append(tools,wheel,rows);
  update();
  return show();
}

export function textureDialog(anchor,label,load){
  const {dialog,body,show}=panel(anchor,label+" · 贴图预览","me-image");
  const stage=make("div","me-image-stage"),image=make("img"),status=make("span","","读取中…");
  const tools=make("div","me-image-tools"),size=make("small"),ratio=make("output");
  let url,scale=1,x=0,y=0,dx,dy;
  image.draggable=false;image.alt=label;image.hidden=true;
  const fit=()=>Math.min(stage.clientWidth/image.naturalWidth,stage.clientHeight/image.naturalHeight,1);
  function draw(){
    const limitX=Math.max(0,(image.naturalWidth*scale-stage.clientWidth)/2);
    const limitY=Math.max(0,(image.naturalHeight*scale-stage.clientHeight)/2);
    x=clamp(x,-limitX,limitX);y=clamp(y,-limitY,limitY);
    image.style.transform="translate("+x+"px,"+y+"px) scale("+scale+")";
    ratio.value=Number((scale*100).toFixed(1))+"%";
    minus.disabled=scale<=fit();plus.disabled=scale>=16;
    stage.toggleAttribute("data-pan",!!(limitX||limitY));
  }
  function zoom(next,cx=0,cy=0){
    const prev=scale;
    scale=clamp(next,fit(),16);
    x=cx+(x-cx)*scale/prev;y=cy+(y-cy)*scale/prev;
    draw();
  }
  const minus=action("−",()=>zoom(scale/1.4),"缩小"),plus=action("+",()=>zoom(scale*1.4),"放大");
  tools.append(size,minus,ratio,plus,action("1:1",()=>zoom(1),"原始尺寸"),action("适应",()=>zoom(fit()),"适应窗口"));
  stage.title="滚轮缩放，拖动查看细节";
  stage.onwheel=e=>{
    e.preventDefault();
    if(image.hidden)return;
    const rect=stage.getBoundingClientRect();
    zoom(scale*(e.deltaY<0?1.2:1/1.2),e.clientX-rect.left-rect.width/2,e.clientY-rect.top-rect.height/2);
  };
  drag(stage,e=>{
    if(image.hidden)return false;
    dx=e.clientX-x;dy=e.clientY-y;
  },e=>{x=e.clientX-dx;y=e.clientY-dy;draw();});
  tools.style.visibility="hidden";
  stage.append(image,status);body.append(stage,tools);
  show();
  const observer=new ResizeObserver(()=>{
    if(dialog.open&&!image.hidden)zoom(scale);
  });
  dialog.addEventListener("close",()=>{
    observer.disconnect();
    image.removeAttribute("src");
    if(url)URL.revokeObjectURL(url);
  },{once:true});
  async function display(){
    try{
      const file=await load();
      if(!dialog.open)return;
      url=URL.createObjectURL(file);
      image.src=url;
      await image.decode();
      if(!dialog.open)return;
      status.remove();image.hidden=false;tools.style.visibility="";
      size.textContent=image.naturalWidth+" × "+image.naturalHeight;
      zoom(fit());observer.observe(stage);
    }catch{status.textContent="无法读取贴图原图。";}
  }
  display();
  return dialog;
}
