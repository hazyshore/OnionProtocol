import {sortDraws} from "./model-draw-state.js";
import {unityCanvas} from "./model-unity-frame.js";
import {nativeSurface} from "./model-surface.js";
import {encodeUnityClip} from "./model-motion.js";
import * as T from "./vendor/model/three.js";

import {createDynamics} from "./model-physics.js";
import {createTurntable,orbitCenter,poseBounds,shoePivot} from "./model-turntable.js";
import {fitShoePose} from "./model-shoe-fit.js";
import {createFraming,previewPacer} from "./model-framing.js";
import {createMmdDance,mmdExpression} from "./model-mmd-rig.js";
import {shotAt} from "./model-vmd.js";
import {createPartGroups,hiddenGarments,convertedBra,environment,partGroup,previewGamut} from "./model-environment.js";
import {fitSleeves,fitOverInner,separateLining,fitSailorTie} from "./model-clothing.js";
import {unityTextureHeaders} from "./model-unity-textures.js";
import {createShading} from "./model-shading.js";
import {particleClock} from "./model-particles.js";
import {createPostFX,previewLookup} from "./model-postfx.js";
import {planCharacter} from "./model-character.js";
import {createMaterialSession} from "./model-material-session.js";
import {createEyeTracking} from "./model-eye-tracking.js";
import {faceShapes,browOpenness,irisVisibility,lidOpenness,makerLidOpenness,gazeRates,irisMotion,restoreEyeMaterials,facialTimeline} from "./model-expression.js";
import {applyObjImport} from "./model-objimport.js";
import {applyShape,createPoseEffects} from "./model-compat.js";

const matrix = data => new T.Matrix4().fromArray(data);
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
// ABMX may collapse a skirt joint along one axis. Keep the flattened
// silhouette while preserving an invertible bind matrix and a finite TRS.
export const jointScale = n => Math.abs(n)<1e-6 ? (n<0?-1e-6:1e-6) : n;

async function geometryBytes(packet) {
  if (!packet?.deflate || packet.bytes > 256 * 1024 * 1024) throw Error("不支持的模型网格数据");
  const compressed = Uint8Array.fromBase64 ? Uint8Array.fromBase64(packet.deflate)
    : Uint8Array.from(atob(packet.deflate), c => c.charCodeAt(0));
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("deflate"));
  const bytes = await new Response(stream).arrayBuffer();
  if (bytes.byteLength !== packet.bytes) throw Error("模型网格数据不完整");
  return bytes;
}

// Unity stores streamed polynomial curves, dense samples and constants in one channel space.
export function animation(source, rig, nodes) {
  const table = new Map(rig.bindingTable);
  const tracks = [];
  let offset = 0;
  for (const [hash, type] of source.bindings) {
    const index = table.get(hash);
    if (nodes[index]) {
      const base=rig.body.nodes[index], rest=rig.body.restNodes[index];
      let adjustment;
      if (type===2 && rig.modifiers?.[base.name]?.rotation) {
        const orientation=([x,y,z,w])=>new T.Quaternion(x,-y,-z,w).normalize();
        adjustment=orientation(rest.rotation).invert().multiply(orientation(base.rotation));
      }
      tracks.push({bone:nodes[index],index,type,offset,base,rest,adjustment});
    }
    offset += type === 2 ? 4 : 3;
  }
  const {stream, dense, constant} = source;
  const channels = new Float32Array(offset);
  channels.set(constant, stream.length + dense.count);
  const phase=time=>(time*source.speed%source.duration)+source.start;
  function evaluate(time){
    const t=phase(time);
    for (let i = 0; i < stream.length; i++) {
      const keys = stream[i];
      let lo = 0, hi = keys.length;
      while (lo + 1 < hi) {
        const mid = (lo + hi) >> 1;
        if (keys[mid][0] <= t) lo = mid;
        else hi = mid;
      }
      const [at,a,b,c,d] = keys[lo], x = at < -1e10 ? 0 : t - at;
      channels[i] = ((a*x + b)*x + c)*x + d;
    }
    const frame = clamp((t - dense.begin) * dense.rate, 0, dense.frames - 1);
    const start = Math.floor(frame), mix = frame - start;
    for (let i = 0; i < dense.count; i++) {
      const a = dense.values[start*dense.count+i], b = dense.values[Math.min(start+1,dense.frames-1)*dense.count+i];
      channels[stream.length+i] = a + (b-a)*mix;
    }
    for (const {bone,type,offset:i,base,rest,adjustment} of tracks) {
      const x=channels[i], y=channels[i+1], z=channels[i+2];
      // Mirror the X axis to match the exported right-handed geometry.
      if (type===2) bone.quaternion.set(x,-y,-z,channels[i+3]).normalize();
      if (adjustment) bone.quaternion.multiply(adjustment);
      if (type===1) {
        const p=base.position, r=rest.position;
        bone.position.set(-(x+p[0]-r[0]),y+p[1]-r[1],z+p[2]-r[2]);
      }
      if (type===3) {
        const s=base.scale, r=rest.scale;
        bone.scale.set(jointScale(x*s[0]/(r[0]||1)),jointScale(y*s[1]/(r[1]||1)),jointScale(z*s[2]/(r[2]||1)));
      }
    }
  }
  evaluate.phase=phase;
  evaluate.encode=effects=>encodeUnityClip(source,tracks,effects);
  return evaluate;
}

// The KK eye targets live in a separate shaped head hierarchy. Looking from
// the head pivot would put the camera above the eyes for a straight-on shot.
export function eyeOrigin(data){
  if(!data?.headNodes||!data.eyes?.length)return null;
  const positions=[];
  for(let index of data.eyes){
    const point=new T.Vector3();
    for(let depth=0;index>=0;depth++){
      const n=data.headNodes[index];
      if(!n||depth>64||!n.position||!n.rotation||!n.scale)return null;
      point.multiply(new T.Vector3().fromArray(n.scale));
      point.applyQuaternion(new T.Quaternion().fromArray(n.rotation));
      point.add(new T.Vector3().fromArray(n.position));
      index=n.parent;
    }
    positions.push(point);
  }
  const center=new T.Vector3();
  for(const p of positions)center.add(p);
  center.multiplyScalar(1/positions.length);
  center.x*=-1;
  return center.toArray().every(Number.isFinite)&&center.length()<.5?center:null;
}

