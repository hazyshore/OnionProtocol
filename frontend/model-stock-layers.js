import * as T from "./vendor/model/three.js";
import {deferredTopEdits,recoveredTopMaterial} from "./model-materials.js";

// The native stock bundle reader sends only the active A state. Bind poses
// have already been reflected in X to match the preview's right-handed rig.
export function stockMesh(layer,rig,mat){
  const {count:n,bones:ids,triangles}=layer;
  const valid=(v,size)=>Array.isArray(v)&&v.length===size&&v.every(Number.isFinite);
  if(!(Number.isInteger(n)&&n>0&&n<=120000&&Array.isArray(ids)&&ids.length&&ids.length<=2048&&
       ids.every(name=>rig.names.has(name))&&valid(layer.bind,16*ids.length)&&
       valid(layer.position,n*3)&&valid(layer.normal,n*3)&&valid(layer.uv,n*2)&&
       valid(layer.indices,n*4)&&valid(layer.weights,n*4)&&layer.indices.every(i=>Number.isInteger(i)&&i>=0&&i<ids.length)&&
       Array.isArray(triangles)&&triangles.length>0&&triangles.length%3===0&&triangles.every(i=>Number.isInteger(i)&&i>=0&&i<n)))
    throw Error("补载服装的骨骼或顶点无效");
  const g=new T.BufferGeometry();
  for(const [key,data,size] of [["position",layer.position,3],["normal",layer.normal,3],["uv",layer.uv,2],
    ["skinIndex",layer.indices,4],["skinWeight",layer.weights,4]])
    g.setAttribute(key,new T.BufferAttribute(new Float32Array(data),size));
  g.setIndex(new T.BufferAttribute(new Uint32Array(triangles),1));g.addGroup(0,triangles.length,0);
  const mesh=new T.SkinnedMesh(g,[mat]);
  const inverses=ids.map((_,i)=>new T.Matrix4().fromArray(layer.bind,i*16));
  mesh.bind(new T.Skeleton(ids.map(name=>rig.names.get(name)),inverses),new T.Matrix4());
  mesh.frustumCulled=false;
  mesh.userData.sourceName=layer.name;
  mesh.userData.previewPart={role:"clothes",partIndex:0,categoryNo:105};
  mesh.userData.stock=true;
  mesh.userData.receivesShadow=true;
  mesh.castShadow=true;
  return mesh;
}

export async function restoreStock(data,{meshes,rig,shading,images,parts,table,session,disposed,edits=[]}){
  if(data.version!==1||!data.layers?.length||data.layers.length>32||data.textures?.length>6)
    throw Error("补载服装数据不兼容");
  const keys=data.textures.map((image,i)=>{
    const id="stock:"+i;
    images.set(id,{id,image});return id;
  });
  const created=[],updates=[];
  const rows=deferredTopEdits(edits);
  try{
    for(const layer of data.layers){
      if(!keys[layer.map])throw Error("补载服装缺少主贴图");
      const source={name:layer.material||layer.name,id:"recovered:"+layer.name+":"+created.length,shader:"Koikano/main_clothes_"+(layer.alpha?"alpha":"opaque"),
        floats:{_Cutoff:layer.alpha?.015:.38},colors:{_ShadowColor:[.82,.84,.94,1]},queue:layer.alpha?3000:2000,
        edited:new Set(["_Cutoff"]),textures:[{property:"_MainTex",texture:keys[layer.map]}]};
      const mat=await shading.material(recoveredTopMaterial(source,rows,images),{role:"clothes",categoryNo:105,partIndex:0});
      if(disposed())return;
      if(layer.alpha){mat.polygonOffset=true;mat.polygonOffsetFactor=-1;mat.polygonOffsetUnits=-1;}
      created.push(stockMesh(layer,rig,mat));
    }
    // Resolve the same stock masks through the standard material path. Keep
    // live editor overrides and preserve the garment visibility switch.
    for(const group of session.groups.values())for(const b of group.bindings){
      const key=/^o_body_/.test(b.meshName)?keys[data.body]:/^o_bra_/.test(b.meshName)?keys[data.bra]:null;
      if(!key||b.source.edited?.has("_AlphaMask")||group.changes?.length)continue;
      const src={...b.source,id:"stockmask:"+b.source.id,floats:{...b.source.floats,_alpha_a:1,_alpha_b:0},
        textures:[...b.source.textures.filter(t=>t.property!=="_AlphaMask"),{property:"_AlphaMask",texture:key,previewGarmentSlot:0}]};
      const replacement=await shading.material(src,b.part,b.meshName);
      if(disposed())return;
      updates.push({b,src,replacement});
    }
    for(const {b,src,replacement} of updates){
      if(b.mesh.material[b.index]!==b.initial)continue;
      b.source=src;b.initial=b.mesh.material[b.index]=replacement;
      shading.outline(b.mesh);
    }
    for(const mesh of created){
      table.add(mesh);parts.add(mesh.userData.previewPart,mesh);
      meshes.push(mesh);shading.outline(mesh);
    }
  }finally{
    for(const mesh of created)if(!mesh.parent){mesh.geometry.dispose();mesh.skeleton.dispose();}
  }
}
