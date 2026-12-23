import {Matrix4,Quaternion,Vector3} from "./vendor/model/three.js";

const clamp=(n,lo,hi)=>Math.min(hi,Math.max(lo,n));
const bounded=(v,fallback,lo,hi)=>Number.isFinite(v)?clamp(v,lo,hi):fallback;

// Evaluate saved Unity curves in normalised chain distance, including tangents.
export function distribution(keys,t) {
  if (!keys?.length) return 1;
  if (t<=keys[0][0]) return keys[0][1];
  for (let i=1;i<keys.length;i++) {
    const a=keys[i-1],b=keys[i], span=b[0]-a[0];
    if (span<=0 || b[0]<t) continue;
    const u=(t-a[0])/span, v=1-u;
    return a[1]*(1+2*u)*v*v + b[1]*(1+2*v)*u*u +
      span*u*v*(v*a[3]-u*b[2]);
  }
  return keys[keys.length-1][1];
}

function editProfile(profile,edit) {
  const distance=[];
  let extent=0;
  for (const bone of profile.bones) {
    const parent=profile.bones[bone.parent];
    const a=bone.matrix,b=parent?.matrix;
    const len=a&&b ? Math.hypot(a[12]-b[12],a[13]-b[13],a[14]-b[14]) : 1;
    const d=parent ? (distance[bone.parent]||0)+len : 0;
    distance.push(d);
    extent=Math.max(extent,d);
  }
  const bones=profile.bones.map((bone,i)=>{
    const parameters=[.2,.18,.25,.6,0].map((fallback,j)=>{
      const base=edit.values?.[j]??bone.parameters?.[j]??fallback;
      return clamp(base*distribution(edit.curves?.[j],distance[i]/(extent||1)),0,j===4 ? .06 : 1);
    });
    return {...bone,parameters};
  });
  const vector=(v,prev)=>v?[-v[0],v[1],v[2]]:prev;
  return {...profile,bones,...(edit.active!=null?{noShake:!edit.active}:{}),
    gravity:vector(edit.gravity,profile.gravity),force:vector(edit.force,profile.force),
    previewAxis:edit.clearAxis?0:edit.axis??profile.previewAxis??profile.axis,previewWeight:edit.active===false?0:bounded(edit.weight,profile.previewWeight??1,0,1)};
}

// A sub-chain may be present in the parent particle list but absent as
// a separate controller. Split only along a verified renderer palette link.
function restoreBranches(item,skin,roots,slot){
  const bindings=skin.dynamicBindings;
  if(!bindings||!item.source||!item.rendererSource)return skin;
  const profiles=skin.dynamics.slice(),links={...bindings};
  const nodeIndex=pair=>Number(String(pair[1]).split(":").pop());
  for(const root of roots){
    if(!root.parent||root.file!==item.source.file||root.file!==item.rendererSource.file||
       root.parameters?.length!==5||profiles.some(q=>q.identity?.at(-1)===root.component))continue;
    const matches=root.slots?.filter(s=>s.renderer===item.rendererSource.pathId&&s.mesh===item.source.pathId);
    if(matches?.length!==1)continue;
    const link=links[matches[0].index];
    if(!link)continue;
    const parent=profiles[link[0]],ids=parent?.identity;
    if(!ids||ids[0]!=="accessory"||ids[1]!==slot||ids.at(-2)!==root.file||ids.at(-1)!==root.parent)continue;
    const first=nodeIndex(link);
    if(!(first>0&&first<parent.bones.length))continue;
    const local=new Map([[first,0]]),bones=[{...parent.bones[first],parent:-1}];
    for(let j=first+1;j<parent.bones.length;j++){
      const bone=parent.bones[j];
      if(!local.has(bone.parent))continue;
      local.set(j,bones.length);
      bones.push({...bone,parent:local.get(bone.parent)});
    }
    if(bones.length<2)continue;
    const index=profiles.length;
    const branch={...parent,bones,axis:root.axis||0,identity:[...ids.slice(0,-1),root.component],
      follow:{key:JSON.stringify(ids),node:first}};
    profiles.push(editProfile(branch,{values:root.parameters,curves:root.curves}));
    for(const [id,pair] of Object.entries(links)){
      if(pair[0]===link[0]&&local.has(nodeIndex(pair)))links[id]=[index,"hair:"+local.get(nodeIndex(pair))];
    }
  }
  return {...skin,dynamics:profiles,dynamicBindings:links};
}

