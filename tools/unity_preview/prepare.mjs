import {unityMaterial,liningSurface,alignedReason,nativeSurfacePlan,resolveBodyCopyQueue,
  nativeBodyLayers,inheritBodyLayers,plusGarmentAtlas,duplicateDetail,legacyUtsAtlas} from "../../frontend/model-unity-material.js";
// Build a Unity-readable scene from the same card packet used by the V3 viewer.
// This step runs under Node, without a browser or GPU. All offsets are bytes.
import fs from "node:fs";
import path from "node:path";
import {inflateSync} from "node:zlib";
import {createHash} from "node:crypto";
import * as T from "../../frontend/vendor/model/three.js";
import {preparePreview,defaults} from "../../frontend/model-plugins.js";
import {makeRig,buildCharacter,animation} from "../../frontend/model-renderer.js";
import {createTurntable,orbitCenter} from "../../frontend/model-turntable.js";
import {createDynamics} from "../../frontend/model-physics.js";
import {createShading,linearPng} from "../../frontend/model-shading.js";
import {faceShapes,restoreEyeMaterials} from "../../frontend/model-expression.js";
import {planCharacter} from "../../frontend/model-character.js";
import {applyObjImport} from "../../frontend/model-objimport.js";
import {createPoseEffects} from "../../frontend/model-compat.js";
import {deferredTopEdits,faceMaterial,useTessellatedFabric,packageProfile} from "../../frontend/model-materials.js";

const dir=path.resolve(process.argv[2]);
// Cold launches can import the renderer while the card reader is running.
// The host publishes this one-byte signal only after all inputs are closed.
if(process.argv.includes("--await-input")){
  const signal=path.join(dir,"input.ready");
  const deadline=performance.now()+150000;
  while(!fs.existsSync(signal)){
    if(performance.now()>deadline)throw Error("Timed out waiting for scene inputs");
    await new Promise(resolve=>setTimeout(resolve,8));
  }
  if(fs.readFileSync(signal,"utf8")==="0")process.exit(0);
}
const start=performance.now();
const auditMaterials=process.env.ONION_PIPELINE_AUDIT==="1";
const read=name=>fs.readFileSync(path.join(dir,name));
const meta=JSON.parse(read("meta.json")), rawPacket=JSON.parse(read("packet.json"));
const options={...defaults,...meta.settings};
const info=meta.settings?preparePreview(meta.info,options):{...meta.info,maker:null};
const packet=info.recoveredEyes?restoreEyeMaterials(rawPacket,info):rawPacket;
if(info.compatibility?.hideExtra)packet.meshes=packet.meshes.filter(m=>m.previewPart.role!=="accessory"||m.previewPart.partIndex<20);
const buffer=b=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength);
const raw=inflateSync(Buffer.from(packet.geometryPacket.deflate,"base64"),{maxOutputLength:256<<20});
if(raw.length!==packet.geometryPacket.bytes) throw Error("Invalid geometry size");
const geo=buffer(raw), motion=packet.characterPreview.motion;
const table=createTurntable(), rig=makeRig(table.rig,motion);
const strands=new Map();
const dynamics=createDynamics(rig,motion.body.nodes,packet.characterPreview.hairColliders,packet.characterPreview,
  (chain,node,driver,proxy)=>{
    if(chain.role!=="hair"&&chain.role!=="clothes")return;
    if(!strands.has(chain))strands.set(chain,[]);
    strands.get(chain).push({node,driver,proxy});
  });
