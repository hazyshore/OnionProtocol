import {test} from "node:test";
import assert from "node:assert/strict";
import {skinState,skinStyles} from "../frontend/model-skin.js";

test("preview skin is opt-in, temporary and bypassed while comparing",()=>{
  const skin=skinState();
  assert.equal(skin.style,"original");
  assert.equal(skin.frame(true),null);
  skin.enable(true);
  const natural=skin.frame();
  assert.equal(skin.style,"natural");
  skin.toggle();
  assert.equal(skin.frame(),null);
  skin.toggle();
  assert.deepEqual(skin.frame(),natural);
  skin.enable(false);
  assert.equal(skin.frame(),null);
  skin.preset("glossy");
  skin.reset();
  assert.equal(skin.frame(),null);
  assert.equal(skinState().frame(),null);
});

test("body and face changes stay independent and only textures use the last word",()=>{
  const skin=skinState();
  for(const key of Object.keys(skinStyles)){
    skin.preset(key);
    const a=skin.frame(false),b=skin.frame(true);
    assert.equal(a.length,13);
    assert.equal(a.at(-1),0);assert.equal(b.at(-1),1);
    assert.deepEqual(a.slice(0,12),b.slice(0,12));
    assert.ok(a.every(n=>n>=0&&n<=1));
    assert.ok(a[2]>a[8]);
  }
  const before=skin.frame();
  skin.change(1,2,67);
  skin.change(0,0,188);
  skin.change(1,4,NaN);
  assert.equal(skin.frame()[8],.67);
  assert.equal(skin.frame()[0],1);
  assert.equal(skin.frame()[2],before[2]);
  assert.equal(skin.frame()[10],before[10]);
  assert.equal(skin.style,"custom");
  skin.preset("glossy");
  assert.deepEqual(skin.frame(),before);
  skin.preset("original");
  assert.equal(skin.frame(),null);
});

test("skin scale is independent per region and omitted for defaults, compare and bypass",()=>{
  const skin=skinState();
  skin.enable(true);
  const parameters=skin.frame(true);
  assert.equal(skin.scaleFrame(),null);
  skin.resize(0,165);
  assert.equal(skin.style,"custom");
  assert.deepEqual(skin.scaleFrame(),[1.65,1]);
  skin.resize(1,250);
  skin.resize(1,NaN);
  assert.equal(skin.scale(1),250);
  assert.deepEqual(skin.frame(true),parameters);
  skin.toggle();
  assert.equal(skin.scaleFrame(),null);
  skin.toggle();
  assert.deepEqual(skin.scaleFrame(),[1.65,2.5]);
  skin.enable(false);
  assert.equal(skin.scaleFrame(),null);
  skin.preset("matte");
  assert.equal(skin.scaleFrame(),null);
  skin.resize(0,-1);
  skin.resize(1,300);
  assert.deepEqual(skin.scaleFrame(),[.5,2.5]);
  skin.reset();
  assert.equal(skin.scale(0),100);
});