// Dynamic Bone Editor targets the real component's root. The body's skin
// driver can be identical for every lock of a custom accessory.
export function applyAccessoryPhysics(items,edits,roots,distributions){
  if(!roots?.length||(!edits?.length&&!distributions?.length))return 0;
  const key=(file,id)=>JSON.stringify([file,id]);
  const components=new Map(roots.map(r=>[key(r.file,r.component),r]));
  const bySlot=new Map(),matched=new Set();
  for(const edit of edits||[]){
    if(!bySlot.has(edit.slot))bySlot.set(edit.slot,new Map());
    const slot=bySlot.get(edit.slot);
    if(!slot.has(edit.name))slot.set(edit.name,[]);
    slot.get(edit.name).push(edit);
  }
  for(const edit of distributions||[])if(edit.slot>=0&&!bySlot.has(edit.slot))bySlot.set(edit.slot,new Map());
  for(const item of items){
    const part=item.previewPart,skin=item.liveSkin;
    if(part.role!=="accessory"||!skin?.dynamics?.length)continue;
    const slot=bySlot.get(part.partIndex);
    if(!slot)continue;
    const resolved=restoreBranches(item,skin,roots,part.partIndex);
    item.liveSkin={...resolved,dynamics:resolved.dynamics.map(profile=>{
      const ids=profile.identity;
      if(!Array.isArray(ids)||ids[0]!=="accessory"||ids[1]!==part.partIndex||!profile.bones?.length)return profile;
      const root=components.get(key(ids.at(-2),ids.at(-1)));
      const rows=root&&slot.get(root.name);
      if(!root)return profile;
      let next={...profile,rootName:root.name,baseValues:{...root.parameters},rootCurves:root.curves};
      for(const row of rows||[]){
        // Unedited channels in the worker already include their distribution.
        const curves={};
        for(const i of Object.keys(row.values||{}))curves[i]=root.curves?.[i];
        next=editProfile(next,{...row,curves});
        Object.assign(next.baseValues,row.values);
        matched.add(row);
      }
      return next;
    })};
  }
  return matched.size;
}

// Repeated names occur on imported hairstyles. An unnamed chain may only
// inherit a slot edit when the whole slot has one unambiguous target path.
export function applyDistributions(items,edits=[]) {
  if (!edits?.length) return 0;
  const groups=new Map(), matched=new Set();
  for (const item of items) {
    const part=item.previewPart, skin=item.liveSkin;
    if (!skin?.dynamics?.length) continue;
    const slot=part.role==="accessory"?part.partIndex:-1;
    if (!groups.has(slot)) groups.set(slot,new Map());
    const group=groups.get(slot);
    for (const [index,p] of skin.dynamics.entries()) {
      if (!p?.bones?.length) continue;
      const id=p.identity?JSON.stringify(p.identity):p;
      if (!group.has(id)) group.set(id,{p,links:[]});
      group.get(id).links.push({skin,index});
    }
  }
  for (const [slot,group] of groups) {
    const byPath=new Map();
    for (const edit of edits) if(edit.slot===slot){
      if(!byPath.has(edit.path))byPath.set(edit.path,[]);
      byPath.get(edit.path).push(edit);
    }
    for(const [path,rows] of byPath) {
      const name=path.split("/").pop();
      const candidates=[...group.values()].filter(({p})=>{
        const root=p.rootName||p.bones[0]?.driver;
        if (root) return root===path || root===name;
        return slot>=0 && byPath.size===1 && (group.size===1 || group.size===rows.length);
      });
      if (candidates.length>1 && candidates.length!==rows.length) continue;
      for (const [i,{p,links}] of candidates.entries()) {
        const edit=rows[i];
        // Apply only explicit distribution changes. For a curve-only edit
        // sample the raw coefficient, not a second copy of the old curve.
        const values={...edit.values},curves={...edit.curves};
        for(const k of Object.keys(curves))values[k]??=p.baseValues?.[k];
        for(const k of Object.keys(values))curves[k]??=p.rootCurves?.[k];
        const next=editProfile(p,{...edit,values,curves});
        for(const {skin,index} of links)skin.dynamics[index]=next;
        matched.add(edit);
      }
    }
  }
  return matched.size;
}

