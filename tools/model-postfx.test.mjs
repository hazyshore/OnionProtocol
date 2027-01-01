import {test} from "node:test";
import assert from "node:assert/strict";
import {createPostFX,postSettings,previewLookup} from "../frontend/model-postfx.js";
import {softGlowFrame} from "../frontend/model-lighting.js";
import {HalfFloatType,UnsignedByteType} from "../frontend/vendor/model/three.js";

test("local game lookup preserves RGB slice order and rejects truncated data",async t=>{
  const previous=globalThis.fetch;
  t.after(()=>{globalThis.fetch=previous;});
  const bytes=new Uint8Array(1024*32*3);
  bytes.set([91,50,69],32*3);
  globalThis.fetch=async()=>new Response(bytes);
  const lut=await previewLookup("test");
  assert.equal(lut.flipY,false);
  assert.deepEqual([...lut.image.data.slice(128,132)],[91,50,69,255]);
  lut.dispose();
  globalThis.fetch=async()=>new Response(bytes.subarray(3));
  assert.equal(await previewLookup("test"),null);
});

test("post controls convert exposure stops and bound invalid values",()=>{
  assert.equal(postSettings({exposure:-1}).exposure,.5);
  assert.equal(postSettings({exposure:1}).exposure,2);
  assert.equal(postSettings({gain:1,bloom:false}).bloom,0);
  assert.equal(postSettings({radius:-1}).radius,.3);
  assert.equal(postSettings({saturation:0}).saturation,0);
  assert.equal(postSettings({haloStrength:0}).haloStrength,0);
  assert.equal(postSettings({haloStrength:8}).haloStrength,2);
  assert.equal(postSettings({grade:2,backdrop:-1}).grade,1);
  assert.equal(postSettings({backdrop:-1}).backdrop,0);
  assert.deepEqual(postSettings({contrast:NaN}),postSettings());
});

function fixture(hdr=true,fail=false,lookup=null) {
  const passes=[],steps=[], gl={FRAMEBUFFER_COMPLETE:1,checkFramebufferStatus:()=>fail?0:1};
  let target=null;
  const renderer={
    getContext:()=>gl,capabilities:{maxSamples:4},extensions:{has:()=>hdr},getPixelRatio:()=>1,
    domElement:{width:1001,height:801},
    setRenderTarget(rt){target=rt;},
    render(scene){
      passes.push(target);
      const u=scene.children?.[0]?.material.uniforms;
      if (u) steps.push({threshold:u.threshold.value,exposure:u.exposure.value,maker:u.maker.value,
        source:u.source.value,glow:u.glowFar.value,stride:u.strideUV.value.toArray(),
        balance:u.whiteBalance.value.toArray(),halo:u.haloStrength.value,grade:u.grade.value,backdrop:u.backdrop.value});
    }
  };
  const post=createPostFX(renderer,lookup);
  const draw=()=>{passes.length=steps.length=0;post.draw({}, {near:.06,far:30},3.2);};
  return {post,passes,steps,renderer,draw};
}