const images=new Map(packet.textures.map(t=>[t.id,t]));
let obj;
if(info.objImport?.meshes?.length){
  obj=buffer(read("obj.bin"));
  packet.meshes=applyObjImport(packet,info.objImport.meshes,obj.byteLength).meshes;
}
const materialEdits=options.materials&&info.hasMaterialEdits?JSON.parse(read("edits.json")):[];
const plan=planCharacter(packet,images,materialEdits,info,rig);
const {sources,meshes:items,report,diagnostics}=plan;
report.accessoryPhysics=plan.bindings.accessoryPhysics;
report.turnLayers=plan.bindings.turnLayers;
report.forwardPasses=[...sources.values()].filter(s=>s.passState).length;
report.inactive=diagnostics.inactive;
report.skipped=diagnostics.skipped;
report.reasons={};
for(const row of diagnostics.rows)report.reasons[row.reason]=(report.reasons[row.reason]||0)+row.count;
if(info.emblem && fs.existsSync(path.join(dir,"emblem.png"))){
  images.set("card-emblem",{id:"card-emblem",image:read("emblem.png").toString("base64")});
  for(const m of sources.values())if(/emblem/i.test(m.name)){
    const main=m.textures.find(t=>t.property==="_MainTex");
    if(main&&!main.texture)main.texture="card-emblem";
  }
}
const compat={...info.compatibility};
// Offline exports without a settings object bypass preparePreview.
if(!meta.settings&&!compat.shape?.enabled)compat.shape=null;
const pose=createPoseEffects(rig,compat.ik);
const chunks=[], textures=[], materials=[], meshes=[], ids=new Map(), unique=new Map();
let offset=0;
function write(array){
  const b=Buffer.from(array.buffer,array.byteOffset,array.byteLength);
  const begin=offset;
  chunks.push(b);offset+=b.length;
  return begin;
}
// Several material passes reference the same packet row. The packet and
// staged files are immutable for this conversion.
const resolvedTextures=new WeakMap();
function textureSource(img) {
  if(resolvedTextures.has(img))return resolvedTextures.get(img);
  const file=meta.assets[img.textureId];
  const bytes=img.image ? Buffer.from(img.image,"base64") : /^asset\d+\.bin$/.test(file)?read(file):null;
  if(!bytes)return null;
  const key=createHash("sha256").update(bytes).update(JSON.stringify([img.sampler??null,!!img.linearSource])).digest("hex");
  if(!unique.has(key)){
    if(!bytes.subarray(0,8).equals(Buffer.from("89504e470d0a1a0a","hex")))throw Error("Expected PNG");
    const width=bytes.readUInt32BE(16),height=bytes.readUInt32BE(20);
    if(!width||!height||width*height>33554432)throw Error("Invalid texture dimensions");
    unique.set(key,textures.length);
    textures.push({offset:write(bytes),size:bytes.length,width,height,uploadKey:key,sampler:img.sampler,authored:!!img.sampler,linearSource:!!img.linearSource});
  }
  const result={index:unique.get(key),width:img.width,height:img.height,
    linear:!!img.textureId&&linearPng(bytes.subarray(0,65536))};
  resolvedTextures.set(img,result);
  return result;
}
const shading=createShading(images,info,packet.globals,options.materials,1,textureSource);
const hierarchy=process.argv.includes("--hierarchy");
const joints=hierarchy?motion.body.nodes.map(({name,parent})=>({name,parent:parent??-1})):undefined;
const deltas=new Map();
const faces=faceShapes((mesh,groups)=>deltas.set(mesh,groups),items,packet.characterPreview.faceEditor),geometry=[],bones=[],boneIDs=new Map();
if(hierarchy)rig.nodes.forEach(boneID);
// MaterialEditor replaces the prefab shader after the card's slot is resolved.
// Only serialize data here. The player decides which local bundles to open.
function materialOverride(item,source,portrait=false,plan=null,body=false) {
  const part=item.previewPart;
  const profile=packageProfile(source.shader,info.game,info.kkltVersion);
  if(profile&&portrait)return null;
  if(!part||!profile&&(item.objImport||source.copied||source.insideFringe))return null;
  // Only switch a surface set to native fabric when the author requests
  // amplified normal shading. Keep metallic trim and stones on the same
  // renderer in that lighting model, including shared submesh materials.
  const relief=item.materials.some(id=>{
    const layer=sources.get(id);
    return /^KKUTS(?:alpha)?$/.test(layer?.shader)&&layer.edited?.has("_NormalMap")&&
      layer.floats?._Is_NormalMapToBase>1;
  });
  // Extrusion and authored folds require the actual tessellation pass.
  // Only enable this on a complete replacement with its own textures.
  const fabric=useTessellatedFabric(info.game,item,source)||!!(relief&&info.game==="kk"&&part.guid&&["clothes","clothesPart","accessory"].includes(part.role)&&
    /^(?:KKUTS|KKUTSalpha)$/.test(source.shader)&&source.edited?.has("_MainTex")&&
    source.edited.has("_NormalMap")&&source.textures.some(t=>t.property==="_NormalMap"&&t.texture));
  // A texture-only edit can target an existing main_alpha on an imported
  // garment. Keep native shading for its opaque cutouts.
  // Explicit render state, masks and layered hosiery keep the aligned path.
  const atlas=!portrait&&info.game==="kk"&&part.guid&&["clothes","clothesPart"].includes(part.role)&&
    ![107,108,110,111].includes(part.categoryNo)&&source.shader==="Shader Forge/main_alpha"&&
    source.sourceProfile==="main-alpha"&&!source.edited?.has("shader")&&source.edited?.has("_MainTex")&&
    source.textures.some(t=>t.property==="_MainTex"&&t.texture)&&!source.textures.some(t=>t.property==="_AlphaMask"&&t.texture)&&
    !["_ZWrite","_ZTest","_Cull","_SrcBlend","_DstBlend","_alpha","_Cutoff"].some(k=>source.edited.has(k));
  if(!profile&&!portrait&&!fabric&&!atlas&&!body&&!plan&&(!["clothes","clothesPart"].includes(part.role)||
    !source.edited?.has("shader")||[107,108].includes(part.categoryNo)))return null;
  const props=[],maps=[],base=[];
  const validProperty=name=>/^_[a-zA-Z0-9_]{1,80}$/.test(name);
  // Shader swaps take their defaults from the replacement shader. For
  // unchanged programs apply prefab values before controller tints and edits.
  const inherited=!source.edited?.has("shader");
  if(inherited){
    for(const [name,scalar] of Object.entries(source.floats||{}))
      if(validProperty(name)&&Number.isFinite(scalar)&&!source.edited?.has(name))base.push({name,scalar});
    for(const [name,color] of Object.entries(source.colors||{}))
      if(validProperty(name)&&color?.length===4&&color.every(Number.isFinite)&&!source.edited?.has(name))base.push({name,color});
  }
  const keys=new Set([...(source.shaderDefaults||[]),...(source.edited||[])]);
  for(const name of profile?.inherited||[]){
    const color=source.colors?.[name];
    if(!inherited&&!keys.has(name)&&color?.length===4&&color.every(Number.isFinite))base.push({name,color});
  }
  if(body)for(const k of ["_overcolor1","_overcolor2","_overcolor3","_tex1mask","_nip","_nipsize"])keys.add(k);
  if(info.game==="kks"&&body&&!inherited){
    for(const [name,scalar] of Object.entries({_DetailMaskScale:0,_Use_BaseAs1st:1,_Use_1stAs2nd:1,
      _SpecularPower:0,_DetailNormalMapScale:0,_Unlit_Intensity:1,_Is_SpecularToHighColor:.1}))base.push({name,scalar});
  }
  const plusAtlas=plusGarmentAtlas(info.game,part,source);
  if(plusAtlas){
    for(const k of ["_ShadowExtend","_SpecularPower"])keys.add(k);
  }
  const face=portrait&&item.name==="cf_O_face"&&/^(?:Shader Forge\/main_skin|xukmi\/SkinPlus)/.test(source.shader);
  if(face)for(const k of ["_overcolor1","_overcolor3","_linetexon","_alpha_a","_alpha_b"])keys.add(k);
  if(source.faceBlushRate!=null)keys.add("_overcolor2");
  if(portrait&&/hitomi/i.test(item.name))for(const name of ["_overcolor1","_overcolor2","_alphaTest","_shadowcolor","_rotation","_rotation1","_rotation2","_rotation3","_exppower"])keys.add(name);
  if(portrait)for(const name of ["_ShadowColor","_skinshadow","_shadowcolor","_refcolor","_ShadowExtend","_SpecularPower","_HairLength2","_rimV","_rimpower","_SpeclarHeight"])keys.add(name);
  for(const name of keys){
    if(!validProperty(name))continue;
    const color=source.colors?.[name],scalar=source.floats?.[name];
    if(Array.isArray(color)&&color.length===4&&color.every(Number.isFinite))props.push({name,color});
    else if(Number.isFinite(scalar))props.push({name,scalar});
  }
  for(const t of source.textures){
    if(!t.texture||!validProperty(t.property))continue;
    if(profile&&!profile.textures.includes(t.property))continue;
    const entry=images.get(t.texture);
    const img=entry?.imageRef?images.get(entry.imageRef):entry;
    if(!img)continue;
    try{
      const map=textureSource(img);
      if(map)maps.push({name:t.property,index:map.index,linear:map.linear,uv:[...(t.scale||[1,1]),...(t.offset||[0,0])]});
    }catch(e){console.warn("Optional texture",t.property,e.message);}
  }
  const shader=/^toon_eyew?_lod0$/.test(source.shader)?"Shader Forge/"+source.shader:source.shader;
  if(plusAtlas){
    const detail=duplicateDetail(source,maps);
    if(detail>=0)maps.splice(detail,1);
  }
  const keywords=Object.entries(source.keywordEdits||{}).filter(([name])=>/^_[a-zA-Z0-9_]{1,80}$/.test(name))
    .slice(0,128).map(([name,on])=>({name,on}));
  const initialKeywords=inherited?String(source.keywords||"").split(/\s+/).filter(validProperty).slice(0,128):[];
  if(plan?.maskDye&&!maps.some(m=>m.name==="_ColorMask"))return null;
  if((atlas||(plan&&!plan.maskDye))&&!maps.some(m=>m.name==="_MainTex"))return null;
  return {shader,fabric,base,initialKeywords,props,maps,keywords,queue:source.queue??-1,
    legacyAtlas:legacyUtsAtlas(info.game,part,source)&&maps.some(m=>m.name==="_MainTex"&&!m.linear),
    cutout:!!plan?.cutout,maskDye:!!plan?.maskDye,contour:!!plan?.contour,restoreAlpha:!!plan?.restoreAlpha,
    oldHair:portrait&&String(source.keywords).includes("_OLDHAIR_ON")};
}
function boneID(b){
  if(!boneIDs.has(b)){boneIDs.set(b,bones.length);bones.push(b);}
  return boneIDs.get(b);
}
function materialID(mat,item,source,repeated) {
  const eye=mat.userData.eyePass||0;
  const key=mat.uuid+":"+eye+":"+Number(repeated);
  if(ids.has(key))return ids.get(key);
  const data=unityMaterial(mat,source,eye,m=>m?.image?.index??-1);
  source=faceMaterial(source,item.previewPart,mat,info.blushRate);
  // The prefab's body mask contains raw values. A replacement PNG from
  // MaterialEditor is colour encoded unless it explicitly declares linear.
  const detail=mat.unityParameters?.opClothDetail?.value;
  if(item.previewPart?.role==="body"&&mat.defines.OP_NATIVE_BODY&&
     source.edited?.has("_DetailMask")&&detail?.image&&!detail.image.linear){
    const ref=source.textures.find(t=>t.property==="_DetailMask")?.texture;
    data.aligned.srgbDetail=!!images.get(ref)?.textureId;
  }
  data.alignedReason=alignedReason(info.game,item.previewPart,source,data);
  const route=nativeSurfacePlan(info.game,item.previewPart,source,data,data.alignedReason,repeated);
  const keepAligned=data.alignedReason&&!route;
  data.replacement=keepAligned||route?.contour||route?.cutout||mat.defines.OP_GARMENT_LAYER&&!packageProfile(source.shader,info.game,info.kkltVersion)?null:
    materialOverride(item,source,false,route,nativeBodyLayers(item.previewPart,source,data));
  if(auditMaterials)data.audit={
    shader:source.shader,edited:[...(source.edited||[])],keywords:source.keywords||"",
    switches:source.keywordEdits||{},maps:source.textures.filter(t=>t.texture).map(t=>t.property),
    scalars:Object.keys(source.floats||{}),colors:Object.keys(source.colors||{}),
    defines:Object.keys(mat.defines||{}),forward:source.passState
  };
  data.portrait=!keepAligned&&(data.kind===1||eye||data.face&&item.name==="cf_O_face")?materialOverride(item,source,true,route):null;
  if(data.portrait?.contour&&item.previewPart?.guid&&item.materials[item.geometry.groups[0]?.materialIndex]===source.id)
    data.portrait.faceEdge=true;
  // KK head mods can supply both apertures as groups of a single face.
  // Koikano's camera mask still needs dedicated eye renderers.
  if(eye===1&&item.name==="cf_O_face"&&info.game!=="kk")data.portrait=null;
  ids.set(key,materials.length);materials.push(data);return materials.length-1;
}
const renderers=buildCharacter(plan,shading,rig,dynamics,table,geo,obj,compat,faces,{liveEmblem:meta.liveEmblem});
for await(const {mesh,item,mats} of renderers){
  const uses=new Map();
  for(const mat of mats)uses.set(mat,(uses.get(mat)||0)+1);
  const ids=mats.map((mat,i)=>materialID(mat,item,sources.get(item.materials[i]),uses.get(mat)>1));
  geometry.push({item,mesh,ids});
}

