import {linearPng} from "./model-shading.js";

// The player owns the full-resolution textures. In the UI only decode the
// selected editor thumbnail, preserving the original colour-space metadata.
export function unityTextureHeaders(id){
  const entries=new WeakMap();
  async function describe(img){
    async function load(header){
      if(!header&&Number.isInteger(img.packetOffset)){
        const q=new URLSearchParams({asset:"packetTexture",id,offset:img.packetOffset});
        const response=await fetch("/model/data?"+q,{cache:"no-store"});
        if(!response.ok)throw Error("贴图不可用");
        return response.blob();
      }
      if(img.image){
        const text=header?img.image.slice(0,32):img.image;
        return new Blob([Uint8Array.from(atob(text),c=>c.charCodeAt(0))]);
      }
      if(img.blob)return header?img.blob.slice(0,24):img.blob;
      const q=new URLSearchParams({asset:"texture",id,texture:img.textureId});
      if(header)q.set("header","1");
      const response=await fetch("/model/data?"+q,{cache:"no-store"});
      if(!response.ok)throw Error("贴图不可用");
      return response.blob();
    }
    const header=await (await load(true)).arrayBuffer();
    const view=new DataView(header);
    if(header.byteLength<24||view.getUint32(0)!==0x89504e47||view.getUint32(4)!==0x0d0a1a0a)return null;
    const width=view.getUint32(16),height=view.getUint32(20);
    if(!width||!height||width*height>33554432)return null;
    const ratio=Math.min(1,96/Math.max(width,height));
    return {width,height,wrapU:img.wrapU,wrapV:img.wrapV,linear:!!img.textureId&&linearPng(new Uint8Array(header)),
      original:()=>load(false),
      async thumbnail(){
        return createImageBitmap(await load(false),{imageOrientation:"flipY",premultiplyAlpha:"none",
          colorSpaceConversion:"none",resizeWidth:Math.max(1,Math.round(width*ratio)),
          resizeHeight:Math.max(1,Math.round(height*ratio)),resizeQuality:"high"});
      }};
  }
  return img=>{
    if(!entries.has(img))entries.set(img,describe(img).catch(()=>null));
    return entries.get(img);
  };
}