export function makeRig(scene, rig) {
  const nodes=[], names=new Map();
  // Keep the head's local hierarchy in the streamed palette. The reader's
  // bind matrices already include its authored pose, so the new inverses
  // cancel that pose at rest and only move the mesh when a slider changes.
  if(rig.sculptHead&&rig.head?.nodes?.length&&!rig.sculptOffset){
    const pivot=rig.body.nodes.findIndex(n=>n.name==="cf_s_head");
    if(pivot>=0){
      const start=rig.sculptOffset=rig.body.nodes.length;
      for(const n of rig.head.nodes){
        const item={...n,name:"@face/"+n.name,parent:n.parent<0?pivot:start+n.parent};
        rig.body.nodes.push(item);
        rig.body.restNodes.push(item);
      }
    }
  }
  for (const item of rig.body.nodes) {
    const bone = new T.Bone();
    bone.name=item.name;
    const [x,y,z,w] = item.rotation;
    bone.position.fromArray(item.position);
    bone.position.x *= -1;
    bone.scale.fromArray(item.scale.map(jointScale));
    bone.quaternion.set(x,-y,-z,w);
    (nodes[item.parent] || scene).add(bone);
    names.set(item.name,bone);
    nodes.push(bone);
  }
  scene.updateMatrixWorld(true);
  const inverse = new Map(nodes.map(n=>[n,n.matrixWorld.clone().invert()]));
  const head = names.get("cf_s_head") || names.get("cf_j_head");
  return {nodes,names,inverse,head,root:scene};
}

// Body-bound accessories use the character skeleton. Their serialized rest
// pose can include a hip offset, so use the source mesh and its bind matrices
// together and do not apply the ordinary head attachment a second time.
export function accessorySkeleton(b,rig,data,buffer,count) {
  if(!b||!data.skinIndex||!data.skinWeight||data.skinIndex[1]!==count*16||
     data.skinWeight[1]!==count*16||count>65536||b.joints.length!==b.bind.length||b.joints.length>256)return;
  const bones=b.joints.map(name=>rig.names.get(name));
  const ids=new Float32Array(buffer,data.skinIndex[0],count*4);
  const weights=new Float32Array(buffer,data.skinWeight[0],count*4);
  for(let i=0;i<ids.length;i++){
    if(!Number.isInteger(ids[i])||ids[i]<0||ids[i]>=bones.length||!Number.isFinite(weights[i])||
       (weights[i]>0&&!bones[ids[i]]))return;
  }
  if(!b.bind.every(m=>m?.length===16&&m.every(x=>Number.isFinite(x)&&Math.abs(x)<1000)))return;
  function decode(text){
    if(typeof text!=="string"||text.length!==count*16)return;
    const raw=atob(text);
    if(raw.length!==count*12)return;
    const values=new Float32Array(Uint8Array.from(raw,c=>c.charCodeAt(0)).buffer);
    if(values.every(Number.isFinite))return values;
  }
  const position=decode(b.position), normal=decode(b.normal);
  if(position&&normal)return {position,normal,bones:bones.map(x=>x||rig.head),bind:b.bind.map(matrix)};
}

export function modelMesh(item, materials, buffer, rig, dynamics) {
  const g = new T.BufferGeometry(), data = item.geometry;
  function attribute(name, range, width) {
    if (!range) return;
    const [offset,size]=range;
    const array = new Float32Array(buffer,offset,size/4);
    g.setAttribute(name,new T.BufferAttribute(array,width));
  }
  attribute("position",data.position,3);
  attribute("normal",data.normal,3);
  attribute("uv",data.uv?.[0],2);
  // Skin shaders address local overlays with secondary coordinates. Falling
  // back to UV0 can project the overlay onto unrelated parts of the atlas.
  const partRole=item.previewPart?.role;
  const secondary=partRole==="head"?materials.some(m=>m.defines?.OP_FACE):
    (partRole==="body"||partRole==="clothes")&&materials.some(m=>m.defines?.OP_SKIN);
  if(secondary&&data.uv?.[1]?.[1]===g.attributes.position.count*8)attribute("uv1",data.uv[1],2);
  // Preserve the authored tangent frame across mirrored UV seams. Imported
  // meshes without a valid frame keep Three's derivative-based fallback.
  if (data.tangent?.[1]===g.attributes.position.count*16) {
    attribute("tangent",data.tangent,4);
    const a=g.attributes.tangent.array;
    for (let i=0;i<a.length;i+=4) {
      const lengthSq=a[i]*a[i]+a[i+1]*a[i+1]+a[i+2]*a[i+2];
      if (!(lengthSq>.01 && lengthSq<4 && Math.abs(a[i+3])>.5)) {
        g.deleteAttribute("tangent");
        break;
      }
    }
  }
  if (materials.some(m=>m.defines.OP_HAIR)) attribute("opHairUV",data.uv?.[1] || data.uv?.[0],2);
  g.setIndex(new T.BufferAttribute(new Uint32Array(buffer,data.index[0],data.index[1]/4),1));
  for (const group of data.groups) g.addGroup(group.start, group.count, group.materialIndex);
  if (item.recalculateNormals || !g.getAttribute("normal")) g.computeVertexNormals();
  const transform = matrix(item.matrix);
  const skin = item.liveSkin;
  const garment=accessorySkeleton(item.bodyBinding,rig,data,buffer,g.attributes.position.count);
  if(garment){
    g.setAttribute("position",new T.BufferAttribute(garment.position,3));
    g.setAttribute("normal",new T.BufferAttribute(garment.normal,3));
    if(item.recalculateNormals)g.computeVertexNormals();
    attribute("skinIndex",data.skinIndex,4);
    attribute("skinWeight",data.skinWeight,4);
    const mesh=new T.SkinnedMesh(g,materials);
    mesh.bind(new T.Skeleton(garment.bones,garment.bind),new T.Matrix4());
    mesh.frustumCulled=false;
    return mesh;
  }
  const head = ["hair","head"].includes(item.previewPart.role) || skin?.domain==="head" || item.runtimeAttachment?.domain==="head";
  const anchor = rig.names.get(item.runtimeAttachment?.joint) || (head ? rig.head : rig.names.get("cf_j_hips"));
  if (!skin || !data.skinIndex) {
    const mesh=new T.Mesh(g,materials);
    const local=rig.inverse.get(anchor).clone().multiply(transform);
    // Converted clothing can carry the full body bind translation in addition
    // to a neck attachment. Rebase only when it matches the rig's hip origin.
    const hips=rig.names.get("cf_j_hips");
    if (item.renderer==="SkinnedMeshRenderer" && item.skinning?.mode==="serialized-rest-pose" &&
        item.runtimeAttachment?.domain==="body" && hips &&
        new T.Vector3().setFromMatrixPosition(local).distanceTo(hips.position)<1e-4) {
      local.premultiply(new T.Matrix4().makeTranslation(-hips.position.x,-hips.position.y,-hips.position.z))
        .premultiply(hips.matrixWorld).premultiply(rig.inverse.get(anchor));
    }
    mesh.applyMatrix4(local);
    anchor.add(mesh);
    return mesh;
  }
  attribute("skinIndex",data.skinIndex,4);
  attribute("skinWeight",data.skinWeight,4);
  const sculpt=skin.domain==="head"&&item.previewPart.role==="head";
  const bones=skin.joints.map(name => (sculpt&&rig.names.get("@face/"+name))||rig.names.get(name)||anchor);
  // The per-renderer palette contains the card's shaped bind pose. Keep it when changing clips.
  const inverses=bones.map((bone,i)=>rig.inverse.get(bone).clone().multiply(transform).multiply(matrix(skin.matrices[i])));
  const mesh=new T.SkinnedMesh(g,materials);
  const skirt=item.previewPart.categoryNo===106 || /skirt/i.test(item.name);
  const group=partGroup(item.previewPart);
  const role=item.previewPart.role==="accessory" && group!=="accessories" ? (group==="hair"?"hair":"clothes") : null;
  mesh.bind(new T.Skeleton(dynamics.bind(skin,bones,anchor,skirt,role),inverses),new T.Matrix4());
  if(item.fitOverInner)fitOverInner(mesh,skin,rig,item.fitOverInner);
  mesh.frustumCulled=false;
  return mesh;
}

