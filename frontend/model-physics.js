import {createSoftBody,naturalProfile} from "./model-softbody.js";
import {Bone, Matrix4, Quaternion, Vector3} from "./vendor/model/three.js";

const clamp = (x, low, high) => Math.max(low, Math.min(high, x));
const point = () => new Vector3();
const matrix = values => new Matrix4().fromArray(values);
const key = identity => JSON.stringify(identity);

function physicsJoint(driver){
  const proxy=new Bone();
  proxy.userData.driver=driver;
  proxy.userData.correction=new Matrix4();
  proxy.matrixWorld.copy(driver.matrixWorld);
  return proxy;
}

// Orbit is a temporary simulation when the animation clock is stopped.
// Preserve Verlet history and contact offsets, including the pose reached by
// pausing in the middle of a clip. Resuming must not consume the orbit ticks.
function holdPose(chains,bindings){
  const state=new Map(),cycles=new Map(),palette=new Map();
  const save=values=>{
    for(const value of values)state.set(value,value.clone());
  };
  for(const chain of chains.values()){
    if(!chain.active)continue;
    if(chain.role==="chest"){
      save([chain.delta,chain.last,chain.speed,chain.lag,chain.velocity]);
      for(const part of new Set(chain.soft.sections.values()))
        save([part.delta,part.scale,part.offset,part.velocity]);
    }else{
      cycles.set(chain,chain.cycles);
      for(const p of chain.points)save([p.position,p.previous,p.target,p.goal,p.previousTarget,p.delta]);
    }
  }
  for(const {proxy} of bindings){
    save([proxy.matrixWorld]);
    palette.set(proxy,proxy.userData.correction.clone());
  }
  return {palette,quiet:0,restore(){
    for(const [target,value] of state)target.copy(value);
    for(const [chain,value] of cycles)chain.cycles=value;
    for(const [proxy,matrix] of palette){
      proxy.userData.correction.copy(matrix);
    }
  }};
}

// These are the animated capsule endpoints exported in the owning bone's local space.
function bodyCapsules(profiles, body, nodes,kk) {
  const owners = new Map(body.map((node,i) => [key(node.identity), i]));
  const capsules = [];
  for (const profile of profiles) {
    const index = owners.get(key(profile.owner)), owner = nodes[index];
    if (!owner || (profile.inside&&!kk) || !profile.a || !profile.b || !(profile.radius >= 0) || (profile.radius===0 && !kk)) continue;
    const thigh=/^cf_hit_thigh\d+_([LR])$/.exec(body[index].name)?.[1];
    capsules.push({profile, owner, thigh,kk,start:point(), axis:point(), radius:0, lengthSq:0});
  }
  return capsules;
}

function updateCapsules(capsules,chest) {
  for (const c of capsules) {
    const world = c.owner.matrixWorld;
    const link=chest.get(c.owner);
    const section=link?.active?link.section(c.owner):null;
    c.start.fromArray(c.profile.a);
    c.axis.fromArray(c.profile.b);
    if(section?.scale){c.start.multiply(section.scale);c.axis.multiply(section.scale);}
    c.start.applyMatrix4(world);c.axis.applyMatrix4(world);
    if(section){c.start.applyMatrix4(section.delta);c.axis.applyMatrix4(section.delta);}
    c.axis.sub(c.start);
    c.lengthSq = Math.max(1e-9, c.axis.lengthSq());
    // Both games scale a capsule's radius along local Z even under nonuniform ABMX
    // transforms. Its two endpoints follow the full transform independently.
    const m=world.elements;
    c.radius = c.profile.radius * (c.kk?Math.hypot(m[8],m[9],m[10]):world.getMaxScaleOnAxis());
  }
}

// The worker supplies a shaped rest pose and coefficients, but no live
// chest simulation. Clothing, skin and colliders use the same segment transforms.
function chestJoints(rig,{bustDynamics:profile,staticBust}) {
  const joints=new Map();
  const soft=profile?.softParameters;
  if (!soft || profile.applied || staticBust?.enabled) return joints;
  const unit=(v,base)=>Number.isFinite(v)?clamp(v,0,1):base;
  const damping=clamp(unit(soft.damping,.16),.10,.8);
  const spring=clamp(unit(soft.elasticity,.18),.06,.5);
  const compliance=1-unit(soft.stiffness,.5);
  // The card's weight slider controls gravity (ChaControl.ChangeBustGravity).
  // Acceleration uses the solver's neutral gain even at zero gravity.
  const driveScale=.5;
  for (const side of ["L","R"]) {
    const root=rig.names.get("cf_j_bust01_"+side);
    const tip=rig.names.get("cf_j_bust03_"+side);
    if (!root || !tip) continue;
    const link={role:"chest",active:false,root,tip,damping,spring,compliance,driveScale,
      delta:new Matrix4(),last:point(),speed:point(),lag:point(),velocity:point(),ready:false};
    const mid=rig.names.get("cf_d_bust02_"+side)||rig.names.get("cf_j_bust02_"+side);
    link.soft=createSoftBody(root,mid,tip,rig.names.get("cf_j_spine03"));
    link.section=bone=>link.legacy?link:link.soft.sections.get(bone);
    root.traverse(bone=>joints.set(bone,link));
  }
  return joints;
}

function particle(bone, parent, driver, frame) {
  const [damping=.2, elasticity=.18, stiffness=.25, inertia=.6, radius=0] = bone.parameters || [];
  const rest = point();
  // Hair and accessory bones may be absent from the body rig. Retain their
  // exported rest offset and follow the attachment's animated transform.
  if (driver.inverse) rest.setFromMatrixPosition(matrix(bone.matrix)).applyMatrix4(frame).applyMatrix4(driver.inverse);
  const node = {
    parent, driver:driver.bone, rest, target:point(), goal:point(), previousTarget:point(), position:point(), previous:point(),
    rotate:bone.rotate!==false, children:[], delta:new Matrix4(),
    damping:clamp(damping,.07,.9), spring:clamp(elasticity,.035,.65),
    stiffness:clamp(stiffness,0,1), inertia:clamp(inertia,0,1), radius:clamp(radius,0,.06)
  };
  if (parent) parent.children.push(node);
  return node;
}

