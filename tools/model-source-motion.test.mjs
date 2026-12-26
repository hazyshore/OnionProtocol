import {test} from "node:test";
import assert from "node:assert/strict";
import {libraryMotion} from "../frontend/model-motion.js";
import {applyStudioPose} from "../frontend/model-renderer.js";
import {Bone,Vector3} from "../frontend/vendor/model/three.js";

test("Studio FK freezes a base frame and uses mirrored Unity rotations",()=>{
  const head=new Bone(),rig={nodes:[head],names:new Map([["head",head]])};
  const data={bindingTable:[[7,0]],body:{nodes:[{position:[0,0,0]}],restNodes:[{position:[0,0,0]}]}};
  const base={bindings:[[7,1]],stream:[],constant:[],speed:1,start:0,duration:1,
    dense:{frames:2,count:3,begin:0,rate:1,values:[0,0,0,2,0,0]}};
  const pose=libraryMotion({source:{static:true,time:.5,base,rotations:[{name:"head",rot:[0,90,0]}]}});
  assert.equal(applyStudioPose(pose,data,rig),1);
  assert.equal(head.position.x,-1);
  assert.ok(new Vector3(0,0,1).applyQuaternion(head.quaternion).distanceTo(new Vector3(-1,0,0))<1e-7);
});
test("invalid FK and malformed motion data are rejected before application",()=>{
  assert.throws(()=>libraryMotion({source:{static:true,time:0,rotations:[{name:"head",rot:[0,Infinity,0]}]}}));
  assert.throws(()=>libraryMotion({source:{static:true,time:0,rotations:[],base:{}}}));
});