{
  const body=geometry.find(({item})=>item.previewPart?.role==="body");
  if(body)for(const {item,ids} of geometry){
    if(item.previewPart?.role!=="clothes"||item.objImport)continue;
    ids.forEach((id,i)=>{
      const skin=materials[body.ids[0]],patch=materials[id],source=sources.get(item.materials[i]);
      inheritBodyLayers(skin,patch,source);
      if(info.game==="kk")resolveBodyCopyQueue(skin,patch,source);
    });
  }
}

// Retain the neutral mesh. The player applies all lid and mouth deltas.
const expressions={brows:[...deltas.values()].some(g=>g.brow?.size),eyes:faces.list("eye"),mouths:faces.list("mouth"),eyeOpen:info.eyesOpen??1,blink:info.blink!==false};
expressions.initialEye=faces.initialEye;
expressions.eyes=expressions.eyes.map(({image,...row})=>{
  const entry=image&&images.get(image);
  return {...row,map:entry?textureSource(entry)?.index??-1:-1};
});
const sampler=animation(motion.source,motion,rig.nodes);
const skinSpace=new T.Matrix4();
function sample(t,reset=false){
  if(!reset)pose?.restore();
  sampler(t);pose?.apply(t);table.updatePose();table.root.updateMatrixWorld(true);dynamics.step(t,reset);
}
sample(0,true);
// For stock KKS rigid irises use the actual skinned white as the neutral
// anchor. Leave other topologies and card-specific UV offsets untouched.
for(const {mesh,item} of geometry){
  if(info.game!=="kks"||mesh.isSkinnedMesh||!/^cf_Ohitomi_[LR]02$/.test(item.name)||!mesh.parent||
    mesh.geometry.attributes.position.count!==179)continue;
  const white=geometry.find(x=>x.item.name===item.name.slice(0,-2))?.mesh;
  if(white?.geometry.attributes.position.count!==107)continue;
  const box=new T.Box3().setFromObject(white,true);
  const a=box.getCenter(new T.Vector3()),b=new T.Box3().setFromObject(mesh,true).getCenter(new T.Vector3());
  const size=box.getSize(new T.Vector3());
  a.z=b.z;
  if(Math.abs(a.x-b.x)>size.x*.45||Math.abs(a.y-b.y)>size.y*.45)continue;
  const inverse=mesh.parent.matrixWorld.clone().invert();
  const shift=a.applyMatrix4(inverse).sub(b.applyMatrix4(inverse));
  mesh.matrix.premultiply(new T.Matrix4().makeTranslation(shift.x,shift.y,shift.z));
  mesh.matrixWorldNeedsUpdate=true;
  mesh.updateMatrixWorld(true);
}
const bounds=new T.Box3();
const linings=new Map();
for(const {mesh,item,ids} of geometry){
  if(!(item.eyeLayer>0))bounds.expandByObject(mesh,true);
  const g=mesh.geometry, a=g.attributes, sk=mesh.skeleton;
  const bones=(sk?.bones||[mesh]).map(boneID);
  const bind=write(new Float32Array((sk?.boneInverses||[skinSpace]).flatMap(m=>m.elements)));
  const attribute=key=>a[key]?.array?.length?write(a[key].array):-1;
  const groups=g.groups.map(({start,count,materialIndex,lining})=>{
    let material=ids[materialIndex];
    if(lining){
      if(!linings.has(material))linings.set(material,materials.push(liningSurface(materials[material]))-1);
      material=linings.get(material);
    }
    return {start,count,material,sourceSlot:materialIndex};
  });
  const part=item.previewPart;
  const stock=part && ["clothes","clothesPart","hair"].includes(part.role) && !item.objImport && !part.guid;
  const shapes=[];
  for(const [kind,rows] of Object.entries(deltas.get(mesh)||{})){
    for(const [key,row] of rows)for(const [phase,shape] of Object.entries(row)){
      if(shapes.length>=192||shape.ids.length>a.position.count||!shape.delta.every(Number.isFinite))continue;
      shapes.push({key,brow:kind==="brow",eye:kind==="eye",open:phase==="op",count:shape.ids.length,indices:write(shape.ids),positions:write(shape.delta)});
    }
  }
  // The source reader exposes additional UVs even on non-hair meshes.
  // Don't infer authored UVs from vertex count or a different head prefab.
  let eyeChannels=null;
  if(!item.objImport&&ids.some(i=>materials[i].irisProfile||materials[i].gazeSide)){
    const channel=n=>item.geometry.uv?.[n];
    if([1,2].every(n=>channel(n)?.[1]===a.position.count*8)){
      eyeChannels=(channel(3)?.[1]===a.position.count*8?[1,2,3]:[1,2]).map(n=>write(new Float32Array(geo,channel(n)[0],a.position.count*2)));
    }
  }
  const skinChannels=!item.objImport&&ids.some(i=>materials[i].kind===2&&!materials[i].face&&
    ["KKUTS","KKLT/Skin","KKLT/SkinTess"].includes(materials[i].replacement?.shader))?[2,3].map(n=>{
      const channel=item.geometry.uv?.[n];
      return channel?.[1]===a.position.count*8?write(new Float32Array(geo,channel[0],a.position.count*2)):-1;
    }):undefined;
  meshes.push({instance:item.instance,slots:groups.map(group=>group.sourceSlot),tangent:attribute("tangent"),skinChannels,
    eyeLayer:item.eyeLayer||0,eyeChannels,cast:item.shadowCastingMode!==0,receive:item.receiveShadows!==false,name:item.name,shapes,role:part?.role,slot:part?.partIndex??-1,bundle:stock?part.bundle:null,prefab:stock?part.asset:null,bones,bind,groups,count:a.position.count,position:attribute("position"),normal:attribute("normal"),
    uv:attribute("uv"),uv2:attribute(a.opHairUV?"opHairUV":"uv1"),skin:sk?attribute("skinIndex"):-1,weight:sk?attribute("skinWeight"):-1,
    indices:write(g.index.array),indexCount:g.index.count});
}
if(process.env.ONION_PREVIEW_QA==="1"&&process.env.ONION_PIPELINE_AUDIT==="1"){
  const {audit}=await import("./offline/runtime_probe.mjs");
  report.pipeline=audit(geometry,sources,materials);
}
const center=orbitCenter(rig,bounds,hierarchy?info.heel:null),size=bounds.getSize(new T.Vector3());
const height=Math.max(rig.head.getWorldPosition(new T.Vector3()).y+.24,1.25);
// The headless test host uses the same sampled pose as Unity. Measure the
// submitted triangles, including clothes and accessory meshes. Large props
// are review candidates, never a reason to delete or reposition geometry.
if(process.env.ONION_PREVIEW_QA==="1"){
  report.textureUsage={...packet.characterPreview.textureUsage,linear:textures.filter(t=>t.linearSource).length};
  report.absent=diagnostics.rows.filter(row=>!row.inactive&&!row.hint).map(({object,slot,reason,count})=>({object,slot,reason,count}));
  const qa={height,vertices:0,repairs:0,zero:0,normalized:0,invalid:0,unbound:0,rigid:[],verified:[],alerts:[],groups:[0,0,0],patterns:0,
    converted:0,held:0,turn:0,active:0};
  const p=new T.Vector3(),controllers=new Map();
  for(const {item,mesh} of geometry){
    if(item.eyeLayer>0)continue;
    const g=mesh.geometry,n=g.attributes.position.count,indices=g.index.array;
    const xyz=new Float32Array(3*n),weight=g.attributes.skinWeight?.array;
    qa.normalized+=item.geometry.normalizedWeights||0;
    qa.invalid+=item.geometry.invalidInfluences||0;
    if(item.geometry.verifiedPrefix)qa.verified.push(item.name);
    if(item.geometry.skinWeight&&!weight&&!item.objImport){
      qa.unbound++;
      qa.rigid.push({name:item.name,role:item.previewPart.role,slot:item.previewPart.partIndex});
    }
    if(weight){
      const ids=g.attributes.skinIndex.array,limit=mesh.skeleton.bones.length;
      for(let i=0;i<weight.length;i++){
        if(!Number.isFinite(weight[i])||weight[i]<0||!Number.isInteger(ids[i])||ids[i]<0||ids[i]>=limit)
          throw Error("Invalid skin influence in "+item.name);
      }
    }
    let zero=0,low=Infinity,high=-Infinity,span=0;
    for(let i=0;i<n;i++){
      mesh.getVertexPosition(i,p).applyMatrix4(mesh.matrixWorld);
      if(!Number.isFinite(p.x+p.y+p.z))throw Error("Nonfinite vertex in "+item.name);
      p.toArray(xyz,3*i);
    }
    const seen=new Set();
    for(const {start,count} of g.groups)for(let j=start;j<start+count;j+=3){
      for(let k=0;k<3;k++){
        const i=indices[j+k],a=i*3,b=indices[j+(k+1)%3]*3;
        if(weight&&!seen.has(i)&&weight[4*i]+weight[4*i+1]+weight[4*i+2]+weight[4*i+3]<=0){
          zero++;seen.add(i);
        }
        low=Math.min(low,xyz[a+1]);high=Math.max(high,xyz[a+1]);
        span=Math.max(span,(xyz[a]-xyz[b])**2+(xyz[a+1]-xyz[b+1])**2+(xyz[a+2]-xyz[b+2])**2);
      }
    }
    qa.vertices+=n;qa.repairs+=item.skinning?.repairedWeights||0;qa.zero+=zero;
    if(zero||Math.sqrt(span)>.3*height||low>height*1.07||high<-.1*height)
      qa.alerts.push({name:item.name,role:item.previewPart.role,slot:item.previewPart.partIndex,
        zero,low,high,edge:Math.sqrt(span)});
    for(const id of item.materials){
      const garment=sources.get(id)?.runtimeClothes;
      if(!garment)continue;
      qa.groups[garment.group-1]++;
      qa.patterns+=garment.patterns?.length||0;
      if(item.previewPart.role==="accessory")qa.converted++;
    }
    for(const profile of item.liveSkin?.dynamics||[]){
      controllers.set(JSON.stringify(profile.identity),profile);
    }
  }
  for(const p of controllers.values()){
    if(p.turnOnly||p.turnPeer)qa.turn++;
    else if(p.noShake||p.previewWeight===0)qa.held++;
    else qa.active++;
  }
  report.geometry=qa;
}
const extent=Math.min(height*1.25,Math.max(height*.65,size.x,size.y,size.z));
const span=Math.max(extent/.93,Math.min(height*1.5,Math.max(size.x,size.z))/.736);
const distance=span/(2*Math.tan(11.5*Math.PI/180))+.05*extent;
const duration=motion.source.duration/motion.source.speed;
// Live sessions stream a complete joint palette on every frame. Only the
// initial pose is needed before the first packet arrives. Keep the standalone
// file exporter's sampled track for players that run their own clock.
const streamed=process.argv.includes("--live");
const frames=streamed?2:Math.min(480,Math.max(2,Math.round(duration*60)));
// A native component owns a tree below one animated attachment. Keep mixed
// driver, locked-axis and cross-chain constraints with the preview solver.
const hairChains=[],garmentChains=[];
const owners=new Map(motion.body.nodes.map((n,i)=>[JSON.stringify(n.identity),i]));
const contacts=[];
if(hierarchy)for(const c of packet.characterPreview.hairColliders||[]){
  const owner=owners.get(JSON.stringify(c.owner));
  if(owner==null||!c.center||c.axis==null||c.height==null)continue;
  contacts.push({owner,axis:c.axis,inside:!!c.inside,height:c.height,radius:c.radius,
    center:[c.center[0],c.center[1],-c.center[2]]});
}
let particles=0;
for(const [chain,refs] of strands){
  const p=chain.points,driver=p[0]?.driver;
  const garment=chain.role==="clothes";
  // The preview solver has already rotated hanging sleeves into the
  // gravity frame. A second arm-local DynamicBone would undo that pose.
  if(garment&&(!hierarchy||!chain.authored||chain.drapeFrame))continue;
  if(hierarchy&&(!garment&&!chain.nativeStrand||chain.follow||chain.turnOnly||chain.axis||
     chain.collision&&!contacts.length))continue;
  if(!driver||p.length<2||particles+p.length>4096||hairChains.length+garmentChains.length>=128||
     p.some((v,i)=>v.driver!==driver||v.rest.length()>1||
     (i&&(!v.parent||v.rest.distanceTo(v.parent.rest)<.0001))))continue;
  const indices=new Map(p.map((point,index)=>[point,index]));
  const links=refs.filter(r=>r.driver===driver&&boneIDs.has(r.proxy))
    .map(r=>({slot:boneID(r.proxy),point:indices.get(r.node)}));
  if(!links.length)continue;
  particles+=p.length;
  const target=garment?garmentChains:hairChains;
  target.push({driver:boneID(driver),links,offsets:p.flatMap(v=>[v.rest.x,v.rest.y,-v.rest.z]),
    parents:p.map(v=>indices.get(v.parent)??-1),locked:p.flatMap((v,i)=>v.rotate?[]:[i]),
    parameters:p.flatMap(v=>[v.damping,v.spring,v.stiffness,v.inertia,v.radius]),
    collision:!!chain.collision,rate:chain.rate,gravity:[chain.gravity.x,chain.gravity.y,-chain.gravity.z],
    damping:p[0].damping,elasticity:p[0].spring,stiffness:p[0].stiffness,inertia:p[0].inertia,radius:p[0].radius,
    force:[chain.force.x,chain.force.y,-chain.force.z],weight:chain.weight});
}
// Native KKS lookups need the full body palette, including sleeve joints
// absent from the meshes that survived the offline reader's size limit.
const top=meta.stockTop;
const missingTop=top&&info.game==="kks"&&!packet.characterPreview.parts.some(p=>
  p.role==="clothesPart"||(p.role==="clothes"&&p.index===0));
