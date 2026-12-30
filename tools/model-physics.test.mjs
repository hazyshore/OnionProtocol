import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {Bone, Matrix4, Vector3, BufferGeometry, BufferAttribute, SkinnedMesh, Skeleton} from "../frontend/vendor/model/three.js";
import {createDynamics} from "../frontend/model-physics.js";
import {pairTurnLayers} from "../frontend/model-compat.js";
import {fitSleeves,fitOverInner,fitSailorTie} from "../frontend/model-clothing.js";

test("a hanging tie clears a nearby sailor shirt without moving its anchor or shared data",()=>{
  function cloth(points){
    const g=new BufferGeometry();
    g.setAttribute("position",new BufferAttribute(new Float32Array(points),3));
    g.setAttribute("skinIndex",new BufferAttribute(new Float32Array([0,0,0,0,1,0,0,0,1,0,0,0]),4));
    g.setAttribute("skinWeight",new BufferAttribute(new Float32Array([1,0,0,0,1,0,0,0,1,0,0,0]),4));
    g.setIndex([0,1,2]);
    const m=new SkinnedMesh(g);
    m.bind(new Skeleton([new Bone(),new Bone()],[new Matrix4(),new Matrix4()]),new Matrix4());
    return m;
  }
  const shirt=cloth([-.3,0,.02,.3,0,.02,0,.3,.02]);
  const tie=cloth([0,.2,.03,-.02,.1,.016,.02,.1,.016]);
  const saved=tie.geometry.attributes.position;
  fitSailorTie(shirt,tie,{joints:["neck","other"]});
  assert.equal(tie.geometry.attributes.position,saved);
  fitSailorTie(shirt,tie,{joints:["neck","cf_j_spinesk_03"]});
  const fitted=tie.geometry.attributes.position;
  assert.notEqual(fitted,saved);
  assert.equal(fitted.getZ(0),saved.getZ(0));
  assert.ok(Math.abs(fitted.getZ(1)-.025)<1e-6&&saved.getZ(1)<.017);
});

test("layered shirts keep a scaled clearance, leave other joints and shared vertices untouched",()=>{
  const hips=new Bone(),neck=new Bone(),joint=new Bone();
  neck.position.y=.24;neck.updateMatrixWorld();
  joint.scale.z=2;joint.updateMatrixWorld();
  const rig={names:new Map([["cf_j_hips",hips],["cf_j_neck",neck]])};
  const source=new Float32Array([0,.12,0,0,.12,0]);
  const geometry=new BufferGeometry();
  geometry.setAttribute("position",new BufferAttribute(source,3));
  geometry.setAttribute("normal",new BufferAttribute(new Float32Array([0,0,1,0,0,1]),3));
  geometry.setAttribute("skinIndex",new BufferAttribute(new Float32Array([0,0,0,0,1,0,0,0]),4));
  geometry.setAttribute("skinWeight",new BufferAttribute(new Float32Array([1,0,0,0,1,0,0,0]),4));
  const mesh=new SkinnedMesh(geometry);
  mesh.bind(new Skeleton([joint,joint],[new Matrix4(),new Matrix4()]),new Matrix4());
  fitOverInner(mesh,{joints:["cf_s_spine02","cf_j_hand_L"]},rig,"shirt");
  assert.ok(Math.abs(geometry.attributes.position.getZ(0)*2-.24*.033)<1e-6);
  assert.equal(geometry.attributes.position.getZ(1),0);
  assert.equal(source[2],0);
  geometry.setAttribute("position",new BufferAttribute(new Float32Array([0,.12,0,0,.01,0]),3));
  fitOverInner(mesh,{joints:["cf_s_spine02","cf_s_waist01"]},rig,"overlay");
  assert.ok(Math.abs(geometry.attributes.position.getZ(0)*2-.24*.033)<1e-6);
  assert.equal(geometry.attributes.position.getZ(1),0);
});

function fixture(collision=false,profile={},preview={}) {
  const head=new Bone();
  const rig={nodes:[head],names:new Map([["head",head]]),inverse:new Map([[head,new Matrix4()]])};
  const colliders=collision ? [{owner:["head"],a:[-.025,-.2,0],b:[-.025,-.05,0],radius:.04}] : [];
  const sim=createDynamics(rig,[{identity:["head"]}],colliders,preview);
  const skin={
    dynamics:[{
      identity:["test"], role:"hair", attachment:{joint:"head"},bodyCollisions:collision,...profile,
      bones:[0,1,2].map(i=>({parent:i-1, matrix:new Matrix4().makeTranslation(0,-.1*i,0).toArray(),parameters:profile.parameters}))
    }],
    dynamicBindings:{0:[0,"hair:0"],1:[0,"hair:1"],2:[0,"hair:2"]}
  };
  const bind=()=>sim.bind(skin,[head,head,head],head);
  const bones=bind();
  const positions=()=>bones.map((bone,i)=>new Vector3(0,-.1*i,0).applyMatrix4(bone.matrixWorld));
  sim.step(0,true);
  return {sim,head,bones,bind,positions};
}

