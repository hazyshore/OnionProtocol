import {test} from "node:test";
import assert from "node:assert/strict";
import {createShading,eyePass,linearPng} from "../frontend/model-shading.js";
import {lidOpenness,gazeRates,irisMotion,restoreEyeMaterials} from "../frontend/model-expression.js";
import {nativeSurfacePlan,unityMaterial} from "../frontend/model-unity-material.js";
import {resolveMaterials} from "../frontend/model-materials.js";
import {Mesh,BufferGeometry,SRGBColorSpace,EqualStencilFunc,ReplaceStencilOp} from "../frontend/vendor/model/three.js";

// Supply texture metadata without persisting card images or game assets.
function fixture(t,anisotropy=1) {
  const slots=["_MainTex","_DetailMask","_NormalMap","_NormalMapDetail","_LineMask","_RampG"];
  const images=new Map(slots.map(id=>[id,{id,blob:new Blob(),format:12,name:id}]));
  const previous=globalThis.createImageBitmap;
  globalThis.createImageBitmap=async()=>({width:64,height:32,close(){}});
  const shading=createShading(images,{}, {textures:{_RampG:"_RampG"}},true,anisotropy);
  t.after(()=>{shading.dispose();globalThis.createImageBitmap=previous;});
  const input={id:"body",name:"cf_m_body",shader:"Shader Forge/main_skin",
    sourceProfile:"main-skin",colors:{_skinshadow:[1,.8,.7,1]},floats:{_SpecularPower:.2,_DetailNormalMapScale:.75,_linetexon:0},
    textures:slots.slice(0,-1).map(property=>({property,texture:property,scale:[1,1],offset:[0,0]}))};
  return {images,shading,input};
}

test("painted item garments ignore a leftover template tint but preserve masks and card edits",async t=>{
  const {images,shading,input}=fixture(t);
  const part={role:"clothes",partIndex:0,guid:"custom"};
  const src={...input,name:"shirt",id:"shirt",sourceProfile:"main-item",shader:"Shader Forge/main_item",
    colors:{_Color:[.2,.6,.2,1],_Color2:[0,1,0,1],_Color3:[0,0,1,1]},textures:[input.textures[0],{property:"_ColorMask"}]};
  const plain=await shading.material(src,part,"top");
  assert.deepEqual(plain.color.toArray(),[1,1,1]);
  const edited=await shading.material({...src,id:"edited",edited:new Set(["_Color"])},part,"top");
  assert.ok(edited.color.g>edited.color.r);
  images.set("dye",{id:"dye",blob:new Blob(),name:"dye"});
  const dye={...src,id:"dyed",textures:[input.textures[0],{property:"_ColorMask",texture:"dye"}]};
  const masked=await shading.material(dye,part,"top");
  assert.ok(masked.color.g>masked.color.r);
  assert.equal(unityMaterial(masked,dye,0,m=>m?1:-1).aligned.itemMask,true);
});

test("stock accessories export all three mask colours before shading without requiring edits",async t=>{
  const {images,shading,input}=fixture(t);
  images.set("mask",{id:"mask",blob:new Blob(),name:"mask"});
  const item={...input,id:"crown",name:"crown",shader:"Shader Forge/main_item",sourceProfile:"main-item",
    colors:{_Color:[1,0,0,1],_Color2:[0,1,0,1],_Color3:[0,0,1,1]},
    textures:[input.textures[0],{property:"_ColorMask",texture:"mask",scale:[2,1],offset:[0,.4]}]};
  const mat=await shading.material(item,{role:"accessory",partIndex:4},"item");
  const {aligned}=unityMaterial(mat,item,0,map=>map?5:-1);
  assert.equal(aligned.itemMask,true);
  assert.equal(aligned.dye,5);
  assert.deepEqual(aligned.dyeST,[2,1,0,.4]);
  assert.deepEqual(aligned.dye2,[0,1,0]);
  assert.deepEqual(aligned.dye3,[0,0,1]);
  const replaced={...item,id:"painted",edited:new Set(["_MainTex"])};
  const saved=await shading.material(replaced,{role:"accessory",partIndex:4},"item");
  assert.equal(saved.defines.OP_ITEM_MASK,undefined);
  const painted={...item,id:"no-mask",textures:item.textures.slice(0,1)};
  const flat=await shading.material(painted,{role:"accessory",partIndex:4},"item");
  assert.equal(flat.defines.OP_ITEM_MASK,undefined);
});

test("legacy gaze restoration requires a full renderer pair and preserves the input UVs",()=>{
  const state={minBendingAngle:-30,maxBendingAngle:30,downBendingAngle:15,upBendingAngle:-15,bendingMultiplier:.4,maxAngleDifference:10};
  const packet={characterPreview:{gaze:{states:[state]}},materials:[],meshes:[]};
  const info={eyesLook:0,recoveredEyes:[]};
  for(const [side,key] of ["L","R"].entries()){
    packet.materials.push({id:key,sourceProfile:"legacy-eye",textures:[{property:"_MainTex",scale:[1,1],offset:[0,0]}]});
    packet.meshes.push({previewPart:{role:"head"},name:"cf_Ohitomi_"+key+"02",rendererSource:{file:"cab",pathId:key},materials:[key]});
    info.recoveredEyes.push({side,file:"cab",renderer:key,textures:{_MainTex:false},offset:[side?.2:-.2,0],scale:[.1,0],
      highlight:[0,0],InsideWait:-100,OutsideWait:100,UpWait:-100,DownWait:100,InsideLimit:-100,OutsideLimit:100,UpLimit:-80,DownLimit:80,power:.001});
  }
  const restored=restoreEyeMaterials(packet,info);
  assert.deepEqual(restored.materials.map(m=>m.runtimeGaze.side),[0,1]);
  assert.deepEqual(restored.materials[0].textures[0].scale,[1.1,1]);
  assert.ok(Math.abs(restored.materials[0].textures[0].offset[0]+.078)<1e-6);
  assert.deepEqual(packet.materials[0].textures[0].offset,[0,0]);
  assert.equal(restoreEyeMaterials(restored,info),restored);
  info.recoveredEyes[1].file="different";
  assert.equal(restoreEyeMaterials(packet,info),packet);
});

test("painted UTS stockings and untinted hair do not reuse a replaced prefab dye",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{game:"kk"},{},true);
  t.after(()=>shading.dispose());
  const textures=["_MainTex","_ColorMask","_NormalMap"].map((property,i)=>{
    const id="me:"+i;
    images.set(id,{id,blob:new Blob()});
    return {property,texture:id};
  });
  const src={...input,id:"tights",name:"fabric",sourceProfile:"main-alpha",
    shader:"KKUTSalpha",colors:{_Color:[.31,.31,.31,1]},textures,
    edited:new Set(["shader","_MainTex","_NormalMap","_ColorMask"])};
  const part={role:"clothes",partIndex:5,categoryNo:110};
  assert.equal((await shading.material(src,part)).color.r,1);
  for(const [i,edits] of [["_MainTex"],[...src.edited,"_Color"]].entries()){
    const item=await shading.material({...src,id:"test"+i,edited:new Set(edits)},part);
    assert.ok(item.color.r<.1);
  }
  const strand={...src,id:"hair",shader:"KKUTShair",sourceProfile:"main-hair",
    colors:{_Color:[1,1,1,1],_Color2:[1,1,1,1],_Color3:[1,1,1,1]},edited:new Set(["_MainTex"])};
  const acc={role:"accessory",categoryNo:123,partIndex:1};
  assert.equal((await shading.material(strand,acc)).defines.OP_HAIR_MASK,undefined);
  const dye=await shading.material({...strand,id:"dye",edited:new Set(["_MainTex","_ColorMask"])},acc);
  assert.equal(dye.defines.OP_HAIR_MASK,1);
});
test("KKUTSalpha caps opacity after sampling and respects the serialized CullMode",async t=>{
  const {shading,input}=fixture(t);
  const src={...input,name:"fabric",shader:"KKUTSalpha",queue:3000,
    floats:{_Tweak_transparency:-.25,_CullMode:1}};
  const m=await shading.material(src,{role:"clothes",partIndex:1});
  const unity=unityMaterial(m,src,0,()=>-1);
  assert.equal(m.opacity,1);
  assert.equal(m.defines.OP_ALPHA_LIMIT,1);
  assert.equal(unity.aligned.alphaReduction,.25);
  assert.equal(unity.draw.cull,1);
  assert.equal(unity.depthWrite,false);
});
test("KCOX resolves the active colour pair, respects replacements and exports both blend switches",async t=>{
  const {images,input}=fixture(t);
  const info={compatibility:{garments:{"clothes/0":{texture:"cloth",linear:true,override:true}}}};
  const sh=createShading(images,info,null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>sh.dispose());
  const part={role:"clothes",partIndex:0};
  const src={...input,id:"g",name:"dress",sourceProfile:"main-opaque",shader:"Shader Forge/main_opaque",runtimeClothes:{group:1}};
  const alpha={...src,id:"a",runtimeClothes:{group:3}};
  const items=["a","g"].map(id=>({name:id,previewPart:part,materials:[id],geometry:{groups:[{materialIndex:0}]}}));
  const sources=new Map([["g",src],["a",alpha]]);
  sh.setupEyes(items,sources);
  assert.equal((await sh.material(alpha,part)).defines.OP_LAYER_OVER,undefined);
  const mat=await sh.material(src,part);
  const data=unityMaterial(mat,src,0,()=>1);
  assert.ok(data.aligned.clothOverride&&data.aligned.linearAlpha);
  assert.equal(mat.defines.OP_LAYER_OVER,1);
  assert.equal((await sh.material(src,{...part,partIndex:1})).defines.OP_LAYER_OVER,undefined);
  images.set("me:42",{id:"me:42",textureId:"42"});
  const edited={...src,id:"edited",edited:new Set(["_MainTex"]),textures:[{property:"_MainTex",texture:"me:42"}]};
  assert.equal((await sh.material(edited,part)).defines.OP_LAYER_OVER,undefined);
  info.compatibility.garments["clothes/0"]={texture:"",override:true};
  const cleared=await sh.material({...src,id:"cleared"},part);
  assert.equal(cleared.opacity,0);
  assert.equal(cleared.userData.ink,undefined);
  assert.equal(cleared.defines.OP_GARMENT_LAYER,1);
  assert.equal((await sh.material({...edited,id:"explicit"},part)).opacity,1);
  assert.equal((await sh.material({...alpha,id:"otherPair"},part)).opacity,1);
});

