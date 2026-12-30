import {uvPath,paintUV,uvSize,uvPNG,containsUV,texturePoint} from "./model-uv.js";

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
  function show(interactive=false){
    if(interactive)dialog.show();
    else dialog.showModal();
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
    function outside(e){
      if(dialog.contains(e.target)||dialog.uvPicker&&e.target.id==="model-image")return;
      dialog.close();
    }
    function escape(e){
      if(e.key!=="Escape"||!dialog.open||document.querySelector("dialog:modal"))return;
      e.preventDefault();e.stopPropagation();dialog.close();
    }
    if(interactive){
      window.addEventListener("pointerdown",outside,true);
      window.addEventListener("keydown",escape,true);
    }
    const bounds=new ResizeObserver(resize);
    bounds.observe(dialog);
    window.addEventListener("resize",resize);
    dialog.addEventListener("close",()=>{
      bounds.disconnect();
      window.removeEventListener("pointerdown",outside,true);
      window.removeEventListener("keydown",escape,true);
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

export function textureDialog(anchor,label,load,uv){
  const {dialog,body,show}=panel(anchor,label+" · 贴图预览","me-image");
  const stage=make("div","me-image-stage"),image=make("img"),status=make("span","","读取中…");
  const tools=make("div","me-image-tools"),size=make("small"),ratio=make("output");
  let url,scale=1,x=0,y=0,dx,dy,fitMode=true;
  let path,frame,timeout;
  const overlay=make("canvas","me-uv-overlay"),notice=make("span","me-uv-notice");
  const settings=make("div","me-uv-settings"),exports=make("div","me-uv-export");
  const link=make("div","me-uv-link"),pin=make("i","me-uv-pin"),coords=make("output");
  const clear=action("清除",()=>locate(null),"清除定位");
  let point,press,face;
  const canLink=!!uv?.locate;
  link.hidden=pin.hidden=true;
  link.append(make("strong","","双向定位"),coords,clear);
  coords.setAttribute("aria-live","polite");
  function positionPin(){
    if(!point)return;
    pin.style.left="calc(50% + "+(x+(point[0]-.5)*image.naturalWidth*scale)+"px)";
    pin.style.top="calc(50% + "+(y+(.5-point[1])*image.naturalHeight*scale)+"px)";
  }
  function locate(next,center=false){
    message("");
    const w=image.naturalWidth,h=image.naturalHeight;
    let triangle;
    if(next&&!containsUV(uv,next,vertices=>triangle=vertices)&&!center){
      message("这里没有当前材质的 UV，请点击线框内部");
      next=null;
    }
    try{
      if(point||next)uv.locate(next,w,h);
    }catch(error){message(error.message);return;}
    point=next;face=triangle;
    if(!overlay.hidden)redraw();
    clear.disabled=pin.hidden=!next;
    coords.value="点击模型或贴图定位";
    if(!point)return;
    const px=Math.min(w-1,Math.floor(point[0]*w)),py=Math.min(h-1,Math.floor((1-point[1])*h));
    coords.value="X "+px+"　Y "+py+" px";
    if(center){
      x=(.5-point[0])*w*scale;y=(point[1]-.5)*h*scale;
      draw();
    }else positionPin();
  }
  function pickModel(hit){
    const next=texturePoint(uv,hit);
    if(!hit)locate(null);
    else if(!next)message("请点击当前材质对应的模型部位");
    else locate(next,true);
  }
  const toggle=action("显示 UV",()=>setUV(overlay.hidden),"显示 UV");
  const exportButton=action("导出 UV",()=>{
    if(overlay.hidden&&!setUV(true))return;
    exports.hidden=!exports.hidden;
    exportButton.setAttribute("aria-expanded",String(!exports.hidden));
  });
  const color=input("color","UV 线条颜色"),opacity=input("range","UV 透明度");
  const percent=make("output"),under=input("checkbox","显示贴图");
  const mode=make("select"),resolution=make("select");
  const save=action("保存 PNG",saveUV);
  function message(text){
    clearTimeout(timeout);
    notice.textContent=text;notice.hidden=!text;
    if(text)timeout=setTimeout(()=>notice.hidden=true,3600);
  }
  const style=()=>({color:color.value,opacity:opacity.valueAsNumber/100});
  function paint(){
    frame=0;
    if(!dialog.open||overlay.hidden)return;
    const w=stage.clientWidth,h=stage.clientHeight;
    if(!w||!h)return;
    const dpr=window.devicePixelRatio||1;
    const pixelsX=Math.round(w*dpr),pixelsY=Math.round(h*dpr);
    if(overlay.width!==pixelsX)overlay.width=pixelsX;
    if(overlay.height!==pixelsY)overlay.height=pixelsY;
    const ctx=overlay.getContext("2d");
    if(!ctx){setUV(false);message("无法创建 UV 预览画布");return;}
    const width=image.naturalWidth*scale,height=image.naturalHeight*scale;
    ctx.setTransform(pixelsX/w,0,0,pixelsY/h,0,0);
    ctx.clearRect(0,0,w,h);
    ctx.translate((w-width)/2+x,(h-height)/2+y);
    paintUV(ctx,path,image,style(),width,height,1);
    // Selection feedback is not part of the exportable wireframe.
    if(face){
      ctx.save();
      ctx.beginPath();ctx.rect(0,0,width,height);ctx.clip();
      ctx.beginPath();
      for(const [u,v] of face)ctx.lineTo(u*width,v*height);
      ctx.closePath();
      ctx.fillStyle="#ff295f55";ctx.fill();
      ctx.strokeStyle="#ff295f";ctx.lineWidth=1.5;ctx.stroke();
      ctx.restore();
    }
  }
  function redraw(){
    percent.value=opacity.value+"%";
    image.style.visibility=overlay.hidden||under.checked?"":"hidden";
    if(!overlay.hidden&&!frame)frame=requestAnimationFrame(paint);
  }
  function setUV(on){
    message("");
    if(on&&!path){
      try{path=uvPath(uv,image.naturalWidth,image.naturalHeight);}
      catch(error){message(error.message);return false;}
    }
    overlay.hidden=settings.hidden=!on;
    toggle.setAttribute("aria-pressed",String(on));
    if(canLink){
      dialog.uvPicker=on?pickModel:null;
      link.hidden=!on;
      dialog.classList.toggle("me-linked",on);
      document.getElementById("model-image")?.classList.toggle("me-uv-picking",on);
      locate(null);
      if(on){
        // Leave the model exposed, covering the inspector instead.
        const panel=document.getElementById("model-panel");
        const right=panel?.getBoundingClientRect().right||innerWidth-8;
        dialog.style.left=Math.max(8,right-dialog.offsetWidth)+"px";
      }
    }
    if(!on){
      exports.hidden=true;
      exportButton.setAttribute("aria-expanded","false");
    }
    redraw();
    return true;
  }
  async function saveUV(){
    save.disabled=true;save.textContent="导出中…";
    try{
      const blob=await uvPNG(path,image,style(),Number(resolution.value),mode.value==="both");
      if(!dialog.open)return;
      const saved=await uv.save(blob);
      if(saved&&dialog.open)message("已导出 UV 图片");
    }catch(error){if(dialog.open)message(error.message||String(error));}
    finally{save.disabled=false;save.textContent="保存 PNG";}
  }
  overlay.hidden=settings.hidden=exports.hidden=notice.hidden=true;
  notice.setAttribute("role","status");
  toggle.setAttribute("aria-pressed","false");
  toggle.title="显示当前材质的 UV0 网格，应用贴图缩放和偏移";
  exportButton.setAttribute("aria-expanded","false");
  color.value="#0878cb";color.title="UV 线条颜色";
  opacity.min=1;opacity.max=100;opacity.value=85;
  under.checked=true;
  color.oninput=opacity.oninput=under.onchange=redraw;
  const base=make("label"),tint=make("label"),alpha=make("label");
  base.append(under,"显示贴图");tint.append("线色",color);alpha.append("透明度",opacity,percent);
  settings.append(base,tint,alpha);
  mode.setAttribute("aria-label","导出内容");
  mode.add(new Option("透明线框","lines"));mode.add(new Option("贴图 + 线框","both"));
  resolution.setAttribute("aria-label","导出分辨率");
  exports.append(mode,resolution,save);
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
    if(!overlay.hidden)redraw();
    positionPin();
  }
  function zoom(next,cx=0,cy=0){
    const prev=scale;
    scale=clamp(next,fit(),16);
    fitMode=scale===fit();
    x=cx+(x-cx)*scale/prev;y=cy+(y-cy)*scale/prev;
    draw();
  }
  const minus=action("−",()=>zoom(scale/1.4),"缩小"),plus=action("+",()=>zoom(scale*1.4),"放大");
  tools.append(size);
  if(uv)tools.append(toggle,exportButton);
  const zoomTools=make("div","me-image-zoom");
  zoomTools.append(minus,ratio,plus,action("1:1",()=>zoom(1),"原始尺寸"),action("适应",()=>zoom(fit()),"适应窗口"));
  tools.append(zoomTools);
  stage.title="滚轮缩放，拖动查看细节";
  stage.onwheel=e=>{
    e.preventDefault();
    if(image.hidden)return;
    const rect=stage.getBoundingClientRect();
    zoom(scale*(e.deltaY<0?1.2:1/1.2),e.clientX-rect.left-rect.width/2,e.clientY-rect.top-rect.height/2);
  };
  drag(stage,e=>{
    if(image.hidden)return false;
    press=dialog.uvPicker?{x:e.clientX,y:e.clientY,id:e.pointerId}:null;
    dx=e.clientX-x;dy=e.clientY-y;
  },e=>{
    if(press&&Math.hypot(e.clientX-press.x,e.clientY-press.y)<=4)return;
    if(stage.hasAttribute("data-pan")&&!stage.hasAttribute("data-dragging"))stage.setAttribute("data-dragging","");
    press=null;x=e.clientX-dx;y=e.clientY-dy;draw();
  });
  stage.onpointerup=e=>{
    if(!press||e.pointerId!==press.id||!dialog.uvPicker)return;
    press=null;
    const r=image.getBoundingClientRect();
    const u=(e.clientX-r.left)/r.width,v=1-(e.clientY-r.top)/r.height;
    if(u<0||v<0||u>1||v>1){
      locate(null);message("这里没有当前材质的 UV，请点击线框内部");return;
    }
    locate([u,v]);
  };
  stage.onpointercancel=stage.onlostpointercapture=()=>{
    press=null;stage.removeAttribute("data-dragging");
  };
  tools.style.visibility="hidden";
  stage.append(image,overlay,pin,status,notice);body.append(stage,tools,link,settings,exports);
  show(canLink);
  const observer=new ResizeObserver(()=>{
    if(dialog.open&&!image.hidden)zoom(fitMode?fit():scale);
  });
  dialog.addEventListener("close",()=>{
    observer.disconnect();
    if(canLink){
      if(point)uv.locate(null);
      dialog.uvPicker=null;
      document.getElementById("model-image")?.classList.remove("me-uv-picking");
    }
    cancelAnimationFrame(frame);clearTimeout(timeout);
    overlay.width=overlay.height=0;path=null;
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
      for(const edge of [0,1024,2048,4096]){
        const dims=uvSize(image.naturalWidth,image.naturalHeight,edge).join(" × ");
        resolution.add(new Option(edge?dims:"原图 · "+dims,String(edge)));
      }
      zoom(fit());observer.observe(stage);
    }catch{status.textContent="无法读取贴图原图。";}
  }
  display();
  return dialog;
}
