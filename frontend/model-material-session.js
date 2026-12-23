import {materialName,materialScope,previewMaterial} from "./model-materials.js";

const garments=["上衣","下装","内搭","内裤","手套","裤袜","袜子","室内鞋","室外鞋"];
function partLabel(object,slot,part) {
  if (object===1) return garments[slot]||"服装 "+(slot+1);
  if (object===2) return "饰品 "+(slot+1);
  if (object===3) return ["后发","前发","侧发","其他发型"][slot]||"头发 "+(slot+1);
  return part.role==="head"?"面部":"身体";
}

// MaterialEditor targets every matching material within a slot. Keep separate
// draw bindings so that a shared Unity material never changes an unrelated slot.
export function createMaterialSession(shading,redraw) {
  const groups=new Map();
  let disposed=false,version=0;
  function register(mesh,item,sources) {
    const scope=materialScope(item.previewPart);
    if (!scope || item.shadowCastingMode===3) return;
    const [object,slot]=scope.split("/").map(Number);
    if (!Number.isInteger(slot)) return;
    item.materials.forEach((id,index)=>{
      const source=sources.get(id), name=materialName(source.name);
      if (!name) return;
      const key=scope+"/"+name;
      if (!groups.has(key)) groups.set(key,{key,object,slot,name,source,
        label:partLabel(object,slot,item.previewPart),bindings:[],revision:0});
      groups.get(key).bindings.push({mesh,index,source,part:item.previewPart,
        meshName:item.name,renderer:item.object||item.name,initial:mesh.material[index]});
    });
  }
  async function apply(group,changes) {
    const revision=++group.revision;
    const next=[];
    try {
      for (const b of group.bindings) {
        if (disposed || revision!==group.revision) return;
        const mat=changes.length ? await shading.material(previewMaterial(b.source,changes),b.part,b.meshName,true) : b.initial;
        next.push([b,mat]);
      }
      if (disposed || revision!==group.revision) return;
      const affected=new Set();
      for (const [b,mat] of next) {
        const {mesh,index,initial}=b;
        const old=mesh.material[index];
        mesh.material[index]=mat;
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
  function dispose() {
    disposed=true;
    for (const g of groups.values()) for (const b of g.bindings) {
      const mat=b.mesh.material[b.index];
      if (mat!==b.initial) shading.release(mat);
    }
    groups.clear();
  }
  return {groups,register,apply,dispose,get version(){return version;}};
}