test("a zero-weight head accessory can follow manual turns without changing playback or explicit locks",()=>{
  const make=(patch={},role="hair")=>{
    const {head,sim}=fixture(false,{}, {gaze:{profile:"kk-eyelook-core"}});
    const profile={role:"accessory",version:2,previewWeight:0,attachment:{domain:"head",joint:"head"},
      identity:["accessory",21,"asset","bundle","hair","cab","code"],...patch,
      bones:[0,1,2,3].map(i=>({parent:i-1,matrix:new Matrix4().makeTranslation(.13,-.1*i,0).toArray()}))};
    const [tip]=sim.bind({dynamics:[profile],dynamicBindings:{0:[0,"hair:3"]}},[head],head,false,role);
    const moved=()=>!tip.matrixWorld.equals(head.matrixWorld);
    sim.step(0,true,true);
    return {sim,tip,head,moved,profile};
  };
  for(const paused of [true,false]){
    const {sim,moved,profile}=make();
    for(let n=0;n<5;n++)sim.step(n/60);
    assert.equal(moved(),false);
    sim.turn(.35,0,0,new Vector3(),paused);
    for(let n=0;n<6;n++)sim.step(n/60);
    assert.ok(moved());
    for(let n=0;n<160;n++)sim.step(n/60);
    assert.equal(moved(),false);
    assert.equal(profile.previewWeight,0);
    sim.configure(true,0,0);
    sim.turn(.35,0,0,new Vector3(),paused);
    sim.step(0);
    assert.equal(moved(),false);
  }
  for(const x of [make({noShake:true}),make({},"accessory"),make({attachment:{domain:"body",joint:"head"}})]){
    x.sim.turn(.35,0,0,new Vector3());x.sim.step(0);
    assert.equal(x.moved(),false);
  }
});

test("coincident hair layers share drag motion only, leaving the saved weight and idle pose intact",()=>{
  const make=(slot,weight,x=0)=>({
    source:{file:"CAB",pathId:"77"},matrix:new Matrix4().makeTranslation(x,0,0).toArray(),
    previewPart:{role:"accessory",categoryNo:122,partIndex:slot,asset:"hat_hair"},
    liveSkin:{dynamicBindings:{0:[0,"hair:1"]},dynamics:[{
      version:2,identity:["accessory",slot,"mod","bundle","hat_hair","CAB","2"],
      role:"accessory",attachment:{domain:"head",joint:"head"},previewWeight:weight,
      bones:[0,1,2].map(i=>({parent:i-1,matrix:new Matrix4().makeTranslation(.1,-.1*i,0).toArray()}))
    }]}
  });
  assert.equal(pairTurnLayers([make(0,0),make(1,1,.2)]),0);
  assert.equal(pairTurnLayers([make(0,0),make(1,1),make(2,1)]),0);
  const layers=[make(0,0),make(1,1,.002)];
  assert.equal(pairTurnLayers(layers),1);
  assert.equal(layers[0].liveSkin.dynamics[0].previewWeight,0);
  const {sim,head}=fixture(false,{}, {gaze:{profile:"kk-eyelook-core"}});
  const [coating,live]=layers.map(x=>sim.bind(x.liveSkin,[head],head,false,"hair")[0]);
  sim.step(0,true,true);
  assert.ok(coating.matrixWorld.equals(head.matrixWorld));
  sim.turn(.4,0,0,new Vector3());
  for(let i=0;i<5;i++)sim.step(0);
  assert.ok(!coating.matrixWorld.equals(head.matrixWorld));
  assert.ok(coating.matrixWorld.equals(live.matrixWorld));
  while(sim.turning)sim.step(0);
  assert.ok(coating.matrixWorld.equals(head.matrixWorld));
  sim.configure(true,0,0);
  sim.turn(.3,0,0,new Vector3());
  assert.equal(sim.turning,false);
});

test("KKS and ordinary head-mounted hair use the authored component tick",()=>{
  for(const [profile,joint,domain] of [["kks-eyelook-core","head","head"],["kk-eyelook-core","cf_s_head","body"]]){
    const x=fixture(false,{version:2,rate:30,attachment:{domain,joint},force:[.003,0,0]},{gaze:{profile}});
    x.sim.step(1/60);
    assert.equal(x.positions()[1].x,0);
    x.sim.step(2/60);
    assert.ok(x.positions()[1].x>0);
  }
});
test("noShake holds the saved pose even when gravity, wind and animation are active",()=>{
  const a=fixture(false,{version:2,noShake:true,force:[.01,0,0],attachment:{domain:"head",joint:"head"}},
    {gaze:{profile:"kk-eyelook-core"}});
  a.sim.configure(true,1,1);
  a.head.position.x=.2;
  a.head.updateMatrixWorld(true);
  for(let i=0;i<20;i++)a.sim.step(i/60);
  assert.equal(a.sim.count,0);
  assert.ok(a.positions()[2].distanceTo(new Vector3(.2,-.2,0))<1e-6);
});