test("converted bra renderers inherit top coverage without replacing the saved material mask",async t=>{
  const {images,input}=fixture(t);
  const info={compatibility:{coverage:{BraMask:"kcox"}}};
  const sh=createShading(images,info,null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>sh.dispose());
  const part={role:"accessory",categoryNo:107,partIndex:15};
  const src={...input,name:"inner",sourceProfile:"main-alpha",shader:"xukmi/MainAlphaPlus"};
  const draw=async (name,s=src,p=part)=>{
    const mat=await sh.material(s,p,name);
    return unityMaterial(mat,s,0,m=>m?1:-1);
  };
  assert.equal((await draw("o_bra_a")).garmentBit,1);
  assert.equal((await draw("decoration")).mask,-1);
  assert.equal((await draw("o_bra_a",src,{...part,categoryNo:122})).mask,-1);
  const edit={...src,id:"edit",textures:[...src.textures,{property:"_AlphaMask",texture:"me:21"}],edited:new Set(["_AlphaMask"])};
  images.set("me:21",{id:"me:21",textureId:"21"});
  const saved=await draw("o_bra_a",edit);
  assert.equal(saved.mask,1);
  assert.equal(saved.garmentBit,0);
});

test("KK Vanilla Plus garment cutouts occlude later layers and respect depth overrides",async t=>{
  const {images,input}=fixture(t);
  const sh=createShading(images,{game:"kk"},null,true);
  t.after(()=>sh.dispose());
  let id=0;
  const draw=async(shader,floats={},categoryNo=105)=>{
    const src={...input,id:String(id++),name:"coat",sourceProfile:"main-alpha",shader,
      floats:{_Cutoff:.4,...floats},edited:new Set(["shader","_Cutoff",...Object.keys(floats)])};
    const mat=await sh.material(src,{role:"clothes",categoryNo,partIndex:categoryNo-105});
    return unityMaterial(mat,src,0,()=>1);
  };
  for(const shader of ["xukmi/MainAlphaPlus","xukmi/MainAlphaPlusTess"]){
    const top=await draw(shader);
    assert.ok(top.depthWrite&&top.blend&&top.cutoff===.4);
    for(const option of ["_AlphaOptionZWrite","_ZWrite","_AlphaOptionCutoff"])
      assert.equal((await draw(shader,{[option]:0})).depthWrite,false);
    assert.equal((await draw(shader,{},110)).depthWrite,false);
  }
});

test("KK accessory cutouts respect the saved Plus depth switch without making lace opaque",async t=>{
  const {images,input}=fixture(t);
  const sh=createShading(images,{game:"kk"},null,true);
  t.after(()=>sh.dispose());
  let id=0;
  const draw=async(floats={},patch={})=>{
    const src={...input,id:String(id++),name:"trim",sourceProfile:"main-alpha",shader:"xukmi/MainAlphaPlus",
      floats:{_Cutoff:.25,...floats},edited:new Set(["shader","_Cutoff",...Object.keys(floats)]),...patch};
    const mat=await sh.material(src,{role:"accessory",categoryNo:122,partIndex:1});
    return unityMaterial(mat,src,0,()=>1);
  };
  const on={_AlphaOptionZWrite:1,_AlphaOptionCutoff:1,_CullOption:0};
  const lace=await draw(on);
  assert.ok(lace.depthWrite&&lace.blend&&lace.cutoff===.25&&lace.draw.cull===0);
  for(const key of ["_AlphaOptionZWrite","_ZWrite","_AlphaOptionCutoff"])
    assert.equal((await draw({...on,[key]:0})).depthWrite,false);
  assert.equal((await draw()).depthWrite,false);
  assert.equal((await draw(on,{copied:true})).depthWrite,false);
});

test("double-sided Plus accessories with a zero cutoff retain default depth and native shading",async t=>{
  const {images,input}=fixture(t);
  const sh=createShading(images,{game:"kk"},null,true);
  t.after(()=>sh.dispose());
  const part={role:"accessory",categoryNo:122,partIndex:3};
  let id=0;
  const draw=async(extra={},patch={})=>{
    const floats={_Cutoff:0,_CullOption:0,...extra};
    const src={...input,id:String(id++),name:"painted",sourceProfile:"main-alpha",shader:"xukmi/MainAlphaPlus",
      queue:2500,textures:[input.textures[0]],floats,edited:new Set(["shader","_MainTex",...Object.keys(floats)]),...patch};
    const mat=await sh.material(src,part);
    const s=unityMaterial(mat,src,0,tex=>tex?1:-1);
    return [s.depthWrite,nativeSurfacePlan("kk",part,src,s)];
  };
  assert.deepEqual(await draw(),[true,{direct:true}]);
  for(const floats of [{_AlphaOptionZWrite:0},{_ZWrite:0},{_Alpha:.5},{_CullOption:2},{_AlphaOptionCutoff:0}])
    assert.deepEqual(await draw(floats),[false,undefined]);
  for(const patch of [{queue:2501},{copied:true},{textures:input.textures},{edited:new Set(["shader","_Cutoff"])}])
    assert.deepEqual(await draw({},patch),[false,undefined]);
});

