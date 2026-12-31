import {test} from "node:test";
import assert from "node:assert/strict";
import {Bone,Matrix4} from "../frontend/vendor/model/three.js";
import {bindCharacter} from "../frontend/model-character.js";
import {animation,modelMesh} from "../frontend/model-renderer.js";

test("facial makeup keeps its authored secondary UVs without replacing the face atlas",()=>{
  const head=new Bone(),hips=new Bone(),rig={head,names:new Map([["cf_j_hips",hips]]),
    inverse:new Map([[head,new Matrix4()],[hips,new Matrix4()]])};
  const data=new ArrayBuffer(96);
  new Float32Array(data,0,9).set([0,0,0,1,0,0,0,1,0]);
  new Float32Array(data,36,6).set([0,0,1,0,0,1]);
  new Float32Array(data,60,6).set([.25,.25,.75,.25,.5,.75]);
  new Uint32Array(data,84,3).set([0,1,2]);
  const make=(role,size=24,defines={OP_FACE:1})=>{
    const geometry={position:[0,36],uv:[[36,24],[60,size]],index:[84,12],groups:[{start:0,count:3,materialIndex:0}]};
    return modelMesh({previewPart:{role},matrix:new Matrix4().toArray(),geometry},[{defines}],data,rig).geometry.attributes;
  };
  const a=make("head");
  assert.deepEqual([...a.uv.array],[0,0,1,0,0,1]);
  assert.deepEqual([...a.uv1.array],[.25,.25,.75,.25,.5,.75]);
  assert.equal(make("head",16).uv1,undefined);
  assert.equal(make("body").uv1,undefined);
  for(const role of ["body","clothes"]){
    assert.deepEqual([...make(role,24,{OP_SKIN:1}).uv1.array],[...a.uv1.array]);
    assert.equal(make(role,16,{OP_SKIN:1}).uv1,undefined);
  }
  assert.equal(make("clothes",24,{OP_NATIVE_CLOTH:1}).uv1,undefined);
});

test("duplicate renderer names resolve by instance and preserve sparse material slots",()=>{
  const root=new Bone(),driver=new Bone();
  driver.name="head";
  root.add(driver);
  const rig={root,nodes:[driver]};
  function mesh(instance){
    const joint=new Bone();
    joint.userData.driver=driver;
    joint.userData.correction=new Matrix4();
    return {userData:{instance,sourceName:"Hair"},skeleton:{bones:[driver,joint]},
      geometry:{attributes:{position:{count:3}},groups:[{materialIndex:2},{materialIndex:0}]}};
  }
  const left=mesh("left"),right=mesh("right");
  const layout={
    boneCount:3,rig:[{name:"head",parent:-1}],driven:[{index:1,driver:0},{index:2,driver:0}],
    meshes:["left","right"].map((instance,i)=>({name:"Hair",instance,slots:[2,0],count:3,bones:[0,i+1]}))
  };
  const {parts,bones}=bindCharacter(layout,[right,left],rig);
  assert.equal(parts[0],left);
  assert.equal(parts[1],right);
  assert.equal(bones[0],driver.matrix);
  assert.equal(bones[1],left.skeleton.bones[1].userData.correction);
  assert.throws(()=>bindCharacter(layout,[left,left],rig),/找不到角色部件/);
  layout.meshes[0].slots.reverse();
  assert.throws(()=>bindCharacter(layout,[right,left],rig),/材质槽不一致/);
});

test("Unity clip keeps unbound offsets, skips IK tracks and transmits shaped bind corrections",()=>{
  const root=new Bone(),controlled=new Bone();
  const rest={position:[1,2,3],scale:[1,1,1],rotation:[0,0,0,1]};
  const shaped={...rest,name:"root",position:[2,1,3],scale:[2,1,1],rotation:[0,1,0,0]};
  const rig={bindingTable:[[1,0],[2,1]],body:{nodes:[shaped,rest],restNodes:[rest,rest]},
    modifiers:{root:{rotation:true}}};
  const source={speed:2,duration:2,start:.25,bindings:[[77,1],[2,1],[1,1],[1,2],[1,3]],
    stream:[[[0,0,0,0,1]]],dense:{count:1,begin:0,rate:1,frames:2,values:[1,2]},
    constant:[1,0,0,0,2,3,4,0,0,0,1,1,1,1]};
  const sampler=animation(source,rig,[root,controlled]);
  const packed=new Float32Array(sampler.encode({owns:node=>node===controlled}));
  assert.equal(sampler.phase(1.25),.75);
  assert.deepEqual([...packed.slice(0,8)],[1,3,1,1,2,0,1,14]);
  assert.deepEqual([...packed.slice(8,15)],[0,1,6,1,-1,0,0]);
  assert.deepEqual([...packed.slice(15,18)],[0,2,9]);
  assert.equal(packed[19],-1);
  assert.equal(packed[21],0);
  assert.deepEqual([...packed.slice(22,29)],[0,3,13,2,1,1,0]);
  assert.equal(sampler.encode({owns:()=>true}).byteLength,0);
});