test("a held double layer responds only to manual inertia and returns to its anchor",()=>{
  const head=new Bone(),matrix=new Matrix4();
  const sim=createDynamics({nodes:[head],names:new Map([["head",head]]),inverse:new Map([[head,matrix]])},
    [{identity:["head"]}],[],{gaze:{profile:"kk-eyelook-core"}});
  const make=(slot,weight)=>({
    source:{file:"cab",pathId:"51"},matrix:matrix.toArray(),
    previewPart:{role:"accessory",categoryNo:122,partIndex:slot,asset:"hat_hair"},
    liveSkin:{dynamicBindings:{0:[0,"hair:1"]},dynamics:[{
      version:2,identity:["accessory",slot,"mod","bundle","hat_hair","cab","17"],
      noShake:true,role:"accessory",attachment:{domain:"head",joint:"head"},previewWeight:weight,
      bones:[0,1,2].map(i=>({parent:i-1,matrix:new Matrix4().makeTranslation(.09,-.1*i,0).toArray()}))
    }]}
  });
  const pair=[make(0,0),make(1,1)];
  assert.equal(pairTurnLayers(pair),1);
  const proxies=pair.map(x=>sim.bind(x.liveSkin,[head],head,false,"hair")[0]);
  sim.configure(true,1,1);
  sim.step(0,true,true);
  sim.step(1);
  assert.ok(proxies.every(p=>p.matrixWorld.equals(matrix)));
  sim.turn(.35,0,0,new Vector3());
  for(let i=0;i<6;i++)sim.step(1);
  assert.ok(proxies.every(p=>!p.matrixWorld.equals(matrix)));
  for(let i=0;i<160;i++)sim.step(1);
  assert.ok(proxies.every(p=>p.matrixWorld.equals(matrix)));
});
test("a strand on the capsule axis escapes without NaNs or stretching",()=>{
  const x=fixture(false,{version:2,rate:60,attachment:{domain:"head",joint:"head"}},
    {gaze:{profile:"kk-eyelook-core"}});
  x.sim.setUnityPhysics({capsules:[{owner:"head",a:[0,-.22,0],b:[0,0,0],radius:.015}]});
  x.sim.step(0,true,true);
  const [root,mid,tip]=x.positions();
  assert.ok(Math.abs(mid.x)>.01);
  assert.ok(Math.abs(root.distanceTo(mid)-.1)<1e-6&&Math.abs(mid.distanceTo(tip)-.1)<1e-6);
});

test("KK strand solver respects slow components, skipped updates and the three-step catch-up limit",()=>{
  const kk={gaze:{profile:"kk-eyelookcalc-0038281c-v1"}};
  const make=()=>fixture(false,{version:2,rate:30,attachment:{domain:"head",joint:"head"},force:[.003,0,0]},kk);
  const a=make(),b=make();
  a.sim.step(1/60);
  assert.equal(a.positions()[1].x,0);
  a.sim.step(2/60);
  assert.ok(a.positions()[1].x>0);
  a.sim.step(.2,false,false,.4);
  for(let i=0;i<4;i++)b.sim.step(i/30,false,false,1/30);
  assert.ok(a.positions()[2].distanceTo(b.positions()[2])<1e-7);
});

test("a free head strand preserves inertia during a fast move before the length constraint",()=>{
  const kk={gaze:{profile:"kk-eyelookcalc-0038281c-v1"}};
  const run=weight=>{
    const {sim,head,positions}=fixture(false,{version:2,rate:60,previewWeight:weight,
      attachment:{domain:"head",joint:"head"},parameters:[0,0,0,0,0]},kk);
    head.position.x=.25;
    head.updateMatrixWorld(true);
    sim.step(1/60);
    const [base,tip]=positions();
    assert.ok(Math.abs(base.distanceTo(tip)-.1)<1e-7);
    return tip.sub(base).normalize();
  };
  const inertial=new Vector3(-.25,-.1,0).normalize();
  assert.ok(run(1).distanceTo(inertial)<1e-6);
  assert.ok(run(.5).distanceTo(inertial)>.1);
});

test("KK settles head strands without advancing the rig and projects contact after stiffness",()=>{
  const profile={version:2,attachment:{domain:"head",joint:"head"},previewWeight:.08};
  const kk={gaze:{profile:"kk-eyelookcalc-0038281c-v1"}};
  const {head,positions,sim}=fixture(true,profile,kk);
  sim.step(0,true,true);
  const [root,mid,tip]=positions();
  assert.ok(mid.x>.012);
  assert.ok(Math.abs(root.distanceTo(mid)-.1)<1e-6&&Math.abs(mid.distanceTo(tip)-.1)<1e-6);
  assert.equal(head.position.lengthSq(),0);
  sim.step(0,true,true);
  assert.ok(tip.distanceTo(positions()[2])<1e-7);
  sim.step(0,true);
  assert.equal(positions()[2].x,0);
  const off=fixture(true,{...profile,previewWeight:0},kk);
  off.sim.step(0,true,true);
  assert.equal(off.positions()[2].x,0);
});
test("strand gravity is relative to the rest frame and an authored force remains active",()=>{
  const gravity=[.25,0,0];
  const neutral=fixture(false,{gravity});
  const forced=fixture(false,{gravity,force:[.002,0,0]});
  for(let i=0;i<60;i++){
    neutral.sim.step(i/60);forced.sim.step(i/60);
  }
  assert.ok(Math.abs(neutral.positions()[2].x)<1e-7);
  assert.ok(forced.positions()[2].x>.001);
  neutral.head.rotation.y=Math.PI/2;
  neutral.head.updateMatrixWorld();
  for(let i=0;i<30;i++)neutral.sim.step(1+i/60);
  const [root,mid,tip]=neutral.positions();
  assert.ok(tip.x>.001);
  assert.ok(Math.abs(root.distanceTo(mid)-.1)<1e-6&&Math.abs(mid.distanceTo(tip)-.1)<1e-6);
});

