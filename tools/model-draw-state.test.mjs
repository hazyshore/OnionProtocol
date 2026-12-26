import {test} from "node:test";
import assert from "node:assert/strict";
import {MeshLambertMaterial,BackSide,DoubleSide,Bone,EqualStencilFunc} from "../frontend/vendor/model/three.js";
import {applyDrawState,sortDraws} from "../frontend/model-draw-state.js";
import {inspectModel} from "../frontend/model-diagnostics.js";
import {unityMaterial,shellOffset} from "../frontend/model-unity-material.js";
import {jointScale} from "../frontend/model-renderer.js";
import {irisVisibility} from "../frontend/model-expression.js";
import {resolveMaterials} from "../frontend/model-materials.js";
import {stockMesh} from "../frontend/model-stock-layers.js";

test("constant displacement belongs only to the copied shell without a map",()=>{
  const a={copied:true,shader:"xukmi/MainAlphaPlusTess",
    floats:{_DisplaceFull:-1,_DisplaceMultiplier:.01},
    edited:new Set(["_DisplaceFull","_DisplaceMultiplier"])};
  assert.equal(shellOffset(a),-.01);
  assert.equal(shellOffset({...a,copied:false}),0);
  assert.equal(shellOffset({...a,edited:new Set(["_DisplaceFull"])}),0);
  assert.equal(shellOffset({...a,textures:[{property:"_DisplaceTex",texture:"saved"}]}),0);
  assert.equal(shellOffset({...a,floats:{_DisplaceFull:1,_DisplaceMultiplier:99}}),.03);
});

