import {outfitCover} from "./model-assembly-media.js";
import {partGroup} from "./model-environment.js";
import {coverFrame} from "./model-unity-frame.js";

const t=key=>window.onionI18n.t(`model.cover.${key}`);
function element(tag,cls){
 const el=document.createElement(tag);
 if(cls)el.className=cls;
 return el;
}
function choice(keys){
 const select=element("select");
 for(const key of keys){
  const opt=element("option");opt.value=key;
  window.onionI18n.bind(opt,"model.cover."+key);
  select.append(opt);
 }
 return select;
}
function field(key,control){
 const label=element("label"),caption=element("span");
 window.onionI18n.bind(caption,"model.cover."+key);
 label.append(caption,control);
 return label;
}
export function coverControls(change,preview){
 const node=element("div","outfit-cover"),extra=element("div","oc-extra");
 const mode=choice(["game","photo","custom"]),pose=choice(["current","standard"]);
 const row=field("title",mode);
 const bar=element("div","oc-bar");bar.append(row);
 if(preview){
  const button=element("button","share-button");
  button.id="as-cover-preview";button.type="button";button.onclick=preview;
  window.onionI18n.bind(button,"model.batch.preview");bar.append(button);
 }
 node.append(bar,extra);extra.hidden=true;
 const background=element("input");background.type="color";background.value="#e8f2fc";
 extra.append(field("pose",pose),field("color",background));
 const files={};
 for(const key of ["background","frame"]){
  const input=element("input"),remove=element("button"),wrap=element("div","oc-file");
  input.type="file";input.accept=key==="frame"?"image/png":"image/png,image/jpeg,image/webp";
  input.setAttribute("aria-label",t(key));remove.type="button";remove.textContent="×";remove.disabled=true;
  remove.setAttribute("aria-label",t("clear")+" "+t(key));
  remove.onclick=()=>{input.value="";remove.disabled=true;change?.();};
  input.onchange=()=>{remove.disabled=!input.files.length;};
  files[key]=input;wrap.append(input,remove);extra.append(field(key,wrap));
 }
 const sliders={};
 for(const key of ["zoom","x","y"]){
  const range=element("input");range.type="range";
  const initial=key==="zoom"?100:0;
  range.min=key==="zoom"?40:-65;range.max=key==="zoom"?220:65;
  range.value=initial;range.ondblclick=()=>{range.value=initial;change?.();};
  sliders[key]=range;extra.append(field(key,range));
 }
 const reset=element("button","share-button");reset.type="button";
 window.onionI18n.bind(reset,"model.cover.reset");
 reset.onclick=()=>{sliders.zoom.value=100;sliders.x.value=sliders.y.value=0;change?.();};
 extra.append(reset);
 node.onchange=()=>{extra.hidden=mode.value!=="custom";change?.();};
 return {node,settings:()=>({
  mode:mode.value,standard:mode.value==="game"||mode.value==="custom"&&pose.value==="standard",
  color:background.value,background:files.background.files[0],frame:files.frame.files[0],
  zoom:+sliders.zoom.value/100,x:+sliders.x.value/100,y:+sliders.y.value/100
 })};
}

export function previewCover(data){
 const dialog=element("dialog","oc-preview"),image=element("img"),close=element("button","share-button");
 image.alt=t("title");image.src="data:image/png;base64,"+data;
 close.type="button";close.onclick=()=>dialog.close();
 window.onionI18n.bind(close,"model.batch.close");
 dialog.append(image,close);document.body.append(dialog);
 dialog.addEventListener("close",()=>dialog.remove(),{once:true});
 dialog.showModal();
}