function torsoFixture(options={}) {
  const spine=new Bone(),root=new Bone(),tip=new Bone();
  spine.add(root);root.add(tip);
  root.position.set(.05,0,.07);
  tip.position.z=.055;
  spine.updateMatrixWorld(true);
  const joints=["cf_j_spine03","cf_j_bust01_L","cf_j_bust03_L"];
  const nodes=[spine,root,tip];
  const rig={nodes,names:new Map(joints.map((name,i)=>[name,nodes[i]]))};
  const profile={weight:.65,softParameters:{damping:.14,elasticity:.17,stiffness:.47}};
  const sim=createDynamics(rig,[],[],{bustDynamics:profile,...options});
  const bind=()=>sim.bind({joints},nodes,spine);
  const bones=bind();
  sim.step(0,true);
  const position=i=>new Vector3().setFromMatrixPosition(bones[i].matrixWorld);
  return {sim,spine,tip,bones,bind,position};
}

test("manual torso motion ignores remote prop bounds and respects stiffness locks",()=>{
  function sweep(pivot,stiffness){
    const {sim,position}=torsoFixture({bustDynamics:{weight:.52,softParameters:{damping:.1844,elasticity:.1922,stiffness}}});
    const rest=position(2);let peak=0;
    for(let i=0;i<16;i++){
      sim.turn(.045,0,0,pivot,true);sim.step(0);
      peak=Math.max(peak,position(2).distanceTo(rest));
    }
    for(let i=0;i<180;i++)sim.step(0);
    assert.ok(position(2).distanceTo(rest)<1e-7);
    return peak;
  }
  const near=sweep(new Vector3(),.86),far=sweep(new Vector3(-.7,.2,.6),.86);
  assert.ok(near>.0005&&near<.008);
  assert.ok(Math.abs(near-far)<1e-7);
  assert.equal(sweep(new Vector3(),1),0);
});
test("manual inertia is independent of the stiffness travel limit until it reaches the limit",()=>{
  function sweep(stiffness,yaw,paused=true){
    const {sim,position}=torsoFixture({bustDynamics:{softParameters:{damping:.19,elasticity:.195,stiffness}}});
    const rest=position(2);
    let peak=0,rebound=0;
    for(let frame=1;frame<=200;frame++){
      if(frame<=16)sim.turn(yaw,0,0,new Vector3(),paused);
      sim.step(paused?0:frame/60);
      const dx=position(2).x-rest.x;
      peak=Math.max(peak,dx);
      if(frame>16)rebound=Math.max(rebound,-dx);
    }
    assert.ok(position(2).distanceTo(rest)<1e-7);
    return {peak,rebound};
  }
  const soft=sweep(.3,.003),firm=sweep(.91,.003);
  assert.ok(soft.peak>0&&Math.abs(firm.peak/soft.peak-1)<.02);
  for(const paused of [true,false]){
    const {peak,rebound}=sweep(.91,.045,paused);
    assert.ok(peak>.002&&peak<.055*.18);
    assert.ok(rebound>.0005&&rebound<peak);
    assert.ok(sweep(.999,.15,paused).peak<=.055*.002);
    assert.equal(sweep(1,.15,paused).peak,0);
  }
});
test("gravity sliders cannot disable inertial response, explicit inertia locks still can",()=>{
  function sample(weight,paused,legacy,locked=false){
    const {sim,position}=torsoFixture({bustDynamics:{weight,softParameters:{damping:.18,elasticity:.19,stiffness:.86}}});
    sim.configure(true,0,1,{},legacy?"legacy":undefined);
    if(locked)sim.setUnityPhysics({parameters:[.18,.19,.86,1]});
    const rest=position(2);
    let peak=0;
    for(let frame=1;frame<=210;frame++){
      if(frame<=16)sim.turn(.045,0,0,new Vector3(),paused);
      sim.step(paused?0:frame/60);
      peak=Math.max(peak,position(2).distanceTo(rest));
    }
    assert.ok(position(2).distanceTo(rest)<1e-7);
    return peak;
  }
  for(const paused of [true,false])for(const legacy of [false,true]){
    const reference=sample(.5,paused,legacy);
    assert.ok(reference>1e-6&&reference<.01);
    for(const gravity of [-1,0,.01,1,2,undefined]){
      assert.ok(Math.abs(sample(gravity,paused,legacy)-reference)<1e-9,
        JSON.stringify({gravity,paused,legacy}));
    }
    assert.ok(sample(-1,paused,legacy,true)<1e-9);
  }
});
test("authored draped cloth does not receive rest gravity twice",()=>{
  const setup=force=>fixture(false,{role:"clothes",rootName:"Skirt_0_2",version:2,gravity:[.003,0,0],force});
  const still=setup([0,0,0]),driven=setup([.003,0,0]);
  for(const f of [still,driven])for(let i=1;i<80;i++)f.sim.step(i/60);
  assert.ok(Math.abs(still.positions()[2].x)<1e-8);
  assert.ok(driven.positions()[2].x>.001);
});
test("torso motion is shared by clothes, bounded, reversible and unaffected by wind",()=>{
  const {sim,bones,bind,position,tip}=torsoFixture();
  assert.equal(sim.count,1);
  assert.equal(bind()[2],bones[2]);
  const initial=position(2);
  sim.configure(true,1);
  for (let i=0;i<60;i++) sim.step(i/60);
  assert.ok(position(2).distanceTo(initial)<1e-8);
  const pivot=new Vector3();
  sim.turn(.12,0,0,pivot);
  sim.step(1);
  assert.ok(position(2).x>initial.x);
  for (let i=0;i<90;i++) {
    sim.turn(i%12<6?-1:1,.2,0,pivot);
    sim.step(i/60);
    assert.ok(Math.abs(position(2).distanceTo(position(1))-.055)<1e-7);
    assert.ok(position(2).distanceTo(initial)<.008);
  }
  for (let i=0;i<240;i++) sim.step(i/60);
  assert.ok(position(2).distanceTo(initial)<1e-7);
  assert.ok(new Vector3().setFromMatrixPosition(tip.matrixWorld).equals(initial));
});

