import test from "node:test";
import assert from "node:assert/strict";
import {eyeMenu,faceShapes} from "../frontend/model-expression.js";
import {forwardState,applyDrawState} from "../frontend/model-draw-state.js";
import {previewMaterial} from "../frontend/model-materials.js";
import {alignedReason} from "../frontend/model-unity-material.js";

test("auto selects the alpha pass per surface, not per card or clothing slot",()=>{
  const part={role:"clothes",guid:"mod",categoryNo:112};
  const src={shader:"Shader Forge/main_alpha",edited:new Set(["_MainTex"]),textures:[{property:"_MainTex",texture:"custom"}]};
  const s={kind:4,blend:true,depthWrite:true};
  assert.equal(alignedReason("kk",part,src,s),"layeredAlpha");
  assert.equal(alignedReason("kk",part,src,{...s,blend:false}),undefined);
  assert.equal(alignedReason("kks",part,src,s),undefined);
  assert.equal(alignedReason("kk",part,{...src,shader:"KKUTSalpha"},s),undefined);
  const studio={...src,shader:"Shader Forge/main_item_studio_alpha",edited:new Set(["_MainTex","shader"])};
  assert.equal(alignedReason("kk",part,studio,s),"layeredAlpha");
  assert.equal(alignedReason("kk",part,studio,{...s,depthWrite:false}),undefined);
  const hair={...src,shader:"Shader Forge/main_hair"};
  const cutout={kind:1,cutoff:.5,blend:false};
  assert.equal(alignedReason("kk",{role:"accessory"},hair,cutout),"cutoutHair");
  assert.equal(alignedReason("kk",{role:"hair"},hair,cutout),undefined);
  assert.equal(alignedReason("kk",{role:"accessory"},{...hair,textures:[...hair.textures,{property:"_ColorMask",texture:"map"}]},cutout),undefined);
});
test("a face keeps its inherited contour without changing explicit material or iris passes",()=>{
  const part={role:"head"},src={shader:"Shader Forge/main_skin",floats:{_outline:1}};
  const data={face:true,aligned:{ink:{width:1}}};
  assert.equal(alignedReason("kk",part,src,data),"faceOutline");
  assert.equal(alignedReason("kk",part,src,{...data,eye:1}),undefined);
  for(const patch of [{edited:new Set(["_outline"])},{edited:new Set(["shader"])},{keywordEdits:{_OUTLINE_ON:false}},{floats:{_outline:0}}])
    assert.equal(alignedReason("kk",part,{...src,...patch},data),undefined);
});

const rows=[
  {index:0,pattern:0},{index:1,pattern:1},{index:2,pattern:2},
  {index:21,pattern:21,layer:1,image:"spiral"},{index:22,pattern:21,layer:1,image:"spiral2"},
  {index:23,pattern:21,layer:2,image:"missing"},
  {index:24,pattern:2,image:"star"},{index:25,pattern:2,image:"heart"},
  {index:39,pattern:28},{index:40,pattern:29}
];
function fixture(){
  const pairs=[],key=s=>"eye_face.f00_"+s;
  pairs[0]=[key("def_cl"),key("def_op")];
  pairs[1]=[key("def_cl"),key("def_cl")];
  pairs[2]=[key("egao_cl"),key("egao_op")];
  for(const [id,shape] of [[5,"winkl_op"],[6,"winkr_op"],[21,"gag"]])pairs[id]=[key(shape),key(shape)];
  return {name:"cf_O_face",editorEyePatterns:pairs};
}

test("row aliases retain IDs, skip absent layers and fall back to the head's existing wink",()=>{
  const menu=eyeMenu(fixture(),{eyeSets:rows},[{eyeLayer:1}]);
  assert.deepEqual(menu.map(x=>x.index),[0,1,2,21,22,24,25,39,40]);
  assert.equal(menu.find(x=>x.index===1).hasOpen,false);
  assert.equal(menu.find(x=>x.index===24).pose,"egao");
  assert.equal(menu.find(x=>x.index===25).key,"set25");
  assert.equal(menu.find(x=>x.index===39).pattern,5);
  assert.equal(new Set(menu.map(x=>x.key)).size,menu.length);
});