function state(floats={},eye=0,extra={}){
  const mat=new MeshLambertMaterial();
  mat.defines={};
  const source={floats,edited:new Set(Object.keys(floats)),name:"Test",shader:"KKUSS",...extra};
  const draw=applyDrawState(mat,source,eye);
  const packet=unityMaterial(mat,source,eye,()=>-1);
  assert.deepEqual(packet.draw,draw);
  return {mat,draw,packet};
}
test("late alpha irises keep the early white stencil and test nearer geometry",()=>{
  const src={shader:"Shader Forge/main_alpha",queue:5000,explicitQueue:true};
  const eye=state({},2,src),white=state({},1,src);
  assert.equal(white.draw.queue,2441);
  assert.equal(eye.packet.draw.queue,5000);
  assert.ok(eye.mat.transparent&&eye.mat.depthTest&&!eye.mat.depthWrite);
  assert.equal(eye.mat.stencilFunc,EqualStencilFunc);
  assert.equal(state({},2,{...src,explicitQueue:false}).draw.queue,2442);
  assert.equal(applyDrawState(new MeshLambertMaterial(),src,2,true).queue,2442);
});
test("compatible rendering exports the same culling, alpha, depth and blend choices to both engines",()=>{
  const {mat,packet,draw}=state({_Cull:1,_ZWrite:0,_ZTest:7,_Cutoff:.79,_SrcBlend:5,_DstBlend:1},0,{queue:3101});
  assert.equal(mat.side,BackSide);
  assert.equal(packet.depthWrite,false);
  assert.equal(mat.depthFunc,5);
  assert.equal(packet.cutoff,.79);
  assert.equal(mat.blendSrc,204);
  assert.equal(mat.blendDst,201);
  assert.equal(packet.blend,true);
  assert.equal(draw.queue,3101);
  assert.equal(state({_Cull:2}).mat.side,0);
  assert.equal(state({_ZTest:0}).mat.depthTest,false);
  const bad=state({_Cull:-2,_ZTest:12,_DstBlend:30,_StencilComp:99},0,{queue:-9});
  assert.equal(bad.mat.side,DoubleSide);
  assert.equal(bad.draw.zTest,4);
  assert.equal(bad.draw.dst,10);
  assert.equal(bad.draw.comp,8);
});
test("custom stencil writes cannot leak into eyelids, including copied passes",()=>{
  const props={_StencilRef:255,_StencilWriteMask:255,_StencilPass:2,_StencilComp:3};
  const {draw,mat}=state(props,0,{copied:true,queue:3000});
  assert.equal(draw.queue,3001);
  assert.equal(draw.ref,127);assert.equal(mat.stencilWriteMask,127);
  const a=state(props,1),b=state(props,2);
  assert.equal(a.draw.write&draw.write,0);
  assert.equal(b.mat.stencilFuncMask,128);
  assert.equal(b.draw.ref,a.draw.ref);assert.equal(b.draw.write,0);
  assert.equal(b.mat.depthWrite,false);assert.equal(b.mat.depthTest,false);
  assert.ok(sortDraws({material:a.mat,groupOrder:0},{material:b.mat,groupOrder:0})<0);
});
test("null and unresolved material slots preserve valid submesh and copy binding",()=>{
  const input={materials:[{name:"M",id:"m",shader:"KKUSS",textures:[]}],meshes:[{
    name:"jacket",enabled:true,materials:[null,"m","missing"],clothesStates:["normal"],previewPart:{role:"clothes",partIndex:0},
    geometry:{groups:[0,1,2].map(materialIndex=>({materialIndex,count:6,start:materialIndex*6}))}}]};
  const out=resolveMaterials(input,new Map(),[{kind:"copy",object:1,slot:0,name:"M",value:"M.MECopy1"}]);
  assert.deepEqual(out.meshes[0].geometry.groups.map(g=>[g.start,g.materialIndex]),[[6,0],[6,1]]);
  assert.equal(input.meshes[0].geometry.groups.length,3);
  assert.ok(out.notes.some(s=>s.includes("未找到材质")));
});
test("fully closed eye occludes only dedicated irises and restores prior visibility",()=>{
  const rig=irisVisibility(),white={userData:{eyePass:1}},iris={userData:{eyePass:2}};
  const eye={material:[iris],visible:true},hidden={material:[iris],visible:false},head={material:[white,iris],visible:true};
  for (const m of [eye,hidden,head])rig.add(m);
  rig.update(false,0);assert.ok(eye.visible);
  rig.update(true,.25);assert.ok(eye.visible);
  rig.update(true,0);rig.update(true,0);assert.ok(!eye.visible&&head.visible);
  rig.update(true,1);assert.ok(eye.visible&&!hidden.visible);
});
test("collapsed rig scales stay invertible without changing finite mirrored joints",()=>{
  assert.equal(jointScale(-2),-2);
  assert.ok(jointScale(0)>0&&jointScale(0)<1e-4);
  assert.ok(jointScale(-1e-9)<0);
  assert.ok(Number.isNaN(jointScale(NaN)));
});
test("stock clothing rejects missing joints and out-of-range indices before creating a mesh",()=>{
  const layer={count:3,bones:["root"],position:Array(9).fill(0),normal:Array(9).fill(0),uv:Array(6).fill(0),
    weights:Array(12).fill(0),indices:Array(12).fill(0),bind:Array(16).fill(0),triangles:[0,1,2]};
  const rig={names:new Map()};
  assert.throws(()=>stockMesh(layer,rig,{}));
  rig.names.set("root",new Bone());
  assert.throws(()=>stockMesh({...layer,triangles:[0,1,3]},rig,{}));
  assert.equal(stockMesh(layer,rig,{}).userData.previewPart.categoryNo,105);
});
test("diagnostics audit actual bindings, exempt empty irises, and keep hidden edits separate",()=>{
  const info={game:"kk",emptyPupils:{L:true,R:true},compatibility:{garments:{"clothes/0":{}},accessoryPhysics:[{},{}]}};
  const viewer={materialSession:{groups:new Map()},compatStats:{garmentLayers:1,accessoryPhysics:1}};
  const report={total:3,matched:1,inactive:2,skipped:0,rows:[
    {name:"sample",reason:"其他服装状态",count:2,inactive:true,indices:[0,2],slot:7,object:1}
  ]};
  const inspect=settings=>inspectModel({info,viewer,report,settings,meshes:[],engine:"webgl"});
  const result=inspect({});
  assert.deepEqual(result.materialAudit.groups[0].indices,[0,2]);
  assert.equal(result.materialAudit.unresolved,0);
  assert.equal(result.rows.find(row=>row.label==="视线材质").value,"卡片关闭独立虹膜");
  assert.ok(!result.issues.includes("视线材质")&&result.issues.includes("插件绑定"));
  assert.ok(!inspect({accessoryPhysics:false}).issues.includes("插件绑定"));
  info.emptyPupils=null;
  assert.ok(inspect({}).issues.includes("视线材质"));
});