test("KK grades once before two reductions, a quarter-size cutoff and two separable blurs",()=>{
  let disposed=false;
  const {post,draw,passes,steps}=fixture(true,false,{dispose(){disposed=true;}});
  post.configure({maker:true,grade:1,gain:1.5,threshold:.88});
  draw();
  assert.deepEqual(passes.map(p=>p?.width),[1001,1001,501,251,251,251,251,251,251,undefined]);
  assert.equal(steps[0].source,passes[0].texture);
  assert.equal(steps[1].source,passes[1].texture);
  assert.equal(steps[1].threshold,-1);
  assert.equal(steps[2].threshold,-1);
  assert.equal(steps[3].threshold,.88);
  assert.deepEqual(steps[4].stride,[0,2/512]);
  assert.deepEqual(steps[6].stride,[0,3/512]);
  assert.equal(steps.at(-1).source,passes[1].texture);
  assert.equal(steps.at(-1).glow,passes[8].texture);
  post.configure({maker:true,grade:1,bloom:false});draw();
  assert.equal(passes.length,3);
  post.configure({maker:false});draw();
  assert.equal(steps.at(-1).maker,false);
  assert.equal(passes.length,8);
  post.dispose();assert.ok(disposed);
});
test("without a local lookup, requests for the KK effect retain the regular pipeline",()=>{
  const {post,draw,passes,steps}=fixture();
  post.configure({maker:true,grade:1});draw();
  assert.equal(passes.length,8);
  assert.equal(steps.at(-1).maker,false);
  assert.equal(postSettings({gain:2.1}).bloom,2);
  post.dispose();
});
test("bloom thresholds only the first level and resets colour controls between draws",()=>{
  const {post,draw,steps}=fixture();
  post.configure({temperature:1,exposure:-1,haloStrength:0,grade:.7,backdrop:0,threshold:.92});
  draw();
  assert.equal(steps[0].threshold,.92);
  assert.equal(steps[3].threshold,-1);
  assert.equal(steps[0].exposure,.5);
  assert.ok(steps[0].balance[0]>1 && steps[0].balance[2]<1);
  assert.equal(steps.at(-1).halo,0);
  assert.equal(steps.at(-1).grade,.7);
  assert.equal(steps.at(-1).backdrop,0);
  post.configure({});
  draw();
  assert.equal(steps[0].threshold,.81);
  assert.deepEqual(steps[0].balance,[1,1,1]);
  assert.equal(steps.at(-1).halo,1);
  assert.equal(steps.at(-1).backdrop,1);
  post.dispose();
});

test("bloom filters linear half- and quarter-size buffers, keeps the stencil and releases resources",()=>{
  const {post,passes,draw,renderer}=fixture();
  draw();
  assert.deepEqual(passes.map(p=>p?.width),[1001,501,501,501,251,251,251,undefined]);
  const main=passes[0];
  assert.equal(main.texture.type,HalfFloatType);
  assert.ok(main.stencilBuffer&&main.depthTexture);
  let released=0;
  for (const p of new Set(passes.filter(Boolean))) p.addEventListener("dispose",()=>released++);
  post.configure({bloom:false});
  draw();
  assert.deepEqual(passes,[main,null]);
  assert.equal(released,0);
  renderer.domElement.width=720;
  draw();
  assert.equal(released,5);
  assert.equal(passes[0].width,720);
  post.configure({enabled:false});
  draw();
  assert.deepEqual(passes,[null]);
  post.dispose();
});

test("photographic diffusion remains independent of game bloom and releases both scales",()=>{
  const {post,draw,passes,steps}=fixture();
  assert.equal(softGlowFrame([0,50,50,50,0]),null);
  assert.equal(softGlowFrame([45,50,50,NaN,0]),null);
  const softGlow=softGlowFrame([70,40,50,20,0]);
  assert.deepEqual(softGlow,[.7,.4,.5,.2,.5]);
  assert.deepEqual(softGlowFrame([120,20,-1,40,-100]),[1,.2,0,.4,0]);
  post.configure({bloom:false,softGlow});
  draw();
  assert.deepEqual(passes.map(p=>p?.width),[1001,251,251,251,126,126,126,126,126,undefined]);
  assert.equal(steps[0].threshold,-2);
  assert.equal(steps[3].threshold,-1);
  const targets=new Set(passes.slice(1,-1));
  assert.equal(targets.size,4);
  let released=0;
  for(const rt of targets)rt.addEventListener("dispose",()=>released++);
  post.configure({bloom:false,softGlow:null});
  draw();
  assert.deepEqual(passes.map(p=>p?.width),[1001,undefined]);
  post.configure({enabled:false,softGlow});
  draw();
  assert.deepEqual(passes,[null]);
  assert.equal(released,4);
  post.dispose();
});

test("fallback for missing HDR or incomplete framebuffers leaves preview available",()=>{
  for (const fail of [false,true]) {
    const {post,passes,draw}=fixture(false,fail);
    draw();
    if (fail) assert.deepEqual(passes,[null]);
    else assert.equal(passes[0].texture.type,UnsignedByteType);
    post.dispose();
  }
});