// Bound the opaque part of the figure, ignoring faint floor shadows.
export function figureBounds(pixels,w,h){
 let left=w,right=-1,top=h,bottom=-1;
 for(let y=0,i=3;y<h;y++)for(let x=0;x<w;x++,i+=4){
  if(pixels[i]<128)continue;
  left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
 }
 return right<left?null:{x:left,y:top,w:right-left+1,h:bottom-top+1};
}
// The game displays the metal frame in sRGB, while its background layer
// has a brighter pink tint. Apply these only to the two stock assets.
export function gradeFrame(pixels,front){
 const srgb=x=>255*(x<=.0031308?12.92*x:1.055*Math.pow(x,1/2.4)-.055);
 for(let i=0;i<pixels.length;i+=4){
  if(!pixels[i+3])continue;
  if(front){
   for(let k=i;k<i+3;k++)pixels[k]=srgb(pixels[k]/255);
  }else{
   pixels[i]*=1.18;
   pixels[i+1]*=1.22;
   pixels[i+2]=pixels[i+2]*.83+pixels[i]*.27;
  }
 }
}
async function stockLayer(data,front){
 const bytes=Uint8Array.fromBase64?Uint8Array.fromBase64(data):Uint8Array.from(atob(data),c=>c.charCodeAt(0));
 const image=await createImageBitmap(new Blob([bytes],{type:"image/png"}),{colorSpaceConversion:"none"});
 const canvas=element("canvas");
 canvas.width=image.width;canvas.height=image.height;
 const ctx=canvas.getContext("2d");
 ctx.drawImage(image,0,0);image.close();
 const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
 gradeFrame(pixels.data,front);ctx.putImageData(pixels,0,0);
 return createImageBitmap(canvas);
}
export function coverHair(group){
 if(group.object!==2)return false;
 return group.bindings.some(({part,source,meshName})=>partGroup(part)==="hair"||part.hairToAccessory||
  !!source.hairComponent||/(?:^|[_ -])hair(?:\d|[_ .-]|$)/i.test(meshName)||
  /^(?:KKLT\/Hair(?:Front)?|Shader Forge\/main_hair(?:_front)?|xukmi\/Hair(?:Front)?Plus(?:Tess)?)$/i.test(source.shader));
}
// The stock mannequin is displayed without the separate eye, brow and
// nose-line renderers. Leave face accessories (glasses, masks, etc.) alone.
export function mannequinFace(actor){
 for(const group of actor.materialSession.groups.values()){
  for(const {mesh,part,meshName} of group.bindings){
   if(part.role==="head"&&/^cf_O_?(mayuge|noseline|eyeline|hitomi|gag_eye)/i.test(meshName))mesh.userData.meHidden=true;
  }
 }
}
function paintFigure(ctx,canvas,settings){
 const {width:w,height:h}=ctx.canvas;
 if(settings.standard){
  const box=figureBounds(canvas.getContext("2d").getImageData(0,0,canvas.width,canvas.height).data,canvas.width,canvas.height);
  if(!box)throw Error(t("failed"));
  const k=Math.min(w*.965/box.w,h*.93/box.h);
  ctx.drawImage(canvas,w/2-(box.x+box.w/2)*k,h/2-(box.y+box.h/2)*k,canvas.width*k,canvas.height*k);
 }else{
  const right=document.getElementById("model-panel").offsetLeft;
  const ref=document.getElementById("model-reference");
  const inset=ref.hidden?0:ref.offsetWidth+24;
  const mid=(right+(right-inset<150?0:inset))/2;
  const k=h/canvas.height;
  ctx.drawImage(coverFrame(canvas).image,w/2-mid*canvas.width/canvas.clientWidth*k,0,canvas.width*k,h);
 }
}
function compose(settings,canvas,back,front,thumbnail){
 const output=element("canvas"),game=settings.mode==="game";
 output.width=504;output.height=704;
 const ctx=output.getContext("2d"),w=output.width,h=output.height;
 ctx.imageSmoothingQuality="high";
 ctx.fillStyle=settings.color;ctx.fillRect(0,0,w,h);
 if(game)ctx.drawImage(back,-12,-8);
 else if(back){
  const k=Math.max(w/back.width,h/back.height);
  ctx.drawImage(back,(w-back.width*k)/2,(h-back.height*k)/2,back.width*k,back.height*k);
 }
 ctx.save();
 if(!game){
  ctx.translate(w*(.5+settings.x),h*(.5+settings.y));
  ctx.scale(settings.zoom,settings.zoom);ctx.translate(-w/2,-h/2);
 }
 paintFigure(ctx,canvas,settings);ctx.restore();
 if(game)ctx.drawImage(front,-12,-8);
 else if(front)ctx.drawImage(front,0,0,w,h);
 if(thumbnail)thumbnail.getContext("2d").drawImage(output,0,0,thumbnail.width,thumbnail.height);
 return output.toDataURL("image/png").split(",")[1];
}

