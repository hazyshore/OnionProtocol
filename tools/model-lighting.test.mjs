import {test} from "node:test";
import assert from "node:assert/strict";
import {gameStyle,styleList,advancedLightFrame} from "../frontend/model-lighting.js";

test("advanced lighting bypasses the shader when disabled, comparing or all strengths zero",()=>{
  const settings={enabled:true,ao:52,reach:48,shadow:42,size:35,lift:22,rim:42,width:3.2,high:false};
  for(const patch of [{enabled:false},{compare:true},{ao:0,shadow:0,rim:0}]){
    assert.equal(advancedLightFrame({...settings,...patch}),null);
  }
  const frame=advancedLightFrame(settings);
  assert.deepEqual(frame.map(x=>+x.toFixed(4)),[.52,.4,.42,.35,.4,.42,.36,0]);
  assert.deepEqual(advancedLightFrame({...settings,reach:111,lift:55,width:8,high:true}),
    [.52,1,.42,.35,1,.42,1,1]);
  assert.deepEqual(advancedLightFrame({...settings,ao:0,shadow:0,lift:0,reach:6,width:.5}),
    [0,0,0,.35,0,.42,0,0]);
});

test("preview reads game line units without rounding 0.307 or losing explicit zero",()=>{
  const globals={values:{_ambientshadowG:[0,0,0,.78],_LineColorG:[.5,.5,.5,.04],_linewidthG:.307},
    textures:{_RampG:"b"},ramps:[{id:1,texture:"a"},{guid:"MyMod",id:1,texture:"b"}]};
  assert.deepEqual(gameStyle({},globals),{key:"mymod/1",shadow:78,density:96,width:30.7});
  assert.deepEqual(gameStyle({lineDepth:0,shadowDepth:0,lineWidth:0,rampId:0}),{key:"game/0",shadow:0,density:0,width:0});
});
test("unavailable mod presets do not accidentally select an unrelated ramp with the same slot",()=>{
  const ramps=[{id:2},{id:850,guid:"other"}];
  const user={name:"local",key:"other/850",density:86,width:35,shadow:31};
  const styles=styleList(ramps,[user,{...user,width:102},null]);
  assert.deepEqual(styles.map(s=>s.available),[true,false,true]);
  assert.deepEqual(styles.slice(0,2).map(s=>[s.shadow,s.density,s.width]),[[78,96,63],[78,96,63]]);
  assert.ok(styleList([...ramps,{id:850,guid:"uppervolta.MoreShadowTypes"}],[])[1].available);
});
