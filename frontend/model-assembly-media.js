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

// Capture only the model canvas. The character is framed in the space
// between the card reference and the visible inspector.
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
 ctx.drawImage(canvas,center-w/2,0,w,canvas.height,0,0,420,560);
 if(thumbnail)thumbnail.getContext("2d").drawImage(out,0,0,thumbnail.width,thumbnail.height);
 return out.toDataURL("image/png").split(",")[1];
}
