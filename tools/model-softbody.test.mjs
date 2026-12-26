import test from "node:test";
import assert from "node:assert/strict";
import {Bone,Vector3} from "../frontend/vendor/model/three.js";
import {createDynamics} from "../frontend/model-physics.js";
import {naturalProfile,parseSoftBodyPreset} from "../frontend/model-softbody.js";

function rigFixture(){
  const names=["cf_j_spine03","cf_j_bust01_L","cf_d_bust02_L","cf_j_bust03_L"];
  const nodes=names.map(()=>new Bone()),[spine,base,mid,end]=nodes;
  spine.add(base);base.add(mid);mid.add(end);
  base.position.set(.06,.01,.08);mid.position.z=.028;end.position.z=.024;
  spine.updateMatrixWorld(true);
  const rig={nodes,names:new Map(names.map((v,i)=>[v,nodes[i]]))};
  const sim=createDynamics(rig,[],[],{bustDynamics:{softParameters:{damping:.14,elasticity:.17,stiffness:.47},weight:.64}});
  const bind=()=>sim.bind({joints:names},nodes,spine);
  const output=bind();
  sim.step(0,true);
  const position=i=>new Vector3().setFromMatrixPosition(output[i].matrixWorld);
  const step=(t,x=0,y=0,z=0)=>{
    spine.position.set(x,y,z);spine.updateMatrixWorld(true);sim.step(t/60);
  };
  return {sim,spine,output,nodes,position,step,bind};
}

function sample(profile,axis){
  const {sim,step,position}=rigFixture();
  sim.configure(true,0,1,{},profile);
  const v=[0,0,0];v[axis]=.004;
  const relative=()=>position(3).sub(position(1));
  const origin=relative();step(1,...v);
  return relative().sub(origin).getComponent(axis);
}

test("natural profile is directional, is the default and can switch to the original solver",()=>{
  const x=sample(undefined,0),y=sample(undefined,1);
  assert.ok(x<0&&y<x);
  assert.equal(sample(naturalProfile,0),x);
  assert.notEqual(sample("legacy",0),x);
  assert.ok(Math.abs(sample("legacy",0)-sample("legacy",1))<1e-10);
  assert.ok(Math.abs(sample({...naturalProfile,amount:0},0))<1e-10);
});

test("each segment conserves rest length and volume, has independent lag, and comes to rest",()=>{
  const {output,nodes,step,position,bind}=rigFixture();
  assert.equal(bind()[3],output[3]);
  let shapeChange=false,differential=false;
  for(let i=1;i<=750;i++){
    if(i<360)step(i,.055*Math.sin(i*.43),.05*Math.cos(i*.8),.045*Math.sin(i*.4));
    else step(i);
    const a=position(2).sub(position(1)),b=position(3).sub(position(2));
    assert.ok(Math.abs(a.length()-.028)<1e-8);
    assert.ok(Math.abs(b.length()-.024)<1e-8);
    assert.ok(a.z>0&&b.z>0);
    if(a.normalize().distanceTo(b.normalize())>.001)differential=true;
    for(const bone of output){
      assert.ok(bone.matrixWorld.elements.every(Number.isFinite));
      assert.ok(Math.abs(bone.matrixWorld.determinant()-1)<1e-6);
      if(Math.abs(new Vector3().setFromMatrixScale(bone.matrixWorld).z-1)>.0001)shapeChange=true;
    }
  }
  assert.ok(shapeChange&&differential);
  for(let i=0;i<nodes.length;i++)for(let j=0;j<16;j++)
    assert.ok(Math.abs(output[i].matrixWorld.elements[j]-nodes[i].matrixWorld.elements[j])<1e-8);
});

test("rapid pose change, profile change and disable release every previous correction",()=>{
  const {step,output,nodes,sim}=rigFixture();
  step(1,.02,.003,.018);
  assert.ok(!output[3].matrixWorld.equals(nodes[3].matrixWorld));
  step(2,.9,0,0);
  assert.ok(output[3].matrixWorld.equals(nodes[3].matrixWorld));
  step(3,.91,0,.008);
  sim.configure(true,0,1,{},"legacy");
  assert.ok(output[3].matrixWorld.equals(nodes[3].matrixWorld));
  sim.configure(true);step(4,.915,0,0);
  sim.configure(false);
  assert.ok(output.every((bone,i)=>bone.matrixWorld.equals(nodes[i].matrixWorld)));
});

function preset(extra=[]){
  const fields=[["Horizontal Compliance",58],["Vertical Compliance",90],["Forward Compliance",52],...extra];
  return ["HS2STUDIO_SOFTBODY_PRESET_1","Name=VGVzdA==","Group=Breast","ValueCount="+fields.length,
    ...fields.map(([key,v])=>"Value."+Buffer.from("p."+key).toString("base64")+"=f:"+v)].join("\n");
}
test("import normalizes bounded values and rejects malformed and unrelated files",()=>{
  const item=parseSoftBodyPreset(preset([["Root Firmness",999],["unknown",12]]));
  assert.equal(item.name,"Test");assert.equal(item.supported,4);assert.equal(item.total,5);
  assert.equal(item.profile.horizontal,.58);assert.equal(item.profile.firmness,1);
  assert.throws(()=>parseSoftBodyPreset(preset().replace("Group=Breast","Group=Region")));
  assert.throws(()=>parseSoftBodyPreset(preset([["Tip Lag","Infinity"]])));
  assert.throws(()=>parseSoftBodyPreset(preset([["Forward Compliance",.25]])));
  assert.throws(()=>parseSoftBodyPreset(preset().replace("ValueCount=3","ValueCount=4")));
  assert.throws(()=>parseSoftBodyPreset("x".repeat(65537)));
});