function sleeveFrame(profile,points,rig,force,gravity){
  // A loose sleeve is authored hanging down in the bind pose. Its pivot
  // follows the arm but gravity stays in character space when the arm lowers.
  if(profile.role!=="clothes"||profile.version!==2||profile.axis||points.length<3)return;
  const root=points[0],bind=rig.inverse.get(root.driver);
  if(!bind||!/^cf_[js]_(?:arm|forearm|elbo|wrist|hand)/.test(root.driver.name)||
     points.some((p,i)=>!profile.bones[i].localOffset||p.driver!==root.driver||p.children.length>1))return;
  const down=force.clone().add(gravity).normalize();
  const rest=bind.clone().invert();
  const pivot=root.rest.clone().applyMatrix4(rest);
  const tip=points.at(-1).rest.clone().applyMatrix4(rest);
  const drop=tip.dot(down)-pivot.dot(down);
  // Exclude cuffs and short decorations, and respect unforced chains.
  if(down.y>=-.8||drop<=.18)return;
  return {down,local:down.clone().transformDirection(bind),swing:new Quaternion(),outward:point(),
    drop,side:Math.sign(pivot.x),reach:Math.abs(tip.x)};
}

// Some skirt prefabs have an unbound "_end" helper folded exactly back
// onto the penultimate joint. It is not a skinned segment. Continue the
// last real segment in its driver's space, including any virtual tip.
function extendSkirtTip(p,bone,profile,rig){
  const parent=p.parent,prev=parent?.parent;
  if(!prev||!bone.matrix)return;
  if(!parent.extension){
    if(!/^cf_j_sk_\d+_\d+_end$/i.test(bone.driver))return;
    const earlier=profile.bones[profile.bones[bone.parent].parent]?.matrix;
    if(!earlier||point().fromArray(earlier,12).distanceToSquared(point().fromArray(bone.matrix,12))>1e-8)return;
  }
  const from=rig.inverse.get(prev.driver),to=rig.inverse.get(parent.driver);
  if(!from||!to)return;
  const start=prev.rest.clone().applyMatrix4(from.clone().invert()).applyMatrix4(to);
  if(start.distanceToSquared(parent.rest)<1e-10)return;
  p.extension=true;
  p.driver=parent.driver;
  p.rest.copy(parent.rest).multiplyScalar(2).sub(start);
}

function buildChain(profile, rig, anchor,hasGameRig) {
  const frame=profile.parent ? matrix(profile.parent) : new Matrix4();
  const points=[];
  const attachment=rig.names.get(profile.attachment?.joint) || anchor;
  const onHead=profile.attachment?.domain==="head"||
    (profile.role==="hair"&&profile.attachment?.joint==="cf_s_head");
  // A free chain attached to a body socket (sleeve ribbons, pendants)
  // uses the same DynamicBone parameters as a head attachment. In particular
  // zero elasticity lets its tail hang independently of the arm's bind pose.
  // Keep joint-driven clothing and inferred chains on their existing solver.
  const bodyStrand=profile.role==="accessory"&&profile.attachment?.domain==="body"&&
    rig.names.has(profile.attachment.joint)&&
    !profile.skirt&&profile.bones.every(b=>!b.driver&&b.matrix&&b.parameters?.length>=4);
  const nativeStrand=hasGameRig&&profile.version===2&&
    (bodyStrand||onHead&&(profile.role==="accessory"||profile.role==="hair"));
  const axis=profile.previewAxis??(nativeStrand||profile.role==="hair"?profile.axis:0);
  // Some imported garments drive several distinct particles with one body
  // joint. Their exported bind positions carry the segment lengths.
  const shared=new Set();
  for (const bone of profile.bones) {
    if (bone.driver && profile.bones[bone.parent]?.driver===bone.driver) shared.add(bone.driver);
  }
  for (const bone of profile.bones) {
    const target=rig.names.get(bone.driver);
    const driver={bone:target || attachment};
    if (bone.matrix && (bone.localOffset || !target || shared.has(bone.driver))) driver.inverse=rig.inverse.get(driver.bone);
    const p=particle(bone,points[bone.parent],driver,frame);
    if(hasGameRig&&profile.version===2&&profile.skirtBase){
      if(!target)extendSkirtTip(p,bone,profile,rig);
      // Only the loose tail may yield to authored downward force. Keep
      // the waist, stiff pleats and inferred skirt profiles constrained.
      if(profile.force?.[1]<0&&bone.parameters?.[1]<.035&&p.stiffness<.1){
        p.freeHem=true;
        p.spring=clamp(bone.parameters[1],0,1);
      }
    }
    if(nativeStrand&&bone.parameters){
      p.damping=clamp(bone.parameters[0]??p.damping,0,1);
      p.spring=clamp(bone.parameters[1]??p.spring,0,1);
      if(axis>=1&&axis<=3&&bone.matrix&&driver.inverse){
        const local=matrix(bone.matrix).premultiply(frame).premultiply(driver.inverse);
        p.plane=point().setFromMatrixColumn(local,axis-1).normalize();
      }
    }
    points.push(p);
  }
  const force=point().fromArray(profile.force || [0,0,0]);
  const gravity=point().fromArray(profile.gravity || [0,0,0]);
  // Mod dresses may be exported as tops with an unmarked skirt chain.
  const skirt=profile.skirt || (profile.role==="clothes" &&
    (/^(?:cf[_-])?skirt(?:[_ .-]|\d|$)/i.test(profile.rootName||"")||
      profile.bones.some(b=>/^cf_j_sk_\d+_\d+$/.test(b.driver))));
  const drapeFrame=skirt?null:sleeveFrame(profile,points,rig,force,gravity);
  return {points, force, gravity,localGravity:point(),collision:profile.bodyCollisions, skirt,role:profile.role,active:true,
    drapeFrame,
    authored:profile.version===2,turnOnly:!!profile.turnOnly,
    rate:Number.isFinite(profile.rate)?Math.max(0,profile.rate):60,cycles:0,
    weight:profile.previewWeight??1,axis,nativeStrand};
}

