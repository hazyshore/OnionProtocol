import {resolveMaterials} from "./model-materials.js";
import {applyParents,applyAccessoryPhysics,applyDistributions,pairTurnLayers} from "./model-compat.js";

// Both the interactive rig and the Unity scene compiler consume this plan.
// Identify an instance in its outfit and component, before either consumer
// filters shadow casters, loads textures or enumerates draw groups.
export function planCharacter(packet,images,edits,info,rig) {
  const result=resolveMaterials(packet,images,edits,info);
  const {meshes}=result;
  const compat=info.compatibility||{};
  const occurrences=new Map();
  for(const item of meshes){
    const part=item.previewPart;
    const renderer=item.rendererSource;
    const source=item.source;
    const key=JSON.stringify([info.outfit,part.role,part.partIndex,part.categoryNo,
      part.guid,part.asset,renderer?.file,renderer?.pathId,source?.file,source?.pathId,item.name]);
    const index=occurrences.get(key)??0;
    occurrences.set(key,index+1);
    item.instance=key+"/"+index;
  }
  const parents=applyParents(meshes,compat.parents,rig);
  const accessoryPhysics=applyAccessoryPhysics(meshes,compat.accessoryPhysics,compat.boneRoots,compat.dynamics);
  const dynamics=applyDistributions(meshes,compat.dynamics);
  const turnLayers=pairTurnLayers(meshes);
  result.bindings={parents,accessoryPhysics,dynamics,turnLayers};
  return result;
}

// Each driven entry sends the correction relative to its animation driver.
// Flat palettes remain readable for existing standalone scenes.
export function bindCharacter(layout,meshes,rig){
  const slots=new Map(),bones=new Array(layout.boneCount);
  const hierarchy=layout.rig;
  const identity=(role,slot,name,count,joints)=>JSON.stringify([role,slot,name,count,joints]);
  const drivers=new Map();
  if(hierarchy){
    if(hierarchy.length!==rig.nodes.length)throw Error("角色骨架数量不一致");
    hierarchy.forEach(({name,parent},i)=>{
      const node=rig.nodes[i];
      if(node.name!==name||parent>=i||parent< -1||node.parent!==(parent<0?rig.root:rig.nodes[parent]))
        throw Error("角色骨架层级不一致 · "+name);
      bones[i]=node.matrix;
    });
    for(const {index,driver} of layout.driven||[]){
      if(index<hierarchy.length||index>=bones.length||driver<0||driver>=hierarchy.length||drivers.has(index))
        throw Error("物理关节索引异常");
      drivers.set(index,rig.nodes[driver]);
    }
  }
  for(const mesh of meshes){
    if(mesh.userData.shadowOnly||mesh.userData.stock)continue;
    const part=mesh.userData.previewPart;
    const key=hierarchy?mesh.userData.instance:identity(part?.role??"",part?.partIndex??-1,
      mesh.userData.sourceName,mesh.geometry.attributes.position.count,mesh.skeleton?.bones.length??1);
    if(!slots.has(key))slots.set(key,[]);
    slots.get(key).push(mesh);
  }
  const parts=layout.meshes.map(part=>{
    const key=hierarchy?part.instance:identity(part.role,part.slot,part.name,part.count,part.bones.length);
    const mesh=slots.get(key)?.shift();
    if(!mesh){
      if(hierarchy)throw Error("找不到角色部件 · "+part.name);
      return;
    }
    const joints=mesh.skeleton?.bones||[mesh];
    if(hierarchy&&(joints.length!==part.bones.length||mesh.geometry.attributes.position.count!==part.count||
        (part.slots?.length??0)!==mesh.geometry.groups.length||
        part.slots?.some((slot,i)=>slot!==mesh.geometry.groups[i].materialIndex)))
      throw Error("角色网格或材质槽不一致 · "+part.name);
    part.bones.forEach((n,i)=>{
      const node=joints[i];
      if(!hierarchy){
        if(n>=0&&n<bones.length)bones[n]=mesh.skeleton?node.matrixWorld:mesh.matrix;
        return;
      }
      if(n<0||n>=bones.length)throw Error("蒙皮索引超出角色骨架");
      if(n<hierarchy.length){
        if(node!==rig.nodes[n])throw Error("蒙皮驱动骨不一致 · "+part.name);
        return;
      }
      const driver=drivers.get(n);
      if(driver!==node.userData.driver)throw Error("物理驱动骨不一致 · "+part.name);
      const matrix=driver?node.userData.correction:mesh.matrix;
      if(!matrix||bones[n]&&bones[n]!==matrix)throw Error("重复的蒙皮绑定 · "+part.name);
      bones[n]=matrix;
    });
    return mesh;
  });
  for(const {Name,Index} of layout.recovery?.joints||[]){
    if(Index>=0&&Index<bones.length)bones[Index]??=rig.names.get(Name)?.matrixWorld;
  }
  if(!bones.some(Boolean)||hierarchy&&bones.includes(undefined))throw Error("Unity 与当前角色的骨骼不匹配");
  return {parts,bones};
}
