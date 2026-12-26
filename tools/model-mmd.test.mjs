import {test} from "node:test";
import assert from "node:assert/strict";
import {Vector3,Quaternion,Bone} from "../frontend/vendor/model/three.js";
import {parseVmd,bone,ikOn,ease,shotAt} from "../frontend/model-vmd.js";
import {createMmdDance,mmdExpression} from "../frontend/model-mmd-rig.js";
import {droppedFiles,scanMmd} from "../frontend/model-mmd-files.js";

function fixture(){
  const bytes=Buffer.alloc(50+4+222+4+23+4+122+4+4+4+9+21);
  bytes.write("Vocaloid Motion Data 0002");
  let i=50;
  const u=n=>{bytes.writeUInt32LE(n,i);i+=4;};
  const f=n=>{bytes.writeFloatLE(n,i);i+=4;};
  u(2);
  for(const frame of [30,0]){
    bytes.write("arm",i);i+=15;u(frame);
    f(frame);f(1);f(2);f(0);f(0);f(0);f(1);i+=64;
  }
  u(1);bytes.write("blink",i);i+=15;u(60);f(.4);
  u(2);
  for(const frame of [4,5]){
    u(frame);f(-10);f(frame);f(2);f(1);f(0);f(0);f(0);i+=24;u(30);bytes[i++]=frame===5?1:0;
  }
  u(0);u(0);u(1);u(10);i++;u(1);bytes.write("IK",i);i+=20;bytes[i++]=0;
  assert.equal(bytes.byteLength,i);
  return bytes.buffer;
}
test("VMD tracks sort by frame, mirror Z, honor camera cuts and IK switches",()=>{
  const m=parseVmd(fixture());
  assert.equal(m.duration,2);
  assert.deepEqual(bone(m.bones.get("arm"),15).p.toArray(),[15,1,-2]);
  assert.equal(ikOn(m.ik.get("IK"),9),true);
  assert.equal(ikOn(m.ik.get("IK"),10),false);
  assert.deepEqual(shotAt(m.camera,4.9,1).p.toArray(),[4,2,9]);
  assert.ok(shotAt(m.camera,5,1).ortho>0);
  assert.equal(shotAt(m.camera,5,1).p.x,5);
  const curve=new Uint8Array(64);curve[0]=110;curve[8]=127;curve[12]=20;
  assert.ok(ease(curve,0,.5)<.2);
});
test("VMD input rejects damaged sections and non-finite bone data",()=>{
  const data=fixture();
  for(const n of [0,20,55,128,data.byteLength-1])assert.throws(()=>parseVmd(data.slice(0,n)));
  new DataView(data).setFloat32(73,NaN,true);
  assert.throws(()=>parseVmd(data),/无效数值/);
  new DataView(data).setUint32(50,0xffffffff,true);
  assert.throws(()=>parseVmd(data),/关键帧/);
});
test("folder probes check the same frames without keeping animation objects",()=>{
  const data=fixture(),probe=parseVmd(data,true),clip=parseVmd(data);
  for(const field of ["cameraCount","duration","cameraDuration"])assert.equal(probe[field],clip[field]);
  assert.equal(probe.camera,undefined);
  assert.deepEqual(probe.bones.get("arm"),[]);
  assert.deepEqual(probe.expressions.get("blink"),[]);
  assert.throws(()=>parseVmd(data.slice(0,-1),true),/不完整/);
  new DataView(data).setFloat32(73,NaN,true);
  assert.throws(()=>parseVmd(data,true),/无效数值/);
});
test("a multi-song selection prefers tracks in one folder and fully decodes only the chosen set",async()=>{
  const dance=Buffer.from(fixture());
  for(const offset of [54,165])dance.write("8fe394bc9067",offset,"hex");
  const clip=dance.buffer.slice(0,303);
  const record=(path,data)=>({path,file:{name:path.split("/").at(-1),size:data?.byteLength||1,arrayBuffer:async()=>data}});
  const {chosen,groups}=await scanMmd([record("other/motion.vmd",clip),record("other/cam.vmd",fixture()),
    record("set/1.vmd",clip),record("set/镜头.vmd",fixture()),record("set/song.wav")]);
  assert.equal(chosen.motion.path,"set/1.vmd");
  assert.equal(chosen.motion.data.bones.get("上半身").length,2);
  assert.equal(chosen.shots.path,"set/镜头.vmd");
  assert.equal(chosen.shots.data.camera.length,2);
  assert.equal(chosen.music.path,"set/song.wav");
  assert.equal(groups.motion.length,2);
  assert.equal(groups.motion[1].data,undefined);
});
test("directory drops traverse all batches and match by VMD tracks, not filename",async()=>{
  const dance=Buffer.from(fixture());
  for(const offset of [54,165])dance.write("8fe394bc9067",offset,"hex"); // 上半身
  const face=Buffer.from(fixture());
  face.write("82dc82ce82bd82ab",280,"hex"); // まばたき
  const file=(name,bytes)=>({name,isFile:true,file:ok=>ok({name,size:bytes?.byteLength||20,arrayBuffer:async()=>bytes})});
  const folder=(name,...batches)=>({name,isDirectory:true,createReader:()=>({readEntries:ok=>ok(batches.shift()||[])})});
  const files=await droppedFiles([folder("song",
    [file("readme.txt"),file("song.mp3"),file("dance.VMD",dance.buffer.slice(0,303))],
    [folder("Cam",[file("001.vmd",fixture())]),file("song.WAV"),file("02.vmd",face.buffer.slice(0,303))],
    [file("broken.vmd",new ArrayBuffer(12)),file("扇子.vmd",dance.buffer.slice(0,276+4))])],()=>true);
  assert.equal(files.length,7);
  const {chosen,groups,skipped}=await scanMmd(files);
  assert.equal(chosen.motion.file.name,"dance.VMD");
  assert.equal(chosen.shots.path,"song/Cam/001.vmd");
  assert.equal(chosen.face.file.name,"02.vmd");
  assert.equal(chosen.music.file.name,"song.WAV");
  assert.equal(groups.music.length,2);
  assert.equal(skipped,2);
});
test("cancelled imports discard old results and an empty folder gives a clear error",async()=>{
  assert.equal(await scanMmd([{file:{name:"later.vmd"}}],{current:()=>false}),null);
  await assert.rejects(scanMmd([{file:{name:"readme.txt"}}]),/没有找到/);
});
test("MMD channels drive both facial channels and preserve held weights",()=>{
  const tracks=new Map([["まばたき",[{f:0,value:0},{f:30,value:1}]],["う",[{f:0,value:1}]]]);
  const face=mmdExpression(tracks,.5);
  assert.equal(face.blink,.5);assert.equal(face.mouth,"san");assert.ok(face.lips>.7);
});
test("two-link IK keeps the ankle planted across a crouch and backwards seek",()=>{
  const names=new Map();
  function joint(name,parent,x,y,z){
    const node=new Bone();
    parent.add(node);node.position.set(x,y,z);names.set("cf_j_"+name,node);return node;
  }
  const hips=joint("hips",new Bone(),0,1,0);
  joint("head",hips,0,.6,0);
  const thigh=joint("thigh00_L",hips,.1,0,0),knee=joint("leg01_L",thigh,0,-.45,0);
  const ankle=joint("leg03_L",knee,0,-.45,0);
  const key=(f,y)=>({f,p:new Vector3(0,y,0),q:new Quaternion(),curve:new Uint8Array(64)});
  const bones=new Map([["センター",[key(0,0),key(30,-2)]],["左足IK",[key(0,0)]]]);
  const dance=createMmdDance({names},{bones,ik:new Map()});
  const at=b=>b.getWorldPosition(new Vector3());
  for(const t of [1,.1,.8,0,1]){
    dance.sample(t);
    assert.ok(at(ankle).distanceTo(new Vector3(.1,.1,0))<1e-5);
    if(t)assert.ok(at(knee).z>0);
  }
});