test("torso follows clip acceleration and clears its correction on reset or disable",()=>{
  const {sim,spine,tip,bones,position}=torsoFixture();
  spine.position.x=.01;
  spine.updateMatrixWorld(true);
  sim.step(1/60);
  assert.ok(position(2).x<.06);
  sim.step(0,true);
  assert.ok(bones[2].matrixWorld.equals(tip.matrixWorld));
  sim.turn(.2,0,0,new Vector3());
  sim.step(1/60);
  sim.configure(true,0,1,{chest:false});
  assert.ok(bones[2].matrixWorld.equals(tip.matrixWorld));
  sim.configure(true);
  sim.turn(.2,0,0,new Vector3());
  sim.step(1/60);
  assert.ok(!bones[2].matrixWorld.equals(tip.matrixWorld));
  sim.configure(false);
  assert.ok(bones[2].matrixWorld.equals(tip.matrixWorld));
});

test("missing, static and already applied torso profiles keep original skinning",()=>{
  for (const options of [{bustDynamics:null},{staticBust:{enabled:true}},{bustDynamics:{applied:true,softParameters:{}}}]) {
    const {sim,bones,tip}=torsoFixture(options);
    assert.equal(bones[2],tip);
    assert.equal(sim.roles.has("chest"),false);
  }
});

test("startup and restore defaults have zero wind without disabling dynamics",()=>{
  const html=readFileSync(new URL("../frontend/index.html",import.meta.url),"utf8");
  assert.match(html,/<input[^>]*id="model-wind"[^>]*value="0"/);
  const {sim,positions}=fixture();
  for (let i=1;i<=90;i++) sim.step(i/60);
  assert.equal(positions()[2].x,0);
  sim.configure(true,1);
  for (let i=1;i<=30;i++) sim.step(i/60);
  assert.ok(positions()[2].x>.01);
  sim.configure(true);
  sim.step(0,true);
  sim.step(1/60);
  assert.equal(positions()[2].x,0);
});

test("moving roots, wind and resets preserve segment lengths",()=>{
  const {sim,head,positions,bind}=fixture();
  bind();
  assert.equal(sim.count,1);
  sim.configure(true,1);
  for(let i=0;i<360;i++) {
    head.position.set(Math.sin(i/14)*.05,0,0);
    head.updateMatrixWorld();
    sim.step(i/60);
    const [a,b,c]=positions();
    assert.ok(a.distanceTo(head.position)<1e-6);
    assert.ok(Math.abs(a.distanceTo(b)-.1)<1e-6);
    assert.ok(Math.abs(b.distanceTo(c)-.1)<1e-6);
  }
  assert.ok(positions()[2].x>head.position.x+.01);
  sim.step(0,true);
  assert.ok(Math.abs(positions()[2].x-head.position.x)<1e-6);
});

test("capsules move strands away from the body and disabling restores the rig",()=>{
  const {sim,head,bones,positions}=fixture(true);
  sim.step(1/60);
  assert.ok(positions()[1].x>.01);
  sim.configure(false,1);
  head.position.y=.2;
  head.updateMatrixWorld();
  sim.step(2/60);
  for (const bone of bones) assert.ok(bone.matrixWorld.equals(head.matrixWorld));
});

test("turn inertia follows drag direction, not pointer event count, and settles at zero wind",()=>{
  const pivot=new Vector3(0,0,-.14);
  function sweep(angle,events) {
    const {sim,positions}=fixture();
    for (let i=0;i<events;i++) sim.turn(angle/events,0,0,pivot);
    sim.step(1/60);
    const first=positions()[2].x;
    assert.ok(sim.turning);
    for(let i=2;i<=180;i++) {
      sim.step(i/60);
      const [root,middle,end]=positions();
      assert.ok(Math.abs(root.distanceTo(middle)-.1)<1e-6);
      assert.ok(Math.abs(middle.distanceTo(end)-.1)<1e-6);
    }
    assert.ok(!sim.turning);
    assert.ok(Math.abs(positions()[2].x)<1e-5);
    return first;
  }
  const right=sweep(.25,1);
  assert.ok(right>.001);
  assert.ok(Math.abs(right+sweep(-.25,1))<1e-7);
  assert.ok(Math.abs(right-sweep(.25,10))<1e-7);
});

test("inertia slider and per-role switches are independent of wind",()=>{
  const {sim,positions}=fixture();
  const centre=new Vector3(0,0,-.15);
  assert.deepEqual([...sim.roles],["hair"]);
  sim.configure(true,0,0);
  sim.turn(.3,0,0,centre);
  sim.step(1/60);
  assert.equal(positions()[2].x,0);
  assert.equal(sim.turning,false);
  sim.configure(true,1,1,{hair:false});
  for(let i=1;i<15;i++) sim.step(i/60);
  assert.equal(positions()[2].x,0);
  sim.configure(true,1,0,{clothes:false});
  for(let i=1;i<15;i++) sim.step(i/60);
  assert.ok(positions()[2].x>0);
});

