import {test} from "node:test";
import assert from "node:assert/strict";
import {Bone,Matrix4,Mesh,BufferGeometry,BufferAttribute} from "../frontend/vendor/model/three.js";
import {preparePreview,defaults,recordSummary,pluginRows} from "../frontend/model-plugins.js";
import {applyParents,applyShape,applyDistributions,createPoseEffects,breathCycle,distribution} from "../frontend/model-compat.js";

const transform=x=>new Matrix4().makeTranslation(x,0,0).toArray();
const viewer={materialReport:{},objStats:{},compatStats:{extra:2,dynamics:1,parents:1}};
const data={extra:2,parents:{22:"target"},parentCount:1,dynamics:[{slot:22,path:"A/root",weight:.75}],
  shape:{size:2},ik:{BreathingEnabled:false,BreathingBPM:15,ShoulderRotatorEnabled:false}};
const info={compatibility:data};
test("PregnancyPlus sliders without an enable flag require manual preview and reset cleanly",()=>{
  for(const shape of [{size:25},{size:25,enabled:false},{size:25,enabled:true}]){
    const card={compatibility:{shape}};
    for(const value of [null,true,false,null]){
      const state={...defaults,shape:value};
      const active=value??(shape.enabled===true);
      assert.equal(preparePreview(card,state).compatibility.shape,active?shape:null);
      const row=pluginRows(card,viewer,state).find(r=>r.key==="shape");
      assert.equal(row.active,active);
      if(value===null&&!active)assert.match(row.label,/默认关闭/);
    }
  }
  assert.equal(preparePreview(info,defaults).compatibility.shape,null);
});
test("saved options, manual overrides and restore stay isolated",()=>{
  assert.equal(preparePreview(info,defaults).compatibility.ik,null);
  const next=preparePreview(info,{...defaults,breathing:true,dynamics:false,extra:false,shape:false,parents:false}).compatibility;
  assert.equal(next.ik.BreathingEnabled,true);
  assert.equal(next.dynamics,null);
  assert.equal(next.parents,null);
  assert.equal(next.shape,null);
  assert.equal(next.hideExtra,true);
  assert.equal(data.ik.BreathingEnabled,false);
  assert.equal(pluginRows(info,viewer,defaults).find(x=>x.key==="breathing").active,false);
  assert.match(recordSummary({id:"moreAccessories"},info,viewer,defaults),/2 \/ 2/);
  assert.match(recordSummary({id:"org.njaecha.plugins.dbde"},info,viewer,defaults),/1 \/ 1/);
  assert.match(recordSummary({id:"AAAAAAAAAAAA_Data"},info,viewer,defaults),/1 \/ 1/);
  assert.match(recordSummary({id:"orange.spork.advikplugin"},info,viewer,defaults),/关闭/);
});
test("rig parent links preserve local offset, skip unknown bones and unrelated slots",()=>{
  const from=new Bone(),to=new Bone();
  from.matrixWorld.fromArray(transform(3));to.matrixWorld.fromArray(transform(7));
  const rig={names:new Map([["original",from],["target",to]]),inverse:new Map([[from,from.matrixWorld.clone().invert()]])};
  const items=[22,23,24].map(partIndex=>({previewPart:{role:"accessory",partIndex},runtimeAttachment:{joint:"original"},matrix:transform(5)}));
  assert.equal(applyParents(items,{22:"target",23:"missing"},rig),1);
  assert.deepEqual(items.map(x=>x.matrix[12]),[9,5,5]);
  assert.equal(items[0].runtimeAttachment.joint,"target");
});
test("DBDE uses scoped paths and interpolates serialized Hermite curves once per chain",()=>{
  const curve=[[0,0,0,1],[1,1,1,0]];
  assert.equal(distribution(curve,.25),.25);
  const profile={identity:["a",0],bones:[0,1,2].map(i=>({driver:i?"child":"root",matrix:transform(i),parent:i-1}))};
  const items=[22,22,23].map(partIndex=>({previewPart:{role:"accessory",partIndex},liveSkin:{dynamics:[profile]}}));
  assert.equal(applyDistributions(items,null),0);
  assert.equal(applyDistributions(items,[{...data.dynamics[0],values:{0:.8},curves:{0:curve}}]),1);
  const edited=items[0].liveSkin.dynamics[0];
  assert.equal(edited,items[1].liveSkin.dynamics[0]);
  assert.equal(edited.previewWeight,.75);
  assert.equal(edited.bones[1].parameters[0],.4);
  assert.equal(profile,items[2].liveSkin.dynamics[0]);
});
test("AdvIK applies a periodic pose without cumulative drift",()=>{
  const names=new Map(["cf_s_spine01","cf_s_spine03","cf_j_arm00_L","cf_j_shoulder_L","cf_j_neck"].map(k=>[k,new Bone()]));
  const pose=createPoseEffects({names},{BreathingEnabled:true,BreathingBPM:15,ShoulderRotatorEnabled:true});
  assert.equal(breathCycle(4,{BreathingBPM:15}),0);
  const upper=names.get("cf_s_spine03");
  for(let i=0;i<60;i++){
    pose.apply(2.3);
    assert.ok(Math.abs(upper.scale.y-1.02)<1e-6);
    assert.notEqual(names.get("cf_j_shoulder_L").quaternion.z,0);
    pose.restore();
    assert.equal(upper.scale.y,1);
    assert.equal(names.get("cf_j_shoulder_L").quaternion.z,0);
  }
});
test("parametric silhouette adjustments are bounded and leave the source buffer untouched",()=>{
  const names=new Map([["cf_j_hips",new Bone()],["cf_j_spine03",new Bone()]]);
  names.get("cf_j_spine03").matrixWorld.makeTranslation(0,.2,0);
  const base=new Float32Array([0,.02,.09,1,1,0,0,0,-.5]);
  const mesh=new Mesh(new BufferGeometry());mesh.isSkinnedMesh=true;
  mesh.geometry.setAttribute("position",new BufferAttribute(base,3));
  const item={matrix:transform(0),previewPart:{role:"clothes"}};
  assert.equal(applyShape(mesh,item,{names},null),false);
  assert.equal(applyShape(mesh,item,{names},{size:12}),true);
  const p=mesh.geometry.attributes.position;
  assert.ok(p.getZ(0)>base[2]&&p.getZ(0)<.2);
  assert.equal(p.getZ(1),base[5]);
  assert.equal(p.getZ(2),base[8]);
  mesh.geometry.dispose();
});