// A painted hair layer and a transparent detail layer may be two instances
// of the same accessory. Match only a unique, co-located live controller.
// Preserve the zero-weight layer's saved animation and idle behaviour.
export function pairTurnLayers(items) {
  const groups=new Map();
  for(const item of items){
    const part=item.previewPart,skin=item.liveSkin;
    if(part?.role!=="accessory"||part.categoryNo!==122||!item.source?.file||
       !item.source.pathId||!/(?:^|[_ -])hair(?:$|[_ -])/i.test(part.asset))continue;
    for(const [index,p] of (skin?.dynamics||[]).entries()){
      const id=p.identity;
      if(p.attachment?.domain!=="head"||!p.attachment.joint||!Array.isArray(id)||id.length<7||
         !p.bones?.length||item.matrix?.length!==16)continue;
      const key=JSON.stringify([item.source.file,item.source.pathId,p.attachment.joint,...id.slice(2),p.bones.length]);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push({item,skin,index,p});
    }
  }
  let count=0;
  for(const group of groups.values()){
    for(const {item,skin,index,p} of group){
      if(p.previewWeight!==0)continue;
      const peers=group.filter(x=>x.p.identity[1]!==p.identity[1]&&(x.p.previewWeight??1)>0&&
        x.item.matrix.every((v,i)=>Math.abs(v-item.matrix[i])<(i>=12 && i<15 ? .01 : .0001)));
      if(peers.length!==1)continue;
      const dynamics=item.liveSkin.dynamics.slice();
      dynamics[index]={...p,turnPeer:JSON.stringify(peers[0].p.identity)};
      item.liveSkin={...item.liveSkin,dynamics};
      const peer=peers[0];
      if(peer.p.noShake){
        const other=peer.item.liveSkin.dynamics.slice();
        other[peer.index]={...peer.p,turnOnly:true};
        peer.item.liveSkin={...peer.item.liveSkin,dynamics:other};
      }
      count++;
    }
  }
  return count;
}

export function applyParents(items,parents,rig) {
  const used=new Set();
  if (!parents) return 0;
  for(const item of items) {
    const part=item.previewPart;
    if(part.role!=="accessory")continue;
    const target=parents[part.partIndex],joint=item.runtimeAttachment?.joint;
    const to=rig.names.get(target),from=rig.names.get(joint);
    if(!target||!from||!to)continue;
    const skin=item.liveSkin;
    if (skin && (!skin.joints || skin.joints.some(j=>j && j!==joint && rig.names.has(j)))) continue;
    const delta=new Matrix4().multiplyMatrices(to.matrixWorld,rig.inverse.get(from));
    const move=matrix=>new Matrix4().fromArray(matrix).premultiply(delta).toArray();
    item.matrix=move(item.matrix);
    item.runtimeAttachment={...item.runtimeAttachment,joint:target};
    if(skin){
      item.liveSkin={...skin,joints:skin.joints.map(j=>j===joint?target:j),
        dynamics:skin.dynamics?.map(p=>({...p,attachment:{...p.attachment,joint:target},parent:move(p.parent||new Matrix4().toArray())}))};
    }
    used.add(part.partIndex);
  }
  return used.size;
}

// Apply the same smooth rest-space displacement to the torso and layered
// garments. The bind matrices then carry it through every animation.
export function applyShape(mesh,item,rig,shape) {
  if (!shape || !(shape.size>0) || !["body","clothes","clothesPart"].includes(item.previewPart.role))return false;
  const hips=rig.names.get("cf_j_hips"), spine=rig.names.get("cf_j_spine03");
  if(!hips||!spine||!mesh.isSkinnedMesh)return false;
  const center=new Vector3().setFromMatrixPosition(hips.matrixWorld);
  const unit=clamp(center.distanceTo(new Vector3().setFromMatrixPosition(spine.matrixWorld)),.08,.35);
  const n=key=>bounded(shape[key],0,-1,1);
  center.y+=unit*(.08+n("MoveY")-.25*n("Drop"));
  center.z+=unit*n("MoveZ");
  const width=unit*(.86+.40*n("StretchX")),height=unit*(.92+.44*n("StretchY"));
  const amount=unit*bounded(shape.size/40,0,0,1.1)*(1+n("Multiplier")*.45);
  const cloth=item.previewPart.role!=="body";
  const toWorld=new Matrix4().fromArray(item.matrix),local=toWorld.clone().invert();
  const attr=mesh.geometry.getAttribute("position"),p=new Vector3();
  let dest;
  for (let i=0;i<attr.count;i++){
    p.fromBufferAttribute(attr,i).applyMatrix4(toWorld);
    const y=(p.y-center.y)/height, x=(p.x-center.x)/width, z=(p.z-center.z)/unit;
    if(Math.abs(y)>=1||Math.abs(x)>=1||z<=0||z>=1.65)continue;
    const r=x*x*(1+n("TaperY")*y*.5)+y*y;
    if(r>=1)continue;
    const w=Math.pow(1-r,2-.6*n("Roundness"))*Math.min(1,z*4,(1.65-z)*3);
    const scale=amount*w;
    p.y+=scale*(n("ShiftY")*.45+y*.10);
    p.z+=scale*(1+n("ShiftZ")*.45+n("TaperZ")*y*.5+(cloth ? .25*n("ClothOffset") : 0));
    p.x+=scale*x*.16;
    p.applyMatrix4(local);
    dest??=attr.clone();
    dest.setXYZ(i,p.x,p.y,p.z);
  }
  if (!dest)return false;
  mesh.geometry.setAttribute("position",dest);
  const normal=mesh.geometry.getAttribute("normal");
  if (normal)mesh.geometry.setAttribute("normal",normal.clone());
  mesh.geometry.computeVertexNormals();
  return true;
}