test("a paused turn preserves a moving chain's contact history and simulation clock",()=>{
  const a=fixture(true,{force:[.002,0,0]}),b=fixture(true,{force:[.002,0,0]});
  for(const x of [a,b]){
    x.head.rotation.y=.15;
    x.head.updateMatrixWorld();
    x.sim.step(1/60);
  }
  const frame=a.sim.stream();
  const pivot=new Vector3(0,0,-.14);
  a.sim.turn(.25,0,0,pivot,true);
  a.sim.step(1/60);
  assert.ok(a.positions()[2].distanceTo(b.positions()[2])>1e-5);
  for(let i=0;i<180&&a.sim.turning;i++)a.sim.step(1/60);
  assert.equal(a.sim.turning,false);
  assert.deepEqual(a.sim.stream(),frame);
  for(let tick=2;tick<20;tick++){
    for(const x of [a,b])x.sim.step(tick/60);
    assert.ok(a.positions()[2].distanceTo(b.positions()[2])<1e-8);
  }
});

test("pitch acts about camera right, and a pose reset or disabled physics cancels any queued turn",()=>{
  const {sim,positions}=fixture();
  const pivot=new Vector3(0,-.7,0);
  sim.turn(0,.2,Math.PI/2,pivot);
  sim.step(1/60);
  assert.ok(positions()[2].x<0);
  sim.step(0,true);
  assert.ok(!sim.turning);
  assert.equal(positions()[2].x,0);
  sim.configure(false);
  sim.turn(1,.5,0,pivot);
  assert.ok(!sim.turning);
  sim.configure(true);
  sim.step(1/60);
  assert.equal(positions()[2].x,0);
});

test("body socket ribbons respect zero spring, pin the root and settle without changing unforced accessories",()=>{
  const make=(force,game)=>{
    const arm=new Bone();
    arm.name="a_n_arm_L";
    arm.position.set(.18,1.1,0);arm.updateMatrixWorld();
    const rig={names:new Map([[arm.name,arm]]),nodes:[arm],inverse:new Map([[arm,arm.matrixWorld.clone().invert()]])};
    const sim=createDynamics(rig,[],[],{gaze:{profile:game+"-eyelook-core"}});
    const bones=[0,1,2,3].map(i=>({parent:i-1,parameters:[.15,0,0,.9,0],matrix:new Matrix4().makeTranslation(.18+.2*i,1.1,0).toArray()}));
    const dynamics=[{role:"accessory",attachment:{domain:"body",joint:arm.name},bones,version:2,rate:60,force:[0,force,0]}];
    const proxies=sim.bind({dynamics,dynamicBindings:bones.map((_,i)=>[0,"hair:"+i])},bones.map(()=>arm),arm);
    const at=i=>new Vector3(.2*i,0,0).applyMatrix4(proxies[i].matrixWorld);
    sim.step(0,true,true);
    return {arm,sim,at};
  };
  for(const game of ["kk","kks"]){
    const {arm,sim,at}=make(-.003,game);
    assert.ok(at(3).y<.53);
    for(let n=0;n<120;n++){
      arm.position.x=.18+.06*Math.sin(n/20);arm.updateMatrixWorld();
      sim.step(n/120,false,false,1/120);
      assert.ok(at(0).distanceTo(arm.position)<1e-6);
      for(let i=1;i<=3;i++)assert.ok(Math.abs(at(i).distanceTo(at(i-1))-.2)<1e-6);
    }
    sim.configure(true,0,1,{accessory:false});
    assert.ok(Math.abs(at(3).y-1.1)<1e-6);
    assert.ok(Math.abs(make(0,game).at(3).y-1.1)<1e-6);
  }
});

test("folded unbound skirt helpers extend the hem while real end joints keep their own transforms",()=>{
  function sample(bound,folded){
    const root=new Bone(),end=new Bone(),tip=new Bone();
    root.name="cf_j_sk_04_04";end.name="cf_j_sk_04_05";tip.name=end.name+"_end";
    end.position.set(0,-.1,-.04);end.updateMatrixWorld();
    const nodes=bound?[root,end,tip]:[root,end];
    const rig={nodes,names:new Map(nodes.map(b=>[b.name,b])),inverse:new Map(nodes.map(b=>[b,b.matrixWorld.clone().invert()]))};
    let chain;
    const sim=createDynamics(rig,[],[],{gaze:{profile:"kk-test"}},c=>chain=c);
    const bones=[root,end,tip].map((b,i)=>({parent:i-1,driver:b.name,parameters:[.15,0,0,.8,0],
      matrix:new Matrix4().makeTranslation(0,i===2&&folded?0:-.1*i,i===2&&folded?0:-.04*i).toArray()}));
    const dynamics=[{role:"clothes",version:2,bones,skirt:true,skirtBase:true,force:[0,-.003,0]}];
    sim.bind({dynamics,dynamicBindings:{0:[0,"cloth:1"]}},[end],root);
    sim.step(0,true,true);
    return chain.points[2];
  }
  const p=sample(false,true);
  assert.ok(p.target.y<-.19&&p.position.y<-.19);
  assert.equal(sample(true,true).extension,undefined);
  assert.equal(sample(false,false).extension,undefined);
});