// Some KKS assets have the skirt skin weights but no exported DynamicBone
// profiles. Only build chains from matching, contiguous joints in the rig.
function skirtProfiles(skin,rig) {
  const panels=new Map(), dynamics=[], dynamicBindings={};
  for (const [slot,name] of skin.joints.entries()) {
    const match=/^cf_j_sk_(\d+)_(\d+)$/.exec(name);
    if (!match || !rig.names.has(name)) continue;
    const [,panel,index]=match;
    if (!panels.has(panel)) panels.set(panel,new Map());
    panels.get(panel).set(Number(index),{slot,name});
  }
  for (const [panel,items] of panels) {
    if (!items.has(0) || !items.has(1)) continue;
    const bones=[];
    for (let i=0;items.has(i);i++) {
      const {slot,name}=items.get(i);
      dynamicBindings[slot]=[dynamics.length,"skirt:"+i];
      bones.push({driver:name,parent:i-1,parameters:[.2,.22/(1+i),Math.max(.12,1-i*.25),.85,.014]});
    }
    dynamics.push({identity:["skirt",panel],role:"clothes",skirt:true,bodyCollisions:true,bones,force:[0,-.002,0]});
  }
  return {dynamics,dynamicBindings};
}

// Fixed 60 Hz Verlet solver. Animated targets are sampled before any simulated
// displacement is applied. Each simulated joint gets a separate skinning matrix.
export function createDynamics(rig, body, profiles=[], preview={},onBinding=null) {
  const chains=new Map(), bindings=[], roles=new Set();
  const chest=chestJoints(rig,preview), chestProxies=new Map();
  const hasGameRig=/^kks?-/.test(preview.gaze?.profile||"");
  const capsules=bodyCapsules(profiles,body,rig.nodes,hasGameRig);
  const offset=point(), along=point(), velocity=point(), direction=point(), adjusted=point();
  const rotation=new Quaternion(), origin=new Matrix4();
  const waist=rig.names.get("cf_d_sk_top");
  const legs=["L","R"].map(side=>({
    side,hip:rig.names.get("cf_j_thigh00_"+side), knee:rig.names.get("cf_j_leg01_"+side),
    colliders:capsules.filter(c=>c.thigh===side), pivot:point(), normal:point(), radius:0, angle:0, spread:0
  }));
  const hasLegRig=waist && legs.every(leg=>leg.hip && leg.knee);
  const pelvisInverse=new Matrix4(), lateral=point(), panelRotation=new Quaternion();
  const panelRoot=point(), panelTip=point(), forward=point(), sideRotation=new Quaternion();
  const support=point();
  let enabled=true, breeze=0, turnStrength=1;
  const pendingTurn=point(), spin=point(), impulse=point(), pivot=point();
  const radius=point(), tangent=point(), force=point();
  let turnTicks=0,turnMix=0,held=null;
  let clock=0,epoch=0,nativeHair=true,nativeClothes=true,chestEnabled=false;
  const turnLayers=[],turnDelta=new Matrix4(),turnRotation=new Quaternion(),turnPosition=point();

  // Transform a manual turn back into the unrotated simulation frame.
  // Preset changes and camera zoom never impart momentum.
  function turn(yaw,pitch,heading,center,paused=false) {
    if (!enabled || !turnStrength || !bindings.length || (!yaw && !pitch)) return;
    if(paused&&!held)held=holdPose(chains,[...bindings,...turnLayers]);
    pivot.copy(center);
    pendingTurn.x-=pitch*Math.cos(heading);
    pendingTurn.y+=yaw;
    pendingTurn.z+=pitch*Math.sin(heading);
    pendingTurn.clampLength(0,.55);
    turnTicks=150;
  }

  function sampleTurn(reset) {
    if (reset || !turnTicks) {
      turnTicks=0;
      turnMix=0;
      pendingTurn.set(0,0,0);
      spin.set(0,0,0);
      impulse.set(0,0,0);
      return;
    }
    // Radians per fixed step. Spread abrupt input over several steps, then
    // use the change in angular velocity for lag and the release rebound.
    impulse.copy(spin).negate();
    spin.copy(pendingTurn).multiplyScalar(.32);
    pendingTurn.sub(spin);
    impulse.addScaledVector(spin,1.12);
    turnTicks--;
    turnMix=Math.min(turnMix+.25,turnTicks/20,1);
  }

  function turnForce(position,center=pivot) {
    radius.subVectors(position,center);
    // Tangential acceleration and outward swing about the view pivot.
    tangent.crossVectors(radius,spin);
    force.crossVectors(impulse,radius);
    force.addScaledVector(offset.crossVectors(spin,tangent),.55);
    return force;
  }

  function turnParticle(p,length,skirt) {
    turnForce(p.position);
    force.multiplyScalar(turnStrength*(1-.5*p.inertia)*(skirt ? .58 : 1));
    force.clampLength(0,length*(skirt ? .07 : .14));
    p.position.add(force);
  }

  let torsoProfile=naturalProfile;
  const base=point(), end=point(), acceleration=point(),torsoPivot=point();
  const upperSpine=rig.names.get("cf_j_spine03");
  function advanceChest(link,reset) {
    const {root,tip,last,speed,lag,velocity,delta,compliance}=link;
    link.legacy=torsoProfile==="legacy";
    base.setFromMatrixPosition(root.matrixWorld);
    end.setFromMatrixPosition(tip.matrixWorld);
    along.subVectors(end,base);
    const length=along.length();
    direction.subVectors(end,last);
    last.copy(end);
    if (reset || !link.ready || length<1e-5 || direction.lengthSq()>.09) {
      speed.set(0,0,0);
      lag.set(0,0,0);
      velocity.set(0,0,0);
      delta.identity();
      link.soft.reset();
      link.ready=true;
      return;
    }
    // Use acceleration rather than absolute pose or wind. Project onto
    // the tangent plane and rotate around the animated base, never stretch.
    acceleration.subVectors(speed,direction);
    speed.copy(direction);
    // The framing box may include a long train or a prop. The upper
    // torso turns around the spine, independent of the camera bounds.
    let orbit=null;
    if (turnTicks) {
      const center=upperSpine?torsoPivot.setFromMatrixPosition(upperSpine.matrixWorld):pivot;
      orbit=turnForce(end,center).multiplyScalar(turnStrength*3);
      if(link.legacy)acceleration.add(orbit);
    }
    if(!link.legacy){
      link.soft.step(link,base,end,acceleration,length,torsoProfile,turnMix,orbit);
      return;
    }
    along.divideScalar(length);
    acceleration.addScaledVector(along,-acceleration.dot(along));
    velocity.addScaledVector(acceleration,compliance*link.driveScale)
      .addScaledVector(lag,-link.spring).multiplyScalar(1-link.damping)
      .clampLength(0,length*.07);
    lag.add(velocity);
    lag.addScaledVector(along,-lag.dot(along)).clampLength(0,length*compliance*.26);
    adjusted.copy(lag).addScaledVector(along,length).normalize();
    rotation.setFromUnitVectors(along,adjusted);
    delta.makeRotationFromQuaternion(rotation).setPosition(base)
      .multiply(origin.makeTranslation(-base.x,-base.y,-base.z));
  }

  // Work in pelvis space: even in a leaning or reclining pose the knee can
  // sweep through an entire panel without a single particle landing inside it.
  function measureLegs() {
    if (!hasLegRig) return;
    pelvisInverse.copy(waist.matrixWorld).invert();
    lateral.setFromMatrixColumn(waist.matrixWorld,0).normalize();
    forward.setFromMatrixColumn(waist.matrixWorld,2).normalize();
    const scale=Math.max(1e-6,waist.matrixWorld.getMaxScaleOnAxis());
    for (const leg of legs) {
      const {hip,knee,pivot,normal,colliders}=leg;
      pivot.setFromMatrixPosition(hip.matrixWorld).applyMatrix4(pelvisInverse);
      direction.setFromMatrixPosition(knee.matrixWorld).applyMatrix4(pelvisInverse).sub(pivot);
      leg.angle=clamp(Math.atan2(direction.z,-direction.y),-1.3,2.35);
      leg.spread=Math.atan2(direction.x,Math.hypot(direction.y,direction.z));
      normal.set(0,Math.sin(leg.angle),Math.cos(leg.angle));
      leg.radius=0;
      for (const c of colliders) leg.radius=Math.max(leg.radius,c.radius/scale);
      if (!leg.radius) leg.radius=direction.length()*.20;
    }
  }

  // Find the tangent from the waistband to the supporting thigh, accounting
  // for the garment's own flare. The centre pleats must clear the higher leg.
  function drape(points) {
    panelRotation.identity();
    support.set(0,0,0);
    // Multiple particles can share a waist driver. Their authored offsets
    // determine the panel span even when the driver origins coincide.
    panelRoot.copy(points[0].rest).applyMatrix4(points[0].driver.matrixWorld).applyMatrix4(pelvisInverse);
    panelTip.copy(points.at(-1).rest).applyMatrix4(points.at(-1).driver.matrixWorld).applyMatrix4(pelvisInverse).sub(panelRoot);
    const span=Math.hypot(panelTip.y,panelTip.z);
    if (span<1e-5) return 0;
    const flare=Math.atan2(panelTip.z,-panelTip.y);
    const width=Math.max(.01,Math.abs(legs[0].pivot.x-legs[1].pivot.x)*.5);
    const side=Math.sign(panelRoot.x);
    let angle=0,spread=0;
    for (const leg of legs) {
      if (Math.sign(leg.pivot.x)===side) {
        const edge=clamp(Math.abs(panelRoot.x)/width-.48,0,1);
        spread=side*edge*Math.max(0,side*leg.spread-.08);
      }
      const sign=Math.sign(leg.angle);
      const facing=clamp(.52+sign*panelRoot.z/width,0,1);
      const clearance=sign*offset.subVectors(panelRoot,leg.pivot).dot(leg.normal);
      const tangent=Math.asin(clamp((leg.radius*1.15-clearance)/span,-1,1));
      const weight=clamp(2.05-Math.abs(panelRoot.x-leg.pivot.x)/width,0,1);
      const lift=weight*facing*clamp(sign*(leg.angle-flare)+tangent,0,Math.abs(leg.angle));
      if (lift>Math.abs(angle)) {
        angle=sign*lift;
        support.copy(leg.normal).transformDirection(waist.matrixWorld).multiplyScalar(sign);
      }
    }
    // With straight legs retain the original cut on the inside of the
    // pleats. A swinging hem may pass between the two thigh capsules.
    if (!angle) support.set(panelRoot.x,0,panelRoot.z).transformDirection(waist.matrixWorld);
    panelRotation.setFromAxisAngle(lateral,-angle);
    if (spread) panelRotation.multiply(sideRotation.setFromAxisAngle(forward,spread));
    return Math.max(Math.abs(angle),Math.abs(spread));
  }

  function bind(skin, bones, anchor, skirt=false,role=null) {
    if (skirt && !skin.dynamics?.length) skin=skirtProfiles(skin,rig);
    if (chest.size) bones=bones.map((driver,i)=>{
      const link=chest.get(driver);
      if (!link || skin.dynamicBindings?.[i]) return driver;
      if (!chestProxies.has(driver)) {
        const proxy=physicsJoint(driver);
        chestProxies.set(driver,proxy);
        link.active=true;
        roles.add(link.role);
        chains.set(link.root,link);
        bindings.push({node:link,chain:link,driver,proxy});
      }
      return chestProxies.get(driver);
    });
    if (!skin.dynamicBindings || !skin.dynamics?.length) return bones;
    const local=skin.dynamics.map(profile=>{
      if(profile.noShake&&!profile.turnOnly)return null;
      if (!profile.bones?.length || !["hair","accessory","clothes"].includes(profile.role)) return null;
      // A zero editor weight locks playback. For a manual turn only, use
      // the original strand's joints without re-enabling its native solver.
      // Explicitly disabled chains and duplicate layers keep their own rules.
      if(profile.previewWeight===0){
        if(role!=="hair"||profile.role!=="accessory"||profile.attachment?.domain!=="head"||
           profile.version!==2||profile.turnPeer||profile.noShake||profile.bones.length<3)return null;
        profile={...profile,turnOnly:true,previewWeight:.35,gravity:null,force:null};
      }
      const id=profile.identity ? key(profile.identity) : profile;
      if (!chains.has(id)) {
        const chain=buildChain(profile,rig,anchor,hasGameRig);
        if(chain.turnOnly)for(const p of chain.points)p.damping=Math.max(.22,p.damping);
        if(profile.follow)chain.follow=chains.get(profile.follow.key)?.points[profile.follow.node];
        if (role) chain.role=role;
        chains.set(id,chain);
      }
      return chains.get(id);
    });
    return bones.map((driver,i)=>{
      const pair=skin.dynamicBindings[i];
      if (!pair) return driver;
      const chain=local[pair[0]];
      const index=Number(String(pair[1]).split(":").pop());
      const peer=skin.dynamics[pair[0]]?.turnPeer;
      if(!chain&&peer&&role==="hair"){
        const proxy=physicsJoint(driver);
        turnLayers.push({driver,proxy,peer,index});
        return proxy;
      }
      const node=chain?.points[index];
      if (!node) return driver;
      const proxy=physicsJoint(driver);
      roles.add(chain.role);
      bindings.push({chain,node,driver,proxy});
      onBinding?.(chain,node,driver,proxy);
      return proxy;
    });
  }

  const thighs=capsules.filter(c=>c.thigh);
  // Keep the original card solver intact. Native preview settings belong
  // only to this Unity session and are reversible on detach or switch.
  const originalCapsules=capsules.length;
  const originalJoints=new Map([...new Set(chest.values())].map(link=>[link,{
    damping:link.damping,spring:link.spring,compliance:link.compliance,driveScale:link.driveScale
  }]));
  let contactFloor=false,pluginActive=false;
  function setUnityPhysics(profile){
    if(!profile&&!pluginActive)return {};
    pluginActive=!!profile;
    capsules.length=originalCapsules;
    contactFloor=!!profile?.floor;
    for(const row of profile?.capsules||[]){
      const owner=rig.names.get(row.owner);
      if(!owner||!(row.radius>0)||row.a?.length!==3||row.b?.length!==3)continue;
      const thigh=/^cf_s_thigh\d+_([LR])$/.exec(row.owner)?.[1];
      capsules.push({owner,thigh,profile:row,start:point(),axis:point(),radius:0,lengthSq:0});
    }
    thighs.splice(0,thighs.length,...capsules.filter(c=>c.thigh));
    for(const leg of legs)leg.colliders=thighs.filter(c=>c.thigh===leg.side);
    let mapped=0;
    for(const [link,original] of originalJoints){
      Object.assign(link,original);
      if(profile?.parameters?.length===4&&chains.has(link.root)){
        const [damping,elasticity,stiffness,inert]=profile.parameters;
        link.damping=clamp(damping,.06,1);
        link.spring=clamp(elasticity,.025,.65);
        link.compliance=1-clamp(stiffness,0,1);
        link.driveScale=original.driveScale*(1-clamp(inert,0,1));
        mapped++;
      }
    }
    step(0,true,true);
    return {bpc:mapped,colliders:capsules.length-originalCapsules};
  }
  const normalStep=point(),slide=point(),beforeContact=point();
  // A point exactly on a capsule axis has no unique normal. Prefer the
  // direction it arrived from, then the authored rest offset.
  function contactAxis(p,c){
    for(const sample of [p.previous,p.target,p.parent.position]){
      normalStep.subVectors(sample,c.start);
      normalStep.addScaledVector(c.axis,-clamp(normalStep.dot(c.axis)/c.lengthSq,0,1));
      if(normalStep.lengthSq()>1e-12)return normalStep.normalize();
    }
    if(c.axis.lengthSq()<1e-12)return normalStep.set(1,0,0);
    slide.copy(c.axis).normalize();
    normalStep.set(Math.abs(slide.x)<.9?1:0,Math.abs(slide.x)<.9?0:1,0);
    return normalStep.addScaledVector(slide,-normalStep.dot(slide)).normalize();
  }
  function collide(p,skirt=false,scale=null) {
    for (const c of skirt ? thighs : capsules) {
      offset.subVectors(p.position,c.start);
      offset.addScaledVector(c.axis,-clamp(offset.dot(c.axis)/c.lengthSq,0,1));
      // Skirt particles include an entire pleat in their exported radius.
      // Use its inner edge for contact, rather than displacing the full pleat.
      if(c.profile.inside&&scale===null)continue;
      const r=skirt ? c.radius*.86+p.radius*.18 : c.radius+p.radius*(scale??.7);
      const d=offset.lengthSq();
      if(d<=1e-12){
        if(!c.profile.inside&&r>0)p.position.addScaledVector(contactAxis(p,c),r);
      }else if(c.profile.inside?d>r*r:d<r*r)p.position.addScaledVector(offset,r/Math.sqrt(d)-1);
    }
  }

  function orientSleeve(frame,root){
    adjusted.copy(frame.local).transformDirection(root.driver.matrixWorld);
    frame.swing.setFromUnitVectors(adjusted,frame.down);
    frame.clearance=0;
    const left=rig.names.get("cf_j_arm00_L"),right=rig.names.get("cf_j_arm00_R");
    if(!left||!right)return;
    base.setFromMatrixPosition(left.matrixWorld);
    end.setFromMatrixPosition(right.matrixWorld);
    const side=frame.outward.subVectors(base,end);
    side.y=0;
    if(side.lengthSq()<1e-6)return;
    side.normalize().multiplyScalar(frame.side);
    base.lerp(end,.5);
    offset.copy(root.rest).applyMatrix4(root.driver.matrixWorld).sub(base);
    frame.clearance=Math.max(0,frame.reach-offset.dot(side));
  }

  // Guide the upper fabric around the body as the elbows come in. Below
  // that bend the free end hangs down, with the original segment lengths.
  function hangSleeve(frame,p,parent,root){
    along.subVectors(p.target,parent.target).applyQuaternion(frame.swing);
    const length=along.length();
    if(length<1e-6){p.goal.copy(parent.goal);return;}
    const travelled=offset.subVectors(parent.goal,root.goal).dot(frame.outward);
    const gap=clamp(frame.clearance-travelled,0,length*.7);
    const drop=clamp(offset.dot(frame.down)/frame.drop,0,1);
    along.normalize().lerp(frame.down,drop);
    along.addScaledVector(frame.outward,Math.max(0,gap/length-along.dot(frame.outward)));
    p.goal.copy(parent.goal).add(along.setLength(length));
  }

  const accelerationStep=point(),restGravity=point(),frameRotation=new Quaternion();
  function advance(chain,t,reset,skip=false) {
    const skirt=chain.skirt && hasLegRig;
    const lift=skirt ? drape(chain.points) : 0;
    const wind=chain.turnOnly?0:breeze*(1-.70*Math.min(lift,1))*(.65+.25*Math.sin(3.2*t)+.1*Math.sin(7.1*t));
    const root=chain.points[0];
    const frame=chain.drapeFrame;
    if(frame)orientSleeve(frame,root);
    const strand=chain.role==="hair"||chain.role==="accessory"&&!chain.skirt;
    accelerationStep.copy(chain.force).add(chain.gravity);
    // Authored DynamicBone garments have the same rest-gravity frame as
    // hair. Constant gravity already shaped the pleats in the prefab.
    if((strand||chain.authored&&chain.role==="clothes")&&chain.gravity.lengthSq()>0){
      // Gravity already acted on the authored rest shape. Only the change
      // in its projection after rotating the attachment should move the tip.
      frameRotation.setFromRotationMatrix(origin.extractRotation(root.driver.matrixWorld));
      if(reset||!chain.localGravity.lengthSq())
        chain.localGravity.copy(chain.gravity).applyQuaternion(rotation.copy(frameRotation).invert());
      restGravity.copy(chain.localGravity).applyQuaternion(frameRotation);
      accelerationStep.addScaledVector(chain.gravity,-clamp(restGravity.dot(chain.gravity)/chain.gravity.lengthSq(),0,1));
    }
    const native=chain.nativeStrand;
    const scale=native?adjusted.setFromMatrixColumn(root.driver.matrixWorld,0).length():1;
    accelerationStep.clampLength(0,native ? .01 : .004);
    for (const p of chain.points) {
      const parent=p.parent;
      p.previousTarget.copy(p.goal);
      p.target.copy(p.rest).applyMatrix4(p.driver.matrixWorld);
      p.goal.copy(p.target);
      if(frame&&parent)hangSleeve(frame,p,parent,root);
      if(chain.follow)p.goal.applyMatrix4(chain.follow.delta);
      if (lift && parent) p.goal.sub(root.target).applyQuaternion(panelRotation).add(root.target);
      if (!parent || reset || !enabled || p.goal.distanceToSquared(p.previousTarget)>.09) {
        p.position.copy(p.goal);
        p.previous.copy(p.goal);
        continue;
      }
      along.subVectors(p.goal,parent.goal);
      const length=along.length();
      if (length<1e-6) {
        p.position.copy(parent.position);
        p.previous.copy(p.position);
        continue;
      }
      // Carry part of the parent's motion into both Verlet samples. A pure
      // translation must not keep accelerating the chain.
      const carrier=strand?root:parent;
      offset.subVectors(carrier.goal,carrier.previousTarget).multiplyScalar(skip?1:p.inertia*(strand?1:.75));
      velocity.subVectors(p.position,p.previous);
      if(!strand)velocity.sub(offset);
      velocity.multiplyScalar(1-p.damping);
      p.previous.copy(p.position).add(offset);
      p.position.add(offset);
      if(!skip){
        const gain=native ? scale : p.freeHem ? 1 : chain.skirt ? .32 : .65;
        p.position.add(velocity).addScaledVector(accelerationStep,gain);
        if (turnTicks) turnParticle(p,length,chain.skirt);
        p.position.x+=wind*length*.065;
        p.position.z+=wind*length*.017*Math.sin(t*4.5);
      }
      direction.copy(along).add(parent.position);
      if(native){
        // Weight limits displacement from rest before collision, not after.
        if(!skip)p.position.lerp(direction,p.spring);
        // DynamicBone bypasses the rest-position limiter at zero effective
        // stiffness. An artificial two-length cap changes the direction after
        // a fast root movement, even once segment length is restored.
        const stiffness=1-(1-p.stiffness)*clamp(chain.weight,0,1);
        if(stiffness>0){
          offset.subVectors(p.position,direction).clampLength(0,2*length*(1-stiffness));
          p.position.copy(direction).add(offset);
        }
        if(!skip&&(chain.collision||capsules.length>originalCapsules))collide(p,false,scale);
        offset.subVectors(p.position,parent.position);
        if(!skip&&chain.axis){
          if(parent.plane)adjusted.copy(parent.plane).transformDirection(parent.driver.matrixWorld);
          else adjusted.setFromMatrixColumn(parent.driver.matrixWorld,chain.axis-1).normalize();
          offset.addScaledVector(adjusted,-adjusted.dot(offset));
        }
        // Dormant strands may rest inside an authored collider. Bound the
        // temporary deflection after contact, then restore segment length.
        if(chain.turnOnly)offset.sub(along).clampLength(0,.35*length).add(along);
        if(offset.lengthSq()<1e-12)offset.copy(along);
        p.position.copy(parent.position).add(offset.setLength(length));
        if(contactFloor&&chain.role==="hair"&&p.position.y<p.radius*scale){
          // Intersect the segment-length sphere with the contact plane.
          const y=clamp(p.radius*scale-parent.position.y,-length,length);
          offset.y=0;
          if(offset.lengthSq()<1e-12)offset.set(1,0,0);
          offset.setLength(Math.sqrt(Math.max(0,length*length-y*y)));
          offset.y=y;
          p.position.copy(parent.position).add(offset);
        }
        continue;
      }
      if(!skip)p.position.lerp(direction,p.spring*.63);
      if ((chain.collision||capsules.length>originalCapsules) && !skirt) collide(p);
      // Constrain stretch and bound angular excursion, including during abrupt
      // motion changes. Stiff roots retain the cut of the garment.
      // Blend back to the knee guard as the leg rises. A hard switch at
      // lift=0 would snap the panel during the first frame of each step.
      const loose=p.freeHem?clamp(1-lift/.4,0,1):0;
      const swing=chain.skirt ? (.36+.54*loose)/(1+lift) : .56;
      offset.subVectors(p.position,direction).clampLength(0,length*(1-p.stiffness)*swing);
      if (chain.axis) {
        adjusted.setFromMatrixColumn(parent.driver.matrixWorld,chain.axis-1).normalize();
        offset.addScaledVector(adjusted,-adjusted.dot(offset));
      }
      offset.multiplyScalar(chain.weight);
      offset.add(along).setLength(length);
      p.position.copy(parent.position).add(offset);
      if(contactFloor&&chain.role==="hair"&&p.position.y<p.radius){
        p.position.y=p.radius;
        offset.subVectors(p.position,parent.position).setLength(length);
        p.position.copy(parent.position).add(offset);
      }
      if (skirt && (chain.collision||capsules.length>originalCapsules)) {
        // A free end can otherwise fall through the leg between the discrete
        // capsules. Limit only inward motion, leaving the hem free to swing.
        const depth=adjusted.subVectors(p.goal,p.position).dot(support);
        const slack=(p.freeHem ? .10+1.7*loose : lift ? .10 : .18)*length;
        if (depth>slack) p.position.addScaledVector(support,depth-slack);
        // Projecting back to the fixed bone length may put the pleat
        // inside the thigh again. Recheck only particles that moved.
        for(let pass=0;pass<3;pass++){
          beforeContact.copy(p.position);
          collide(p,true);
          offset.subVectors(p.position,parent.position);
          if(offset.lengthSq()<1e-12)offset.copy(along);
          p.position.copy(parent.position).add(offset.setLength(length));
          if(beforeContact.distanceToSquared(p.position)<1e-12)break;
        }
      }
    }
    for (const p of chain.points) {
      rotation.identity();
      if (p.rotate && p.children.length===1) {
        const child=p.children[0];
        direction.subVectors(child.target,p.target);
        if(frame)direction.applyQuaternion(frame.swing);
        adjusted.subVectors(child.position,p.position);
        if (direction.lengthSq()>1e-10 && adjusted.lengthSq()>1e-10) {
          rotation.setFromUnitVectors(direction.normalize(),adjusted.normalize());
        }
      }
      if(frame)rotation.multiply(frame.swing);
      p.delta.makeRotationFromQuaternion(rotation).setPosition(p.position)
        .multiply(origin.makeTranslation(-p.target.x,-p.target.y,-p.target.z));
    }
  }

  function simulate(chain,t,dt){
    if(!(chain.nativeStrand||chain.authored&&chain.role==="clothes")||!chain.rate)return advance(chain,t,false);
    // DynamicBone carries the root even on frames without a physics tick.
    // The game drops accumulated time after three catch-up steps.
    chain.cycles+=chain.rate*dt;
    const count=Math.min(3,Math.floor(chain.cycles+1e-8));
    chain.cycles=count===3?0:Math.max(0,chain.cycles-count);
    if(!count)advance(chain,t,false,true);
    for(let i=0;i<count;i++)advance(chain,t,false);
  }
  function endOrbit(){
    held?.restore();
    held=null;
    sampleTurn(true);
  }

  // Advance all authored chains in dependency order against a fixed pose.
  // Slow components must get a real integration step before testing rest.
  function equilibrate(t){
    const active=[...chains.values()].filter(chain=>chain.active&&chain.points&&!chain.turnOnly);
    const count=active.reduce((total,chain)=>total+chain.points.length,0);
    if(!count)return;
    const budget=Math.min(180,Math.max(12,Math.floor(120000/count)));
    const slowest=Math.min(60,...active.map(chain=>chain.rate||60));
    const window=Math.min(budget,Math.ceil(60/slowest)*5);
    let quiet=0;
    for(let frame=0;frame<budget&&quiet<window;frame++){
      let residual=0;
      for(const chain of active){
        simulate(chain,t,1/60);
        for(const p of chain.points)
          residual=Math.max(residual,p.position.distanceToSquared(p.previous));
      }
      quiet=residual<1e-12?quiet+1:0;
    }
    for(const chain of active)chain.cycles=0;
  }

  const currentPos=point(),restPos=point(),currentScale=point(),restScale=point();
  const currentRot=new Quaternion(),restRot=new Quaternion();
  function publish(proxy,driver,delta,scale,turnOnly=false){
    const out=proxy.userData.correction;
    if(delta)out.copy(delta);
    else out.identity();
    if(scale)out.scale(scale);
    if((held||turnOnly)&&turnMix<1){
      const base=held?.palette.get(proxy);
      out.decompose(currentPos,currentRot,currentScale);
      if(base)base.decompose(restPos,restRot,restScale);
      else {restPos.set(0,0,0);restRot.identity();restScale.set(1,1,1);}
      const mix=turnMix*turnMix*(3-2*turnMix);
      out.compose(restPos.lerp(currentPos,mix),restRot.slerp(currentRot,mix),restScale.lerp(currentScale,mix));
      proxy.matrixWorld.makeRotationFromQuaternion(restRot).setPosition(restPos)
        .multiply(driver.matrixWorld).scale(restScale);
      return;
    }
    if(delta)proxy.matrixWorld.multiplyMatrices(delta,driver.matrixWorld);
    else proxy.matrixWorld.copy(driver.matrixWorld);
    if(scale)proxy.matrixWorld.scale(scale);
  }
  function step(t, reset=false,settle=false,dt=1/60) {
    if(reset){
      endOrbit();
      clock=0;
      epoch++;
    }else if(!held)clock+=dt;
    if(turnTicks)sampleTurn(false);
    if(held&&!turnTicks){endOrbit();return;}
    if (enabled && bindings.length) {
      for (const chain of chains.values()) if (chain.active && chain.role==="chest") advanceChest(chain,reset);
      updateCapsules(capsules,chest);
      measureLegs();
      for (const chain of chains.values()) if (chain.active && chain.role!=="chest") {
        if(reset||chain.turnOnly&&!turnMix){
          chain.cycles=0;
          advance(chain,t,true);
        }else simulate(chain,t,dt);
      }
      if(hasGameRig&&reset&&settle)equilibrate(t);
    }
    for (const {proxy,driver,node,chain} of bindings) {
      if (enabled && chain.active) {
        const correction=chain.role==="chest"?chain.section(driver):node;
        publish(proxy,driver,correction.delta,correction.scale,chain.turnOnly);
      }
      else publish(proxy,driver);
    }
    // Resolve after all slots are bound. Blend around each joint, so
    // returning to the authored pose cannot shrink the mesh or leave a snap.
    for(const {driver,proxy,peer,index} of turnLayers){
      const live=enabled && turnMix>0 && chains.get(peer);
      const p=live?.active && live.points[index];
      if(!p){publish(proxy,driver);continue;}
      if(turnMix===1||held){publish(proxy,driver,p.delta);continue;}
      turnRotation.setFromRotationMatrix(p.delta).slerp(rotation.identity(),1-turnMix);
      turnPosition.lerpVectors(p.target,p.position,turnMix);
      turnDelta.makeRotationFromQuaternion(turnRotation).setPosition(turnPosition)
        .multiply(origin.makeTranslation(-p.target.x,-p.target.y,-p.target.z));
      publish(proxy,driver,turnDelta);
    }
    // A paused pose can sleep once both the input and its rendered correction
    // have settled. The turn budget bounds even undamped or trapped chains.
    if(held&&turnTicks<120&&spin.lengthSq()<1e-12){
      let quiet=true;
      for(const [proxy,base] of held.palette){
        const values=proxy.userData.correction.elements;
        if(values.some((v,i)=>Math.abs(v-base.elements[i])>1e-6)){quiet=false;break;}
      }
      held.quiet=quiet?held.quiet+1:0;
      if(held.quiet>=5)endOrbit();
    }
  }
  return {
    bind,step,turn,roles,setUnityPhysics,
    // Monotonic simulation time is independent of clip speed and display FPS.
    // During orbit the contact-aware preview solver owns the temporary pose.
    stream(){
      const local=enabled&&!breeze&&!contactFloor&&capsules.length===originalCapsules;
      const body=enabled&&torsoProfile===naturalProfile&&!pluginActive&&chestEnabled;
      // Raised legs require the preview's articulated panel constraints.
      const lift=hasLegRig?Math.max(...legs.map(leg=>Math.abs(leg.angle))):0;
      const garmentMix=1-clamp((lift-.25)/.4,0,1);
      return [epoch,clock,local&&nativeHair?1-turnMix:-1,body?1-turnMix:-1,
        local&&nativeClothes?garmentMix*(1-turnMix):-1];
    },
    resume(){if(held)endOrbit();},
    get turning() {return turnTicks>0;},
    get count() {return chains.size;},
    configure(on,wind=0,inertia=1,groups={},profile=naturalProfile) {
      let changed=enabled!==on;
      if(profile!==torsoProfile){
        torsoProfile=profile;
        for(const link of originalJoints.keys())link.ready=false;
        changed=true;
      }
      for (const chain of chains.values()) {
        const active=groups[chain.role]!==false;
        if (active!==chain.active) changed=true;
        chain.active=active;
      }
      enabled=on;
      nativeHair=groups.hair!==false;
      nativeClothes=groups.clothes!==false;
      chestEnabled=groups.chest!==false&&chestProxies.size>0;
      breeze=clamp(wind,0,1);
      turnStrength=clamp(inertia,0,2);
      if (!turnStrength && turnTicks)endOrbit();
      if (changed) step(0,true,true);
    }
  };
}