test("diagnostics separate bindings from availability, redact paths and discard stale Unity data",()=>{
  const input={info:{game:"kk",notes:["缺失 · D:\\private\\foo.png"],plugins:[{id:"unmapped"}]},settings:{},
    viewer:{materialSession:{groups:new Map()}},meshes:[],report:{rows:[],total:0,skipped:0,inactive:0},
    engine:"ready",layout:{plugins:{api:"failed"},renderStatus:{total:10,bound:5,requested:6,matched:5,fallback:["test"]}}};
  const native=inspectModel(input);
  assert.ok(native.issues.includes("眼睛遮罩")&&native.issues.includes("插件与存档"));
  assert.ok(!JSON.stringify(native).includes("private"));
  const web=inspectModel({...input,engine:"webgl"});
  assert.equal(web.initialNative,null);
  assert.ok(!web.issues.includes("插件与存档"));
  assert.equal(web.plugins.length,0);
});
test("a measured copy queue is already final, eye passes still own their stencil order",()=>{
  assert.equal(state({},0,{copied:true,queue:2999,makerQueue:2999}).draw.queue,2999);
  assert.equal(state({},0,{copied:true,queue:2999}).draw.queue,3000);
  assert.equal(state({},0,{makerQueue:3040}).draw.queue,2000);
  assert.equal(state({},2,{queue:2999,makerQueue:2999}).draw.queue,2442);
});


test("studio alpha copies respect the shader depth switch without biasing the base out",()=>{
  for(const z of [0,1]){
    const mat=new MeshLambertMaterial({transparent:true,depthWrite:false,polygonOffset:true});
    const state=applyDrawState(mat,{shader:"xukmi/MainItemStudioAlphaPlus",copied:true,
      edited:new Set(["_AlphaOptionZWrite"]),floats:{_AlphaOptionZWrite:z}});
    assert.equal(state.cull,2);
    assert.equal(mat.depthWrite,!!z);
    assert.equal(mat.polygonOffset,!z);
  }
  const white=new MeshLambertMaterial();
  applyDrawState(white,{shader:"xukmi/EyeWPlus"},1);
  assert.ok(white.stencilWrite&&!white.depthWrite);
});
test("a paired front fringe respects its translucent underpass and reads the eye mask only after the iris",()=>{
  const fringe={shader:"xukmi/HairFrontPlus",fringeMask:true,queue:3000};
  const brow={shader:"xukmi/EyeWPlus",name:"cf_m_mayuge_00",queue:2474};
  const draw=(input,paired)=>applyDrawState(new MeshLambertMaterial(),input,0,paired);
  assert.equal(draw(fringe,false).comp,8);
  assert.equal(draw(fringe,true).comp,6);
  assert.equal(draw(brow,true).write,128);
  assert.equal(draw({...brow,queue:2400},true).write,0);
  assert.equal(draw({copied:true,queue:2999,explicitQueue:true},true).queue,2999);
  assert.equal(draw({...fringe,edited:new Set(["_StencilComp"]),floats:{_StencilComp:3}},true).comp,3);
});