test("long sleeve pendants stay pinned and hang on opposite sides when the arms lower",()=>{
  const names=new Map(),inverse=new Map(),arms=[];
  for(const side of [1,-1]){
    const arm=new Bone();
    arm.name="cf_j_arm00_"+(side===1?"L":"R");
    arm.position.set(.1*side,1.2,0);
    arm.updateMatrixWorld();
    names.set(arm.name,arm);
    inverse.set(arm,arm.matrixWorld.clone().invert());
    arms.push(arm);
  }
  const sim=createDynamics({names,nodes:arms,inverse},[],[],{gaze:{profile:"kk-test"}});
  const chains=arms.map((arm,i)=>{
    const side=i===0?1:-1;
    const bones=[0,1,2,3].map(j=>({parent:j-1,driver:arm.name,localOffset:true,
      matrix:new Matrix4().makeTranslation(.24*side,1.2-.14*j,0).toArray()}));
    const dynamics=[{role:"clothes",version:2,bones,force:[0,-.003,0]}];
    const proxies=sim.bind({dynamics,dynamicBindings:bones.map((_,j)=>[0,"hair:"+j])},bones.map(()=>arm),arm);
    return j=>new Vector3(.14*side,-.14*j,0).applyMatrix4(proxies[j].matrixWorld);
  });
  sim.step(0,true,true);
  for(let i=0;i<2;i++)assert.ok(chains[i](3).y<.8);
  for(let n=1;n<=90;n++){
    for(const [i,arm] of arms.entries()){
      arm.rotation.z=(i===0?-1:1)*Math.min(n/60,1)*Math.PI/2;
      arm.updateMatrixWorld();
    }
    sim.step(n/60);
    for(const [i,at] of chains.entries()){
      const pin=new Vector3(i===0?.14:-.14,0,0).applyMatrix4(arms[i].matrixWorld);
      assert.ok(at(0).distanceTo(pin)<1e-7);
      for(let j=1;j<4;j++)assert.ok(Math.abs(at(j).distanceTo(at(j-1))-.14)<1e-7);
    }
  }
  assert.ok(chains[0](3).x>.14&&chains[1](3).x<-.14);
  for(const at of chains)assert.ok(at(3).y<at(0).y-.32);
  sim.configure(true,0,1,{clothes:false});
  for(const at of chains)assert.ok(Math.abs(at(3).y-at(0).y)<1e-7);
  sim.configure(true,0,1,{clothes:true});
  for(const at of chains)assert.ok(at(3).y<at(0).y-.32);
});

test("several garment particles can follow a single named joint without collapsing",()=>{
  const waist=new Bone();
  waist.position.y=1;
  waist.updateMatrixWorld();
  const rig={nodes:[waist],names:new Map([["waist",waist]]),inverse:new Map([[waist,waist.matrixWorld.clone().invert()]])};
  const sim=createDynamics(rig,[]);
  const bones=[0,1,2].map(i=>({parent:i-1,driver:"waist",matrix:new Matrix4().makeTranslation(0,1-.1*i,.12).toArray()}));
  const proxies=sim.bind({dynamics:[{role:"clothes",bones}],dynamicBindings:{0:[0,"cloth:0"],1:[0,"cloth:1"],2:[0,"cloth:2"]}},[waist,waist,waist],waist);
  const end=()=>new Vector3(0,-.2,.12).applyMatrix4(proxies[2].matrixWorld);
  sim.step(0,true);
  assert.ok(end().distanceTo(new Vector3(0,.8,.12))<1e-6);
  sim.turn(.28,0,0,new Vector3());
  sim.step(1/60);
  assert.ok(end().x>.001);
});

test("shared anchor panels keep their span and clear a raised knee",()=>{
  const root=new Bone(),names=new Map([["cf_d_sk_top",root]]);
  for(const [s,x] of [["L",.08],["R",-.08]]){
    for(const [part,z] of [["thigh00",0],["leg01",.42]]){
      const joint=new Bone();
      joint.position.set(x,-.14,z);root.add(joint);
      names.set("cf_j_"+part+"_"+s,joint);
    }
  }
  root.updateMatrixWorld(true);
  const sim=createDynamics({names,nodes:[...names.values()],inverse:new Map([[root,new Matrix4()]])},[]);
  const points=[0,1,2,3].map(i=>new Vector3(0,-.08*i,.08+.015*i));
  const bones=points.map((p,i)=>({parent:i-1,driver:"cf_d_sk_top",matrix:new Matrix4().makeTranslation(...p.toArray()).toArray()}));
  const proxies=sim.bind({dynamics:[{role:"clothes",skirt:true,bones,version:2,rate:30}],
    dynamicBindings:points.map((_,i)=>[0,"cloth:"+i])},points.map(()=>root),root);
  for(let n=0;n<90;n++){
    sim.step(n/60,n===0);
    const tip=points[3].clone().applyMatrix4(proxies[3].matrixWorld);
    assert.ok(tip.y>-.08 && tip.z>.28);
  }
});

test("KKS skirt fallback binds existing contiguous joints only",()=>{
  const names=["cf_j_sk_00_00","cf_j_sk_00_01","cf_j_sk_00_02","cf_j_sk_01_02"];
  const nodes=names.map((name,i)=>{
    const bone=new Bone();
    bone.position.y=-i*.08;
    bone.updateMatrixWorld();
    return bone;
  });
  const rig={nodes,names:new Map(names.map((name,i)=>[name,nodes[i]]))};
  const sim=createDynamics(rig,names.map(name=>({identity:[name]})),[]);
  const bones=sim.bind({joints:names},nodes,nodes[0],true);
  assert.equal(sim.count,1);
  assert.equal(bones[3],nodes[3]);
  sim.step(0,true);
  sim.configure(true,1);
  for(let i=1;i<30;i++) sim.step(i/60);
  assert.ok(bones[2].matrixWorld.elements[12]>0);
});

