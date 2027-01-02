// Values in a recipe are never interpreted as paths. Each row is an
// independent variation of the same editor snapshot.
export function variantName(pattern,name,index,outfit){
  const values={name,index:String(index+1).padStart(2,"0"),outfit};
  let stem=pattern.trim().replace(/\{(name|index|outfit)\}/g,(_,key)=>values[key])
    .replace(/\.png$/i,"").replace(/[\\/:*?"<>|\x00-\x1f]/g,"_").trim().replace(/[. ]+$/,"");
  if(!stem||stem.length>251||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(stem))return "";
  return stem+".png";
}

export function folderVariants(files){
  const sets=new Map(),keys=new Map();
  for(const file of files){
    if(!/\.png$/i.test(file.name))continue;
    const path=(file.webkitRelativePath||file.name).split("/");
    if(path.length<2)continue;
    const folder=path.slice(0,-1).join("/"),key=file.name.toLowerCase();
    if(!sets.has(folder))sets.set(folder,{name:path.at(-2),files:new Map()});
    const row=sets.get(folder);
    if(row.files.has(key))throw Error("duplicate");
    row.files.set(key,file);
    keys.set(key,file.name);
  }
  const rows=[...sets.values()].sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true}));
  return {rows,keys};
}

export function batchColour(group,property,hex,original,base){
  const previous=base.find(c=>c.kind==="color"&&c.property===property);
  const rgb=hex.slice(1).match(/../g).map(n=>parseInt(n,16)/255);
  return {object:group.object,slot:group.slot,name:group.name,kind:"color",property,
    original:previous?.original??original,value:[...rgb,previous?.value?.[3]??original[3]??1]};
}

// A shader can inherit prefab color values in the card without declaring
// those properties at runtime. Offer a portable main-map tint in that case.
export function tintChoices(shader,colors,label){
  let fields=colors;
  if(/^xukmi\/Main(?:Alpha|Opaque)Plus(?:Tess)?$/i.test(shader))
    fields=colors.filter(([k])=>["_EmissionColor","_CustomAmbient","_OutlineColor","_ReflectCol","_KKPRimColor"].includes(k));
  else if(shader==="Shader Forge/main_alpha")fields=colors.filter(([k])=>!/^_Color[23]?$/.test(k));
  return [...fields,["@tint",label]];
}

export function tintPixels(bytes,hex){
  const [r,g,b]=hex.slice(1).match(/../g).map(n=>parseInt(n,16)/255);
  for(let i=0;i<bytes.length;i+=4){
    bytes[i]*=r;bytes[i+1]*=g;bytes[i+2]*=b;
  }
}

export function batchTexture(group,property,file,bitmap,base){
  const source=group.source.textures?.find(t=>t.property===property);
  const previous=base.find(c=>c.kind==="texture"&&c.property===property);
  return {object:group.object,slot:group.slot,name:group.name,kind:"texture",property,
    scaleOriginal:source?.scale??[1,1],offsetOriginal:source?.offset??[0,0],
    ...previous,file,bitmap,removeTexture:false};
}

export function mergeVariant(base,changes){
  const map=new Map(base.map(c=>[c.kind+"/"+c.property,c]));
  for(const c of changes)map.set(c.kind+"/"+c.property,c);
  return [...map.values()];
}

// Drag entries must be obtained synchronously by the drop handler. Chromium
// returns directories in pages, even when the files all belong to one set.
export async function folderFiles(entries,current){
  const files=[];
  async function visit(entry,parent){
    if(!current())return;
    if(entry.isFile){
      if(!/\.png$/i.test(entry.name))return;
      const file=await new Promise((ok,fail)=>entry.file(ok,fail));
      files.push({name:file.name,webkitRelativePath:parent+file.name,source:file});
    }else if(entry.isDirectory){
      const reader=entry.createReader();
      while(current()){
        const page=await new Promise((ok,fail)=>reader.readEntries(ok,fail));
        if(!page.length)break;
        for(const child of page)await visit(child,parent+entry.name+"/");
      }
    }
  }
  for(const entry of entries)await visit(entry,"");
  return files;
}