function garment(t) {
  const {images,shading,input}=fixture(t,16);
  images.set("trim",{id:"trim",blob:new Blob()});
  input.textures.push({property:"_AnotherRamp",texture:"trim"});
  Object.assign(input,{name:"jacket",sourceProfile:"main-opaque",shader:"Shader Forge/main_opaque",
    floats:{_DetailRLineR:1,_DetailBLineG:1,_linetexon:1,_BumpScale:1,_linewidth:.4,_SpecularPower:.24}});
  const part={role:"clothesPart",categoryNo:211,partIndex:1};
  return {images,shading,input,part};
}
test("binocular UVs preserve baked neutral offsets and follow asymmetric gaze limits",()=>{
  const s={minBendingAngle:-36,maxBendingAngle:23,bendingMultiplier:.4,maxAngleDifference:10,
    upBendingAngle:-30,downBendingAngle:10};
  const g={offset:[-.2,0],scale:[0,.25],power:.001,InsideWait:-100,OutsideWait:100,
    UpWait:-100,DownWait:100,InsideLimit:-100,OutsideLimit:100,UpLimit:-80,DownLimit:80};
  const neutral=gazeRates(s,0,0);
  assert.ok(Math.abs(neutral[0]+gazeRates(s,0,0,true)[0])<1e-8);
  assert.deepEqual(irisMotion(g,neutral,neutral),[0,0]);
  const down=gazeRates(s,5,-5);
  const [x,y]=irisMotion(g,down,neutral);
  assert.ok(x>0&&Math.abs(y-.04)<1e-6);
  assert.ok(irisMotion(g,gazeRates(s,-5,5),neutral)[1]<0);
  assert.deepEqual(irisMotion(null,down,neutral),[0,0]);
  assert.deepEqual(gazeRates(s,100,-100),[1,-1]);
});
test("moving iris emission and independent glint offsets reach both shader paths",async t=>{
  const {input,shading}=fixture(t);
  const source={...input,shader:"Shader Forge/main_item_emission",name:"cf_m_hitomi_00",
    floats:{_VPanner:-.1,_EmissionPower:.35},edited:new Set(["_DetailMask"]),
    runtimeGaze:{side:1,highlight:[.08,0]},textures:[...input.textures,{property:"_AnimationMask",texture:"_DetailMask"}]};
  const mat=await shading.material(source,{role:"head"},"cf_Ohitomi_R02");
  const data=unityMaterial(mat,source,2,t=>t?7:-1);
  assert.deepEqual(data.aligned.panner,[0,-.1,.35]);
  assert.equal(data.aligned.emissionMap,7);
  assert.equal(data.gazeSide,2);assert.deepEqual(data.glintY,[.08,0]);
  const shader={vertexShader:"#include <uv_vertex>",fragmentShader:"",uniforms:{}};
  mat.onBeforeCompile(shader);
  shading.orientEyes([1,0,.1,.2]);
  assert.deepEqual(shader.uniforms.opGaze.value.toArray(),[.1,.2]);
  assert.match(shader.vertexShader,/vMapUv\+=opGaze/);
});
test("stock KK hair with a gloss atlas does not receive the fallback band",async t=>{
  const {input,images}=fixture(t);
  const shading=createShading(images,{game:"kk"},{});
  t.after(()=>shading.dispose());
  const hair={...input,name:"hair",shader:"Shader Forge/main_hair_front",sourceProfile:"main-hair",
    textures:[...input.textures,{property:"_HairGloss",texture:"_DetailMask"}]};
  const mat=await shading.material(hair,{role:"hair",partIndex:0},"hair");
  assert.equal(mat.defines.OP_STOCK_GLOSS,1);
  assert.equal(unityMaterial(mat,hair,0,()=>-1).aligned.stockGloss,true);
});
test("eye control limits the default pose and applies gaze only to camera-following eyes",()=>{
  const control={min:0,max:.92,openMax:.92,fixedRate:-.1,eyeLook:[0,.33,.17]};
  const state={lookType:1,hAngleLimit:110,vAngleLimit:80,upBendingAngle:-30,downBendingAngle:10,minBendingAngle:-36,maxBendingAngle:23};
  assert.equal(lidOpenness(control,state,1,0,0),.92);
  assert.equal(lidOpenness(control,state,0,0,-8),0);
  assert.ok(Math.abs(lidOpenness(control,state,1,0,-2.5)-.92*(1-.33*.5))<1e-6);
  assert.equal(lidOpenness(control,{...state,lookType:3},1,15,-8),.92);
  assert.equal(lidOpenness(control,state,1,160,-8),.92);
  assert.equal(lidOpenness(null,state,.6,5,-5),.6);
});
test("Plus hosiery shares the garment highlight without changing transparent items or custom blends",async t=>{
  const {shading,input}=garment(t);
  const part={role:"clothes",partIndex:5,categoryNo:110};
  const source={...input,name:"fabric",sourceProfile:"main-alpha",shader:"xukmi/MainAlphaPlus",
    floats:{_SpecularPower:.15},edited:new Set(["shader","_SpecularPower"])};
  let count=0;
  const surface=async(patch={},target={})=>{
    const src={...source,...patch,id:"plus"+count++};
    const mat=await shading.material(src,{...part,...target});
    return unityMaterial(mat,src,0,()=>-1);
  };
  const tights=await surface();
  assert.ok(tights.aligned.plusHosiery&&tights.blend&&!tights.depthWrite);
  assert.equal(tights.aligned.mod[2],.15);
  assert.ok((await surface({shader:"xukmi/MainAlphaPlusTess"},{categoryNo:111,partIndex:6})).aligned.plusHosiery);
  for(const item of [{categoryNo:105},{categoryNo:112},{role:"accessory"}])
    assert.equal((await surface({},item)).aligned.plusHosiery,false);
  for(const patch of [{copied:true},{shader:"Shader Forge/main_alpha"},{edited:new Set(["_SrcBlend"])}])
    assert.equal((await surface(patch)).aligned.plusHosiery,false);
});
test("stock sheer tights retain fractional alpha in both renderers while opaque shoes keep depth writes",async t=>{
  const {shading,input}=garment(t);
  const source={...input,shader:"Shader Forge/main_alpha",name:"cf_m_panst_02"};
  const mat=await shading.material(source,{role:"clothes",partIndex:5,categoryNo:110});
  const surface=unityMaterial(mat,source,0,()=>-1);
  assert.ok(mat.transparent&&surface.blend&&surface.aligned.sheer);
  assert.equal(surface.depthWrite,false);
  assert.ok(surface.cutoff<.01);
  const stocking={...source,id:"stocking",sourceProfile:"main-alpha",queue:-1};
  const socks={role:"clothes",partIndex:6,categoryNo:111};
  const layered=unityMaterial(await shading.material(stocking,socks),stocking,0,()=>-1);
  assert.ok(layered.blend&&layered.aligned.sheer&&!layered.depthWrite&&layered.cutoff<.01);
  const solid=await shading.material({...input,id:"solid-socks"},socks);
  assert.ok(!solid.transparent&&solid.depthWrite);
  const shoe=await shading.material({...source,shader:"Shader Forge/main_opaque"},{role:"clothes",partIndex:8,categoryNo:112});
  assert.ok(!shoe.transparent&&shoe.depthWrite);
});

function uniforms(mat) {
  const shader={uniforms:{},fragmentShader:"#include <normal_fragment_maps>\n#include <opaque_fragment>"};
  mat.onBeforeCompile(shader);
  return shader.uniforms;
}

