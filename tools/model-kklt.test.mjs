import {test} from "node:test";
import assert from "node:assert/strict";
import {kkltNames,kkltProfile} from "../frontend/model-kklt-profiles.js";
import {previewMaterial,shaderFamily,packageProfile,faceMaterial} from "../frontend/model-materials.js";
import {shaderChoices} from "../frontend/model-material-editor.js";

const base={game:"kk",id:"original",name:"cloth",shader:"Shader Forge/main_opaque",queue:-1,
  colors:{_Color:[.3,.2,.1,1]},floats:{},textures:[{property:"_MainTex",texture:"me:2"}]};

test("KKLT 1.6.4 exposes only its sixteen public KK programs",()=>{
  const groups=shaderChoices(base.shader,[],"kk");
  assert.equal(new Set(kkltNames).size,16);
  assert.deepEqual(groups.get("KKLT"),kkltNames);
  assert.ok(!shaderChoices(base.shader,[],"kks").has("KKLT"));
  for(const name of kkltNames){
    assert.equal(shaderFamily(name,"kk"),"KKLT");
    assert.equal(shaderFamily(name,"kks"),"fallback");
    assert.equal(packageProfile(name,"kks"),undefined);
    const p=kkltProfile(name,"kk");
    assert.ok(p.queue>=1000&&p.queue<=5000);
    for(const [key,[lo,hi]] of Object.entries(p.ranges)){
      assert.ok(Number.isFinite(lo)&&Number.isFinite(hi)&&lo<=hi,key);
      assert.ok(Number.isFinite(p.defaults[key]),key);
    }
    const m=previewMaterial(base,[{kind:"shader",shader:name}]);
    assert.equal(m.queue,p.queue);
    assert.equal(m.textures[0].texture,"me:2");
    assert.deepEqual(m.shaderDefaults,[]);
  }
  for(const name of ["KKLT/Unknown","Hidden/KKLT/Pass/Opaque","KKLT/opaque","KKLT/../Skin"]){
    assert.equal(kkltProfile(name,"kk"),undefined);
    assert.equal(shaderFamily(name),"fallback");
  }
});

test("KKLT swaps respect author colours, explicit queue, zero values and map transforms",()=>{
  const p=packageProfile("KKLT/Cutout","kk");
  assert.equal(p.queue,2450);
  assert.equal(p.defaults._UseRim,0);
  for(const name of ["_MainTex","_ShadowStrengthMask","_Emission2ndMap","_BumpMap"])
    assert.ok(p.textures.includes(name));
  const m=previewMaterial(base,[
    {kind:"float",property:"_ShadowStrength",value:[0]},
    {kind:"shader",shader:"KKLT/Cutout",queue:3090},
    {kind:"color",property:"_Color",value:[.2,.4,.6,0]},
    {kind:"texture",property:"_MainTex",offset:[.2,0],scale:[2,3]}
  ]);
  assert.equal(m.queue,3090);
  assert.equal(m.floats._ShadowStrength,0);
  assert.deepEqual(m.colors._Color,[.2,.4,.6,0]);
  assert.deepEqual(m.textures[0].scale,[2,3]);
  assert.deepEqual(m.textures[0].offset,[.2,0]);
  assert.deepEqual(base.colors._Color,[.3,.2,.1,1]);
  assert.equal(base.textures[0].offset,undefined);
});

test("KKLT hair retains controller colours and facial overlays use the expression rate",()=>{
  for(const shader of ["KKLT/Hair","KKLT/HairFront"]){
    const hair=previewMaterial({...base,queue:3500,explicitQueue:true},[{kind:"shader",shader}]);
    assert.deepEqual(hair.colors._Color,base.colors._Color);
    assert.equal(hair.queue,3500);
  }
  const skin=previewMaterial({...base,colors:{_overcolor2:[1,.5,.3,1]}},[{kind:"shader",shader:"KKLT/Skin"}]);
  const face=faceMaterial(skin,{role:"head"},{defines:{OP_FACE:1},userData:{}},.25);
  assert.deepEqual(face.colors._overcolor2,[1,.5,.3,.25]);
  assert.equal(skin.colors._overcolor2[3],1);
});