export function breathCycle(t,settings) {
  const phase=(t*bounded(settings.BreathingBPM,15,2,80)/60)%1;
  const pause=bounded(settings.BreathingIntakePause,.05,0,.4);
  const hold=bounded(settings.BreathingHoldPause,.1,0,.4);
  const inhale=(1-pause-hold)*bounded(settings.BreathingInhalePercentage,.6,.05,.95);
  const u=phase<pause?0:phase<pause+inhale?(phase-pause)/inhale:
    phase<pause+inhale+hold?1:(1-phase)/(1-pause-inhale-hold);
  return .5-.5*Math.cos(Math.PI*u);
}

// Restore the previous frame before sampling the clip. This also works on
// tracks that omit some axes and prevents pose corrections accumulating.
export function createPoseEffects(rig,ik) {
  if (!ik) return null;
  const store=new Map();
  const remember=b=>{
    if(b&&!store.has(b))store.set(b,{scale:b.scale.clone(),rotation:b.quaternion.clone(),pos:b.position.clone()});
    return b;
  };
  const breathing=[];
  if(ik.BreathingEnabled){
    for(const [key,name,defaults] of [
      ["UpperChest","cf_s_spine03",[.04,.20,.025]],
      ["LowerChest","cf_s_spine02",[.05,.10,.045]],
      ["Abdomen","cf_s_spine01",[-.045,0,-.15]]
    ]){
      const bone=remember(rig.names.get(name));
      if (!bone)continue;
      const axes=["x","y","z"].map((axis,i)=>bounded(ik["Breathing"+key+"Scaling."+axis],defaults[i],-1,1)*
        bounded(ik["BreathingMagnitude."+axis],1,0,3));
      breathing.push({bone,axes});
    }
  }
  const arms=[];
  for (const side of ["L","R"]){
    const shoulder=rig.names.get("cf_j_shoulder_"+side),arm=rig.names.get("cf_j_arm00_"+side);
    if(!shoulder||!arm)continue;
    const right=side==="R"&&ik.IndependentShoulders;
    arms.push({shoulder:remember(shoulder),arm,side,sign:side==="L"?-1:1,
      reverse:ik["ReverseShoulder"+side]?-1:1,
      weight:bounded(ik[right?"ShoulderRightWeight":"ShoulderWeight"],1.5,0,4),
      offset:bounded(ik[right?"ShoulderRightOffset":"ShoulderOffset"],.2,-1,1)});
  }
  const neck=remember(rig.names.get("cf_j_neck"));
  const axis=new Vector3(0,0,1),vec=new Vector3(),turn=new Quaternion();
  function restore(){
    for(const [b,s] of store){b.scale.copy(s.scale);b.quaternion.copy(s.rotation);b.position.copy(s.pos);}
  }
  function apply(t){
    const lift=ik.BreathingEnabled ? breathCycle(t,ik)*bounded(ik.MagnitudeFactor,1,0,3) : 0;
    for(const [b,s] of store){s.scale.copy(b.scale);s.rotation.copy(b.quaternion);s.pos.copy(b.position);}
    for(const {bone,axes} of breathing){
      bone.scale.multiply(vec.set(...axes).multiplyScalar(.1*lift).addScalar(1));
    }
    if(neck)neck.position.y+=lift*.003*(1-bounded(ik.NeckMotionDampeningFactor,.5,0,1));
    for(const {shoulder,arm,sign,reverse,weight,offset} of arms){
      shoulder.position.y+=lift*.005*(1-bounded(ik.BreathingShoulderDampeningFactor,.5,0,1));
      if (!ik.ShoulderRotatorEnabled)continue;
      vec.set(sign,0,0).applyQuaternion(arm.quaternion);
      const raise=clamp((vec.y+1)*.5-offset,0,1);
      shoulder.quaternion.multiply(turn.setFromAxisAngle(axis,sign*reverse*weight*raise*.19));
    }
  }
  return {restore,apply,owns:bone=>store.has(bone),breathing:breathing.length,shoulders:arms.length};
}
