import test from "node:test";
import assert from "node:assert/strict";
import {Matrix4,Vector3,Quaternion} from "../frontend/vendor/model/three.js";
import {createEyeTracking} from "../frontend/model-eye-tracking.js";
import {browOpenness,faceShapes,facialTimeline,makerLidOpenness} from "../frontend/model-expression.js";
import {unityMaterial} from "../frontend/model-unity-material.js";

const state={lookType:1,hAngleLimit:110,vAngleLimit:80,forntTagDis:50,
  bendingMultiplier:.4,maxAngleDifference:10,leapSpeed:10,upBendingAngle:-30,
  downBendingAngle:10,minBendingAngle:-36,maxBendingAngle:23};
test("brow range is independent of lid correction and uses its selected blendshape pair",()=>{
  const control={min:.1,max:.9,fixedRate:-1,sync:true};
  near(browOpenness(control,.5),.5);
  near(browOpenness({...control,sync:false},0),.9);
  const data=new ArrayBuffer(32);
  new Float32Array(data).set([0,0,2,0,0,0,6,0]);
  const pair=["mayuge.mayu01_def_cl","mayuge.mayu01_def_op"];
  const item={name:"cf_O_face",geometry:{studioFaceBytes:[0,32]},browPatterns:[pair],
    studioFace:pair.map((name,i)=>({name,baseline:0,count:1,delta:{indices:16*i,position:16*i+4}}))};
  const position={array:new Float32Array([0,0,0]),count:1};
  const controller=faceShapes(null,[item]);
  controller.add(item,{geometry:{getAttribute:()=>position}},data);
  controller.update("def","def",.8,0,null,.5);
  near(position.array[1],4);
  controller.update("def","def",.8,0,null,1);
  near(position.array[1],6);
  controller.update("def","def",0,0,null,1);
  near(position.array[1],6);
  assert.deepEqual(controller.list("eye").map(x=>x.key),["def"]);
});

function rig(){
  const joint=(name,parent,x=0,y=0,z=0)=>({name,parent,position:[x,y,z],rotation:[0,0,0,1],scale:[1,1,1]});
  const rest=[joint("root",-1),joint("centre",0,0,.1,.06),
    joint("left",1,-.05),joint("EyeTargetL",2),joint("right",1,.05),joint("EyeTargetR",4)];
  return {referenceNodes:rest,headNodes:structuredClone(rest),eyes:[3,5],root:0,center:1,
    separation:.05,correct:true,look:[0,0,1],up:[0,1,0]};
}
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-6,a+" vs "+b);

test("late eye shader replacement drops only the two unsupported glint maps",()=>{
  const mat={defines:{OP_EYE:1,OP_IRIS:1},userData:{gazeSide:2},
    unityParameters:{opGlintA:{value:7},opGlintB:{value:9}}};
  function surface(shader){
    return unityMaterial(mat,{name:"cf_m_hitomi_00",shader},2,id=>id??-1);
  }
  for(const shader of ["Shader Forge/main_item_emission","Shader Forge/main_alpha"]){
    const s=surface(shader);
    assert.deepEqual([s.glintA,s.glintB,s.gazeSide,s.iris],[-1,-1,2,true]);
  }
  for(const shader of ["Shader Forge/toon_eye_lod0","xukmi/EyePlus"]){
    const s=surface(shader);
    assert.deepEqual([s.glintA,s.glintB],[7,9]);
  }
});

test("the reference axes are captured before independent shaped parent rotations",()=>{
  const data=rig(),world=new Matrix4(),target=new Vector3(0,.1,1.06);
  const q=new Quaternion().setFromAxisAngle(new Vector3(0,1,0),.2).toArray();
  data.headNodes[2].rotation=q;
  const [l,r]=createEyeTracking(data,state)(world,target);
  near(l[0],-.2*180/Math.PI);near(r[0],0);
  data.referenceNodes[2].rotation=q;
  near(createEyeTracking(data,state)(world,target)[0][0],0);
  data.headNodes[2].position[1]=.01;
  near(createEyeTracking(data,state)(world,target)[0][1],-Math.atan(.01)*180/Math.PI);
});

test("two virtual camera targets share the shaped centre's scale, with half-unit near clamp",()=>{
  const data=rig(),world=new Matrix4();
  data.headNodes[1].scale=[1.5,1,2];
  const solve=createEyeTracking(data,state);
  const [left,right]=solve(world,new Vector3(0,.08,.1));
  near(left[0],0);near(right[0],0);near(left[1],-Math.atan(.02)*180/Math.PI);
  const side=solve(world,new Vector3(-1,.1,2));
  assert.ok(side[0][0]>20&&side[1][0]>20);
});

test("a camera behind the head uses the pitched forward target, never an inverted gaze",()=>{
  const data=rig();
  const solve=createEyeTracking(data,state);
  const world=new Matrix4(),front=createEyeTracking(data,{...state,lookType:3});
  const back=solve(world,new Vector3(0,0,-2));
  assert.ok(back[0][1]<-5&&back[0][1]>-6);
  assert.deepEqual(back,front(world,new Vector3(1,0,0)));
  assert.equal(createEyeTracking({...data,referenceNodes:null},state),null);
  data.headNodes[1].parent=1;
  assert.equal(createEyeTracking(data,state),null);
});

test("eyelids and iris consume the same late gaze once per simulation step",()=>{
  const timeline=facialTimeline(),s={...state,minBendingAngle:-30,maxBendingAngle:30};
  function sample(t,h,running=true){
    timeline.sample(t,running,false,"def","def");
    return timeline.gazeForFace(s,h,0,false)[0];
  }
  near(sample(0,0),0);
  near(sample(.05,90),0);
  near(sample(.05,90),0);
  near(sample(.10,90),.5);
  near(sample(.10,-90,false),-1);
  near(sample(.12,90),-1);
  near(sample(0,90),1);
});

test("manual aperture sets the rate and cap, blinking changes the rate independently",()=>{
  const c={min:0,max:.92,eyeLook:[0,.33,.17],fixedRate:-1};
  assert.equal(makerLidOpenness(c,.5,false,1,[0,0]),.25);
  assert.equal(makerLidOpenness(c,.5,true,1,[0,0]),.5);
  assert.equal(makerLidOpenness(c,1,false,1,[0,0]),.92);
  assert.equal(makerLidOpenness(c,1,true,0,[0,0]),0);
  assert.equal(makerLidOpenness(c,1,false,1,[0,-.25]),.76);
  assert.equal(makerLidOpenness({...c,fixedRate:.456},1,true,0,[0,0]),.45);
});
