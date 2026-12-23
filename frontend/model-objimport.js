// Geometry is already validated and converted to viewer coordinates by Go.
// Offsets refer to the separate, session-scoped ObjImport binary response.
function geometry(mesh,byteLength) {
  const {vertices,indices,offset}=mesh;
  const index=offset+vertices*12,uv=index+indices*4,normal=uv+vertices*8;
  if (![offset,vertices,indices].every(Number.isSafeInteger) || offset<0 || offset%4 ||
      vertices<3 || indices<3 || indices%3 || normal+vertices*12>byteLength) return null;
  return {
    position:[offset,vertices*12], index:[index,indices*4], uv:{0:[uv,vertices*8]},
    normal:[normal,vertices*12], groups:[{start:0,count:indices,materialIndex:0}]
  };
}

export function applyObjImport(packet,descriptors,byteLength) {
  const slots=new Map(), hosts=new Map(), notes=[];
  for (const entry of descriptors) {
    if (!slots.has(entry.slot)) slots.set(entry.slot,[]);
    slots.get(entry.slot).push(entry);
  }
  for (const item of packet.meshes) {
    const part=item.previewPart;
    if (part.role!=="accessory" || !slots.has(part.partIndex) || !item.clothesStates.includes("normal") ||
        item.renderer!=="MeshRenderer" || !item.materials.length) continue;
    const old=hosts.get(part.partIndex);
    if (!old || (!old.enabled && item.enabled)) hosts.set(part.partIndex,item);
  }
  const replacements=new Map();
  for (const [slot,entries] of slots) {
    const host=hosts.get(slot);
    if (!host) {
      notes.push("ObjImport 饰品 "+(slot+1)+" · 缺少静态网格挂点，请检查原饰品 Mod");
      continue;
    }
    const shapes=entries.map(entry=>geometry(entry,byteLength));
    if (shapes.some(shape=>!shape)) {
      notes.push("ObjImport 饰品 "+(slot+1)+" · 数据不完整，保留原网格");
      continue;
    }
    // ObjImport reuses the original MeshFilter transform and renderer material.
    // Every additional imported object has its own name but shares that transform.
    replacements.set(slot,entries.map((entry,i)=>({
      ...host, name:entry.name||host.name, object:entry.name||host.object,
      objImport:entry, vertices:entry.vertices, geometry:shapes[i],
      materials:[host.materials[0]], recalculateNormals:entry.recalculateNormals,
      liveSkin:null, studioFace:null
    })));
  }
  const meshes=[];
  for (const item of packet.meshes) {
    const {role,partIndex}=item.previewPart;
    if (role!=="accessory" || item.renderer!=="MeshRenderer" || !replacements.has(partIndex)) {
      meshes.push(item);
    } else if (item===hosts.get(partIndex)) {
      meshes.push(...replacements.get(partIndex));
    }
  }
  return {meshes,notes};
}
