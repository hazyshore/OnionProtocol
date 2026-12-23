// Adapted from Hazyshore.VrcLibrary.MmdPlayer.HumanoidDance. KK and KKS
// supply a shaped transform hierarchy rather than a Mecanim humanoid avatar.
import * as T from "./vendor/model/three.js";
import {bone,ikOn,weight} from "./model-vmd.js";

const V=T.Vector3,Q=T.Quaternion;
const point=b=>b.getWorldPosition(new V());
const world=b=>b.getWorldQuaternion(new Q()).normalize();
const setWorld=(b,q)=>b.quaternion.copy(world(b.parent).invert().multiply(q)).normalize();
const aim=(a,b)=>new Q().setFromUnitVectors(a.normalize(),b.normalize());
function combine(a,b){
  return {p:b.p.applyQuaternion(a.q).add(a.p),q:a.q.clone().multiply(b.q)};
}

function solveFoot(foot,root,f,unit){
  const {thigh,knee,ankle,localBend,start,rotation,keys,parent}=foot;
  const goal=bone(keys,f),base=bone(parent,f);
  const target=goal.p.multiplyScalar(unit).add(start).applyQuaternion(base.q)
    .addScaledVector(base.p,unit).applyQuaternion(root.q).addScaledVector(root.p,unit);
  const hip=point(thigh),shin=point(knee),end=point(ankle);
  const upper=hip.distanceTo(shin),lower=shin.distanceTo(end);
  const axis=target.sub(hip),length=axis.length();
  if(Math.min(upper,lower,length)<.0001)return;
  axis.normalize();
  const reach=Math.min(upper+lower,Math.max(length,Math.abs(upper-lower)+.00001));
  const along=(upper*upper+reach*reach-lower*lower)/(2*reach);
  // Carry the knee pole with the thigh even when the leg is nearly straight.
  const leg=shin.sub(hip),orientation=world(thigh);
  const bend=localBend.clone().applyQuaternion(orientation).applyQuaternion(aim(leg,axis));
  const wanted=axis.clone().multiplyScalar(along).addScaledVector(bend,Math.sqrt(Math.max(0,upper*upper-along*along)));
  setWorld(thigh,aim(leg,wanted).multiply(orientation));
  const joint=point(knee);
  setWorld(knee,aim(point(ankle).sub(joint),hip.addScaledVector(axis,reach).sub(joint)).multiply(world(knee)));
  setWorld(ankle,root.q.clone().multiply(base.q).multiply(goal.q).multiply(rotation));
}

export function createMmdDance(rig,motion){
  const tracks=motion.bones,joints=[],feet=[],matched=new Set();
  const get=name=>rig.names.get("cf_j_"+name);
  const track=name=>{
    const keys=tracks.get(name);
    if(keys)matched.add(name);
    return keys;
  };
  function bind(id,...names){
    const b=get(id);
    if(!b)return;
    const rest=world(b),local=b.quaternion.clone().multiply(rest.clone().invert());
    const keys=names.map(track).filter(Boolean);
    const joint={b,rest,keys,rotate(delta){
      b.quaternion.copy(local).multiply(delta).multiply(rest).normalize();
    }};
    joints.push(joint);
    return joint;
  }
  if(!get("hips")||!get("head"))throw Error("角色缺少 MMD 所需的髋部或头部骨骼");
  const unit=Math.max(.001,point(get("head")).y/16);
  // The exported meshes are mirrored on X. Anatomical left is screen right.
  for(const side of ["L","R"]){
    const arm=get("arm00_"+side),elbow=get("forearm01_"+side);
    if(arm&&elbow)setWorld(arm,aim(point(elbow).sub(point(arm)),new V(side==="L"?1:-1,-.65,0)).multiply(world(arm)));
  }
  const hips=bind("hips","下半身"),hipStart=point(hips.b);
  const master=track("全ての親"),center=track("センター"),groove=track("グルーブ"),waist=track("腰");
  const spine=bind("spine01","上半身");
  bind("spine02","上半身2");bind("spine03","上半身3");
  bind("neck","首");bind("head","頭");
  for(const side of ["L","R"]){
    const s=side==="L"?"左":"右";
    const limb=(id,...names)=>bind(id+"_"+side,...names.map(n=>s+n));
    limb("shoulder","肩P","肩");limb("arm00","腕","腕捩");
    limb("forearm01","ひじ","手捩");limb("hand","手首");
    for(const [id,label] of [["thumb","親指"],["index","人指"],["middle","中指"],["ring","薬指"],["little","小指"]]){
      for(let i=1;i<=3;i++)limb(id+"0"+i,label+(id==="thumb"?i-1:i));
    }
    const thigh=limb("thigh00","足"),knee=limb("leg01","ひざ"),ankle=limb("leg03","足首");
    limb("toes","つま先");
    const name=s+"足IK",keys=track(name);
    if(thigh&&knee&&ankle&&keys){
      const axis=point(knee.b).sub(point(thigh.b)).normalize();
      const bend=new V(0,0,1).projectOnPlane(axis);
      if(bend.lengthSq()<.0001)bend.set(0,1,0).projectOnPlane(axis);
      feet.push({thigh:thigh.b,knee:knee.b,ankle:ankle.b,start:point(ankle.b),rotation:ankle.rest,
        localBend:bend.normalize().applyQuaternion(thigh.rest.clone().invert()),keys,parent:track(name+"親"),switches:motion.ik.get(name)});
    }
  }
  const travel=new V();
  function sample(seconds){
    const f=seconds*30,root=bone(master,f);
    const middle=combine(combine(combine(root,bone(center,f)),bone(groove,f)),bone(waist,f));
    const pelvis=bone(hips.keys[0],f).q;
    hips.b.position.copy(hips.b.parent.worldToLocal(hipStart.clone().applyQuaternion(root.q).addScaledVector(middle.p,unit)));
    hips.rotate(middle.q.multiply(pelvis));
    for(const joint of joints){
      if(joint===hips)continue;
      const q=joint===spine?pelvis.clone().invert():new Q();
      for(const keys of joint.keys)q.multiply(bone(keys,f).q);
      joint.rotate(q);
    }
    for(const foot of feet)if(ikOn(foot.switches,f))solveFoot(foot,root,f,unit);
    // Keep the performer in the lit preview volume. Subtract the same
    // horizontal travel from authored camera positions, never from jump height.
    travel.copy(point(hips.b)).sub(hipStart);travel.y=0;
    hips.b.position.copy(hips.b.parent.worldToLocal(point(hips.b).sub(travel)));
  }
  return {sample,unit,count:matched.size,feet:feet.length,travel};
}

// Preview expressions are paired open/closed channels, not MMD morph slots.
export function mmdExpression(tracks,seconds){
  const get=(...names)=>Math.max(...names.map(n=>weight(tracks.get(n),seconds*30)));
  const blink=get("まばたき","瞬き"),smile=get("笑い","にこり");
  const left=get("ウィンク","ウィンク2"),right=get("ウィンク右","ウィンク2右");
  const open=get("あ","あ2","ワ","口開け"),round=get("お","う"),wide=get("い","え");
  return {eye:left>.5?"winkl":right>.5?"winkr":smile>.4?"egao":get("びっくり")>.5?"odoro":null,
    blink:Math.max(blink,smile),mouth:round>.4?"san":wide>.4||get("にやり")>.5?"egao":null,
    lips:Math.max(open,round*.83,wide*.56)};
}
