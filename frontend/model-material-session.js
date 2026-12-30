import {materialName,materialScope,previewMaterial,faceMaterial,hasTextureOverride} from "./model-materials.js";

const garments=["上衣","下装","内搭","内裤","手套","裤袜","袜子","室内鞋","室外鞋"];
function partLabel(object,slot,part) {
  if (object===1) return garments[slot]||"服装 "+(slot+1);
  if (object===2) return "饰品 "+(slot+1);
  if (object===3) return ["后发","前发","侧发","其他发型"][slot]||"头发 "+(slot+1);
  return part.role==="head"?"面部":"身体";
}

// MaterialEditor targets every matching material within a slot. Keep separate
// draw bindings so that a shared Unity material never changes an unrelated slot.
export function createMaterialSession(shading,redraw,blushRate) {
  const groups=new Map(),objects=new Map(),byMesh=new WeakMap();
  let selected=null;
  function outline(object){
    if(selected===object)return;
    for(const m of selected?.meshes||[])delete m.userData.meFocus;
    selected=object;
    for(const m of selected?.meshes||[])m.userData.meFocus=true;
    if(!disposed)redraw();
  }
  let disposed=false,version=0;
  function register(mesh,item,sources) {
    const scope=materialScope(item.previewPart);
    if (!scope || item.shadowCastingMode===3) return;
    const [object,slot]=scope.split("/").map(Number);
    if (!Number.isInteger(slot)) return;
    const renderer=materialName(item.object||item.name);
    if(!renderer)return;
    const objectKey="r/"+scope+"/"+renderer;
    if(!objects.has(objectKey))objects.set(objectKey,{
      key:objectKey,object,slot,name:renderer,label:partLabel(object,slot,item.previewPart),
      meshes:[],materials:new Set(),names:new Set(),defaults:[1,item.shadowCastingMode??1,
        Number(item.receiveShadows!==false),Number(!!item.recalculateNormals),Number(!!item.alwaysUpdate)]
    });
    const target=objects.get(objectKey);
    target.meshes.push(mesh);
    target.names.add(item.name);
    const slots=[];
    byMesh.set(mesh,{target,slots});
    item.materials.forEach((id,index)=>{
      const source=faceMaterial(sources.get(id),item.previewPart,mesh.material[index],blushRate);
      const name=materialName(source.name);
      if (!name) return;
      const key=scope+"/"+name;
      slots[index]=key;
      target.materials.add(key);
      if (!groups.has(key)) groups.set(key,{key,object,slot,name,source,
        label:partLabel(object,slot,item.previewPart),bindings:[],revision:0});
      groups.get(key).bindings.push({mesh,index,source,part:item.previewPart,
        meshName:item.name,renderer:item.object||item.name,initial:mesh.material[index]});
    });
  }
  // Check the combined payload before publishing. Restored originals also
  // count against Unity's live PNG budget, even though they are not saved.
  function checkMaps(group,changes,originals){
    let bytes=0,pixels=0;
    const seen=new Set();
    function include(image,file){
      if(!file||seen.has(image))return;
      seen.add(image);
      bytes+=file.size;
      pixels+=image.width*image.height;
    }
    for(const g of groups.values()){
      const rows=g===group?changes:g.changes;
      if(!rows?.length)continue;
      for(const c of rows)include(c.bitmap,c.file);
      if(g===group){
        for(const {image,file} of originals.values())include(image,file);
      }else for(const b of g.bindings)if(b.restored){
        for(const map of b.restored.values())if(map)include(map.image,map.file);
      }
    }
    if(bytes>48*1024*1024||pixels>67108864)throw Error("贴图总量超过实时预览上限，请分批修改并另存");
  }
  async function apply(group,changes) {
    const revision=++group.revision;
    const next=[];
    const removals=changes.filter(c=>c.removeTexture);
    // The Unity scene was built with the saved override already applied.
    // Resolve the underlying map separately for each bound renderer.
    const originals=new Map();
    try {
      for (const b of group.bindings) {
        if (disposed || revision!==group.revision) return;
        const source=changes.length?previewMaterial(b.source,changes):b.source;
        let restored;
        for(const {property} of removals){
          const slot=b.source.textures.find(t=>t.property===property);
          if(!hasTextureOverride(slot))continue;
          restored??=new Map();
          const id=slot.fallback;
          if(id&&!originals.has(id)){
            const previous=b.restored?.get(property);
            if(previous?.id===id)originals.set(id,previous);
            else{
              const image=await session.texture(id);
              const file=await image?.original();
              if(!file||file.size>16*1024*1024)throw Error("无法载入原贴图，请还原后重试");
              originals.set(id,{id,image,file});
            }
          }
          restored.set(property,originals.get(id)??null);
        }
        if(disposed||revision!==group.revision)return;
        const mat=changes.length ? await shading.material(source,b.part,b.meshName,true) : b.initial;
        next.push([b,mat,source,restored]);
      }
      if (disposed || revision!==group.revision) return;
      if(originals.size||changes.some(c=>c.file))checkMaps(group,changes,originals);
      const affected=new Set();
      for (const [b,mat,source,restored] of next) {
        const {mesh,index,initial}=b;
        const old=mesh.material[index];
        mesh.material[index]=mat;
        // Publish the resolved shader and its uniforms together. A stale
        // async edit must never override the latest Unity draw state.
        b.preview=source;
        b.restored=restored;
        if (old!==initial) shading.release(old);
        affected.add(mesh);
      }
      next.length=0;
      for (const mesh of affected) {
        if (!mesh.material.some(m=>m.stencilWrite)) mesh.renderOrder=Math.max(...mesh.material.map(m=>m.userData.order||0));
        shading.outline(mesh);
      }
      group.changes=changes;
      ++version;
      redraw();
    } finally {
      for (const [b,mat] of next) if (mat!==b.initial) shading.release(mat);
    }
  }
  function visibility(target,hidden){
    target.hidden=hidden;
    for(const mesh of target.meshes)mesh.userData.meHidden=hidden;
    redraw();
  }
  // Renderers disabled in a saved card are omitted by the scene compiler.
  // Keep their names for a scoped re-enable on the next save and reload.
  function disabled(items,edits){
    const states=new Map();
    for(const e of edits)if(e.kind==="renderer"&&e.property==="0")
      states.set(e.object+"/"+e.slot+"/"+materialName(e.name),e.value);
    if(!states.size)return;
    for(const item of items){
      const part=item.previewPart,scope=materialScope(part);
      const name=materialName(item.object||item.name),id=scope+"/"+name,key="r/"+id;
      if(!scope||!name||states.get(id)!==0||objects.has(key)||!item.clothesStates?.includes("normal"))continue;
      const [object,slot]=scope.split("/").map(Number);
      objects.set(key,{key,object,slot,name,label:partLabel(object,slot,part),names:new Set([item.name]),
        materials:new Set(),meshes:[],defaults:[0],hidden:true,dormant:true});
    }
  }
  function dispose() {
    disposed=true;
    outline(null);
    objects.clear();
    for (const g of groups.values()) for (const b of g.bindings) {
      const mat=b.mesh.material[b.index];
      if (mat!==b.initial) shading.release(mat);
    }
    groups.clear();
  }
  const session={groups,objects,byMesh,register,disabled,apply,visibility,outline,dispose,get version(){return version;}};
  return session;
}
