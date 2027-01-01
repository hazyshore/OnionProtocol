import {test} from "node:test";
import assert from "node:assert/strict";
import {photoFrame,parsePhoto,projectionPixels} from "../frontend/model-photo.js";

const base={stars:0,threshold:82,length:53,turn:12,flare:0,fringe:0,grain:0,rays:0,
  x:25,y:94,follow:true,width:56,pattern:0,amount:72,scale:45,angle:56,rate:38,
  rim:0,aura:0,holo:0,dissolve:0,edge:44,color:"#53dcff"};

test("photo controls skip disabled passes and map to Unity uniform order",()=>{
  assert.equal(photoFrame(base),null);
  assert.equal(photoFrame({...base,pattern:4}),null);
  assert.equal(photoFrame({...base,pattern:3,amount:0}),null);
  for(const k of ["stars","flare","fringe","grain","rays","rim","aura","holo","dissolve"]){
    assert.equal(photoFrame({...base,[k]:1}).values.length,25,k);
  }
  const mask=new Uint8Array(512**2);
  const frame=photoFrame({...base,stars:36,pattern:4,dissolve:100},mask);
  assert.equal(frame.mask,mask);
  assert.deepEqual(frame.values,[.36,.82,.53,.12,0,0,0,0,.25,.94,1,.56,
    4,.72,.45,.56,.38,0,0,0,1,.44,83/255,220/255,1]);
  assert.equal(photoFrame({...base,pattern:2},mask).mask,null);
});
test("projection transmittance applies alpha, luminance and bottom-up rows exactly once",()=>{
  const pixels=new Uint8Array(512*512*4);
  pixels.set([255,255,255,128,255,0,0,255,255,255,255,0]);
  pixels.set([255,255,255,255],pixels.length-4);
  const mask=projectionPixels(pixels);
  assert.deepEqual([...mask.slice(511*512,511*512+3)],[128,54,0]);
  assert.equal(mask[511],255);
  assert.throws(()=>projectionPixels(pixels.subarray(1)));
});
test("photo presets reject unknown formats, paths, oversized or incomplete projection data",()=>{
  const valid={format:"onion-photo-1",values:{"photo-pattern":4},filter:null};
  for(const mask of [null,"not a mask","file:///projection.png","!".repeat(349528)])
    assert.throws(()=>parsePhoto(JSON.stringify({...valid,mask})));
  const mask=Buffer.alloc(512*512,157).toString("base64");
  const shot=parsePhoto(JSON.stringify({...valid,mask}));
  assert.equal(shot.mask[0],157);
  assert.equal(shot.mask.length,512*512);
  assert.throws(()=>parsePhoto(JSON.stringify({...valid,format:"unknown",mask})));
  assert.throws(()=>parsePhoto("x".repeat(1200001)));
});