test("skirt clears a single lifted leg on reset and while moving, even in a tilted pelvis",()=>{
  const names=new Map(), root=new Bone();
  root.rotation.set(.5,.25,-.4);
  root.position.set(.1,.86,.25);
  names.set("cf_d_sk_top",root);
  function add(name,x,y,z) {
    const bone=new Bone();
    bone.position.set(x,y,z);
    root.add(bone);
    names.set(name,bone);
    return bone;
  }
  for (const s of ["L","R"]) {
    const x=s==="L" ? .08 : -.08;
    add("cf_j_thigh00_"+s,x,-.14,0);
    add("cf_j_leg01_"+s,x,-.56,0);
  }
  const joints=["cf_j_sk_00_00","cf_j_sk_00_01","cf_j_sk_00_02","cf_j_sk_00_03"];
  const drivers=joints.map((n,i)=>add(n,0,-.08*i,.08+.015*i));
  root.updateMatrixWorld(true);
  const sim=createDynamics({names,nodes:[...names.values()]},[]);
  const bones=sim.bind({joints},drivers,root,true);
  const inverse=root.matrixWorld.clone().invert();
  const local=b=>new Vector3().setFromMatrixPosition(b.matrixWorld).applyMatrix4(inverse);
  for (const side of ["L","R"]) {
    const knee=names.get("cf_j_leg01_"+side);
    for (let i=0;i<100;i++) {
      knee.position.setY(-.14+.015*Math.sin(i/15)).setZ(.42);
      root.updateMatrixWorld(true);
      sim.step(i/60,i===0);
      const positions=bones.map(local);
      assert.ok(positions[3].y>-.08 && positions[3].z>.28);
      for (let j=1;j<bones.length;j++) {
        assert.ok(Math.abs(positions[j-1].distanceTo(positions[j])-Math.hypot(.08,.015))<1e-6);
      }
    }
    knee.position.setY(-.56).setZ(0);
  }
  sim.configure(false,0);
  assert.ok(local(bones[3]).distanceTo(drivers[3].position)<1e-6);
});

test("sleeve fitting separates overlapping layers but leaves cuffs, seams and shared packet data intact",()=>{
  const names=new Map();
  for (const [i,name] of ["arm00","forearm01","hand"].entries()) {
    const bone=new Bone();
    bone.position.x=i*.23;
    bone.updateMatrixWorld();
    names.set("cf_j_"+name+"_L",bone);
  }
  const source=new Float32Array([0,.03,0,.15,.03,0,.15,.03,0,.44,.03,0]);
  const layers=[false,true].map(outer=>{
    const g=new BufferGeometry();
    g.setAttribute("position",new BufferAttribute(source,3));
    g.setAttribute("skinIndex",new BufferAttribute(new Float32Array(16),4));
    g.setAttribute("skinWeight",new BufferAttribute(new Float32Array(16).map((_,i)=>i%4?0:1),4));
    const mesh=new SkinnedMesh(g);
    mesh.bind(new Skeleton([new Bone()],[new Matrix4()]),new Matrix4());
    return {mesh,outer,skin:{joints:["cf_s_arm02_L"]}};
  });
  fitSleeves([layers[0]],{names});
  assert.equal(layers[0].mesh.geometry.attributes.position.array,source);
  fitSleeves(layers,{names});
  for (const {mesh,outer} of layers) {
    const p=mesh.geometry.attributes.position;
    assert.equal(p.getY(3),source[10]);
    assert.equal(p.getY(1),p.getY(2));
    assert.ok(outer ? p.getY(1)>source[4] : p.getY(1)<source[4]);
  }
  assert.equal(source[4],Math.fround(.03));
});

test("native physics data affects the solver independently of card plugin records and detaches cleanly",()=>{
  const turn=profile=>{
    const {sim,position}=torsoFixture();
    if(profile){
      const applied=sim.setUnityPhysics(profile);
      assert.equal(applied.bpc,1);
      if(profile.detach)sim.setUnityPhysics(null);
    }
    const initial=position(2);
    sim.turn(.12,0,0,new Vector3());
    sim.step(1/60);
    return position(2).distanceTo(initial);
  };
  const baseline=turn(null);
  assert.ok(baseline>0);
  const profile={parameters:[.21,.18,.5,.25]};
  assert.notEqual(turn(profile),baseline);
  assert.equal(turn({...profile,detach:true}),baseline);
  assert.ok(turn({parameters:[.2,.18,1,.25]})<1e-7);
});

test("plugin colliders attach by bone name, work without card collision metadata and release on detach",()=>{
  const {sim,positions}=fixture(false);
  const before=positions();
  const capsule={owner:"head",a:[-.025,-.2,0],b:[-.025,-.05,0],radius:.04};
  const applied=sim.setUnityPhysics({capsules:[capsule,{...capsule,owner:"absent"}]});
  assert.equal(applied.colliders,1);
  for(let i=0;i<5;i++)sim.step(i/60);
  assert.ok(positions()[1].distanceTo(before[1])>1e-5);
  sim.setUnityPhysics(null);
  assert.ok(positions()[1].distanceTo(before[1])<1e-7);
});
