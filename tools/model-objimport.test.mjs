import {test} from "node:test";
import assert from "node:assert/strict";
import {applyObjImport} from "../frontend/model-objimport.js";
import {resolveMaterials} from "../frontend/model-materials.js";

const part=(slot,renderer="MeshRenderer")=>({
  name:"sphere",object:"sphere",renderer,enabled:true,clothesStates:["normal"],
  previewPart:{role:"accessory",partIndex:slot},geometry:{groups:[]},
  materials:["base"],matrix:[1,0,0,0,0,1,0,0,0,0,1,0,.1,.2,.3,1],
  runtimeAttachment:{domain:"body",joint:"a_n_arm_R"}
});
const geometry=(name,offset=0)=>({name,offset,slot:3,vertices:3,indices:3});

test("ObjImport replaces the selected static host, preserving the rig and submesh ranges",()=>{
  const host=part(3), other=part(4);
  const packet={meshes:[host,other]};
  const {meshes,notes}=applyObjImport(packet,[geometry("Plane"),geometry("Plane.001",108)],216);
  assert.equal(meshes.length,3);
  assert.equal(meshes[2],other);
  assert.equal(meshes[0].matrix,host.matrix);
  assert.equal(meshes[1].runtimeAttachment,host.runtimeAttachment);
  assert.deepEqual(meshes[1].geometry.uv[0],[156,24]);
  assert.deepEqual(meshes[1].geometry.normal,[180,36]);
  assert.equal(host.name,"sphere");
  assert.deepEqual(notes,[]);
});

test("base shader is inherited before exact imported overrides; stale Plane texture stays unused",()=>{
  const packet={meshes:[part(3),part(4)],materials:[{id:"base",name:"holder",shader:"Standard",textures:[]}]};
  packet.meshes=applyObjImport(packet,[geometry("Plane.001")],108).meshes;
  const edits=[
    {kind:"shader",name:"holder",value:"xukmi/MainItemPlus"},
    {kind:"texture",name:"Plane",property:"MainTex",texture:"9"},
    {kind:"texture",name:"Plane.001",property:"MainTex",texture:"8"}
  ].map(e=>({...e,object:2,slot:3}));
  const images=new Map();
  const {meshes,sources,diagnostics,report}=resolveMaterials(packet,images,edits);
  const material=sources.get(meshes[0].materials[0]);
  assert.equal(material.shader,"xukmi/MainItemPlus");
  assert.equal(material.name,"Plane.001");
  assert.equal(material.textures[0].texture,"me:8");
  assert.ok(!images.has("me:9"));
  assert.equal(sources.get(meshes[1].materials[0]).name,"holder");
  assert.equal(report.matched,2);
  assert.equal(diagnostics.imported,1);
  assert.equal(diagnostics.skipped,1);
  assert.equal(diagnostics.rows[0].hint,"Plane.001");
});

test("missing, skinned and truncated hosts never produce partial geometry",()=>{
  for(const hosts of [[],[part(3,"SkinnedMeshRenderer")],[part(3)]]){
    const result=applyObjImport({meshes:hosts},[geometry("first"),geometry("second",108)],128);
    assert.deepEqual(result.meshes,hosts);
    assert.equal(result.notes.length,1);
  }
});