test("painted clothing uses its own texture color but still honors explicit tints",async t=>{
  const {shading,input,part}=garment(t);
  input.runtimeClothes={useColor:true};
  input.colors._Color=[.85,.7,.4,1];
  input.edited=new Set(["_MainTex"]);
  const painted=await shading.material(input,part);
  assert.deepEqual(painted.color.toArray(),[1,1,1]);
  const tint=await shading.material({...input,id:"tinted",edited:new Set(["_Color","_MainTex"])},part);
  assert.ok(tint.color.r>tint.color.b);
});
test("KK hair coverage accepts red-only masks without suppressing explicit or garment channels",async t=>{
  const {images}=fixture(t);
  images.set("mask",{id:"mask",blob:new Blob()});
  for(const game of ["kk","kks"]){
    const shading=createShading(images,{game},{},true);
    t.after(()=>shading.dispose());
    let seq=0;
    const channels=async (shader,floats={},extra={})=>{
      const src={id:String(seq++),name:"fringe",shader,floats,colors:{},edited:new Set(["_AlphaMask"]),
        textures:[{property:"_AlphaMask",texture:"mask",...extra}]};
      const m=await shading.material(src,{role:"accessory",partIndex:0});
      const surface=unityMaterial(m,src,0,v=>v?4:-1);
      assert.equal(surface.mask,4);
      return surface.channels;
    };
    for(const shader of ["Shader Forge/main_hair","Shader Forge/main_hair_front","xukmi/HairFrontPlus"]){
      assert.deepEqual(await channels(shader),game==="kk"?[1,0]:[1,1]);
      assert.deepEqual(await channels(shader,{_alpha_a:0,_alpha_b:1}),[0,1]);
      assert.deepEqual(await channels(shader,{},{previewGarmentSlot:0}),[1,1]);
    }
    assert.deepEqual(await channels("Shader Forge/main_alpha"),[1,1]);
  }
});
test("prefab skin masks suppress placeholder lines and whites without a material edit",async t=>{
  const {input,shading,images}=fixture(t);
  images.set("mask",{id:"mask",blob:new Blob(),name:"mask"});
  const part={role:"head",partIndex:0};
  const src={...input,id:"hidden",name:"placeholder",shader:"Shader Forge/main_skin",sourceProfile:"main-skin",
    floats:{_alpha_a:1,_alpha_b:0},textures:[input.textures[0],{property:"_AlphaMask",texture:"mask"}]};
  for(const name of ["cf_Ohitomi_L","cf_O_eyeline"]){
    const m=await shading.material(src,part,name);
    const data=unityMaterial(m,src,m.userData.eyePass||0,v=>v?3:-1);
    assert.equal(data.mask,3);
    assert.equal(data.garmentBit,0);
    assert.deepEqual(data.channels,[1,0]);
  }
  const other=await shading.material({...src,id:"normal",sourceProfile:"main-item"},part,"decor");
  assert.equal(unityMaterial(other,src,0,v=>v?3:-1).mask,-1);
});
test("only sclera groups on a merged head write the moving iris aperture",async t=>{
  const {input,shading}=fixture(t),part={role:"head",partIndex:0};
  const white={...input,name:"cf_m_sirome_00",shader:"xukmi/EyeWPlus"};
  const face=await shading.material(white,part,"cf_O_face");
  assert.equal(face.userData.eyePass,1);
  assert.equal(face.stencilZPass,ReplaceStencilOp);
  assert.equal((await shading.material(white,part,"other")).stencilWrite,false);
  assert.equal(eyePass("cf_O_face","cf_m_sirome2nd_00"),1);
  for(const alias of ["Sirome","cf_hm_sirome_00","cf_m_face_眼白","cf_m_face_00_眼白","cf_m_face眼白2","cf_m_face_眼睛白","白目"])
    assert.equal(eyePass("cf_O_face",alias),1,alias);
  assert.equal(eyePass("cf_Ohitomi_R02_0","cf_m_hitomi_00"),2);
  for (const name of ["cf_m_eyeline_00_up","cf_m_face_00","cf_m_siromeO_00","cf_hm_siromeO_00"])
    assert.equal(eyePass("cf_O_face",name),0);
  assert.equal(eyePass("cf_Ohitomi_L","white"),1);
  const iris=await shading.material({...input,id:"iris",name:"cf_m_hitomi_R_00"},part,"cf_Ohitomi_R02");
  assert.equal(iris.userData.eyePass,2);
  assert.equal(iris.stencilFunc,EqualStencilFunc);
  assert.ok(iris.stencilWrite&&!iris.depthTest&&!iris.depthWrite);
});
test("unpaired irises use mesh depth without exposing a stencil through the head",async t=>{
  const {input,shading}=fixture(t);
  const iris={...input,id:"IR",name:"cf_m_hitomi_00",shader:"xukmi/EyePlus",edited:new Set(["_ZTest"]),floats:{_ZTest:8}};
  const item={name:"cf_Ohitomi_L02",materials:["IR"],geometry:{groups:[{materialIndex:0}]}};
  const source=new Map([["IR",iris]]);
  shading.setupEyes([item],source);
  const m=await shading.material(iris,{role:"head"},item.name);
  assert.equal(m.userData.irisDepthOnly,true);
  assert.equal(m.stencilWrite,false);
  assert.equal(m.depthTest,true);
  assert.equal(m.userData.draw.zTest,4);
});
test("solid late-queue HairPlus occludes rear strands but leaves alpha and copy passes alone",async t=>{
  const {input,shading}=fixture(t);
  const part={role:"accessory",partIndex:2};
  for(const shader of ["xukmi/HairFrontPlus","xukmi/HairPlus","Shader Forge/main_hair_front","Koikano/hair_main_sun","KKUTShair","KKUSShair"]){
    const source={...input,id:shader,shader,name:"hair",queue:3040,edited:new Set(["shader"])};
    const hair=await shading.material(source,part);
    assert.ok(hair.depthWrite&&hair.transparent&&hair.alphaTest>.1);
    assert.ok(unityMaterial(hair,source,0,()=>-1).depthWrite);
    for(const [i,edit] of [{copied:true},{edited:new Set(["_alpha"]),floats:{_alpha:.6}},
      {edited:new Set(["_ZWrite"]),floats:{_ZWrite:0}}].entries()){
      const layer=await shading.material({...source,...edit,id:shader+i},part);
      assert.ok(layer.transparent&&!layer.depthWrite);
    }
  }
});
test("stock hair tint alpha does not hide fringe or the studio copy's explicit coverage",async t=>{
  const {input,shading}=fixture(t);
  const part={role:"accessory",partIndex:0};
  const base={...input,id:"fringe",shader:"Shader Forge/main_hair_front",queue:3040,
    colors:{_Color:[1,1,1,0]},floats:{},edited:new Set(["shader","_Color"])};
  const hair=await shading.material(base,part);
  assert.equal(hair.opacity,1);
  assert.ok(hair.depthWrite);
  for(const alpha of [0,.76]){
    const copy={...base,id:"layer"+alpha,shader:"Shader Forge/main_item_studio_alpha",
      queue:2472,copied:true,floats:{_alpha:alpha},edited:new Set([...base.edited,"_alpha"])};
    const layer=await shading.material(copy,part);
    assert.equal(layer.opacity,alpha);
    assert.equal(layer.depthWrite,false);
  }
  const glass=await shading.material({...base,id:"glass",shader:"IBL_Shader_alpha"},part);
  assert.equal(glass.opacity,0);
});
test("linear PNGs skip sRGB decoding for painted albedo in both renderers",async t=>{
  const png=Buffer.from("89504e470d0a1a0a0000000d4948445200000001000000010806000000000000000000000467414d41000186a0000000000000000049444154","hex");
  assert.ok(linearPng(png));
  assert.ok(!linearPng(png.subarray(0,44)));
  const srgb=Buffer.from(png);
  srgb.writeUInt32BE(45455,41);
  assert.ok(!linearPng(srgb));
  assert.ok(!linearPng(Buffer.concat([png.subarray(0,-8),Buffer.from("0000000173524742","hex"),png.subarray(-8)])));
  const {images,input}=fixture(t);
  const shading=createShading(images,{},null,true,1,async()=>({linear:true,index:0,close(){}}));
  t.after(()=>shading.dispose());
  const mat=await shading.material(input,{role:"head"});
  assert.equal(mat.map.colorSpace,"");
  assert.ok(unityMaterial(mat,input,0,()=>0).aligned.linearMain);
});
test("hair accessory with a replaced shader uses its own palette and respects explicit colours",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{accessoryTints:{20:[1,1,1,1]}},{});
  t.after(()=>shading.dispose());
  const brown=[.69,.56,.53,1],part={role:"accessory",partIndex:20,categoryNo:122};
  const src={...input,name:"paint",sourceProfile:"main-hair",shader:"Shader Forge/main_alpha",
    textures:[input.textures[0]],colors:{_Color:brown,_Color2:brown,_Color3:brown},edited:new Set(["shader"])};
  const painted=await shading.material(src,part);
  assert.equal(painted.color.getHex(),0xffffff);
  const other=await shading.material(src,{...part,partIndex:21});
  assert.ok(other.color.r>other.color.b);
  const manual=await shading.material({...src,id:"override",edited:new Set(["_Color"])},part);
  assert.deepEqual(manual.color.toArray(),other.color.toArray());
});
test("KKS painted alpha garments keep the authored depth pass without overriding explicit ME edits",async t=>{
  const {images,input,part}=garment(t);
  images.set("me:1",{id:"me:1",blob:new Blob()});
  const sh=createShading(images,{game:"kks"},{},true);
  t.after(()=>sh.dispose());
  let id=0;
  async function check(patch={},piece={...part,guid:"mod"}){
    const src={...input,id:String(id++),game:"kks",sourceProfile:"main-alpha",shader:"Shader Forge/main_alpha",
      textures:[{property:"_MainTex",texture:"me:1"}],queue:3040,passState:{write:1,src:5,dst:10},
      edited:new Set(["_MainTex"]),...patch};
    const m=await sh.material(src,piece);
    assert.equal(m.transparent,true);
    return unityMaterial(m,src,0,()=>0).depthWrite;
  }
  assert.equal(await check(),true);
  for(const patch of [{passState:{write:0}},{passState:null},{copied:true},{edited:new Set()},
    {edited:new Set(["_MainTex","_ZWrite"]),floats:{_ZWrite:0}},{textures:[{property:"_MainTex",texture:"absent"}]}])
    assert.equal(await check(patch),false);
  assert.equal(await check({},part),false);
});

