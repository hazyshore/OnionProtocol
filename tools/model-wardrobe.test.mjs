import {test} from "node:test";
import assert from "node:assert/strict";
import {faceShapes} from "../frontend/model-expression.js";
import {motionSource} from "../frontend/model-motion.js";

test("pre-posed KK eyelids are neutralized once and Unity receives the same mirrored deltas",()=>{
  const buffer=new ArrayBuffer(48);
  const channel=(name,i,baseline,values)=>{
    new Float32Array(buffer,16*i+4,3).set(values);
    return {name,baseline,count:1,delta:{indices:16*i,position:16*i+4}};
  };
  // Neutral vertex (10,20,30), plus 8% closed and 92% open. The X
  // coordinates of the original Unity shape keys have not yet been flipped.
  const item={name:"cf_O_face",geometry:{studioFaceBytes:[0,48]},studioFace:[
    channel("eye_face.f00_def_cl",0,8,[2,-4,1]),
    channel("eye_face.f00_def_op",1,92,[-1,2,-2]),
    channel("mayuge_face.f00_def_op",2,100,[4,5,6])
  ]};
  const packet=new Float32Array([10.76,21.52,28.24]);
  const pos={array:packet,count:1}, mesh={geometry:{getAttribute:()=>pos}};
  const near=expected=>expected.forEach((x,i)=>assert.ok(Math.abs(x-pos.array[i])<1e-5));
  for(let run=0;run<2;run++){
    pos.array=packet;
    const rig=faceShapes((_,groups)=>{
      near([10,20,30]);
      assert.deepEqual([...groups.eye.get("def").cl.delta],[-2,-4,1]);
      assert.deepEqual([...groups.eye.get("def").op.delta],[1,2,-2]);
    });
    rig.add(item,mesh,buffer);
    rig.update("def","def",.92,0);near(packet);
    rig.update("def","def",0,0);near([8,16,31]);
    rig.update("def","def",1,0);near([11,22,28]);
    rig.update("def","def",.5,0);near([9.5,19,29.5]);
    assert.equal(new Float32Array(buffer,4,3)[0],2);
    assert.equal(packet[0],Math.fround(10.76));
  }
});

test("KK expression indices link different lash and face poses and preserve fixed winks",()=>{
  const buffer=new ArrayBuffer(48);
  const make=(name,part)=>{
    const names=["def_cl","egao_cl","winkl_op"].map(key=>"eye_"+part+".f00_"+key);
    const [def,smile,wink]=names;
    return {name,geometry:{studioFaceBytes:[0,48]},editorEyePatterns:[[def,"eye_"+part+".f00_def_op"],[smile,wink]],
      studioFace:names.map((name,i)=>({name,count:1,delta:{indices:i*16,position:i*16+4}}))};
  };
  for(let i=0;i<3;i++)new Float32Array(buffer,i*16+4,3)[0]=i+1;
  const face=make("cf_O_face","face"),lash=make("cf_O_eyeline","lash");
  face.editorEyePatterns[1][0]=face.editorEyePatterns[1][1];
  const rig=faceShapes(null,[lash,face]);
  const outputs=[lash,face].map(item=>{
    const attr={array:new Float32Array(3),count:1};
    rig.add(item,{geometry:{getAttribute:()=>attr}},buffer);
    return attr;
  });
  rig.update("winkl","def",0,0);
  assert.deepEqual(outputs.map(a=>a.array[0]),[2,3]);
  assert.equal(rig.eyeRate("winkl",0),1);
  assert.equal(rig.eyeRate("def",.6),.6);
});

test("facial controls combine compatible per-mesh deltas and reset without drift",()=>{
  const controller=faceShapes();
  const buffer=new ArrayBuffer(32);
  new Float32Array(buffer,4,3).set([0,2,0]);
  new Float32Array(buffer,20,3).set([4,0,0]);
  const position={array:new Float32Array([1,2,3]),count:1};
  const mesh={geometry:{getAttribute:()=>position}};
  const item={name:"cf_O_face",geometry:{studioFaceBytes:[0,32]},studioFace:[
    {name:"eye_face.f00_def_cl",delta:{indices:0,position:4},count:1},
    {name:"kuti_face.f00_egao_op",delta:{indices:16,position:20},count:1},
    {name:"kuti_face.f00_bad_op",delta:{indices:0,position:500},count:2}
  ]};
  controller.add(item,mesh,buffer);
  assert.deepEqual(controller.list("mouth").map(x=>x.key),["def","egao"]);
  controller.update("def","egao",.5,.75);
  assert.deepEqual([...position.array],[4,3,3]);
  controller.update("def","def",1,0);
  assert.deepEqual([...position.array],[1,2,3]);
});

test("invalid and partial clip packets are rejected before playback",()=>{
  const clip={bindings:[[1234,1]],speed:1,start:0,duration:1,stream:[],dense:{rate:30,frames:0,count:0,begin:0,values:[]},constant:[0,1,0]};
  assert.equal(motionSource({source:clip}),clip);
  assert.equal(motionSource(clip),clip);
  for (const patch of [{duration:0},{stream:[[]]},{bindings:[[1234,2]]},{constant:[0,NaN,0]},{speed:Infinity},{dense:{}}]){
    assert.throws(()=>motionSource({...clip,...patch}));
  }
});
