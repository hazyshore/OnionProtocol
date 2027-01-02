import {outfitCover} from "./model-assembly-media.js";
import {batchColour,batchTexture,mergeVariant,tintPixels} from "./model-outfit-batch.js";
import {textureID} from "./model-materials.js";

async function tintSource(session,group,rows,hex,message){
  const prior=rows.find(c=>c.kind==="texture"&&c.property==="_MainTex");
  const source=group.source.textures.find(t=>t.property==="_MainTex");
  const id=textureID(source,prior);
  const file=prior?.file||(id&&await (await session.texture(id))?.original());
  if(!file)throw Error(message("no_source"));
  const bitmap=await createImageBitmap(file,{colorSpaceConversion:"none"});
  const canvas=document.createElement("canvas");
  try{
    if(bitmap.width>8192||bitmap.height>8192||bitmap.width*bitmap.height>32*1024*1024)
      throw Error(window.onionI18n.t("model.me_drop_dimensions"));
    canvas.width=bitmap.width;canvas.height=bitmap.height;
    const ctx=canvas.getContext("2d",{willReadFrequently:true});
    ctx.drawImage(bitmap,0,0);
    const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
    tintPixels(pixels.data,hex);
    ctx.putImageData(pixels,0,0);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
    if(!blob)throw Error(message("no_source"));
    return new File([blob],"tint.png",{type:"image/png"});
  }finally{bitmap.close();canvas.width=0;}
}

// Keep temporary variants outside the editor's draft map, history and save
// revision. Only the rendered material session sees them.
export function batchRenderer({viewer,active,original,drafts,valid,records,pngError},message){
  const base=g=>[...(drafts.get(g.key)?.values()??[])];
  const saved=new Map();
  let images=[];
  const close=items=>{for(const image of items)image.close();};
  async function restore(){
    if(!saved.size)return;
    if(valid())await viewer.renderMaterials(saved);
    close(images);images=[];saved.clear();
  }
  async function render(inputs,exporting,thumbnail){
    const changes=new Map(),next=[],used=new Set();
    let bytes=0,pixels=0;
    try{
      for(const input of inputs){
        const {group,hex}=input;
        const bake=input.property==="@tint",property=bake?"_MainTex":input.property;
        if(!valid())throw Error(message("stale"));
        const slot=JSON.stringify([group.key,property]);
        if(used.has(slot))throw Error(message("duplicate"));
        used.add(slot);
        const rows=base(group);
        let row;
        if(hex&&!bake){
          row=batchColour(active,property,hex,original(property),rows);
        }else{
          const source=bake?await tintSource(viewer.materialSession,group,rows,hex,message):input.file.source??input.file;
          bytes+=source.size;
          if(source.size>16*1024*1024||bytes>48*1024*1024)throw Error(window.onionI18n.t("model.me_drop_limit"));
          const data=await source.arrayBuffer(),error=pngError(data);
          if(error)throw Error(source.name+" · "+window.onionI18n.t(error));
          const h=new DataView(data);
          pixels+=h.getUint32(16)*h.getUint32(20);
          if(pixels>67108864)throw Error(message("pixels"));
          const file=new File([data],source.name,{type:"image/png"});
          const bitmap=await createImageBitmap(file,{imageOrientation:"flipY",premultiplyAlpha:"none",colorSpaceConversion:"none"});
          next.push(bitmap);
          row=batchTexture(group,property,file,bitmap,rows);
        }
        if(!changes.has(group))changes.set(group,[]);
        changes.get(group).push(row);
      }
      if(!valid()||!changes.size)throw Error(message("stale"));
      const merged=new Map();
      for(const [g,rows] of changes)merged.set(g.key,mergeVariant(base(g),rows));
      const publish=new Map();
      for(const [group,rows] of saved)if(!changes.has(group))publish.set(group,rows);
      for(const g of changes.keys()){
        if(!saved.has(g))saved.set(g,base(g));
        publish.set(g,merged.get(g.key));
      }
      const cover=await viewer.renderMaterials(publish,()=>outfitCover(thumbnail));
      if(!cover||!valid())throw Error(message("frame"));
      close(images);images=next;
      if(!exporting)return {cover};
      const all=[];
      for(const [key,map] of drafts)if(!merged.has(key))all.push(...map.values());
      for(const rows of merged.values())all.push(...rows);
      return {cover,changes:await records(all)};
    }catch(error){
      try{await restore();}finally{if(images!==next)close(next);}
      throw error;
    }
  }
  return {render,restore};
}
