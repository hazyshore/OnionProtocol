import {test} from "node:test";
import assert from "node:assert/strict";
import {Bone, Box3, BufferGeometry, BufferAttribute, Matrix4, Mesh, Skeleton, SkinnedMesh, Vector3} from "../frontend/vendor/model/three.js";
import {createTurntable,orbitCenter,poseBounds,shoePivot} from "../frontend/model-turntable.js";
import {createShading} from "../frontend/model-shading.js";

const near=(a,b)=>assert.ok(a.distanceTo(b)<1e-6,`${a.toArray()} != ${b.toArray()}`);

test("costume accessories below the soles do not move the floor on restore",()=>{
  function piece(role,partIndex,y,visible=true){
    const geo=new BufferGeometry();
    geo.setAttribute("position",new BufferAttribute(new Float32Array([0,y,0,.5,1,0]),3));
    const mesh=new Mesh(geo);
    mesh.userData.previewPart={role,partIndex};
    mesh.visible=visible;
    return mesh;
  }
  const body=piece("body",0,.02),shoes=piece("clothes",8,0);
  const extra=piece("accessory",35,-.15),hidden=piece("clothes",7,-.3,false);
  const original=[body,shoes,extra,hidden];
  assert.equal(poseBounds(original).min.y,0);
  assert.equal(poseBounds([body,piece("clothes",7,-.125)]).min.y,-.125);
  assert.equal(poseBounds(original).min.y,0);
  shoes.visible=false;
  assert.ok(Math.abs(poseBounds(original).min.y-.02)<1e-6);
  assert.ok(Math.abs(poseBounds([extra]).min.y+.15)<1e-6);
});

test("ankle midpoint stays fixed through a full turn regardless of tail or side prop",()=>{
  const table=createTurntable(),left=new Bone(),right=new Bone();
  const rig={names:new Map([["cf_j_foot_L",left],["cf_j_foot_R",right]])};
  table.rig.position.set(.4,0,-.1);
  left.position.set(-.15,.03,.05);right.position.set(.05,.09,-.15);
  table.rig.add(left,right);table.updatePose();
  const box=new Box3(new Vector3(-.5,-.1,-3),new Vector3(2,1.9,.3));
  const center=orbitCenter(rig,box);
  near(center,new Vector3(.35,.9,-.15));
  box.min.z=-10;box.max.x=8;
  near(orbitCenter(rig,box),center);
  const feet=new Vector3(.35,.06,-.15);
  for(let i=-12;i<=12;i++){
    table.rotate(i*Math.PI/6,center);
    near(feet.clone().applyMatrix4(table.root.matrix),feet);
  }
  left.position.z+=.2;table.updatePose();
  near(center,new Vector3(.35,.9,-.15));
  near(orbitCenter(rig,box),new Vector3(.35,.9,-.05));
});

test("heel-aware pivot accounts for the posed lower leg without changing the rig",()=>{
  const names=new Map(),root=new Bone(),feet=[];
  root.position.z=.18;
  for(const side of ["L","R"]){
    const calf=new Bone(),foot=new Bone(),toe=new Bone();
    calf.name="cf_j_leg03_"+side;
    root.add(calf);calf.add(foot);foot.add(toe);
    calf.scale.y=1.2;foot.position.y=-.3;
    names.set("cf_j_foot_"+side,foot);names.set("cf_j_toes_"+side,toe);
    feet.push(foot);
  }
  root.updateMatrixWorld(true);
  const box=new Box3(new Vector3(-1,0,-2),new Vector3(1,2,1));
  near(orbitCenter({names},box,{leg:30}),new Vector3(0,1,0));
  near(orbitCenter({names},box),new Vector3(0,1,.18));
  for(const foot of feet)near(foot.getWorldPosition(new Vector3()),new Vector3(0,-.36,.18));
  const pivot=shoePivot({names},box);
  root.position.z+=.5;
  root.updateMatrixWorld(true);
  near(pivot(30),new Vector3(0,1,0));
  near(pivot(0),new Vector3(0,1,.18));
});

test("incomplete rigs prefer a symmetric fallback over a lone foot",()=>{
  const box=new Box3(new Vector3(-1,0,-2),new Vector3(1,2,1));
  const left=new Bone(),hips=new Bone();
  left.position.x=.3;hips.position.set(.04,.95,.1);
  const names=new Map([["cf_j_foot_L",left],["cf_j_hips",hips]]);
  near(orbitCenter({names},box),new Vector3(.04,1,.1));
  names.delete("cf_j_hips");
  near(orbitCenter({names},box),new Vector3(0,1,-.5));
});

