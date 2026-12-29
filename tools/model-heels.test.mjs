import test from "node:test";
import assert from "node:assert/strict";
import {shoeKey,shoeValues,initialShoePose} from "../frontend/model-heels.js";
import {fitShoePose,highHeel} from "../frontend/model-shoe-fit.js";
import {Bone,Object3D} from "../frontend/vendor/model/three.js";

test("shoe adjustments are scoped by edition, shoe type and mod catalog entry",()=>{
  const part={role:"clothes",partIndex:8,guid:"studio",slot:400,asset:"shoes"};
  const key=shoeKey("kk",part);
  assert.ok(key);
  assert.equal(shoeKey("kk",{...part,renderer:"extra"}),key);
  assert.notEqual(shoeKey("kks",part),key);
  for(const patch of [{partIndex:7},{guid:"other"},{asset:"shoe2"},{slot:401}])
    assert.notEqual(shoeKey("kk",{...part,...patch}),key);
  for(const patch of [{role:"accessory"},{asset:""},{partIndex:6}])
    assert.equal(shoeKey("kk",{...part,...patch}),null);
});

test("shoe values retain profile precision, reject invalid input and discard unrelated fields",()=>{
  const values={leg:25,ankle:17,toes:-20.129099999999994,height:.06099999};
  assert.deepEqual(shoeValues({...values,slot:8,source:"local"}),values);
  for(const patch of [{leg:Infinity},{ankle:90.1},{toes:-91},{height:NaN},{height:-.11},{height:.51},{ankle:"0"}])
    assert.equal(shoeValues({...values,...patch}),null);
  assert.equal(shoeValues(null),null);
});

test("remembered values including flat feet take precedence over profiles and detection",()=>{
  const flat={leg:0,ankle:0,toes:0,height:0},profile={...flat,leg:17};
  assert.deepEqual(initialShoePose(profile,flat,highHeel).values,flat);
  const saved=initialShoePose(null,flat,highHeel);
  assert.deepEqual(saved.values,flat);
  assert.deepEqual(saved.target,highHeel);
  assert.equal(saved.mode,"manual");
  assert.deepEqual(initialShoePose(profile,null,highHeel).values,profile);
  assert.deepEqual(initialShoePose(flat,null,highHeel).values,flat);
  assert.deepEqual(initialShoePose(null,null,null).values,flat);
  const fit={leg:18,ankle:6,toes:-19,height:.033};
  const detected=initialShoePose(null,{ankle:NaN},fit);
  assert.equal(detected.mode,"auto");
  assert.deepEqual(detected.values,fit);
  detected.values.ankle=12;
  assert.deepEqual(detected.target,fit);
});

function pair(before,role="clothes"){
  const root=new Object3D(),names=new Map(),feet=[];
  for(const x of [.08,-.08]){
    const side=x>0?"L":"R";
    const leg=new Bone(),foot=new Bone(),toes=new Bone();
    root.add(leg);leg.add(foot);foot.add(toes);
    leg.position.set(x,.08,0);toes.position.z=.1;
    for(const [name,bone] of Object.entries({leg03:leg,foot,toes}))names.set("cf_j_"+name+"_"+side,bone);
    feet.push(leg);
  }
  root.updateMatrixWorld(true);
  const shoes=feet.map((leg,j)=>({
    isSkinnedMesh:true,visible:true,userData:{previewPart:{role,partIndex:8}},
    geometry:{attributes:{position:{count:36}}},
    getVertexPosition(i,out){
      const foot=leg.children[0],toes=foot.children[0];
      // A rigid heel and a toe box which bends independently at z=.1.
      const z=(i<12?0:i<24?.09:.13)+(i%12)*.001;
      return out.set(0,(i<12?0:before[j])-.08,z-(i>=24?.1:0))
        .applyMatrix4(i>=24?toes.matrixWorld:foot.matrixWorld);
    }
  }));
  return {shoes,rig:{names},feet};
}

test("both soles must improve, and the neutral skeleton is restored after measurement",()=>{
  const {shoes,rig,feet}=pair([.04,.04]);
  const matrices=feet.map(b=>b.matrixWorld.clone());
  const fit=fitShoePose(shoes,rig);
  assert.ok(fit.leg>0&&fit.ankle>0&&fit.toes<0&&fit.height>0);
  assert.deepEqual(fitShoePose(shoes,rig),fit);
  feet.forEach((b,i)=>assert.ok(b.matrixWorld.equals(matrices[i])));
  assert.equal(fitShoePose(shoes.slice(0,1),rig),null);
  shoes[1].visible=false;
  assert.equal(fitShoePose(shoes,rig),null);
});
test("flat, asymmetric, poorly fitting and accessory shoes keep the original pose",()=>{
  for(const sample of [pair([0,0]),pair([.04,.01]),pair([.04,0]),pair([.09,.09]),pair([.04,.04],"accessory")])
    assert.equal(fitShoePose(sample.shoes,sample.rig),null);
});

test("fit adapts to the incline and never accumulates pitch between trials",()=>{
  const fit=rise=>{
    const {shoes,rig}=pair([rise,rise]);
    return fitShoePose(shoes,rig);
  };
  const low=fit(.02),high=fit(.055);
  assert.ok(high.leg>low.leg&&high.ankle>low.ankle&&high.toes<low.toes);
  assert.notEqual(low.height,high.height);
  assert.deepEqual(fit(.02),low);
});

// The unposed heel shaft sweeps forward under the arch. Its bottom is
// around 2/3 of the ankle-to-toe span, past the old forefoot threshold.
function angledPair(){
  const pairData=pair([0,0]);
  const profile=[[.36,-.61],[.43,-.68],[.48,-.73],[.52,-.77],[.56,-.81],
    [.60,-.85],[.65,-.89],[.68,-.88],[.72,-.30],[.77,-.32],[.86,-.37],
    [.95,-.43],[1,-.43],[1.08,-.4],[1.25,-.41],[1.4,-.37]];
  pairData.shoes.forEach((shoe,side)=>{
    const foot=pairData.feet[side].children[0],toes=foot.children[0];
    shoe.geometry.attributes.position.count=profile.length*5;
    shoe.getVertexPosition=(i,out)=>{
      const [z,y]=profile[Math.floor(i/5)],toe=z>1;
      return out.set((i%5-2)*.001,y*.1,(z-Number(toe))*.1).applyMatrix4((toe?toes:foot).matrixWorld);
    };
  });
  return pairData;
}

test("forward-leaning stilettos separate the heel tip from the forefoot before pitching",()=>{
  const {shoes,rig,feet}=angledPair();
  const fit=fitShoePose(shoes,rig);
  assert.ok(fit&&fit.leg+fit.ankle>35&&fit.height>.06);
  for(const [i,leg] of feet.entries()){
    const foot=leg.children[0],toes=foot.children[0];
    const y=j=>shoes[i].getVertexPosition(j*5,foot.position.clone()).y;
    assert.ok(y(11)-y(6)>.04);
    for(const [node,angle] of [[leg,fit.leg],[foot,fit.ankle],[toes,fit.toes]])node.rotateX(angle*Math.PI/180);
    leg.updateMatrixWorld(true);
    const rear=Math.min(y(6),y(7)),front=Math.min(y(11),y(12),y(13),y(14),y(15));
    assert.ok(Math.abs(front-rear)<.002);
  }
});

test("a single angled heel does not cause automatic fitting of the other shoe",()=>{
  const {shoes,rig}=angledPair();
  shoes[1].geometry.attributes.position.count=35;
  assert.equal(fitShoePose(shoes,rig),null);
});
