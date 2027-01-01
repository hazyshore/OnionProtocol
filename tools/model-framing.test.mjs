import test from "node:test";
import assert from "node:assert/strict";
import {createFraming,previewPacer} from "../frontend/model-framing.js";

const full={yaw:0,pitch:0,lift:0,focus:0,fov:23,shift:0,distance:4};
const drawer={...full,shift:210,distance:4.6};
function frames(camera,start,end){
  for(let t=start+16;t<end;t+=16)camera.sample(t);
  return camera.sample(end);
}

test("drawer pan and fit travel together, reverse from the current frame and finish exactly",()=>{
  const camera=createFraming();
  camera.set(full,0);
  camera.set(drawer,10,300);
  const half=frames(camera,10,160);
  assert.ok(half.shift>0&&half.shift<210&&half.distance>4&&half.distance<4.6);
  const reverse=camera.set(full,160,300);
  assert.ok(Math.abs(half.distance-reverse.distance)<1e-10);
  assert.equal(reverse.shift,half.shift);
  assert.ok(frames(camera,160,290).shift<half.shift);
  assert.deepEqual(frames(camera,290,460),full);
  assert.equal(camera.moving,false);
});

test("duplicate layout events do not restart easing and dragging stays live",()=>{
  const camera=createFraming();
  camera.set(full,0);
  camera.set(drawer,10,300);
  frames(camera,10,150);
  camera.set({...drawer},150,300);
  const drag=camera.set({...drawer,yaw:.45},160,null);
  assert.equal(drag.yaw,.45);
  assert.ok(drag.shift>0&&drag.shift<210);
  assert.equal(frames(camera,160,310).shift,210);
  assert.equal(camera.moving,false);
});

test("a burst of drag events renders the last pose once without changing the fit",()=>{
  const camera=createFraming();
  camera.set(drawer,0);
  for(let i=0;i<100;i++)camera.drag({yaw:i,pitch:i/100,lift:i/200});
  assert.equal(camera.moving,true);
  const final={...drawer,yaw:99,pitch:.99,lift:.495};
  assert.deepEqual(camera.sample(16),final);
  assert.equal(camera.moving,false);
  assert.deepEqual(camera.sample(32),final);
  camera.drag({yaw:1,pitch:.5,lift:0});
  assert.deepEqual(camera.set(full,33,0),full);
  assert.equal(camera.moving,false);
  assert.deepEqual(camera.sample(48),full);
});

test("dragging during drawer animation preserves the transition and final angle",()=>{
  const camera=createFraming();
  camera.set(full,0);
  camera.set(drawer,0,300);
  frames(camera,0,122);
  const drag={yaw:.45,pitch:-.37,lift:.15};
  camera.drag(drag);
  const middle=camera.sample(134);
  assert.equal(middle.yaw,drag.yaw);
  assert.equal(middle.pitch,drag.pitch);
  assert.ok(middle.shift>0&&middle.shift<drawer.shift);
  assert.deepEqual(frames(camera,134,310),{...drawer,...drag});
  assert.equal(camera.moving,false);
});

test("presets take the short orbit, interpolate lens and allow an immediate reduced-motion reset",()=>{
  const camera=createFraming();
  camera.set({...full,yaw:Math.PI*2-.2},0);
  camera.set({...drawer,fov:13,focus:1,distance:1.2},10,340);
  const close=frames(camera,10,180);
  assert.ok(Math.abs(close.yaw)<.2&&close.focus>0&&close.focus<1&&close.fov<23&&close.fov>13);
  assert.deepEqual(camera.set(full,200,0),full);
  assert.equal(camera.moving,false);
});
test("a slow first layout cannot consume the entire transition in one frame",()=>{
  const camera=createFraming();
  camera.set(full,0);
  camera.set(drawer,10,300);
  assert.ok(camera.sample(230).shift<drawer.shift*.1);
  assert.deepEqual(camera.sample(1000),drawer);
});

test("preview cap preserves fractional intervals and never catches up a background stall",()=>{
  for(const hz of [60,90,120,144,165,240]){
    for(const cap of [0,30,60,90,120,144]){
      const pacer=previewPacer();
      let count=0;
      for(let i=0;i<hz*10;i++)if(pacer.due(i*1000/hz,cap))count++;
      assert.ok(Math.abs(count-Math.min(hz,cap||hz)*10)<=1,JSON.stringify({hz,cap,count}));
    }
  }
  const pacer=previewPacer();
  assert.ok(pacer.due(0,30));
  assert.equal(pacer.due(8,30),false);
  assert.ok(pacer.due(8,60));
  assert.ok(pacer.due(2000,60));
  assert.equal(pacer.due(2001,60),false);
  pacer.reset();
  assert.ok(pacer.due(2001,60));
});