test("late KK outfit atlases keep the serialized ZWrite when a card changes the map",async t=>{
  const {images,input,part}=garment(t);
  const shading=createShading(images,{game:"kk"},{},true);
  t.after(()=>shading.dispose());
  let seq=0;
  const check=async (overrides={},piece={...part,guid:"mod"})=>{
    const src={...input,sourceProfile:"main-alpha",shader:"Shader Forge/main_alpha",queue:3040,
      passState:{write:1,src:5,dst:10},edited:new Set(["_MainTex"]),...overrides,id:String(seq++)};
    const mat=await shading.material(src,piece);
    assert.equal(mat.transparent,true);
    return unityMaterial(mat,src,0,()=>0).depthWrite;
  };
  assert.equal(await check(),true);
  assert.equal(await check({shader:"Shader Forge/main_item_studio_alpha"},{role:"accessory",guid:"mod",partIndex:1}),true);
  for(const x of [{passState:{write:0}},{passState:null},{copied:true},
    {edited:new Set(["_ZWrite"]),floats:{_ZWrite:0}},
    {edited:new Set(["_alpha"]),floats:{_alpha:.42}}])assert.equal(await check(x),false);
  assert.equal(await check({},part),false);
  assert.equal(await check({},{...part,guid:"mod",categoryNo:110}),false);
});
test("KK main_alpha follows the resolved garment material independently of the clothing slot",async t=>{
  const {shading,input}=garment(t);
  const src={...input,sourceProfile:"main-alpha",shader:"Shader Forge/main_alpha",
    floats:{_rimpower:.2,_rimV:.5},colors:{_ShadowColor:[.8,.83,.95,1]},textures:[input.textures[0]]};
  for(const categoryNo of [105,110,111,112]){
    const piece={role:"clothes",categoryNo,partIndex:categoryNo-104};
    const m=await shading.material({...src,id:String(categoryNo)},piece);
    const read=(source,eye=0)=>unityMaterial(m,source,eye,()=>0);
    const surface=read(src);
    assert.equal(surface.aligned.mainAlpha,true);
    assert.equal(surface.aligned.rimV,.5);
    assert.equal(surface.aligned.band[2],.2);
    assert.equal(read({...src,floats:{...src.floats,_rimV:0}}).aligned.rimV,0);
    for(const patch of [{game:"kks"},{copied:true},{shader:"KKUTSalpha"},{shader:"Shader Forge/main_item_alpha"},
      {floats:{_rimpower:.2}},{floats:{_rimV:NaN,_rimpower:.2}}]){
      const other=read({...src,...patch});
      assert.equal(other.aligned.mainAlpha,false);
      for(const k of ["blend","depthWrite","opacity","cutoff"])assert.equal(other[k],surface[k]);
    }
    assert.equal(read(src,2).aligned.mainAlpha,false);
  }
  for(const role of ["hair","head","accessory"]){
    const m=await shading.material({...src,id:role},{role,partIndex:0});
    assert.equal(unityMaterial(m,src,0,()=>0).aligned.mainAlpha,false);
  }
});
test("painted imports with a single colour texture do not double the stock shade band",async t=>{
  const {shading,input,part}=garment(t);
  const src={...input,sourceProfile:"main-alpha",shader:"Shader Forge/main_alpha",
    textures:[input.textures[0]],floats:{_ShadowExtend:.3},colors:{}};
  const slot={...part,guid:"example"};
  const painted=await shading.material(src,slot);
  assert.equal(unityMaterial(painted,src,0,()=>0).aligned.paintedCloth,true);
  const patch={...src,id:"pocket",shader:"Shader Forge/main_item_studio_alpha",
    edited:new Set(["shader"]),floats:{_ShadowExtend:.3,_Cutoff:.5},queue:-1};
  const mat=await shading.material(patch,slot);
  assert.ok(mat.transparent&&mat.depthWrite);
  assert.equal(mat.alphaTest,.5);
  const glass=await shading.material({...patch,id:"glass",floats:{...patch.floats,_alpha:.4},edited:new Set(["shader","_alpha"])},slot);
  assert.ok(glass.transparent&&!glass.depthWrite);
  assert.ok(!(await shading.material({...src,id:"stock"},part)).defines.OP_PAINTED_CLOTH);
  assert.ok(!(await shading.material({...src,id:"explicit",edited:new Set(["_ShadowExtend"])},slot)).defines.OP_PAINTED_CLOTH);
});
test("painted fringe without a root dye does not take a second, white gradient",async t=>{
  const {images,shading,input}=fixture(t);
  images.set("me:24",{id:"me:24",blob:new Blob()});
  images.set("gradient",{id:"gradient",blob:new Blob()});
  const source={...input,name:"Bangs",shader:"xukmi/HairFrontPlus",sourceProfile:"hair",colors:{_Color:[1,1,1,1]},
    textures:[{property:"_MainTex",texture:"me:24"},{property:"_ColorMask",texture:"gradient"}],edited:new Set(["_MainTex"])};
  const slot={role:"accessory",categoryNo:123,partIndex:7};
  const hair=await shading.material(source,slot);
  assert.equal(hair.defines.OP_HAIR_MASK,undefined);
  const dyed=await shading.material({...source,id:"dyed",colors:{_Color2:[.8,.5,.4,1]},edited:new Set(["_MainTex","_Color2"])},slot);
  assert.equal(dyed.defines.OP_HAIR_MASK,1);
});
test("configured hair accessories with neutral defaults keep painted tips and authored dyes",async t=>{
  const {images}=fixture(t);
  const part={role:"accessory",categoryNo:123,partIndex:7};
  const info={game:"kk",hairAccessories:{7:{match:false}}};
  const shading=createShading(images,info,{},true);
  t.after(()=>shading.dispose());
  for(const id of ["me:24","mask","gradient"])images.set(id,{id,blob:new Blob()});
  const white=[1,1,1,1];
  const src={name:"strand",shader:"Shader Forge/main_hair",hairComponent:{strand:true},hairConfigured:true,
    colors:{_Color:white,_Color2:white,_Color3:white},floats:{},
    textures:[{property:"_MainTex",texture:"me:24"},{property:"_AlphaMask",texture:"mask"},
      {property:"_ColorMask",texture:"gradient"}],edited:new Set(["_MainTex","_AlphaMask"])};
  const hasDye=async(id,opts={})=>!!(await shading.material({...src,...opts,id},part)).defines.OP_HAIR_MASK;
  assert.equal(await hasDye("neutral"),false);
  assert.equal(await hasDye("gradient",{colors:{...src.colors,_Color2:[.4,.5,.7,1]}}),true);
  for(const k of ["_ColorMask","_Color2","_Color3"])
    assert.equal(await hasDye(k,{edited:new Set([...src.edited,k])}),true);
  info.hairAccessories[7].match=true;
  assert.equal(await hasDye("match"),true);
});
test("KK and KKS keep cloth and trim ramps separate and sample masks as data",async t=>{
  const {shading,input,part}=garment(t);
  for(const shader of ["Shader Forge/main_opaque","Koikano/main_clothes_opaque"]) {
    const mat=await shading.material({...input,shader,id:shader},part);
    const u=uniforms(mat);
    assert.equal(mat.defines.OP_NATIVE_CLOTH,1);
    assert.equal(mat.defines.OP_TRIM_RAMP,1);
    assert.notEqual(u.opRamp.value,u.opTrimRamp.value);
    assert.deepEqual(u.opClothChannels.value.toArray(),[1,1,1]);
    assert.equal(mat.map.colorSpace,SRGBColorSpace);
    assert.equal(mat.map.anisotropy,4);
    for (const map of [mat.normalMap,u.opNormal2.value,u.opClothDetail.value,u.opLines.value,u.opTrimRamp.value]) {
      assert.notEqual(map.colorSpace,SRGBColorSpace);
    }
    assert.deepEqual(mat.normalScale.toArray(),[1,-1]);
    assert.equal(u.opClothSpecular.value,.24);
  }
});

test("clothing edits honour zero strength, full-ramp override and explicit outline colour",async t=>{
  const {shading,input,part}=garment(t);
  const initial=await shading.material(input,part);
  const mesh=new Mesh(new BufferGeometry(),[initial]);
  shading.outline(mesh);
  assert.equal(mesh.children[0].material[0].uniforms.opInkMap.value,initial.map);
  const edited=await shading.material({...input,edited:new Set(["_LineColor","_BumpScale","_DetailMaskScale"]),
    floats:{...input.floats,_BumpScale:0,_AnotherRampFull:1,_DetailMaskScale:0,_linetexon:0}},part,"",true);
  assert.equal(edited.normalScale.x,0);
  const u=uniforms(edited);
  assert.equal(u.opRamp.value,uniforms(initial).opTrimRamp.value);
  assert.equal(u.opTrimRamp,undefined);
  assert.equal(u.opClothDetailGain.value,0);
  assert.equal(u.opClothChannels.value.z,0);
  assert.equal(u.opSpecular.value,0);
  mesh.material=[edited];
  shading.outline(mesh);
  assert.equal(mesh.children[0].material[0].defines.OP_DYED_INK,undefined);
  shading.release(edited);
  mesh.geometry.dispose();
});

test("unavailable trim masks keep the global ramp and only the inner shirt gets depth bias",async t=>{
  const {images,shading,input,part}=garment(t);
  images.delete("_DetailMask");
  const shirt=await shading.material({...input,floats:{...input.floats,_outline:0}},
    {...part,categoryNo:210,partIndex:0});
  assert.equal(shirt.defines.OP_TRIM_RAMP,undefined);
  assert.equal(shirt.defines.OP_RAMP,1);
  assert.equal(shirt.polygonOffset,true);
  const mesh=new Mesh(new BufferGeometry(),[shirt]);
  shading.outline(mesh);
  assert.equal(mesh.children.length,0);
  mesh.geometry.dispose();
  const jacket=await shading.material(input,part);
  assert.equal(jacket.polygonOffset,false);
  const mod=await shading.material({...input,id:"mod",shader:"KKUTS"},part);
  assert.equal(mod.defines.OP_NATIVE_CLOTH,undefined);
  assert.equal(mod.defines.OP_TRIM_RAMP,undefined);
});

test("KK and KKS skin bind the game ramp, masks and packed detail normal even on unedited cards",async t=>{
  const {shading,input}=fixture(t);
  for (const shader of ["Shader Forge/main_skin","Koikano/main_skin"]) {
    const mat=await shading.material({...input,id:shader,shader},{role:"body"});
    for (const key of ["OP_SKIN","OP_NATIVE_BODY","OP_RAMP","OP_DETAILS","OP_LINEMASK","OP_EXTRA_NORMAL","OP_DETAIL_AG"]) {
      assert.equal(mat.defines[key],1,key);
    }
    assert.equal(mat.defines.OP_MOD,undefined);
    assert.ok(mat.normalMap);
    for(const {property} of input.textures) assert.equal(mat.userData.textureSlots.get(property).status,"已载入");
    const compiled={uniforms:{},fragmentShader:"#include <normal_fragment_maps>\n#include <opaque_fragment>"};
    mat.onBeforeCompile(compiled);
    assert.equal(compiled.uniforms.opSkinPower.value,.2);
    assert.equal(compiled.uniforms.opSkinLines.value,0);
    assert.equal(compiled.uniforms.opNormalPower.value.x,.75);
    assert.equal(compiled.uniforms.opSkinShadow.value.r,1);
  }
});

test("ME body NormalMask uses packed AG, its own UV and colour space, and falls back to the prefab",async t=>{
  const {input,images}=fixture(t);
  for(const game of ["kk","kks"]){
    for(const id of ["me:good","me:linear","me:bad"])images.set(id,{id,textureId:id});
    const sh=createShading(images,{game},{},true,1,async img=>img.id==="me:bad"?null:
      {index:img.id,linear:img.id==="me:linear",close(){}});
    t.after(()=>sh.dispose());
    const read=async (id,role="body",extra=[])=>{
      const src={...input,game,id:id+role+extra,shader:game==="kk"?input.shader:"Koikano/main_skin",
        textures:[...input.textures,{property:"_NormalMask",texture:id,scale:[2,3],offset:[.1,.2]}],
        edited:new Set(["_NormalMask",...extra])};
      const mat=await sh.material(src,{role});
      return unityMaterial(mat,src,0,m=>m?.image?.index??-1).aligned;
    };
    const good=await read("me:good");
    assert.equal(good.normal,"me:good");
    assert.equal(good.customNormal,false);
    assert.equal(good.srgbNormal,true);
    assert.deepEqual(good.normalST,[2,3,.1,.2]);
    assert.equal((await read("me:linear")).srgbNormal,false);
    assert.equal((await read("me:bad")).normal,"_NormalMap");
    assert.equal((await read("me:good","body",["_NormalMap"])).normal,"_NormalMap");
    assert.notEqual((await read("me:good","head")).normal,"me:good");
  }
});