const recovery=missingTop?{slot:top.slot,colors:top.colors.slice(0,3).flatMap(c=>c.baseColor.slice(0,3)),
  joints:[...rig.names].map(([name,node])=>({name,index:boneID(node)}))}:null;
if(recovery){
  report.pendingTop=diagnostics.rows.filter(r=>r.object===1&&r.slot===0&&!r.inactive)
    .map(({reason,indices})=>({reason,indices}));
  recovery.edits=[];
  for(const edit of deferredTopEdits(materialEdits)){
    const row={name:edit.name,property:edit.property,index:edit.index,map:-1};
    if(edit.kind==="color")row.tint=edit.value;
    if(edit.kind==="float")row.scalar=edit.value;
    if(edit.kind==="texture"){
      if(edit.texture!=null){
        try{
          const img=textureSource({textureId:edit.texture});
          if(!img)continue;
          row.map=img.index;row.linear=img.linear;
        }catch{continue;}
      }
      if(edit.offset)row.offset=edit.offset;
      if(edit.scale)row.scale=edit.scale;
    }
    recovery.edits.push(row);
  }
}
const driven=[];
const palette=bones.map((bone,index)=>{
  if(!hierarchy)return bone.matrixWorld;
  if(index<joints.length||!bone.isBone)return bone.matrix;
  const driver=boneIDs.get(bone.userData.driver);
  if(driver==null||driver>=joints.length)throw Error("Missing physics driver");
  driven.push({index,driver});
  return bone.userData.correction;
});
const tracks=new Float32Array(frames*bones.length*10);
const pos=new T.Vector3(),rot=new T.Quaternion(),scale=new T.Vector3();
let at=0;
for(let f=0;f<frames;f++){
  if(f&&!streamed)sample(f*duration/frames);
  for(const transform of palette){
    transform.decompose(pos,rot,scale);
    tracks.set([pos.x,pos.y,-pos.z,-rot.x,-rot.y,rot.z,rot.w,scale.x,scale.y,scale.z],at);
    at+=10;
  }
}
if(!tracks.every(Number.isFinite))throw Error("Invalid sampled transforms");
const clip=write(tracks);
const globals=packet.globals?.values||{},ramp=images.get(packet.globals?.textures?._RampG);
const lighting={ramp:ramp?textureSource(ramp)?.index??-1:-1,ambient:globals._ambientshadowG,
  ramps:(packet.globals?.ramps||[]).map(({texture})=>{
    const image=images.get(texture);
    return image?textureSource(image)?.index??-1:-1;
  }),
  line:globals._LineColorG,width:globals._linewidthG,shaderType:info.graphics?.shaderType??-1};