async function loadLayout(url){
 const end=performance.now()+90000;
 while(performance.now()<end){
  const res=await fetch(url,{cache:"no-store"});
  if(res.status===202){await new Promise(r=>setTimeout(r,100));continue;}
  if(!res.ok)throw Error(await res.text()||t("failed"));
  return res.json();
 }
 throw Error(t("failed"));
}

async function makeStudio(api,info,viewer,base){
 const result=await api.ModelOpenCover(info.id,await base());
 if(!result)throw Error(t("missing"));
 const {model,session}=result,canvas=element("canvas");
 const url="/model/cover?id="+encodeURIComponent(session);
 let actor,back,front;
 async function dispose(){
  actor?.dispose();canvas.remove();back?.close();front?.close();
  await api.ModelCloseCover(model.id);
 }
 try{
  const {createViewer}=await import("./model-renderer.js");
  const {defaults,preparePreview}=await import("./model-plugins.js");
  const res=await fetch("/model/data?headers=1&id="+encodeURIComponent(model.id),{cache:"no-store"});
  if(!res.ok)throw Error(t("failed"));
  canvas.style.cssText="position:fixed;left:-4096px;top:0;width:960px;height:960px;visibility:hidden;pointer-events:none";
  document.body.append(canvas);
  const packet=await res.json();
  actor=await createViewer(canvas,packet,preparePreview(model,defaults),true,true);
  actor.speed(0);
  const layout=await loadLayout(url);
  if(layout.renderStatus?.recovered)await actor.stock(url);
  actor.play(null);
  mannequinFace(actor);
  for(const mesh of actor.hairMeshes)mesh.visible=false;
  for(const group of actor.materialSession.groups.values()){
   if(coverHair(group))for(const mesh of actor.accessories.get(group.slot)?.objects||[])mesh.visible=false;
  }
  const options=viewer.coverOptions;
  actor.configure({...options,background:"auto",adaptive:false,blink:false,eyeOpen:0,mouthOpen:0,
   eyeShape:"def",mouthShape:"def",timeOfDay:0,brightness:1,angle:0,physics:false,
   shadows:false,particles:null,photo:null,advancedLighting:null,post:{...options.post,filter:null,vignette:0}});
  actor.view({yaw:0,pitch:0,lift:0,zoom:1,closeUp:false},{clean:true,duration:0});
  await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error(t("failed"))),30000);
   actor.attachSurface({layout,url,waiting:true,onReady(){clearTimeout(timer);resolve();},
    onError(error){clearTimeout(timer);reject(error);}});
  });
  back=await stockLayer(result.back,false);front=await stockLayer(result.front,true);
  let prior=new Set();
  return {canvas,back,front,dispose,async apply(changes){
   const updates=new Map(),next=new Set();
   for(const [g,rows] of changes){
    const group=actor.materialSession.groups.get(g.key);
    if(!group)throw Error(t("unmatched")+" · "+g.name);
    updates.set(group,rows);next.add(group);
   }
   for(const g of prior)if(!next.has(g))updates.set(g,[]);
   if(updates.size&&!await actor.renderMaterials(updates))throw Error(t("failed"));
   prior=next;
  }};
 }catch(error){await dispose();throw error;}
}

export function coverSession(style,api,info,viewer,base){
 let studio;
 const images=new Map();
 async function image(key,file){
  if(!file)return null;
  const old=images.get(key);
  if(old?.file===file)return old.bitmap;
  if(file.size>16*1024*1024||key==="frame"&&file.type!=="image/png")throw Error(t("invalid"));
  let bitmap;
  try{bitmap=await createImageBitmap(file);}catch{throw Error(t("invalid"));}
  if(bitmap.width*bitmap.height>32*1024*1024){bitmap.close();throw Error(t("invalid"));}
  old?.bitmap.close();images.set(key,{file,bitmap});return bitmap;
 }
 return {
  async capture(thumbnail,changes=new Map()){
   const settings=style.settings();
   if(settings.mode==="photo")return outfitCover(thumbnail);
   if(settings.standard){
    studio??=await makeStudio(api,info,viewer,base);
    await studio.apply(changes);
   }
   const game=settings.mode==="game";
   const source=settings.standard?studio.canvas:document.getElementById("model-image");
   return compose(settings,source,game?studio.back:await image("background",settings.background),
    game?studio.front:await image("frame",settings.frame),thumbnail);
  },
  async dispose(){
   for(const {bitmap} of images.values())bitmap.close();
   await studio?.dispose();
  }
 };
}