test("missing skin maps leave the fallback usable and are identified separately from unused slots",async t=>{
  const {images,shading,input}=fixture(t);
  images.delete("_NormalMap");
  images.delete("_DetailMask");
  const mat=await shading.material(input,{role:"body"});
  assert.equal(mat.defines.OP_DETAILS,undefined);
  assert.equal(mat.defines.OP_EXTRA_NORMAL,undefined);
  assert.equal(mat.normalMap,null);
  assert.equal(mat.userData.textureSlots.get("_DetailMask").status,"贴图不可用");
  assert.ok(!mat.userData.textureSlots.has("_NormalMapDetail"));
});

test("Koikano skin avoids the inherited KK tint and preserves a deliberate shadow edit",async t=>{
  const {input,images}=fixture(t);
  const sh=createShading(images,{game:"kks"},{},true);
  t.after(()=>sh.dispose());
  const read=async(id,shader,keys=[])=>{
    const src={...input,id,shader,game:"kks",floats:{_ShadowExtend:.3},edited:new Set(keys)};
    const mat=await sh.material(src,{role:"body"});
    return unityMaterial(mat,src,0,()=>0).aligned;
  };
  const stock=await read("base","Koikano/main_skin");
  const edited=await read("edit","Koikano/main_skin",["_skinshadow"]);
  const legacy=await read("legacy","Shader Forge/main_skin");
  assert.deepEqual(stock.skinShadow,[1,1,1]);
  assert.notDeepEqual(stock.skinShadow,edited.skinShadow);
  assert.deepEqual(edited.skinShadow,legacy.skinShadow);
  assert.ok(Math.abs(stock.band[0]+.35-legacy.band[0])<1e-6);
});

test("KK body shadow control preserves custom ramp shifts and explicit skin colours",async t=>{
  const {input,images}=fixture(t);
  const sh=createShading(images,{game:"kk"},{},true);
  t.after(()=>sh.dispose());
  const read=async(id,extent,keys)=>{
    const src={...input,id,game:"kk",floats:{_ShadowExtend:extent},edited:new Set(keys)};
    return unityMaterial(await sh.material(src,{role:"body"}),src,0,()=>0).aligned;
  };
  const base=await read("original",.3,[]);
  const narrow=await read("narrow",.3,["_ShadowExtend"]);
  const tinted=await read("tinted",.3,["_ShadowExtend","_skinshadow"]);
  const shifted=await read("shifted",.3,["_ShadowExtend","_rampshift"]);
  const broad=await read("broad",.9,["_ShadowExtend"]);
  assert.ok(narrow.band[0]<base.band[0]);
  assert.deepEqual(narrow.skinShadow,[1,1,1]);
  assert.deepEqual(shifted.band,base.band);
  for(const s of [shifted,tinted,broad])assert.deepEqual(s.skinShadow,base.skinShadow);
});

test("skin cast shadows are adjustable independently of ramp depth and gloss",async t=>{
  const {shading,input}=fixture(t);
  const u=uniforms(await shading.material(input,{role:"body"}));
  const settings={shadows:true,line:1,lighting:{key:[1,1,1],fill:[1,1,1]},shadowDepth:.29,gloss:1.5};
  for(const [skinShadow,want] of [[undefined,.08],[0,0],[.7,.7],[3,1]]) {
    shading.configure({...settings,skinShadow});
    assert.equal(u.opSkinShadowGain.value,want);
    assert.equal(u.opShadowDepth.value,.29);
    assert.equal(u.opGlossGain.value,1.5);
  }
});

test("stock clothing and hair grading stays separate from Mod shaders and restoration",async t=>{
  const {shading,input}=fixture(t);
  for(const [role,shader,flag] of [["hair","Shader Forge/main_hair","OP_NATIVE_HAIR"],["clothesPart","Koikano/main_opaque","OP_NATIVE_CLOTH"]]) {
    const mat=await shading.material({...input,name:"sample",id:role,shader,sourceProfile:""}, {role});
    assert.equal(mat.defines[flag],1);
  }
  const mod=await shading.material({...input,shader:"KKUTS",edited:new Set(["_NormalMap","_DetailMask"])},{role:"body"});
  assert.equal(mod.defines.OP_NATIVE_BODY,undefined);
  assert.equal(mod.defines.OP_UTS,1);
  const edited=await shading.material({...input,edited:new Set(["_SpecularPower"]),floats:{_SpecularPower:0}},{role:"body"},"",true);
  const compiled={uniforms:{},fragmentShader:""};
  edited.onBeforeCompile(compiled);
  assert.equal(compiled.uniforms.opSkinPower.value,0);
  assert.equal(compiled.uniforms.opSpecular.value,0);
  shading.release(edited);
});

test("Unity receives authored edge extent only for compatible bodies and dyed fabric",()=>{
  const src={floats:{_ShadowExtend:.82},runtimeClothes:{useColor:true}};
  const fabric={OP_NATIVE_CLOTH:1};
  function edge(flags,patch={},transparent=false){
    const mat={defines:flags,userData:{},transparent,opacity:1};
    return unityMaterial(mat,{...src,...patch},0,()=>-1).aligned.edgeExtend;
  }
  assert.equal(edge(fabric),.82);
  assert.equal(edge({OP_SKIN:1,OP_NATIVE_BODY:1},{runtimeClothes:null}),.82);
  assert.equal(edge({OP_SKIN:1,OP_NATIVE_FACE:1}),0);
  assert.equal(edge({OP_HAIR:1}),0);
  assert.equal(edge(fabric,{},true),0);
  for(const key of ["OP_SHEER","OP_UNLIT","OP_PAINTED_CLOTH"])assert.equal(edge({...fabric,[key]:1}),0);
  for(const patch of [{game:"kks"},{copied:true},{runtimeClothes:null},{floats:{}},
    {edited:new Set(["_ShadowColor"])},{edited:new Set(["_AnotherRamp"])}])assert.equal(edge(fabric,patch),0);
});
test("stock fabric keeps ramp colour at narrow, zero and broad extents",()=>{
  const mat={defines:{OP_NATIVE_CLOTH:1,OP_BALANCE_SHADE:1},userData:{},opacity:1};
  const src={shader:"Shader Forge/main_opaque",runtimeClothes:{useColor:true}};
  const read=(extent,patch={})=>unityMaterial(mat,{...src,floats:{_ShadowExtend:extent},...patch},0,()=>-1).aligned;
  for(const width of [0,.25,.5,.66,.8,1]){
    const a=read(width);
    assert.equal(a.dyedCloth,true);
    assert.equal(a.tintedCloth,false);
    assert.equal(a.edgeExtend,width);
  }
  assert.equal(read(undefined).dyedCloth,false);
  for(const patch of [{game:"kks"},{copied:true},{runtimeClothes:null},
    {edited:new Set(["_ShadowColor"])},{edited:new Set(["_AnotherRamp"])}])
    assert.equal(read(.25,patch).dyedCloth,false);
});
test("edited opaque cloth tints keep their own colour and the default light ramp",()=>{
  const src={shader:"Shader Forge/main_opaque",runtimeClothes:{useColor:true},floats:{_ShadowExtend:.5}};
  function settings(edits,patch={},flags={},transparent=false){
    const mat={defines:{OP_NATIVE_CLOTH:1,...flags},userData:{},transparent,opacity:1};
    return unityMaterial(mat,{...src,...patch,edited:new Set(edits)},0,()=>-1).aligned;
  }
  const edit=["_ShadowColor","_MainTex"];
  assert.equal(settings(edit).tintedCloth,true);
  assert.equal(settings(edit).edgeExtend,0);
  assert.equal(settings(["_shadowcolor"]).tintedCloth,true);
  assert.equal(settings(["_MainTex"]).tintedCloth,false);
  assert.equal(settings(["_MainTex"]).edgeExtend,.5);
  for(const k of ["_AnotherRamp","_rampshift","_rampcontrast"])
    assert.equal(settings([...edit,k]).tintedCloth,false);
  for(const patch of [{game:"kks"},{shader:"Shader Forge/main_alpha"},{copied:true},{runtimeClothes:null}])
    assert.equal(settings(edit,patch).tintedCloth,false);
  for(const flag of ["OP_SHEER","OP_UNLIT","OP_PAINTED_CLOTH"])
    assert.equal(settings(edit,{},{[flag]:1}).tintedCloth,false);
  assert.equal(settings(edit,{},{},true).tintedCloth,false);
});
test("stock shade balancing respects explicit tints and live shadow controls",async t=>{
  const {shading,input}=fixture(t);
  const part={role:"clothes"};
  const fabric={...input,name:"blazer",sourceProfile:"main-opaque",shader:"Shader Forge/main_opaque",
    colors:{_ShadowColor:[.4,.5,.95,1]},floats:{_rampshift:.08,_rampcontrast:.5}};
  const base=await shading.material(fabric,part);
  const edited=await shading.material({...fabric,edited:new Set(["_ShadowColor"])},part,"",true);
  assert.equal(base.defines.OP_BALANCE_SHADE,1);
  assert.equal(edited.defines.OP_BALANCE_SHADE,undefined);
  const shader={uniforms:{},fragmentShader:""};
  base.onBeforeCompile(shader);
  shading.configure({line:1,shadows:true,lighting:{key:[1,1,1],fill:[1,1,1]},
    shadowTone:.6,softness:.5,shadowDepth:.33});
  assert.equal(shader.uniforms.opShadowDepth.value,.33);
  assert.equal(shader.uniforms.opShadowTone.value,.6);
  assert.equal(shader.uniforms.opFeather.value,.12);
  assert.equal(shader.uniforms.opRampContrast.value,.8);
  shading.release(edited);
});
test("cutout front hair retains depth without flattening authored alpha",async t=>{
  const {shading,input}=fixture(t);
  const source={...input,queue:2475,shader:"xukmi/HairFrontPlus",sourceProfile:"main-alpha",name:"hairF",
    floats:{_transparency:.3},edited:new Set(["_transparency","shader"])};
  const slot={role:"accessory",partIndex:0};
  const hair=await shading.material(source,slot);
  assert.equal(hair.opacity,1);
  assert.equal(hair.depthWrite,true);
  const alpha=await shading.material({...source,id:"blend",floats:{_alpha:.55},edited:new Set(["_alpha"])},slot);
  assert.equal(alpha.opacity,.55);
  assert.equal(alpha.depthWrite,false);
});
test("generated KSOX skin is used once, before upper layers and MaterialEditor",async t=>{
  const {images,input}=fixture(t);
  const info={overlays:{FaceUnder:"under",FaceOver:"over"}};
  images.set("baked",{id:"baked",name:"character-skin-under",blob:new Blob()});
  const skin={...input,name:"cf_m_face_00",skinUnder:{slot:"FaceUnder",base:"_MainTex",texture:"baked"}};
  const part={role:"head",partIndex:0};
  const packet={materials:[skin],meshes:[{name:"cf_O_face",enabled:true,clothesStates:["normal"],
    previewPart:part,materials:[skin.id],geometry:{groups:[{materialIndex:0,start:0,count:6}]}}]};
  for(const [on,edit,expected] of [[true,null,"baked"],[false,null,"_MainTex"],[true,"bad","baked"],[true,"ok","me:ok"]]){
    const settings={...info,useOverlays:on};
    const rows=edit?[{object:4,slot:0,name:skin.name,kind:"texture",property:"MainTex",texture:edit}]:[];
    const {sources,meshes}=resolveMaterials(packet,images,rows,settings);
    const source=sources.get(meshes[0].materials[0]);
    const shading=createShading(images,settings,{},true,1,async img=>img.id==="me:bad"?null:{id:img.id});
    t.after(()=>shading.dispose());
    const m=await shading.material(source,part,"cf_O_face");
    assert.equal(m.map.image.id,expected);
    assert.equal(m.defines.OP_LAYER_UNDER,undefined);
    assert.equal(!!m.defines.OP_LAYER_OVER,on&&edit!=="ok");
    assert.equal(shading.skinUnderlays.FaceUnder,expected==="baked"?"atlas":undefined);
  }
  assert.equal(skin.textures[0].texture,"_MainTex");
});