test("a suffixed face mesh needs an unambiguous bound head renderer",()=>{
  const item={...fixture(),name:"cf_O_face_0",object:"cf_O_face",previewPart:{role:"head"},
    studioFace:[{name:"eye_face.f00_def_op"}]};
  const options=items=>faceShapes(null,items,{eyeSets:rows}).list("eye");
  assert.ok(options([item]).some(o=>o.key==="set24"));
  assert.equal(options([item,{...item}]).length,1);
  assert.equal(options([{...item,previewPart:{role:"accessory"}}]).length,1);
  assert.equal(options([{...item,object:"other"}]).length,1);
});

test("ordinary, overlay and unnamed gag endpoints use one neutral mesh with no state left behind",()=>{
  const item=fixture(),names=[...new Set(item.editorEyePatterns.flat())];
  const bytes=new ArrayBuffer(names.length*16);
  item.geometry={studioFaceBytes:[0,bytes.byteLength]};
  item.studioFace=names.map((name,i)=>{
    new Float32Array(bytes,16*i+4,3).set([0,i+1,0]);
    return {name,count:1,baseline:0,delta:{indices:i*16,position:i*16+4}};
  });
  const ctrl=faceShapes(null,[item,{eyeLayer:1}],{eyeSets:rows,eyes:24});
  const pos={array:new Float32Array(3),count:1};
  ctrl.add(item,{geometry:{getAttribute:()=>pos}},bytes);
  assert.equal(ctrl.initialEye,"set24");
  function select(key,amount=1){
    ctrl.update(key,"def",ctrl.eyeRate(key,amount),0);
    return pos.array[1];
  }
  const smile=select("egao"),normal=select("def");
  assert.equal(smile,select("set24"));
  assert.equal(select("set21"),names.findIndex(n=>n.endsWith("gag"))+1);
  assert.equal(select("set22"),select("set21"));
  assert.equal(select("def"),normal);
  assert.equal(select("fbs1"),select("def",0));
});

test("forward pass accepts only bounded constants or named numeric properties",()=>{
  const source={passState:{queue:2900,cull:"_Cull",test:4,write:0,src:5,dst:10},floats:{_Cull:2}};
  assert.equal(forwardState(source).cull,2);
  assert.deepEqual(forwardState({passState:{queue:99,cull:"constructor",write:8,test:NaN}}),{});
  const mat={userData:{},defines:{},depthWrite:true};
  const draw=applyDrawState(mat,{...source,shader:"local/cloth",queue:-1});
  assert.equal(draw.queue,2900);
  assert.equal(draw.cull,2);
  assert.equal(mat.depthWrite,false);
  const eye={userData:{},defines:{}};
  assert.equal(applyDrawState(eye,{...source,queue:-1},2).queue,2442);
});

test("material edits win over authored state and swapping shaders discards the old pass",()=>{
  const source={shader:"local/one",passState:{queue:3100,cull:2,write:1,test:4},
    queue:-1,id:"base",name:"item",floats:{},colors:{},textures:[]};
  const edited=previewMaterial(source,[{kind:"float",property:"_ZWrite",value:[0]},
    {kind:"float",property:"_ZTest",value:[2]}]);
  const mat={defines:{},userData:{},depthWrite:true};
  assert.equal(applyDrawState(mat,edited).zTest,2);
  assert.equal(mat.depthWrite,false);
  const swapped=previewMaterial(source,[{kind:"shader",shader:"local/two"}]);
  assert.equal(swapped.passState,undefined);
  assert.equal(source.passState.write,1);
});

test("a local alpha pass can both write depth and blend, and a disabled depth test wins",()=>{
  const mat={userData:{},defines:{},alphaTest:.38};
  const base={shader:"local/alpha",queue:-1,passState:{queue:3020,write:1,test:4,src:5,dst:10,cull:2}};
  const draw=applyDrawState(mat,base);
  assert.equal(draw.cull,2);
  assert.equal(mat.side,0);
  assert.equal(mat.depthWrite,true);
  assert.equal(mat.transparent,true);
  assert.equal(mat.alphaTest,.005);
  applyDrawState(mat,{...base,passState:{...base.passState,test:0}});
  assert.equal(mat.depthTest,false);
  assert.equal(mat.depthWrite,false);
});