test("turntable rotates skin, outlines and rigid attachments together without rotating simulation space",async()=>{
  const table=createTurntable(), anchor=new Bone(), pivot=new Vector3(.25,1,.12);
  anchor.position.copy(pivot);
  table.rig.add(anchor);
  table.updatePose();
  const vertex=new Vector3(.25,1,.32);
  const geometry=new BufferGeometry();
  geometry.setAttribute("position",new BufferAttribute(new Float32Array(vertex.toArray()),3));
  geometry.setAttribute("skinIndex",new BufferAttribute(new Float32Array(4),4));
  geometry.setAttribute("skinWeight",new BufferAttribute(new Float32Array([1,0,0,0]),4));
  const shading=createShading(new Map(),{},{});
  const fabric=await shading.material({id:"jacket",name:"coat",textures:[],shader:"Shader Forge/main_opaque"},{role:"clothes"});
  const skin=new SkinnedMesh(geometry,[fabric]);
  skin.bind(new Skeleton([anchor]),new Matrix4());
  const accessory=new Mesh();
  accessory.position.z=.2;
  anchor.add(accessory);
  table.add(skin);
  table.add(accessory);
  shading.outline(skin);
  const vertexWorld=m=>m.getVertexPosition(0,new Vector3()).applyMatrix4(m.matrixWorld);
  const check=expected=>{
    table.root.updateMatrixWorld(true);
    near(vertexWorld(skin),expected);
    near(vertexWorld(skin.children[0]),expected);
    near(accessory.getWorldPosition(new Vector3()),expected);
    near(pivot.clone().applyMatrix4(table.root.matrixWorld),pivot);
  };
  table.updatePose();
  table.rotate(0,pivot);
  check(vertex);
  table.rotate(Math.PI/2,pivot);
  check(new Vector3(.05,1,.12));
  near(anchor.getWorldPosition(new Vector3()),pivot);
  anchor.position.y+=.15;
  table.updatePose();
  check(new Vector3(.05,1.15,.12));
  table.rotate(-Math.PI/2,pivot);
  shading.outline(skin);
  check(new Vector3(.45,1.15,.12));
  table.rotate(0,pivot);
  check(new Vector3(.25,1.15,.32));
  shading.dispose();
});

test("hair light follows head tilt and model yaw, with one preview gain shared by live materials",async()=>{
  const shading=createShading(new Map(),{},{});
  const input={id:"hair",name:"hair",textures:[],shader:"Shader Forge/main_hair",floats:{_SpeclarPallaxU:0,_SpeclarPallaxV:.5}};
  async function uniforms(live){
    const mat=await shading.material(input,{role:"hair"},"",live);
    const shader={uniforms:{},vertexShader:"#include <uv_vertex>",fragmentShader:"#include <opaque_fragment>"};
    mat.onBeforeCompile(shader);
    if (live) shading.release(mat);
    return shader.uniforms;
  }
  const initial=await uniforms(false);
  const live=await uniforms(true);
  assert.equal(initial.opHairParallax.value.x,0);
  assert.ok(initial.opHairParallax.value.y>0);
  const rest=new Vector3(0,1,0);
  shading.orientHair(rest,new Matrix4().makeRotationX(Math.PI/2),new Matrix4().makeRotationY(-Math.PI/2));
  near(initial.opHairUp.value,new Vector3(-1,0,0));
  near(rest,new Vector3(0,1,0));
  for(const [gloss,want] of [[undefined,1],[0,0],[1.5,1.5],[3,2]]){
    shading.configure({gloss,shadows:true,line:1,lighting:{key:[1,1,1],fill:[1,1,1]}});
    assert.equal(initial.opGlossGain.value,want);
    assert.equal(live.opGlossGain.value,want);
  }
  shading.dispose();
});
import {accessorySkeleton} from "../frontend/model-renderer.js";
test("accessory binding requires a valid weighted palette and exact geometry",()=>{
  const encode=x=>Buffer.from(new Float32Array(x).buffer).toString("base64");
  const raw=new Float32Array([0,0,0,0,1,0,0,0]);
  const part={position:encode([.25,.6,.1]),normal:encode([0,1,0]),joints:["leg"],bind:[new Matrix4().toArray()]};
  const joint=new Bone(),rig={names:new Map([["leg",joint]])};
  const data={skinIndex:[0,16],skinWeight:[16,16]};
  const binding=accessorySkeleton(part,rig,data,raw.buffer,1);
  assert.equal(binding.bones[0],joint);
  assert.equal(binding.position[0],.25);
  assert.equal(accessorySkeleton(part,rig,data,raw.buffer,2),undefined);
  assert.equal(accessorySkeleton({...part,joints:["unavailable"]},rig,data,raw.buffer,1),undefined);
  assert.equal(accessorySkeleton({...part,position:encode([0,NaN,0])},rig,data,raw.buffer,1),undefined);
  raw[0]=1;
  assert.equal(accessorySkeleton(part,rig,data,raw.buffer,1),undefined);
});