test("copied garment skin follows body layers, without painting unrelated accessories",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{overlays:{BodyUnder:"base",BodyOver:"ink"}},{},true,1,async img=>({id:img.id}));
  t.after(()=>shading.dispose());
  const patch={...input,name:"DoNotEdit_cf_m_body"};
  const m=await shading.material(patch,{role:"clothes",partIndex:0});
  assert.equal(m.defines.OP_LAYER_UNDER,1);
  assert.equal(m.defines.OP_LAYER_OVER,1);
  assert.equal((await shading.material(patch,{role:"accessory",partIndex:0})).defines.OP_LAYER_OVER,undefined);
});

test("face overlays use the primary custom skin and leave transparent eye slots alone",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{overlays:{FaceOver:"paint"}},null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>shading.dispose());
  const skin={...input,id:"skin",name:"cf_m_custom_face_00"};
  const lid={...input,id:"lid",name:"cf_m_face_00_眼",shader:"Shader Forge/main_alpha",sourceProfile:"main-alpha"};
  shading.setupEyes([{name:"cf_O_face",geometry:{groups:[{materialIndex:0},{materialIndex:1}]},materials:["skin","lid"]}],new Map([["skin",skin],["lid",lid]]));
  const head={role:"head",partIndex:0};
  assert.equal((await shading.material(skin,head,"cf_O_face")).defines.OP_LAYER_OVER,1);
  assert.equal((await shading.material(lid,head,"cf_O_face")).defines.OP_LAYER_OVER,undefined);
});
test("custom cf_<model> skin keeps the face atlas, depth and ink despite an unrelated alpha edit",async t=>{
  const {images,input}=fixture(t);
  const sh=createShading(images,{game:"kk",overlays:{FaceOver:"paint"}},null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>sh.dispose());
  const skin={...input,id:"skin",name:"cf_example_face_00",edited:new Set(["_alpha"]),floats:{_alpha:.33,_outline:1}};
  const lid={...input,id:"lid",name:"cf_m_face_00_眼",shader:"Shader Forge/main_alpha",sourceProfile:"main-alpha"};
  const part={role:"head",guid:"custom",partIndex:0};
  sh.setupEyes([{name:"cf_O_face",geometry:{groups:[{materialIndex:0},{materialIndex:1}]},materials:["skin","lid"]}],new Map([["skin",skin],["lid",lid]]));
  const m=await sh.material(skin,part,"cf_O_face");
  assert.equal(m.defines.OP_FACE,1);
  assert.equal(m.defines.OP_LAYER_OVER,1);
  assert.equal(m.transparent,false);
  assert.equal(m.depthWrite,true);
  assert.ok(m.userData.ink.width>0);
  assert.equal((await sh.material(lid,part,"cf_O_face")).defines.OP_LAYER_OVER,undefined);
  const transparent={...skin,id:"copy",name:"cf_m_face_decal",shader:"Shader Forge/main_item_studio_alpha"};
  assert.equal((await sh.material(transparent,part,"cf_O_face")).opacity,.33);
});

test("painted UTS hair does not add a second stock highlight, manual specular remains available",async t=>{
  const {shading,input}=fixture(t);
  const base=[.69,.56,.53,1],part={role:"accessory",partIndex:20,categoryNo:122};
  const src={...input,name:"fringe",sourceProfile:"main-hair",shader:"KKUTShair",
    textures:[input.textures[0]],colors:{_Color:base,_Color2:base,_Color3:base},edited:new Set(["shader"])};
  const mat=await shading.material(src,part);
  assert.equal(unityMaterial(mat,src,0,()=>0).amount,0);
  const manual={...src,id:"manual",edited:new Set(["shader","_specular"]),floats:{_specular:.7}};
  assert.equal(unityMaterial(await shading.material(manual,part),manual,0,()=>0).amount,.7);
});

test("eye gaze uses the shaped head hierarchy and asymmetric horizontal travel",async()=>{
  const {eyeOrigin}=await import("../frontend/model-renderer.js");
  const node=(x,y,parent)=>({parent,position:[x,y,0],scale:[1,1,1],rotation:[0,0,0,1]});
  const headNodes=[node(0,.08,-1),node(-.04,.01,0),node(.04,.01,0)];
  assert.deepEqual(eyeOrigin({headNodes,eyes:[1,2]}).toArray(),[-0,.09,0]);
  assert.equal(eyeOrigin({headNodes,eyes:[8,2]}),null);
  const control={max:.92,fixedRate:-1,eyeLook:[0,.33,.17]};
  const state={lookType:1,hAngleLimit:110,vAngleLimit:80,upBendingAngle:-30,downBendingAngle:10,minBendingAngle:-36,maxBendingAngle:23,bendingMultiplier:.4,maxAngleDifference:10};
  assert.equal(lidOpenness(control,state,1,0,0),.84);
  assert.equal(lidOpenness(control,state,1,0,-2.5),.75);
  assert.equal(lidOpenness(control,state,0,0,-2.5),0);
  assert.equal(lidOpenness({...control,fixedRate:.51},state,1,0,-2.5),.51);
});
test("a MaterialEditor iris replacement owns the final pupil without a second overlay",async t=>{
  const {images,input}=fixture(t);
  images.set("me:eye",{id:"me:eye",textureId:"eye"});
  const shading=createShading(images,{overlays:{EyeOverL:"overlay"}},null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>shading.dispose());
  const src={...input,id:"iris",name:"cf_m_hitomi_L_00",shader:"xukmi/EyePlus",sourceProfile:"legacy-eye",
    textures:[{property:"_MainTex",texture:"me:eye"}],edited:new Set(["_MainTex"])};
  const eye=await shading.material(src,{role:"head"},"cf_Ohitomi_L02");
  assert.equal(eye.defines.OP_LAYER_OVER,undefined);
  const original=await shading.material({...src,id:"normal",edited:new Set(),textures:[input.textures[0]]},{role:"head"},"cf_Ohitomi_L02");
  assert.equal(original.defines.OP_LAYER_OVER,1);
});
test("a loaded face replacement owns the atlas, but UV changes and a failed map keep the overlays",async t=>{
  const {images,input}=fixture(t);
  for(const id of ["me:ok","me:missing"])images.set(id,{id,textureId:id});
  const shading=createShading(images,{overlays:{FaceOver:"over",FaceUnder:"under"}},null,true,1,
    async img=>img.id==="me:missing"?null:{index:1,close(){}});
  t.after(()=>shading.dispose());
  for(const id of ["me:ok","_MainTex","me:missing"]){
    const src={...input,id,name:"cf_m_face_00",edited:new Set(["_MainTex"]),
      textures:[{property:"_MainTex",texture:id,fallback:"_MainTex",offset:[.02,0]}]};
    const m=await shading.material(src,{role:"head"},"cf_O_face");
    assert.ok(m.map);
    for(const prop of ["OP_LAYER_OVER","OP_LAYER_UNDER"])
      assert.equal(m.defines[prop],id==="me:ok"?undefined:1);
  }
});
test("the baked complexion correction is shared and does not change manually tinted maps",async t=>{
  const {images,input,shading}=fixture(t);
  images.get("_MainTex").name="character-face";
  const src={...input,name:"cf_m_face_00",shader:"xukmi/SkinPlus",colors:{_Color:[.94,.83,.8,1]}};
  for(const manual of [true,false]){
    const m=await shading.material({...src,id:String(manual),edited:new Set(manual?["_Color"]:[])},{role:"head"},"cf_O_face");
    assert.equal(unityMaterial(m,src,0,()=>0).aligned.skin[3],manual?0:1);
  }
});

