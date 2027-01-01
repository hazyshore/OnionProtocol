import {test} from "node:test";
import assert from "node:assert/strict";
import {particleClock,particlePixels} from "../frontend/model-particles.js";

const snow={density:.47,size:.55,foreground:.68,opacity:.95,speed:.38,wind:.17,tint:[1,1,1],glow:0,spin:0,flutter:.5,flicker:.34,angle:1,variance:1,blur:1};
test("snow uses continuous travel independent of the character clip",()=>{
  const clock=particleClock();
  assert.equal(clock.frame(null,3),null);
  assert.deepEqual(clock.frame(snow,3),[.47,.55,.68,.95,0,0,0,3,1,1,1,0,0,.5,.34,1,1,1]);
  clock.advance(snow,.05);
  const first=clock.frame(snow,3);
  assert.ok(first[4]>0&&first[5]>0);
  const changed={...snow,wind:-1,speed:0};
  assert.deepEqual(clock.frame(changed,3),first);
  clock.advance(changed,.05);
  const next=clock.frame(changed,3);
  assert.equal(next[4],first[4]);
  assert.ok(next[5]<first[5]);
  assert.equal(next[6],.1);
  assert.equal(clock.frame(changed,.1)[7],.45);
});
test("snow freeze, disable and invalid deltas leave every particle in place",()=>{
  const clock=particleClock();
  clock.advance(snow,1);
  const before=clock.frame(snow,1);
  assert.equal(before[6],.1);
  clock.advance({...snow,frozen:true},.1);
  clock.advance(null,.1);
  clock.advance(snow,NaN);
  clock.advance(snow,-1);
  assert.deepEqual(clock.frame(snow,1),before);
  assert.equal(clock.frame(snow,NaN),null);
});
test("texture particles integrate signed rise, wind and spin independently",()=>{
  const clock=particleClock(),rising={...snow,speed:-.5,wind:0,spin:-90};
  clock.advance(rising,.1);
  const values=clock.frame(rising,4);
  assert.equal(values.length,18);
  assert.ok(values[4]<0);
  assert.equal(values[5],0);
  assert.ok(Math.abs(values[12]+Math.PI/20)<1e-8);
  clock.advance({...rising,speed:0,spin:0},.08);
  const next=clock.frame(rising,4);
  assert.equal(next[4],values[4]);
  assert.equal(next[12],values[12]);
});
test("particle sprites dematte before premultiplication and discard invisible fringe colour",()=>{
  assert.deepEqual([...particlePixels([255,0,0,128,255,255,255,0])],[128,0,0,128,0,0,0,0]);
  assert.deepEqual([...particlePixels([0,128,0,255],"black")],[0,128,0,128]);
  assert.deepEqual([...particlePixels([127,127,255,255],"white")],[0,0,128,128]);
  assert.deepEqual([...particlePixels([128,128,128,255])],[55,55,55,255]);
  assert.throws(()=>particlePixels([0,0,0,255],"black"));
  assert.throws(()=>particlePixels([255,255,255,255],"white"));
});
