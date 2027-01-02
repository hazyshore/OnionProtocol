import {test} from "node:test";
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import {kkltNames,kkltProfile,kkltNamesFor,kkltVersions} from "../frontend/model-kklt-profiles.js";
import {previewMaterial,shaderFamily,packageProfile,faceMaterial,resolveMaterials} from "../frontend/model-materials.js";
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

test("each reviewed KKLT release has its own KK-only program list and valid properties",()=>{
  assert.equal(kkltVersions.length,19);
  let total=0;
  for(const version of kkltVersions){
    const names=kkltNamesFor(version);
    total+=names.length;
    assert.deepEqual(shaderChoices(base.shader,[],"kk",version).get("KKLT"),names);
    assert.equal(shaderChoices(base.shader,[],"kks",version).has("KKLT"),false);
    assert.equal(names.includes("KKLT/SkinTess"),version.startsWith("2."));
    assert.equal(names.includes("KKLT/TransparentTess"),version.startsWith("2."));
    for(const name of names){
      const profile=packageProfile(name,"kk",version);
      assert.equal(shaderFamily(name,"kk",version),"KKLT");
      assert.equal(kkltProfile(name,"kks",version),undefined);
      for(const [key,[lo,hi]] of Object.entries(profile.ranges))
        assert.ok(lo<=profile.defaults[key]&&profile.defaults[key]<=hi,version+" "+name+" "+key);
      for(const key of profile.cubemaps)assert.ok(!profile.textures.includes(key));
    }
  }
  assert.equal(total,304);
  for(const version of ["","2.6","9.1","__proto__","constructor"]){
    assert.deepEqual(kkltNamesFor(version),[]);
    assert.equal(kkltProfile("KKLT/Skin","kk",version),undefined);
  }
  assert.equal(kkltProfile("KKLT/Hitomi","kk","1.0"),undefined);
  assert.equal(kkltProfile("KKLT/Skin","kk","1.0").defaults._UseShadow,0);
  assert.equal(kkltProfile("KKLT/Skin","kk","1.6.4").defaults._UseRim,0);
  assert.equal(kkltProfile("KKLT/Skin","kk","2.6B").defaults._UseRim,1);
});

test("the editor uses the manifest edition even when A and B share a shader bundle",()=>{
  for(const version of ["2.4","2.6"]){
    const a=kkltProfile("KKLT/Hair","kk",version+"A");
    const b=kkltProfile("KKLT/Hair","kk",version+"B");
    assert.equal(a.controls._ZWrite,true);
    assert.deepEqual(a.controls._MatCapBlendMode.at(-1),[4,"Overlay"]);
    assert.equal(b.controls._MatCapBlendMode,undefined);
    assert.ok(!b.textures.includes("_ReflectionCubeTex"));
  }
  assert.equal(kkltProfile("KKLT/Hair","kk","1.8.0").controls._MatCapBlendMode.length,4);
});

test("versioned material swaps keep explicit ME values, texture IDs and skin blush",()=>{
  const packet={materials:[base],meshes:[{name:"cf_O_face",enabled:true,clothesStates:["normal"],
    previewPart:{role:"head",partIndex:0},materials:[base.id],geometry:{groups:[{start:0,count:3,materialIndex:0}]}}]};
  const row={name:base.name,object:4,slot:0};
  function load(kkltVersion){
    const view=resolveMaterials(packet,new Map(),[{...row,kind:"shader",value:"KKLT/Skin"},
      {...row,kind:"float",property:"ShadowStrength",value:.31}],{game:"kk",kkltVersion});
    return view.sources.get(view.meshes[0].materials[0]);
  }
  const old=load("1.6.4"),modern=load("2.6B");
  assert.equal(old.floats._UseRim,0);
  assert.equal(modern.floats._UseRim,1);
  const tess=previewMaterial(modern,[{kind:"shader",shader:"KKLT/SkinTess"}]);
  assert.equal(tess.floats._ShadowStrength,.31);
  assert.equal(tess.floats._TessMax,4);
  assert.equal(tess.textures[0].texture,"me:2");
  assert.deepEqual(kkltProfile(tess.shader,"kk",modern.kkltVersion).ranges._TessMax,[1,16]);
  assert.equal(kkltProfile("KKLT/TransparentTess","kk","2.6B").queue,2460);
  assert.equal(faceMaterial(tess,{role:"head"},{defines:{OP_FACE:1},userData:{}},.4).colors._overcolor2[3],.4);
  assert.equal(old.floats._TessMax,undefined);
  assert.equal(old.floats._UseRim,0);
});

test("desktop, Unity and editor versions agree and obsolete KKLT choices do not leak between cards",()=>{
  const read=path=>readFileSync(new URL(path,import.meta.url),"utf8");
  const pins=JSON.parse(read("../internal/desktop/kklt_packages.json"));
  const player=read("./unity_preview/UnityPreview/Assets/Runtime/KkltPackages.cs");
  assert.deepEqual(kkltVersions,pins.map(([version])=>version));
  for(const [version,manifest,bundle] of pins)
    assert.ok(player.includes('{"'+manifest+'",("'+version+'","'+bundle+'")}'),version);
  const names=["KKLT/SkinTess","KKLT/Hitomi","KKLT/Hair","Other/Example"];
  const old=shaderChoices(base.shader,names,"kk","1.0");
  assert.deepEqual(old.get("KKLT"),kkltNamesFor("1.0"));
  assert.deepEqual(old.get("卡内着色器"),["Other/Example"]);
  assert.ok(!shaderChoices(base.shader,names,"kks","2.6B").has("KKLT"));
  assert.ok(shaderChoices("KKLT/SkinTess",names,"kk","1.0").get("").includes("KKLT/SkinTess"));
});
