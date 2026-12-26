import {test} from "node:test";
import assert from "node:assert/strict";
import {facialTimeline,faceShapes,gazeRates} from "../frontend/model-expression.js";
import {resolveMaterials,deferredTopEdits,reconcileTopEdits,recoveredTopMaterial} from "../frontend/model-materials.js";
import {splitEyeFringes,applyDrawState} from "../frontend/model-draw-state.js";
import {MeshLambertMaterial} from "../frontend/vendor/model/three.js";

test("blink phases use random intervals, independent speeds and a frame-count hold",()=>{
  const draws=[0,0,.99,.5,.5];
  const clock=facialTimeline(()=>draws.shift());
  function at(t,enabled=true){return clock.sample(t,true,enabled,"def","def").open;}
  assert.equal(at(0),1);
  assert.equal(at(.01),1);
  assert.ok(Math.abs(at(.085)-.5)<1e-8);
  assert.equal(at(.17),0);
  assert.equal(at(.17),0);
  assert.equal(at(.18),0);
  assert.equal(at(.19),0);
  assert.ok(Math.abs(at(.2775)-.5)<1e-8);
  assert.equal(at(.39),1);
  assert.equal(draws.length,0);
  assert.equal(at(.4,false),1);
  assert.equal(at(.3,false),1);
});

test("gaze follows bounded angles, while eyes and mouth have independent 150 ms fades",()=>{
  const c=facialTimeline();
  const s={minBendingAngle:-30,maxBendingAngle:30,upBendingAngle:-20,downBendingAngle:10,
    leapSpeed:10,bendingMultiplier:.4,maxAngleDifference:10};
  c.sample(0,true,false,"def","def");c.gaze(s,0,0,false);
  c.sample(.05,true,false,"egao","def");
  assert.deepEqual(c.gaze(s,100,0,false),[.5,0]);
  assert.deepEqual(c.gaze(s,100,0,true),gazeRates(s,100,0,true));
  const step=c.sample(.075,true,false,"egao","egao");
  assert.ok(Math.abs(step.mix.eyeWeight-.5)<1e-6);
  assert.ok(Math.abs(step.mix.mouthWeight-1/6)<1e-6);
  assert.deepEqual(c.sample(.075,true,false,"egao","egao"),step);
  assert.equal(c.sample(.23,true,false,"egao","egao").mix,null);
  assert.equal(c.sample(.05,true,false,"def","def").mix,null);
  c.sample(.1,false,false,"winkr","def");
  assert.deepEqual(c.gaze(s,-100,0,false),[-1,0]);
});

test("finishing a transition commits its last pose even if selection and openness are unchanged",()=>{
  const fx=faceShapes(),buf=new ArrayBuffer(32);
  new Float32Array(buf,4,3)[0]=2;
  new Float32Array(buf,20,3)[0]=6;
  const attr={count:1,array:new Float32Array(3)};
  fx.add({name:"cf_O_face",geometry:{studioFaceBytes:[0,32]},studioFace:["def","egao"].map((k,i)=>({
    name:"eye_face.f00_"+k+"_op",count:1,delta:{indices:i*16,position:4+i*16}
  }))},{geometry:{getAttribute:()=>attr}},buf);
  fx.update("egao","def",1,0,{eye:"def",mouth:"def",eyeWeight:.5,mouthWeight:1});
  assert.equal(attr.array[0],4);
  fx.update("egao","def",1,0);
  assert.equal(attr.array[0],6);
});

test("the fringe alpha pass is clipped to an earlier eye mask with a separate cutoff",()=>{
  function fixture(queue){
    const mats=new Map([["white",{name:"white",shader:"toon_eyew_lod0",queue}],
      ["iris",{name:"iris",shader:"toon_eye_lod0",queue:2474}],
      ["hair",{id:"hair",shader:"xukmi/HairFrontPlus",queue:2475,floats:{_transparency:.3,_Cutoff:.45}}]]);
    const items=[...mats.keys()].map(name=>({name,materials:[name],geometry:{groups:[{start:0,count:3,materialIndex:0}]}}));
    const n=splitEyeFringes(items,mats,name=>name==="white"?1:name==="iris"?2:0,"kk");
    return {n,mats,items};
  }
  assert.equal(fixture(3000).n,0);
  const {n,mats,items}=fixture(2472);
  assert.equal(n,1);
  assert.equal(items[2].geometry.groups.length,2);
  const draws=items[2].materials.map(k=>{
    const mat=new MeshLambertMaterial();
    return {mat,state:applyDrawState(mat,mats.get(k),0,true)};
  });
  assert.deepEqual(draws.map(x=>x.state.comp),[6,3]);
  assert.equal(draws[1].mat.userData.fringeAlpha,.7);
  assert.equal(draws[1].mat.alphaTest,.45);
  assert.ok(draws.every(x=>x.mat.depthWrite&&x.state.write===0));
});

test("late top material matching keeps every unresolved record outside the confirmed set",()=>{
  const base={name:"sleeve",object:1,slot:0};
  const edits=[{...base,kind:"texture",property:"MainTex",texture:"8"},
    {...base,kind:"color",property:"_ShadowColor",value:[1,.5,.2,1]},
    {...base,kind:"shader",value:"custom"},
    {...base,kind:"float",property:"rimV",value:0,slot:1}];
  const out=resolveMaterials({materials:[],meshes:[]},new Map(),edits,{materialSlots:{"1/0":{id:216},"1/1":{missing:true,guid:"absent"}}});
  const report={...out.report,...out.diagnostics};
  assert.equal(report.rows[1].reason,"缺失或未能解析 Mod");
  const eligible=deferredTopEdits(edits);
  assert.deepEqual(eligible.map(x=>x.index),[0,1]);
  const src={id:"a",name:"sleeve (Instance)",textures:[]};
  const next=recoveredTopMaterial(src,eligible,new Map());
  assert.equal(next.textures[0].texture,"me:8");
  assert.deepEqual(next.colors._ShadowColor,[1,.5,.2,1]);
  assert.equal(reconcileTopEdits(report,[0,1,1,3]),2);
  assert.equal(reconcileTopEdits(report,[0,1]),0);
  assert.deepEqual(report.rows.map(r=>r.indices),[[2],[3]]);
  assert.equal(report.skipped,2);
});