fs.writeFileSync(path.join(dir,"scene.bin"),Buffer.concat(chunks));
const scene={format:2,heel:hierarchy?info.heel:undefined,rig:joints,driven,physicsSettings:meta.settings?.physicsSettings,game:info.game,sourceGame:info.sourceGame,outfit:info.outfit,outfitCount:info.outfits,hideGlints:!!info.hideEyeHighlight,sourceHash:packet.characterPreview.id,emblemBundle:meta.liveEmblem,emblemName:info.emblem,title:info.title,center:[center.x,center.y,-center.z],distance,frames,clip,duration,boneCount:bones.length,
  bodyDynamics:hierarchy?packet.characterPreview.bodyDynamics:undefined,garmentChains,
  textures,materials,meshes,lighting,hairChains,contacts,recovery,expressions,bytes:offset,parseMs:meta.parseMs,stageMs:meta.stageMs,convertMs:Math.round(performance.now()-start),report};
if(compat.garments)report.garmentLayers=[...shading.appliedGarments];
fs.writeFileSync(path.join(dir,"scene.json"),JSON.stringify(scene));
console.log(JSON.stringify({...scene,expressions:[expressions.eyes.length,expressions.mouths.length],recovery:recovery?.slot,hairChains:hairChains.length,textures:textures.length,materials:materials.length,meshes:meshes.length}));
