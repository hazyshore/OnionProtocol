import test from "node:test";
import assert from "node:assert/strict";
import {alignedReason,nativeSurfacePlan,paintedHairTint} from "../frontend/model-unity-material.js";

const garment={role:"clothes",categoryNo:109,guid:"sample"};
const texture={property:"_MainTex",texture:"me:1"};
const material={shader:"Shader Forge/main_alpha",textures:[texture],edited:new Set(["_MainTex"])};
const surface={kind:4,opacity:1,blend:true,depthWrite:true,main:3,mask:-1,over:-1,under:-1,
  aligned:{},draw:{src:5,dst:10,cull:0,zTest:4,queue:3040}};
function plan(part=garment,src=material,s=surface,repeated=false,game="kk"){
  return nativeSurfacePlan(game,part,src,s,alignedReason(game,part,src,s),repeated);
}

test("native coverage is limited to unmasked depth-writing alpha with the known blend equation",()=>{
  assert.deepEqual(plan(),{restoreAlpha:true});
  assert.equal(plan(garment,material,surface,true),undefined);
  assert.equal(plan(garment,material,surface,false,"kks"),undefined);
  for(const patch of [{mask:2},{under:0},{over:4},{depthWrite:false},{opacity:.9},{main:-1},{eye:1},
    {aligned:{sheer:true}},{aligned:{depthFirst:true}},...[{src:1},{dst:0},{write:128},{cull:2},{zTest:8},{queue:2300}].map(x=>({draw:{...surface.draw,...x}}))]){
    assert.equal(plan(garment,material,{...surface,...patch}),undefined);
  }
  for(const key of ["_ZTest","_ZWrite","_StencilRef","_Cull","_alpha","_Cutoff","_SrcBlend","_DstBlend"]){
    assert.equal(plan(garment,{...material,edited:new Set(["_MainTex",key])}),undefined);
  }
  const studio={...material,shader:"Shader Forge/main_item_studio_alpha",edited:new Set(["shader","_MainTex"])};
  assert.equal(plan(garment,studio),undefined);
});

test("native face contour supports a face overlay but leaves explicit outlines and eye layers untouched",()=>{
  const head={role:"head"},skin={...material,shader:"Shader Forge/main_skin",floats:{_outline:1}};
  const s={...surface,face:true,kind:2,blend:false,over:2,aligned:{ink:{width:1}}};
  assert.deepEqual(plan(head,skin,s),{contour:true});
  assert.equal(plan(head,{...skin,edited:new Set(["_LineWidthS"])},s),undefined);
  assert.equal(plan(head,skin,{...s,eye:2}),undefined);
});

test("a repeated fringe is not treated like a single alpha cutout",()=>{
  const part={role:"accessory"},hair={...material,shader:"Shader Forge/main_hair"};
  const s={...surface,kind:1,blend:false,cutoff:.5};
  assert.deepEqual(plan(part,hair,s),{cutout:true});
  const tinted={...hair,edited:new Set(["_MainTex","_Color"]),colors:{_Color:[.5,.2,.8,1]}};
  assert.equal(plan(part,tinted,{...s,gradient:-1}),undefined);
  assert.deepEqual(plan(part,{...tinted,colors:{_Color:[1,1,1,1]}},{...s,gradient:-1}),{cutout:true});
  assert.equal(plan(part,hair,s,true),undefined);
  assert.equal(plan(part,hair,{...s,depthWrite:false}),undefined);
  assert.equal(plan(part,{...hair,shader:"Shader Forge/main_hair_front"},s),undefined);
});

test("a tint-only item uses shader white only when the missing albedo was never overridden",()=>{
  const part={role:"accessory"},src={shader:"Shader Forge/main_item",textures:[{property:"_ColorMask",texture:"dye"}]};
  const s={...surface,kind:0,main:-1,blend:false,aligned:{itemMask:true}};
  for(const game of ["kk","kks"])assert.deepEqual(plan(part,src,s,false,game),{maskDye:true});
  assert.equal(plan(part,{...src,edited:new Set(["_MainTex"])},s),undefined);
  assert.equal(plan(part,{...src,textures:[texture,...src.textures]},s),undefined);
  assert.equal(plan(part,src,{...s,aligned:{}}),undefined);
});

test("direct programs exclude unverified toon surfaces and recolourable clothing",()=>{
  const part={role:"accessory"},s={...surface,blend:false},src={...material,shader:"KKUTSitem",edited:new Set(["shader"])};
  assert.deepEqual(plan(part,src,s,false,"kks"),{direct:true});
  assert.equal(plan(part,{...src,shader:"KKUTS"},s),undefined);
  assert.equal(plan(part,{...material,runtimeClothes:{useColor:true}},s),undefined);
  assert.equal(plan(part,{...src,shader:"xukmi/MainOpaquePlus"},s),undefined);
});

test("painted KKS accessory tint uses the same route on edit and reopen",()=>{
  const part={role:"accessory",partIndex:20},s={...surface,kind:1,blend:false,cutoff:.5,gradient:-1};
  const source={...material,shader:"Shader Forge/main_hair"},tint=[.4,.7,.2,1];
  const saved={...source,colors:{_Color:tint},edited:new Set(["_MainTex","_Color"])};
  assert.equal(paintedHairTint("kks",part,source,s,tint),true);
  assert.equal(alignedReason("kks",part,saved,s),"paintedHairTint");
  assert.equal(alignedReason("kks",part,source,s),undefined);
  assert.equal(paintedHairTint("kks",part,source,s,[1,1,1,1]),false);
  assert.equal(paintedHairTint("kks",{role:"hair"},source,s,tint),false);
  assert.equal(paintedHairTint("kks",part,{...source,textures:[texture,{property:"_ColorMask",texture:"dye"}]},s,tint),false);
  assert.equal(paintedHairTint("kks",part,source,{...s,blend:true},tint),false);
});