test("a dedicated sclera with an EyePlus shader never gets a duplicate iris",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{overlays:{EyeOverL:"paint"}},null,true,1,async()=>({index:1,close(){}}));
  t.after(()=>shading.dispose());
  const white={...input,id:"white",name:"cf_m_sirome_00",shader:"xukmi/EyePlus",sourceProfile:"toon-eyew"};
  const iris={...input,id:"iris",name:"cf_m_hitomi_00",shader:"Shader Forge/main_item_emission",sourceProfile:"legacy-eye"};
  const mats=new Map([["white",white],["iris",iris]]);
  const pair=["cf_Ohitomi_L","cf_Ohitomi_L02"].map((name,i)=>({name,materials:[i?"iris":"white"],geometry:{groups:[{materialIndex:0}]}}));
  shading.setupEyes(pair,mats);
  const a=await shading.material(white,{role:"head"},pair[0].name);
  const b=await shading.material(iris,{role:"head"},pair[1].name);
  assert.equal(a.userData.eyePass,1);assert.equal(a.defines.OP_IRIS,undefined);
  assert.equal(a.defines.OP_LAYER_OVER,undefined);
  assert.equal(b.userData.eyePass,2);assert.equal(b.defines.OP_LAYER_OVER,1);
});
test("KKUTS reflection mask is a data texture with a separate transform",async t=>{
  const {images,input,shading,part}=garment(t);
  for(const id of ["cap","matcapMask"])images.set(id,{id,blob:new Blob()});
  const source={...input,shader:"KKUTS",textures:[...input.textures,
    {property:"_MatCap_Sampler",texture:"cap"},
    {property:"_Set_MatcapMask",texture:"matcapMask",scale:[.5,1],offset:[0,.25]}]};
  const m=await shading.material(source,part),u=uniforms(m);
  assert.equal(m.defines.OP_CAPTURE_MASK,1);
  assert.notEqual(u.opCaptureMask.value.colorSpace,SRGBColorSpace);
  const a=unityMaterial(m,source,0,map=>map===u.opCaptureMask.value?8:-1).aligned;
  assert.equal(a.captureMask,8);
  assert.deepEqual(a.captureMaskST,[.5,1,0,.25]);
});
test("KKUTS skin reads highlight colour and independent mask tiling",async t=>{
  const {images,input,shading}=fixture(t);
  for(const id of ["highlight","mask"])images.set(id,{id,blob:new Blob()});
  const source={...input,shader:"KKUTS",floats:{_Is_SpecularToHighColor:1},
    textures:[...input.textures,{property:"_HighColor_Tex",texture:"highlight"},
      {property:"_Set_HighColorMask",texture:"mask",scale:[15,15]}]};
  const mat=await shading.material(source,{role:"body"});
  const u=uniforms(mat);
  assert.equal(u.opHighMap.value.colorSpace,SRGBColorSpace);
  assert.notEqual(u.opHighMask.value.colorSpace,SRGBColorSpace);
  const a=unityMaterial(mat,source,0,t=>t===u.opHighMap.value?3:4).aligned;
  assert.deepEqual(a.highMaps,[3,4]);
  assert.deepEqual(a.highMaskST,[15,15,0,0]);
});
test("KKUTS separates multiplicative MatCap from strength and preserves the authored tint",async t=>{
  const {images,input,shading,part}=garment(t);
  images.set("capture",{id:"capture",blob:new Blob()});
  for(const blend of [0,1,undefined]){
    const source={...input,id:"matcap-"+blend,shader:"KKUTS",
      floats:{_MatCap:1,_Is_BlendAddToMatCap:blend},colors:{_MatCapColor:[1,.5,0,1]},
      textures:[...input.textures,{property:"_MatCap_Sampler",texture:"capture"}]};
    const m=await shading.material(source,part);
    const aligned=unityMaterial(m,source,0,()=>1).aligned;
    assert.equal(aligned.reflection[1],1);
    if(blend===undefined)assert.equal(aligned.utsCapture,undefined);
    else{
      assert.equal(aligned.utsCapture[3],blend);
      assert.ok(aligned.utsCapture[0]>.99&&aligned.utsCapture[1]>.21&&aligned.utsCapture[1]<.22&&aligned.utsCapture[2]===0);
    }
  }
});
test("KK SkinPlus bodies inherit skin light inputs without applying the body ramp to a face",async t=>{
  const {images,input}=fixture(t);
  for(const game of ["kk","kks"]){
    const shading=createShading(images,{game},{textures:{_RampG:"_RampG"}},true);
    t.after(()=>shading.dispose());
    for(const shader of ["xukmi/SkinPlus","xukmi/SkinPlusReflect","xukmi/SkinPlusTessReflect"]){
      const src={...input,shader,id:shader,edited:new Set(["shader"])};
      const body=await shading.material(src,{role:"body"});
      const a=unityMaterial(body,src,0,m=>m?1:-1).aligned;
      assert.equal(a.plusBody,game==="kk");
      if(game==="kk"){
        assert.equal(a.ramp,1);
        assert.equal(a.skin[0],.2);
        assert.equal(a.mod[2],0);
        assert.ok(a.skinShadow[0]>a.skinShadow[1]);
      }
      const face=await shading.material({...src,name:"cf_m_face_00"},{role:"head"},"cf_O_face");
      assert.equal(unityMaterial(face,src,0,()=>0).aligned.plusBody,false);
    }
  }
});
test("Plus hair albedo requires untinted detail without gloss, gradient or painted replacement",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{game:"kk"},{},true);
  t.after(()=>shading.dispose());
  const textures=input.textures.slice(0,2);
  let seq=0;
  const check=async patch=>{
    const src={...input,id:String(++seq),name:"hair",sourceProfile:"main-hair",
      shader:"xukmi/HairPlus",colors:{_Color:[1,1,1,1]},textures,...patch};
    const mat=await shading.material(src,{role:"accessory",categoryNo:122,partIndex:1});
    return unityMaterial(mat,src,0,()=>1).aligned.plusAlbedo;
  };
  assert.equal(await check({}),true);
  assert.equal(await check({shader:"xukmi/HairFrontPlus"}),true);
  for(const patch of [{shader:"Shader Forge/main_hair"},{textures:textures.slice(0,1)},
    {edited:new Set(["_MainTex"])},{colors:{_Color:[.65,1,1,1]}},{copied:true},
    ...["_HairGloss","_ColorMask"].map(property=>({textures:[...textures,{property,texture:"_MainTex"}]}))])
    assert.equal(await check(patch),false);
});
test("painted Plus hair keeps its tone model without changing opacity or the depth buffer",async t=>{
  const {images,input}=fixture(t);
  const shading=createShading(images,{},null,true,1,async()=>({linear:true,index:1,close(){}}));
  t.after(()=>shading.dispose());
  const src={...input,shader:"xukmi/HairPlus",name:"Back",sourceProfile:"main-alpha",
    edited:new Set(["_MainTex"]),textures:[input.textures[0]]};
  const m=await shading.material(src,{role:"accessory",categoryNo:122,partIndex:2});
  const s=unityMaterial(m,src,0,()=>1);
  assert.equal(s.aligned.hair[3],1);assert.equal(s.depthWrite,true);assert.equal(s.opacity,1);
});

test("PPCAM upper-body coverage follows the top and preserves explicit skin mask edits",async t=>{
  const {images,input}=fixture(t);
  const info={game:"kk",compatibility:{coverage:{BodyMask:"coverage-ppcam-top"}}};
  const sh=createShading(images,info,null,true,1,async image=>({index:image.textureId==="coverage-ppcam-top"?5:8,close(){}}));
  t.after(()=>sh.dispose());
  const body={role:"body",partIndex:0};
  const src={...input,floats:{...input.floats,_alpha_a:0,_alpha_b:0}};
  const mat=await sh.material(src,body,"o_body_a");
  const data=unityMaterial(mat,src,0,m=>m?.image?.index??-1);
  assert.equal(data.mask,5);
  assert.equal(data.garmentBit,1);
  assert.deepEqual(data.channels,[1,0]);
  for(const visible of [false,true]){
    sh.configure({line:0,lighting:{key:[1,1,1],fill:[1,1,1]},parts:{state:key=>String(key!=="top"||visible)}});
    assert.equal(mat.unityParameters.opGarment.value,Number(visible));
  }
  images.set("me:9",{id:"me:9",textureId:"9"});
  const edit={...input,id:"explicit",edited:new Set(["_AlphaMask"]),textures:[...input.textures,{property:"_AlphaMask",texture:"me:9"}]};
  const saved=unityMaterial(await sh.material(edit,body),edit,0,m=>m?.image?.index??-1);
  assert.equal(saved.mask,8);
  assert.equal(saved.garmentBit,0);
});