// Construct the same shaped mesh, material slots and physical bindings in
// both hosts. Only the WebGL fallback needs separate shadow-only objects.
export async function* buildCharacter(plan,shading,rig,dynamics,table,buffer,objects,compat,faces,options={}){
  const {sources,meshes}=plan;
  shading.setupEyes(meshes,sources);
  const sleeves=[],ties=[];
  let sailorShirt;
  for(const item of meshes){
    if(item.shadowCastingMode===3&&!options.shadows)continue;
    if(/emblem|noseline/i.test(item.name)&&!(options.liveEmblem&&/emblem/i.test(item.name))&&
       !item.materials.some(id=>sources.get(id)?.textures.some(t=>t.property==="_MainTex"&&t.texture)))continue;
    const part=item.previewPart,mats=[];
    for(const id of item.materials)mats.push(await shading.material(sources.get(id),part,item.name));
    const mesh=modelMesh(item,mats,item.objImport?objects:buffer,rig,dynamics);
    if(!item.objImport&&["clothes","clothesPart","accessory"].includes(part.role)&&mesh.geometry.groups.length>1)
      separateLining(mesh.geometry,item.materials.map(id=>sources.get(id)));
    mesh.userData.instance=item.instance;
    mesh.userData.sourceName=item.name;
    mesh.userData.previewPart=part;
    const shaped=applyShape(mesh,item,rig,compat.shape);
    if(part.role==="clothesPart"&&mesh.isSkinnedMesh&&item.liveSkin&&!item.objImport&&item.shadowCastingMode!==3){
      if(part.categoryNo===200&&part.guid&&!/emblem/i.test(item.name)&&
         (!sailorShirt||mesh.geometry.index.count>sailorShirt.geometry.index.count))sailorShirt=mesh;
      if(part.categoryNo===202)ties.push({mesh,skin:item.liveSkin});
    }
    if(mesh.isSkinnedMesh&&part.role==="clothesPart"&&[210,211].includes(part.categoryNo)&&
       !/emblem/i.test(item.name)&&item.shadowCastingMode!==3)
      sleeves.push({mesh,skin:item.liveSkin,outer:part.categoryNo===211});
    faces.add(item,mesh,buffer);
    table.add(mesh);
    yield {mesh,item,mats,part,shaped};
  }
  fitSleeves(sleeves,rig);
  if(sailorShirt)for(const {mesh,skin} of ties)fitSailorTie(sailorShirt,mesh,skin);
}

function groundShadow() {
  const material=new T.ShaderMaterial({
    transparent:true, depthWrite:false, side:T.DoubleSide,
    vertexShader:`
      varying vec2 spot;
      void main() {
        spot = uv*2.0-1.0;
        gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0);
      }
    `,
    fragmentShader:`
      varying vec2 spot;
      void main() {
        float r = dot(spot,spot);
        gl_FragColor = vec4(.03,.07,.13,.19*exp(-r*5.)+.25*exp(-r*29.));
        #include <colorspace_fragment>
      }
    `
  });
  const plane=new T.Mesh(new T.PlaneGeometry(1,1),material);
  plane.rotation.x=-Math.PI/2;
  return plane;
}

// A card's chosen emblem is a separate Texture2D. Decode the selected stock
// asset with the same local Unity reader used by the repository thumbnails.
async function loadEmblem(info) {
  const response=await fetch("/model/data?asset=emblem&id="+encodeURIComponent(info.id),{cache:"no-store"});
  if (!response.ok) return null;
  const bytes=await response.arrayBuffer();
  const worker=new Worker("vendor/modthumb/worker.js",{type:"module"});
  let timeout;
  try {
    return await new Promise(resolve=>{
      timeout=setTimeout(()=>resolve(null),6000);
      worker.onmessage=event=>resolve(event.data);
      worker.onerror=()=>resolve(null);
      worker.postMessage({bytes,names:[info.emblem]},[bytes]);
    });
  } finally {
    clearTimeout(timeout);
    worker.terminate();
  }
}

// Unity Euler angles use Z-X-Y order. Mirror the same axis as the
// regular animation sampler and keep the card's scale and proportions.
export function applyStudioPose(pose,rigData,rig){
  if(pose.base){
    const clip=pose.base;
    animation(clip,rigData,rig.nodes)(clamp(pose.time,0,.999999)*clip.duration/(clip.speed||1));
  }
  const axes=[new T.Vector3(1,0,0),new T.Vector3(0,1,0),new T.Vector3(0,0,1)];
  const q=new T.Quaternion(),toRadians=Math.PI/180;
  let count=0;
  for(const {name,rot} of pose.rotations){
    const bone=rig.names.get(name);
    if(!bone)continue;
    bone.quaternion.setFromAxisAngle(axes[1],-rot[1]*toRadians)
      .multiply(q.setFromAxisAngle(axes[0],rot[0]*toRadians))
      .multiply(q.setFromAxisAngle(axes[2],-rot[2]*toRadians)).normalize();
    count++;
  }
  return count;
}

