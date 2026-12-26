import {test} from "node:test";
import assert from "node:assert/strict";
import {BufferGeometry,BufferAttribute} from "../frontend/vendor/model/three.js";
import {separateLining} from "../frontend/model-clothing.js";
import {liningSurface} from "../frontend/model-unity-material.js";

function fixture(){
  const g=new BufferGeometry();
  const attr=(name,n,a)=>g.setAttribute(name,new BufferAttribute(Float32Array.from(a),n));
  attr("position",3,[0,0,0, 1,0,0, 0,1,0, 1,1,0, 0,0,0, 1,0,0, 0,1,0]);
  attr("uv",2,[0,0, .4,0, 0,.4, .4,.4, .5,0, .9,0, .5,.4]);
  attr("skinIndex",4,Array(28).fill(0));
  attr("skinWeight",4,Array.from({length:28},(_,i)=>i%4?0:1));
  g.setIndex([0,1,2, 1,3,2, 6,5,4]);
  g.addGroup(0,6,0);g.addGroup(6,3,1);
  const sources=["opaque","alpha"].map(kind=>({shader:"Shader Forge/main_"+kind,
    textures:[{property:"_MainTex",texture:"atlas"}]}));
  return {g,sources};
}

test("reverse atlas faces draw one side without changing adjacent trim or source buffers",()=>{
  const {g,sources}=fixture();
  const old=g.index.array;
  separateLining(g,sources);
  assert.deepEqual([...old],[0,1,2, 1,3,2, 6,5,4]);
  assert.deepEqual([...g.index.array],[1,3,2, 0,1,2, 6,5,4]);
  assert.deepEqual(g.groups.map(x=>[x.materialIndex,x.start,x.count,x.lining]),
    [[0,0,3,false],[0,3,3,true],[1,6,3,true]]);
  const material={draw:{cull:0,queue:3040}};
  assert.deepEqual(liningSurface(material),{sourceCull:true,draw:{cull:2,queue:3040}});
  assert.equal(material.draw.cull,0);
  assert.equal(liningSurface(material,{edited:new Set(["_Cull"])}),material);
});

test("front and reverse hair atlas regions can share one material across two slots",()=>{
  for(const shader of ["Shader Forge/main_hair","Shader Forge/main_hair_front"]){
    const {g,sources}=fixture();
    const hair={...sources[0],shader};
    separateLining(g,[hair,hair]);
    assert.deepEqual(g.groups.map(v=>[v.materialIndex,v.count,v.lining]),[[0,3,false],[0,3,true],[1,3,true]]);
    const other=fixture();
    hair.edited=new Set(["_Cull"]);
    separateLining(other.g,[hair,hair]);
    assert.equal(other.g.groups.length,2);
  }
});
test("copies, different poses, UV matches, front layers and explicit culling stay intact",()=>{
  for(const change of [
    (g,s)=>s[1].copied=true,(g,s)=>s[1].edited=new Set(["_Cull"]),
    (g,s)=>s[1].textures[0].texture="other",g=>g.attributes.position.setZ(4,.01),
    g=>g.attributes.skinIndex.setX(4,1),g=>g.attributes.uv.array.copyWithin(8,0,6),
    g=>g.index.array.set([4,5,6],6)
  ]){
    const {g,sources}=fixture(),old=g.index;
    change(g,sources);separateLining(g,sources);
    assert.equal(g.index,old);assert.equal(g.groups.length,2);
  }
});
