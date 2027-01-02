import {coverFrame,vignetteMask} from "./model-unity-frame.js";

// One decode at a time. Adjacent parts usually share a thumbnail bundle.
// Keep one small bundle and a bounded set of decoded images per search.
export function partThumbnails(){
 let queue=Promise.resolve(),generation=0,worker,bundle,listing;
 const cache=new Map();
 function decode(bytes,name){
  worker??=new Worker("vendor/modthumb/worker.js",{type:"module"});
  return new Promise(resolve=>{
   const timer=setTimeout(()=>{worker.terminate();worker=null;resolve(null)},6500);
   worker.onmessage=e=>{clearTimeout(timer);resolve(e.data)};
   worker.onerror=()=>{clearTimeout(timer);worker.terminate();worker=null;resolve(null)};
   worker.postMessage({bytes,names:[name]},[bytes]);
  });
 }
 async function load(asset,rev){
  const {preview,texture}=asset;
  if(!texture)return null;
  const route="/mods/unity/"+encodeURIComponent(preview);
  if(listing?.route!==route){
   const res=await fetch(route);
   if(!res.ok||rev!==generation)return null;
   const parts=await res.json();
   if(rev!==generation)return null;
   listing={route,parts};
  }
  const index=listing.parts.findIndex(part=>part.textures.includes(texture));
  if(index<0){
   const loose=await fetch("/mods/thumb/"+encodeURIComponent(preview)+"?texture="+encodeURIComponent(texture),{cache:"no-store"});
   return loose.ok?loose.blob():null;
  }
  const url=route+"?part="+index;
  if(bundle?.url!==url){
   const res=await fetch(url);
   if(!res.ok||rev!==generation)return null;
   const bytes=await res.arrayBuffer();
   if(rev!==generation)return null;
   if(bytes.byteLength>16*1024*1024)return decode(bytes,texture);
   bundle={url,bytes};
  }
  return decode(bundle.bytes.slice(0),texture);
 }
 const observer=new IntersectionObserver(entries=>{
  for(const {isIntersecting,target:img} of entries){
   if(!isIntersecting)continue;
   observer.unobserve(img);
   const asset=img.asset,rev=generation;
   queue=queue.then(async()=>{
    if(!img.isConnected||rev!==generation)return;
    const key=JSON.stringify([asset.preview,asset.texture]);
    const blob=cache.has(key)?cache.get(key):await load(asset,rev).catch(()=>null);
    if(rev!==generation)return;
    cache.set(key,blob);
    if(cache.size>80)cache.delete(cache.keys().next().value);
    if(!img.isConnected)return;
    if(blob){
     const url=URL.createObjectURL(blob);
     img.onload=img.onerror=()=>URL.revokeObjectURL(url);
     img.src=url;
    }else{
     img.title="Mod 包预览图，可能包含其他部件";
     img.parentElement.classList.add("as-package");
     img.src="/mods/thumb/"+encodeURIComponent(asset.preview)+"?v="+generation;
     img.onerror=()=>img.remove();
    }
   }).catch(()=>{});
  }
 },{rootMargin:"80px"});
 return {
  observe(cell,asset){
   if(!asset.preview)return;
   const img=document.createElement("img");
   img.alt="";img.decoding="async";img.asset=asset;
   cell.append(img);observer.observe(img);
  },
  reset(){
   observer.disconnect();generation++;cache.clear();bundle=listing=null;
   const last=queue;
   last.finally(()=>{if(queue===last){worker?.terminate();worker=null}});
  }
 };
}

// Photograph the stage without UI. CSS scenery is behind the transparent
// model canvas, so reproduce its object-fit crop in the same camera space.
export function outfitCover(thumbnail){
 const get=id=>document.getElementById("model-"+id);
 const canvas=get("image"),rect=canvas.getBoundingClientRect();
 if(!rect.width||!canvas.height||get("page").hasAttribute("data-unity-pending"))
  throw Error("请等预览画面就绪后再导出。");
 const right=get("panel").offsetLeft;
 const inset=get("reference").hidden?0:get("reference").offsetWidth+24;
 const left=right-inset<150?0:inset;
 const out=document.createElement("canvas");
 out.width=420;out.height=560;
 const ctx=out.getContext("2d");
 ctx.fillStyle="#e8f2fc";ctx.fillRect(0,0,420,560);
 const w=canvas.height*.75,center=canvas.width*(left+right)/2/rect.width;
 const mode=get("background").value,scale=560/rect.height;
 const cx=210+(rect.width-left-right)*scale/2;
 const photo=mode==="scene"?get("scenery"):mode==="image"?get("local-background"):null;
 if(photo&&!photo.hidden&&photo.naturalWidth&&photo.complete){
  ctx.save();
  const blur=+get("scene-blur").value;
  const k=Math.max(rect.width/photo.naturalWidth,rect.height/photo.naturalHeight)*scale*(1+blur/160);
  const bw=photo.naturalWidth*k,bh=photo.naturalHeight*k;
  ctx.filter="blur("+blur*scale+"px) brightness("+get("scene-light").value+"%)";
  ctx.drawImage(photo,Math.min(0,Math.max(420-bw,cx-bw/2)),280-bh/2,bw,bh);
  ctx.restore();
 }else if(mode==="solid"||mode==="gradient"){
  ctx.fillStyle=get("bg-first").value;
  if(mode==="gradient"){
   const angle=Number(get("bg-angle").value)*Math.PI/180;
   const x=Math.sin(angle),y=-Math.cos(angle),d=(Math.abs(x)*rect.width+Math.abs(y)*rect.height)*scale/2;
   const gradient=ctx.createLinearGradient(cx-d*x,280-d*y,cx+d*x,280+d*y);
   gradient.addColorStop(0,get("bg-first").value);gradient.addColorStop(1,get("bg-second").value);
   ctx.fillStyle=gradient;
  }
  ctx.fillRect(0,0,420,560);
 }
 const {image,vignette}=coverFrame(canvas);
 ctx.drawImage(image,center-w/2,0,w,canvas.height,0,0,420,560);
 if(vignette>0){
  ctx.globalAlpha=vignette;ctx.drawImage(vignetteMask(420,560),0,0);ctx.globalAlpha=1;
 }
 if(thumbnail)thumbnail.getContext("2d").drawImage(out,0,0,thumbnail.width,thumbnail.height);
 return out.toDataURL("image/png").split(",")[1];
}