export async function createViewer(canvas, packet, info, useEdits=true, unityOnly=true) {
  if(info.recoveredEyes)packet=restoreEyeMaterials(packet,info);
  const [buffer,lookup]=await Promise.all([geometryBytes(packet.geometryPacket),previewLookup(info.id)]);
  const rigData=packet.characterPreview.motion;
  if (!rigData?.body?.nodes || !rigData.source) throw Error("游戏目录中缺少可用的角色骨骼或动作资源");
  const display=unityOnly?unityCanvas(canvas):null;
  const renderer=display?null:new T.WebGLRenderer({canvas,antialias:true,alpha:true,stencil:true});
  if(renderer){
    renderer.setOpaqueSort(sortDraws);renderer.setTransparentSort(sortDraws);
    renderer.setPixelRatio(Math.min(devicePixelRatio,2));
    renderer.shadowMap.enabled=true;
    renderer.shadowMap.type=T.PCFShadowMap;
  }
  const scene=new T.Scene(), camera=new T.PerspectiveCamera(28,1,0.06,30);
  const light=new T.DirectionalLight(0xffffff,1.55);
  const keyDirection=new T.Vector3();
  light.castShadow=true;
  light.shadow.mapSize.set(1024,1024);
  Object.assign(light.shadow.camera,{near:.1,far:7,top:1.25,bottom:-1.25,left:-1.25,right:1.25});
  light.shadow.camera.updateProjectionMatrix();
  light.shadow.normalBias=.003;
  light.shadow.bias=-.00025;
  light.target.position.y=.85;
  light.position.set(-1.4,2.65,2.4);
  scene.add(light.target);
  const sky=new T.HemisphereLight(0xffffff,0xeeeef1,2.25);
  const groundTint=sky.groundColor.clone();
  scene.add(light,sky);
  const table=createTurntable();
  scene.add(table.root);
  const rig=makeRig(table.rig,rigData);
  const compat=info.compatibility||{};
  const poseEffects=createPoseEffects(rig,compat.ik);
  const extraSlots=new Set(), compatStats={};
  const dynamics=createDynamics(rig,rigData.body.nodes,packet.characterPreview.hairColliders,packet.characterPreview);
  const images=new Map(packet.textures.map(t=>[t.id,t]));
  const describeTexture=unityTextureHeaders(info.id);
  const shading=createShading(images,info,packet.globals,useEdits,renderer?.capabilities.getMaxAnisotropy()??1,display?describeTexture:null);
  const post=renderer?createPostFX(renderer,lookup):null, focusPoint=new T.Vector3();
  const restUp=new T.Vector3(0,1,0).transformDirection(rig.inverse.get(rig.head));
  let surface, shown=true, lightingOptions, openness=1,browOpen=1,dance,player;
  const movie=new T.PerspectiveCamera(30,1,.005,100),flat=new T.OrthographicCamera(-1,1,1,-1,.005,100);
  function renderCamera(){
    if(!player?.useCamera)return camera;
    const shot=shotAt(player.shots,time*30,dance.unit);
    const lens=shot.ortho?flat:movie;
    lens.aspect=camera.aspect;lens.fov=shot.fov;
    const shift=camera.projectionMatrix.elements[8];
    if(shot.ortho){
      const w=shot.ortho*lens.aspect;
      flat.left=w*(shift-1);flat.right=w*(shift+1);
      flat.top=shot.ortho;flat.bottom=-shot.ortho;
    }
    lens.updateProjectionMatrix();
    if(!shot.ortho){
      lens.projectionMatrix.elements[8]=shift;
      lens.projectionMatrixInverse.copy(lens.projectionMatrix).invert();
    }
    lens.userData.vmd={ortho:shot.ortho,shift};
    lens.position.copy(shot.p).sub(dance.travel).applyMatrix4(table.root.matrix);
    lens.quaternion.copy(table.root.quaternion).multiply(shot.q);
    return lens;
  }
  const particleTime=particleClock();
  let photoTime=0;
  let stagingMaterials=false;
  function draw(presentAt=0) {
    if(stagingMaterials)return;
    shading.opSeconds.value=time;
    shading.orientHair(restUp,rig.head.matrixWorld,table.root.matrix);
    // Keep focus on the face when turning the character or changing clips.
    const lens=renderCamera();
    if(makerLens&&lightingOptions)
      light.position.copy(keyDirection).applyQuaternion(lens.quaternion).add(light.target.position);
    expression(time,lens);
    lens.updateMatrixWorld();
    focusPoint.setFromMatrixPosition(rig.head.matrixWorld).applyMatrix4(table.root.matrix).applyMatrix4(lens.matrixWorldInverse);
    if (surface) {
      // Unity evaluates the original clip curves. Include the fraction
      // between solver ticks without speeding up the 60 Hz physics.
      const motionTime=surface.smoothMotion&&sample?.encode?time+elapsed*speed:time;
      surface.request({playing:speed!==0,camera:lens,floor,hairUp:shading.hairUp,root:table.root,eyeShape:shownEye,mouthShape:shownMouth,openness,browOpen,lips:shownLips,lightingOptions,irisShift,time:motionTime,mix:expressionMix,physics:dynamics.stream(),
        presentAt,photoTime,particles:particleTime.frame(lightingOptions.particles,lens===camera?camera.position.distanceTo(target):-focusPoint.z),
        motion:sample?.encode?sample:null,poseEffects,shoePose});
      if (surface.ready||surface.waiting) return;
    }
    if(display)return;
    if(!surface&&canvas.closest("[data-unity-pending],[data-unity-error]"))return;
    const hidden=meshes.filter(m=>m.visible&&m.userData.meHidden);
    for(const mesh of hidden)mesh.visible=false;
    try{post.draw(scene,lens,-focusPoint.z);}
    finally{for(const mesh of hidden)mesh.visible=true;}
  }
  const materialSession=createMaterialSession(shading,draw,info.blushRate);
  async function renderMaterials(changes,capture){
    // Publish all linked slots together, without rendering partial variants.
    stagingMaterials=true;
    try{
      for(const [group,rows] of changes)await materialSession.apply(group,rows);
    }finally{stagingMaterials=false;}
    if(disposed||!shown||display&&!surface?.ready)return null;
    const version=materialSession.version;
    draw();
    if(surface&&!await surface.waitForMaterial(version))return null;
    if(disposed||version!==materialSession.version||!shown)return null;
    return capture?capture():true;
  }
  materialSession.texture=id=>{
    const entry=images.get(id),image=entry?.imageRef?images.get(entry.imageRef):entry;
    return image?describeTexture(image):null;
  };
  let materialReport,edits=[];
  const objStats={meshes:0,vertices:0,triangles:0};
  const meshes=[], faceController=faceShapes(null,packet.meshes,packet.characterPreview.faceEditor), floor=groundShadow();
  const irises=irisVisibility();
  const accessories=new Map(), hairMeshes=[], trialHeadwear=[], parts=createPartGroups();
  const keptHair=new Set(info.trialHair), suitHeadwear=new Set(info.trialHeadwear);
  let eyeShape="def", mouthShape="def", lips=0;
  let shownEye,shownMouth,shownLips,expressionMix;
  const timeline=facialTimeline();
  let eyeOpen=info.eyesOpen??1, blink=info.blink;
  const eyeControl=packet.characterPreview.faceEditor?.eyeControl;
  const gazeData=packet.characterPreview.gaze;
  const gaze=gazeData?.states?.[info.eyesLook]??gazeData?.states?.[gazeData.pattern??0];
  const makerLens=info.game==="kk";
  // A KK or KKS lookup belongs to its own installation. Never apply a
  // second display transform on top of a recognized saturation profile.
  const makerGrade=!!lookup&&(makerLens||info.game==="kks"&&info.graphics?.grade!=null);
  const eyeCenter=gazeData?eyeOrigin(gazeData):null;
  const eyeData=packet.characterPreview.gaze;
  const tracker=createEyeTracking(eyeData,gaze);
  const pupils=eyeCenter&&(gaze?.lookType===1||tracker)&&Number.isFinite(gaze.bendingMultiplier)&&
    Number.isFinite(gaze.maxAngleDifference)&&eyeData.eyes.length===2?
    eyeData.eyes.map((index,i)=>({
      origin:eyeOrigin({...eyeData,eyes:[index]}).sub(eyeCenter),
      profile:packet.materials.find(m=>m.runtimeGaze?.side===i)?.runtimeGaze,
      neutral:gazeRates(gaze,0,0,i===1)
    })):null;
  let irisShift=pupils?.some(p=>p.profile)?new Float32Array(4):null;
  const gazeSides=new Set();
  const gazePoint=new T.Vector3(),gazePointScale=new T.Vector3(),headWorld=new T.Matrix4(),headRotation=new T.Quaternion();
  function expression(t,lens) {
    const face=player&&mmdExpression(player.expressions,t);
    shownEye=face?.eye||eyeShape;shownMouth=face?.mouth||mouthShape;
    const event=timeline.sample(t,speed!==0,blink,shownEye,shownMouth);
    expressionMix=event.mix;
    shownLips=Math.max(lips,face?.lips||0);
    let horizontal=0,vertical=0,tracking;
    if(lens&&(gaze?.lookType===1||tracker)){
      headWorld.multiplyMatrices(table.root.matrix,rig.head.matrixWorld);
      if(tracker){
        const angles=tracker(headWorld,lens.position);
        irisShift?.fill(0);
        for(let i=0;i<2;i++){
          const [h,v]=angles[i];
          const rate=timeline.gazeForFace(gaze,h,v,i===1);
          if(!i)tracking=rate;
          if(irisShift&&gazeSides.has(i+1)){
            const {profile,neutral}=pupils[i];
            irisShift.set(irisMotion(profile,[rate[0],tracking[1]],neutral),2*i);
          }
        }
        if(irisShift)shading.orientEyes(irisShift);
      }else{
        headWorld.decompose(gazePoint,headRotation,gazePointScale);
        if(eyeCenter)gazePoint.copy(eyeCenter).applyMatrix4(headWorld);
        gazePoint.subVectors(lens.position,gazePoint).applyQuaternion(headRotation.invert());
        horizontal=Math.atan2(gazePoint.x,gazePoint.z)*180/Math.PI;
        vertical=Math.atan2(gazePoint.y,Math.hypot(gazePoint.x,gazePoint.z))*180/Math.PI;
        if(irisShift){
          irisShift.fill(0);
          if(Math.abs(horizontal)<gaze.hAngleLimit&&Math.abs(vertical)<gaze.vAngleLimit){
            const target=gazePoint.divide(gazePointScale);
            if(eyeData.correct)target.z=Math.max(.5,target.z);
            const yaw=Math.atan2(target.x,target.z);
            let leftVertical=0;
            for(const [i,{origin,profile,neutral}] of pupils.entries()){
              const spacing=eyeData.correct?(i?-1:1)*(eyeData.separation||0):0;
              const x=target.x+spacing*Math.cos(yaw)-origin.x;
              const z=target.z-spacing*Math.sin(yaw)-origin.z;
              const h=-Math.atan2(x,z)*180/Math.PI;
              const v=Math.atan2(target.y-origin.y,Math.hypot(x,z))*180/Math.PI;
              const rates=timeline.gaze(gaze,h,v,i===1);
              if(i===0){horizontal=h;vertical=v;tracking=rates;}
              if(gazeSides.has(i+1))irisShift.set(irisMotion(profile,[rates[0],i?leftVertical:rates[1]],neutral),2*i);
              if(i===0)leftVertical=rates[1];
            }
          }else{
            // Outside the tracking cone EyeLookCalc returns to forward.
            for(const [i,{profile,neutral}] of pupils.entries()){
              const rates=timeline.gaze(gaze,0,0,i===1);
              if(gazeSides.has(i+1))irisShift.set(irisMotion(profile,rates,neutral),2*i);
              if(!i)tracking=rates;
            }
            if(speed!==0)horizontal=vertical=0;
          }
          shading.orientEyes(irisShift);
        }
      }
    }
    const blinkRate=Math.min(event.open,1-(face?.blink||0));
    const lid=tracker?makerLidOpenness(eyeControl,eyeOpen,blink,blinkRate,tracking):
      lidOpenness(eyeControl,gaze,eyeOpen*blinkRate,horizontal,vertical,tracking);
    openness=faceController.eyeRate(shownEye,lid);
    browOpen=browOpenness(packet.characterPreview.faceEditor?.browControl,blinkRate);
    faceController.update(shownEye,shownMouth,openness,shownLips,expressionMix,browOpen);
    irises.update(faceController.hasEyelids,openness);
  }
  const tick=1/60;
  let elapsed=0;
  const height=Math.max(rig.head.getWorldPosition(new T.Vector3()).y+0.24,1.25);
  const center=new T.Vector3(), face=new T.Vector3();
  let bareCenter,shoeCenter,pivot,shoePose=null,autoHeel=null;
  function setShoePose(value){
    shoePose=value;
    shoeCenter=pivot((shoePose??info.heel)?.leg);
  }
  let extent=height;
  const size=new T.Vector3();
  const pacer=previewPacer();
  let raf=null, last, time=0, speed=1, sample, disposed=false;
  const reset=()=>{
    for (const [i,n] of rig.nodes.entries()) {
      const item=rigData.body.nodes[i];
      n.position.fromArray(item.position);
      n.position.x*=-1;
      n.scale.fromArray(item.scale.map(jointScale));
      const [x,y,z,w]=item.rotation;
      n.quaternion.set(x,-y,-z,w);
    }
  };
  const sculptRest=new Map();
  function sculptPose(pose){
    if(disposed||!rigData.sculptOffset)return;
    const changed=new Map();
    for(const area of ["face","body"]){
      const start=area==="face"?rigData.sculptOffset:0;
      const rows=pose[area]||[];
      if(rows.length&&rows.length!==(start?rigData.head.nodes.length:rigData.sculptOffset))return;
      rows.forEach((v,i)=>{
        const n=start+i,item=rigData.body.nodes[n];
        const rest=sculptRest.get(n)||[...item.position,...item.rotation,...item.scale];
        if(v.length===10&&v.every(Number.isFinite)&&v.some((x,j)=>Math.abs(x-rest[j])>1e-7)){
          sculptRest.set(n,rest);changed.set(n,v);
        }
      });
    }
    for(const [i,rest] of sculptRest){
      const v=changed.get(i)||rest,item=rigData.body.nodes[i],bone=rig.nodes[i];
      item.position=v.slice(0,3);item.rotation=v.slice(3,7);item.scale=v.slice(7);
      bone.position.set(-v[0],v[1],v[2]);
      bone.quaternion.set(v[3],-v[4],-v[5],v[6]);
      bone.scale.fromArray(item.scale.map(jointScale));
      if(!changed.has(i))sculptRest.delete(i);
    }
    table.updatePose();draw();
  }
  function play(source) {
    reset();
    timeline.reset();
    player=source?.mmd&&typeof source.advance==="function"?source:null;
    dance=player?createMmdDance(rig,player.motion):null;
    // The shaped KK/KKS bind pose already has extended arms. Don't replace
    // it with the unmodified template rig or sample a zero-duration clip.
    if(source?.static)applyStudioPose(source,rigData,rig);
    sample=player?dance.sample:source===null||source.static ? null : animation(source,rigData,rig.nodes);
    time=elapsed=0;
    if(!player)sample?.(time);
    poseEffects?.apply(time);
    // Always measure poses in the same local frame, even after dragging.
    table.rotate(0,center);
    table.updatePose();
    scene.updateMatrixWorld(true);
    dynamics.step(0,true,!player);
    const box=poseBounds(meshes);
    bareCenter=orbitCenter(rig,box);
    pivot=shoePivot(rig,box,bareCenter);
    shoeCenter=unityOnly?pivot((shoePose??info.heel)?.leg):bareCenter;
    center.copy(parts.state("shoes")==="false"?bareCenter:shoeCenter);
    box.getSize(size);
    extent=clamp(Math.max(size.x,size.y,size.z),height*.65,height*1.25);
    floor.position.set(center.x,box.min.y-.002,center.z);
    floor.scale.set(Math.max(.95,size.x*1.35),Math.max(.64,size.z*1.35),1);
    rig.head.getWorldPosition(face);
    face.y+=makerLens ? .025 : height*.06;
    // Maker's neutral portrait camera targets the centre plane of the
    // character. A head leaning forward should not move the lens with it.
    if(makerLens&&!player&&source===rigData.source)face.z=0;
    if(player){
      sampleDance(player.time,true);
      return {tracks:dance.count,feet:dance.feet};
    }
  }
  function sampleDance(seconds,resetPhysics,dt=tick){
    poseEffects?.restore();
    if(resetPhysics)timeline.reset();
    time=seconds;
    dance.sample(time);
    poseEffects?.apply(time);
    table.updatePose();
    dynamics.step(time,resetPhysics,false,dt);
  }
  function seekDance(){
    if(!player)return;
    sampleDance(player.time,true);
    draw();
  }
  function dispose() {
    disposed=true;
    surface?.dispose();
    cancelAnimationFrame(raf);
    materialSession.dispose();
    if(!display)canvas.style.background="";
    images.clear();
    for (const mesh of meshes) {
      mesh.geometry.dispose();
      mesh.skeleton?.dispose();
    }
    shading.dispose();
    post?.dispose();
    if(display){display.dispose();lookup?.dispose();}
    floor.geometry.dispose();
    floor.material.dispose();
    light.shadow.dispose();
    renderer?.dispose();
  }
  try {
    if (compat.hideExtra) {
      packet.meshes=packet.meshes.filter(m=>m.previewPart.role!=="accessory" || m.previewPart.partIndex<20);
    }
    if (info.hasMaterialEdits && useEdits) {
      const response=await fetch("/model/data?asset=edits&id="+encodeURIComponent(info.id),{cache:"no-store"});
      if (!response.ok) throw Error("材质数据已失效，请重新载入角色卡。");
      edits=await response.json();
    }
    let objects;
    if (info.objImport?.meshes?.length) {
      try {
        const response=await fetch("/model/data?asset=obj&id="+encodeURIComponent(info.id),{cache:"no-store"});
        if (!response.ok) throw Error("自定义网格已失效");
        objects=await response.arrayBuffer();
        const result=applyObjImport(packet,info.objImport.meshes,objects.byteLength);
        packet.meshes=result.meshes;
        (info.notes??=[]).push(...result.notes);
      } catch(error) {
        (info.notes??=[]).push("ObjImport 读取失败，保留原饰品 · "+error.message);
      }
    }
    const plan=planCharacter(packet,images,edits,info,rig);
    const {sources,notes,report,diagnostics}=plan;
    Object.assign(compatStats,plan.bindings);
    compatStats.shape=0;
    materialReport={...report,...diagnostics};
    (info.notes??=[]).push(...notes);
    if (info.emblem && packet.meshes.some(m=>m.name.includes("emblem"))) {
      const blob=await loadEmblem(info).catch(()=>null);
      if (blob) {
        images.set("card-emblem",{id:"card-emblem",name:"card-emblem",blob});
        for (const material of sources.values()) {
          if (!/emblem/i.test(material.name)) continue;
          const main=material.textures.find(t=>t.property==="_MainTex");
          if (main && !main.texture) main.texture="card-emblem";
        }
      } else (info.notes??=[]).push("未能读取服装徽章");
    }
    const options={shadows:!!renderer,liveEmblem:!!info.emblem};
    for await(const {mesh,item,mats,part,shaped} of buildCharacter(plan,shading,rig,dynamics,table,buffer,objects,compat,faceController,options)){
      if(item.shadowCastingMode!==3)for(const group of mesh.geometry.groups){
        const side=mats[group.materialIndex]?.userData.gazeSide;
        if(group.count>0&&side)gazeSides.add(side);
      }
      if (shaped) compatStats.shape++;
      if (part.role==="accessory" && part.partIndex>=20) extraSlots.add(part.partIndex);
      if (item.objImport) {
        objStats.meshes++;
        objStats.vertices+=item.objImport.vertices;
        objStats.triangles+=item.objImport.indices/3;
      }
      mesh.renderOrder=Math.max(...mats.map(mat=>mat.userData.order||0));
      if (item.alwaysUpdate) mesh.frustumCulled=false;
      irises.add(mesh);
      if (part.role==="hair"||part.role==="accessory"&&keptHair.has(part.partIndex)) hairMeshes.push(mesh);
      if (part.role==="accessory"&&suitHeadwear.has(part.partIndex))trialHeadwear.push(mesh);
      if (part.role==="accessory" && part.categoryNo>=121) {
        if (!accessories.has(part.partIndex)) accessories.set(part.partIndex,{label:part.asset||item.name,objects:[]});
        accessories.get(part.partIndex).objects.push(mesh);
      }
      // Clip the irises to the moving eye openings, including during blinks.
      if (mats.some(mat=>mat.userData.eyePass===2)) mesh.renderOrder=4;
      else if (mats.some(mat=>mat.userData.eyePass===1)) mesh.renderOrder=3;
      mesh.castShadow=item.shadowCastingMode!==0;
      mesh.userData.shadowOnly=item.shadowCastingMode===3;
      if (mesh.userData.shadowOnly) mesh.layers.set(1);
      mesh.userData.receivesShadow=item.receiveShadows!==false;
      if(renderer)shading.outline(mesh);
      materialSession.register(mesh,item,sources);
      meshes.push(mesh);
    }
    compatStats.extra=extraSlots.size;
    if((!info.trialName||info.editableTrial)&&useEdits)materialSession.disabled(packet.meshes,edits);
    if(!gazeSides.size)irisShift=null;
    compatStats.garmentLayers=shading.appliedGarments.size;
    compatStats.skinUnderlays=shading.skinUnderlays;
    for (const mesh of meshes) {
      const part=mesh.userData.previewPart;
      parts.add(part.role==="accessory"&&keptHair.has(part.partIndex)?{role:"hair"}:part,mesh);
    }
    if(unityOnly&&!info.heel)autoHeel=fitShoePose(meshes,rig);
    play(rigData.source);
    table.root.add(floor);
  } catch(error) { dispose(); throw error; }

  const framing=createFraming(),target=new T.Vector3();
  let orientAxis;
  function view({yaw,pitch,zoom,lift,closeUp},{left=0,right=0,rail=0,clean=false,duration=0,axis}={}) {
    orientAxis=axis;
    const {clientWidth:w,clientHeight:h}=canvas;
    if (!w||!h) return;
    if(display)display.resize(w,h);
    else if (Math.floor(w*renderer.getPixelRatio())!==canvas.width || Math.floor(h*renderer.getPixelRatio())!==canvas.height) renderer.setSize(w,h,false);
    shading.resize(w,h);
    // Match the native Maker capture's 23-degree lens and head-relative
    // target at the default face zoom. Leave manual zoom and panning intact.
    const fov=closeUp&&!makerLens ? 13 : 23;
    // Keep a full-resolution canvas. Only shift the projection when a drawer
    // or reference image occupies part of it; never modify the user's orbit.
    if (w-left-right<150) left=0;
    const shift=(right-left)/2;
    const lens=Math.tan(14*Math.PI/180)/Math.tan(fov*Math.PI/360);
    const room=Math.max(120,w-left-(right||2*rail));
    const middle=w/2-shift;
    const inset=clean ? .035*h : middle<525 || w-middle<245 ? 68 : Math.max(22,.045*h);
    const available=Math.max(h*.6,h-inset*2);
    const width=clamp(Math.max(size.x,size.z),0,height*1.5);
    const span=Math.max(extent*h/available,width*h/(room*.92));
    const distance=closeUp ? (makerLens?1.52*4:lens*height*2.48)/zoom : (span/(2*Math.tan(fov*Math.PI/360))+.05*extent)/zoom;
    place(framing.set({yaw,pitch,lift,shift,distance,fov,focus:closeUp?1:0},performance.now(),duration));
    draw();
    if(framing.moving)wake();
  }
  function place({yaw,pitch,lift,shift,distance,fov,focus}){
    const {clientWidth:w,clientHeight:h}=display?.viewport??canvas;
    if(!w||!h)return;
    camera.aspect=w/h;
    camera.fov=fov;
    if(shift)camera.setViewOffset(w,h,shift,0,w,h);
    else camera.clearViewOffset();
    const heel=shoePose??info.heel;
    const wearing=unityOnly&&heel&&parts.state("shoes")!=="false";
    center.copy(wearing?shoeCenter:bareCenter);
    floor.position.x=center.x;
    floor.position.z=center.z;
    table.rotate(yaw,center);
    orientAxis?.(yaw,pitch);
    target.lerpVectors(center,face,focus).applyMatrix4(table.root.matrix);
    target.y+=height*lift;
    if(wearing)target.y+=heel.height*(.5+.5*focus);
    camera.position.setFromSphericalCoords(distance,Math.PI/2-pitch,0).add(target);
    camera.lookAt(target);
  }
  function advance(seconds=tick,redraw=false,presentAt=0) {
    if(speed)particleTime.advance(lightingOptions?.particles,seconds);
    if(speed&&lightingOptions?.photo&&!lightingOptions.photo.frozen)photoTime+=Math.min(.1,Math.max(0,seconds));
    if(player&&speed){
      const next=player.advance(seconds,speed);
      sampleDance(next,next<time||next-time>.25,seconds);
      draw(presentAt);return;
    }
    elapsed+=seconds;
    if (elapsed<tick) {
      if(redraw||(speed&&sample?.encode&&surface?.smoothMotion&&surface.canSample))draw(presentAt);
      return;
    }
    while (elapsed>=tick) {
      elapsed-=tick;
      time+=tick*speed;
      if ((sample || poseEffects) && speed) {
        poseEffects?.restore();
        sample?.(time);
        poseEffects?.apply(time);
        table.updatePose();
      }
      dynamics.step(time);
      if(!speed&&!dynamics.turning){elapsed=0;break;}
    }
    draw(presentAt);
  }
  function wake(){
    if(raf===null&&shown&&!disposed&&(speed||dynamics.turning||framing.moving))
      raf=requestAnimationFrame(frame);
  }
  function frame(now) {
    raf=null;
    if(disposed||!shown||canvas.closest("[hidden]"))return;
    let limit=lightingOptions?.fpsLimit||0;
    if(lightingOptions?.backgroundLimit&&!document.hasFocus())limit=Math.min(30,limit||30);
    // Direct manipulation stays responsive even on a capped preview.
    const moving=framing.moving;
    if(!moving&&!pacer.due(now,limit)){wake();return;}
    if(moving)place(framing.sample(performance.now()));
    // Anchor capped particle playback to the simulation tick, not the
    // variable transfer time. Never hold a drag or an uncapped frame.
    const presentAt=!moving&&limit>0&&limit<=60&&speed&&lightingOptions?.particles?now+30:0;
    if(speed||dynamics.turning)advance(Math.min((now-(last??now))/1000,player ? .5 : .10),moving,presentAt);
    else if(moving)draw();
    last=now;
    if(!speed&&!dynamics.turning&&!framing.moving){last=undefined;pacer.reset();}
    wake();
  }
  function visible(show) {
    shown=show;
    surface?.visible(show);
    if(raf!==null)cancelAnimationFrame(raf);
    raf=null;last=undefined;pacer.reset();
    wake();
  }
  function configure(options) {
    const gamut=display?display.configure(options):previewGamut(renderer.getContext(),options.gamut,options.wide);
    const angle=options.angle*Math.PI/180;
    const lighting=environment(options.timeOfDay,options.brightness,options.background);
    // KK's Maker directional light is a child of the camera with identity
    // rotation. Keep the authored elevation for the other sky presets.
    if(makerLens)lighting.height*=Math.min(1,(options.timeOfDay||0)*2);
    canvas.style.background=lighting.background;
    // The local game LUT expects an ungraded input. Keep the game's
    // own colour response when post-processing or the LUT is unavailable.
    const useLookup=!!(lookup||options.post.filter)&&options.post.enabled;
    lightingOptions={...options,useLookup,lighting,maker:(makerGrade||!!options.post.filter)&&useLookup,
      hiddenGarments:hiddenGarments(parts)};
    const elevation=lighting.height*.52;
    light.position.set(2.8*Math.sin(angle),light.target.position.y+elevation,2.8*Math.cos(angle));
    keyDirection.subVectors(light.position,light.target.position);
    light.color.fromArray(lighting.key);
    sky.color.fromArray(lighting.fill);
    sky.groundColor.copy(groundTint).multiply(sky.color);
    const shadows=options.shadows;
    light.shadow.radius=.75+3.25*(options.softness??0);
    if(renderer){renderer.shadowMap.autoUpdate=shadows;renderer.shadowMap.needsUpdate=shadows;}
    floor.visible=shadows;
    const coverInner=compat.fullBraMask&&["true","mixed"].includes(parts.state("top"));
    for (const mesh of meshes) {
      mesh.receiveShadow=shadows && mesh.userData.receivesShadow;
      // ClothesToAccessories applies the top's mask to converted bras too.
      // Keep the underlying MaterialEditor mask intact for removing the top.
      if(compat.fullBraMask&&!mesh.userData.shadowOnly&&convertedBra(mesh.userData.previewPart,mesh.userData.sourceName)){
        mesh.userData.coveredByTop=coverInner;
        if(renderer)mesh.layers.set(coverInner?1:0);
      }
    }
    shading.configure({...options,useLookup,lighting,parts});
    post?.configure({...options.post,backdrop:lighting.backdrop,maker:(makerLens||!!options.post.filter)&&useLookup});
    dynamics.configure(options.physics,options.wind,options.inertia,options.physicsGroups,options.torsoProfile);
    blink=options.blink??info.blink;
    eyeOpen=options.eyeOpen??1;
    eyeShape=options.eyeShape||"def"; mouthShape=options.mouthShape||"def";
    lips=options.mouthOpen??0;
    return gamut;
  }
  function attachSurface(options) {
    surface?.dispose();
    surface=null;
    if (disposed) return;
    const applied=dynamics.setUnityPhysics(options?.layout.physics);
    if(options)options.layout.physicsApplied=applied;
    if(options){
      surface=nativeSurface(meshes,rig,materialSession,canvas,display,options);
      surface.visible(shown);
    }
    draw();
  }
  async function pick(x,y){
    const hit=await surface?.pick(x,y);
    if(hit!==undefined)return hit;
    // Compatibility with an older player that predates the ID buffer.
    const lens=renderCamera(),ray=new T.Raycaster();
    lens.updateMatrixWorld();table.root.updateMatrixWorld(true);
    ray.setFromCamera(new T.Vector2(x*2-1,1-y*2),lens);
    const targets=meshes.filter(m=>m.visible&&!m.userData.meHidden&&materialSession.byMesh.has(m));
    for(const m of targets)if(m.isSkinnedMesh){
      m.skeleton.update();m.boundingSphere=null;m.boundingBox=null;
    }
    const first=ray.intersectObjects(targets,false)[0];
    return first?{mesh:first.object,index:first.face?.materialIndex??0}:null;
  }
  const renderInputs={meshes,info,autoHeel,report:materialReport,warnings:packet.warnings||[]};
  let stockRequest;
  function stock(url){
    return stockRequest??=(async()=>{
      const {restoreStock}=await import("./model-stock-layers.js");
      const response=await fetch(url+"&stock",{cache:"no-store"});
      if(!response.ok)throw Error("Unity 未返回补载衣装");
      const data=await response.json();
      if(disposed)return;
      await restoreStock(data,{meshes,rig,shading,images,parts,table,edits,session:materialSession,disposed:()=>disposed});
      if(disposed)return;
      window.onionModelControls?.updateParts();
      draw();
    })().catch(e=>{stockRequest=null;throw e;});
  }
  return {sculptPose,setShoePose,stock,renderInputs,pick,direct:!!display,hasMakerLookup:makerGrade,attachSurface,view,play,seekDance,advance,visible,dispose,configure,materialSession,materialReport,objStats,compatStats,hairSlots:shading.hairSlots.size,chains:dynamics.count,hasEyelids:faceController.hasEyelids,
    renderMaterials,
    get uvPicking(){return !!surface?.markUV;},
    markUV(...args){
      if(disposed||!surface?.markUV)return;
      surface.markUV(...args);
      draw();
    },
    faceOptions:faceController.list,initialEye:faceController.initialEye,accessories,hairMeshes,trialHeadwear,parts,physicsRoles:dynamics.roles,
    supportsMotion(source){
      const hashes=new Set(rigData.bindingTable.map(b=>b[0]));
      if(source.static)return source.rotations.some(b=>rig.names.has(b.name))||!!source.base?.bindings.some(b=>hashes.has(b[0]));
      return source.bindings.some(b=>hashes.has(b[0]));
    },speed(value){
      if(value&&!speed){dynamics.resume();last=undefined;pacer.reset();}
      speed=value;
      wake();
      if(!value&&surface&&display?.reduced)draw();
    },
    dragView(camera){framing.drag(camera);wake();},
    turn(yaw,pitch,heading){dynamics.turn(yaw,pitch,heading,center,!speed);wake();}};
}
