import {test} from "node:test";
import assert from "node:assert/strict";
import {unityEffects,unpackUnityFrame,applyUnityDelta,unityCanvas,frameMeter,vignetteMask,playbackResolution} from "../frontend/model-unity-frame.js";
import {unityTextureHeaders} from "../frontend/model-unity-textures.js";
import {unityMaterial} from "../frontend/model-unity-material.js";
import {createShading} from "../frontend/model-shading.js";
import {nativeSurface,playbackPresenter,frameStream} from "../frontend/model-surface.js";
import {Matrix4} from "../frontend/vendor/model/three.js";

test("FPS uses delivered frames and resets on idle and disposal",t=>{
  t.mock.timers.enable({apis:["setTimeout"]});
  const label={};
  let clock=0;
  const meter=frameMeter(label,()=>clock);
  assert.equal(label.textContent,"— FPS");
  meter.present();
  for(let i=0;i<24;i++){clock+=25;t.mock.timers.tick(25);meter.present();}
  assert.equal(label.textContent,"40 FPS");
  t.mock.timers.tick(1100);clock+=1100;
  assert.equal(label.textContent,"0 FPS");
  meter.present();
  for(let i=0;i<6;i++){clock+=100;t.mock.timers.tick(100);meter.present();}
  assert.equal(label.textContent,"10 FPS");
  meter.dispose();
  t.mock.timers.tick(2000);
  assert.equal(label.textContent,"— FPS");
});

test("adaptive resolution requires sustained slow delivery and a large payload, and recovers without oscillating",()=>{
  const quality=playbackResolution();
  let t=0;
  function sample(rate,bytes,pixels=2100000){
    const step=1000/rate;
    for(let i=0;i<rate;i++)quality.sample(t+=step,bytes,pixels);
  }
  sample(40,3400000);
  assert.equal(quality.scale,1);
  sample(20,900000);
  assert.equal(quality.scale,1);
  sample(20,3400000);
  assert.equal(quality.scale,.72);
  sample(35,1700000);
  assert.equal(quality.scale,.72);
  sample(40,590000);sample(40,590000);
  assert.equal(quality.scale,1);
  sample(15,2500000,750000);sample(15,2500000,750000);
  assert.equal(quality.scale,1);
  sample(15,2500000,1100000);
  assert.ok(quality.scale>.72&&quality.scale<1);
  quality.reset();
  assert.equal(quality.scale,1);
});

test("vignette reproduces the normalized Unity falloff for non-square canvases",t=>{
  const stops=[];
  const ctx={
    setTransform(...values){assert.deepEqual(values,[800,0,0,450,800,450]);},
    createRadialGradient(x,y,lo,a,b,hi){
      assert.equal(lo,Math.sqrt(.26));assert.equal(hi,Math.sqrt(1.92));
      return {addColorStop(p,color){stops.push([p,Number(color.slice(11,-1))]);}};
    },
    fillRect(...args){assert.deepEqual(args,[-1,-1,2,2]);}
  };
  const old=globalThis.document;
  t.after(()=>{if(old)globalThis.document=old;else delete globalThis.document;});
  globalThis.document={createElement:()=>({getContext:()=>ctx})};
  const mask=vignetteMask(1600,900);
  assert.equal(mask.height,900);
  assert.equal(stops.length,65);
  for(const [p,alpha] of stops){
    const r=(1-p)*Math.sqrt(.26)+p*Math.sqrt(1.92);
    const x=(r*r-.26)/1.66;
    assert.ok(Math.abs(alpha-x*x*(3-2*x))<1e-6);
  }
});

test("Unity row decoding preserves RGBA, reverses scan order and clears the previous silhouette",()=>{
  const frame=new Uint32Array(12).fill(42);
  unpackUnityFrame(new Uint32Array([(2<<16)+1,4,1<<16,0x7fff0022,0xff654321,0xaabbccdd]),frame,4,3);
  assert.deepEqual([...frame],[0xaabbccdd,0,0,0,0,0,0,0,0,0x7fff0022,0xff654321,0]);
  unpackUnityFrame(new Uint32Array([4,4,4]),frame,4,3);
  assert.ok(frame.every(v=>v===0));
  for(const invalid of [[],[0,0,0,1],[(1<<16)+4,0,0,1],[0,0,1<<16]])
    assert.throws(()=>unpackUnityFrame(new Uint32Array(invalid),frame,4,3));
});

test("Unity post trailer preserves the settings order used by the C# player",()=>{
  const post={enabled:true,gain:.7,threshold:.5,haloStrength:2,grade:.6,radius:2,exposure:1,
    temperature:-.5,contrast:.8,saturation:1.1,vignette:.4};
  const values=unityEffects({maker:true,post,lighting:{backdrop:.25}},1.5);
  assert.deepEqual(values,[1,1,.7,.5,2,.25,.6,2,2,-.5,.8,1.1,.4,1.5]);
  assert.equal(unityEffects({maker:false,post:{enabled:false},lighting:{}},1)[0],0);
});

test("ordered RGBA deltas update disjoint pixels, clear old pixels and reject malformed spans",()=>{
  const result=new Uint32Array([11,22,33,44,55,66]);
  const delta=(...values)=>applyUnityDelta(new Uint32Array([0xffffffff,...values]),result);
  delta(0,1,0,3,2,7,8);
  delta();
  assert.deepEqual([...result],[0,22,33,7,8,66]);
  for(const bad of [[2],[1,0],[1,4,5],[5,2,6,7],[3,1,1,3,1,2],[5,1,1,0,1,2]]){
    assert.throws(()=>delta(...bad));
  }
});

test("discarded playback updates its own history across pauses, stills and resizes",t=>{
  for(const [name,value] of Object.entries({devicePixelRatio:1,matchMedia:()=>({matches:false}),
    ImageData:class {constructor(width,height,{colorSpace}){Object.assign(this,{width,height,colorSpace,data:new Uint8ClampedArray(4*width*height)});}}})){
    const original=Object.getOwnPropertyDescriptor(globalThis,name);
    Object.defineProperty(globalThis,name,{configurable:true,writable:true,value});
    t.after(()=>original?Object.defineProperty(globalThis,name,original):delete globalThis[name]);
  }
  const paints=[],output=unityCanvas({getContext(){return {putImageData:image=>paints.push([...new Uint32Array(image.data.buffer)])};}});
  const history={},frame=(data,show=true)=>output.draw(Uint32Array.from(data),3,2,0,history,show);
  output.resize(3,2);
  assert.throws(()=>frame([0xffffffff]));
  frame([3<<16,3<<16,4,5,6,1,2,3]);
  assert.deepEqual(paints[0],[1,2,3,4,5,6]);
  frame([0xffffffff,1,1,8],false);
  output.draw(Uint32Array.of(0,0),3,2);
  assert.deepEqual(paints[1],[0,0,0,0,0,0]);
  output.resize(4,2);
  assert.equal(frame([0xffffffff,2,1,9]),false);
  output.resize(3,2);
  frame([0xffffffff,5,1,0]);
  assert.deepEqual(paints[2],[1,8,9,4,5,0]);
  assert.equal(paints.length,3);
  output.dispose();
});

test("direct Unity canvas never acquires a WebGL context or paints stale resized frames",t=>{
  for(const [name,value] of Object.entries({devicePixelRatio:2,matchMedia:()=>({matches:false}),
    ImageData:class {constructor(width,height,{colorSpace}){Object.assign(this,{width,height,colorSpace,data:new Uint8ClampedArray(4*width*height)});}}})){
    const original=Object.getOwnPropertyDescriptor(globalThis,name);
    Object.defineProperty(globalThis,name,{configurable:true,writable:true,value});
    t.after(()=>original?Object.defineProperty(globalThis,name,original):delete globalThis[name]);
  }
  let paints=0,clears=0;
  const canvas={getContext(type){
    assert.equal(type,"2d");
    return {putImageData:()=>paints++,clearRect(){clears++;}};
  }};
  const output=unityCanvas(canvas);
  output.resize(4000,3000);
  const viewport=output.viewport;
  assert.deepEqual(viewport,{clientWidth:4000,clientHeight:3000});
  const [w,h]=output.requestSize(false);
  assert.ok(w*h<=3145728&&w*h>0);
  assert.equal(output.draw(new Uint32Array(0),12,12),false);
  output.resize(2,1);
  assert.equal(output.draw(new Uint32Array([4,4]),4,2),true);
  assert.equal(paints,1);
  output.resize(3,2);
  assert.deepEqual([canvas.width,canvas.height],[4,2],"hold the last frame while resizing");
  assert.equal(output.draw(new Uint32Array([4,4]),4,2),false);
  assert.equal(output.draw(new Uint32Array([6,6,6,6]),6,4),true);
  assert.deepEqual([canvas.width,canvas.height],[6,4]);
  globalThis.devicePixelRatio=1.25;
  output.resize(803,602);
  assert.deepEqual(viewport,{clientWidth:803,clientHeight:602},"CSS dimensions follow resizes independently of DPI");
  assert.deepEqual(output.requestSize(false),[1004,753],"match the current monitor, rounding fractional pixels");
  globalThis.devicePixelRatio=2;
  output.dispose();
  // A second viewer owns the same visible canvas after an outfit change.
  const next=unityCanvas(canvas);
  next.resize(2,1);
  assert.equal(clears,0);
  assert.deepEqual([canvas.width,canvas.height],[6,4]);
  assert.equal(output.draw(new Uint32Array([6,6,6,6]),6,4),false);
  assert.throws(()=>next.draw(new Uint32Array([4]),4,2));
  assert.deepEqual([canvas.width,canvas.height],[6,4],"malformed first frame cannot erase the old outfit");
  assert.equal(paints,2);
  assert.equal(next.draw(new Uint32Array([1<<16,4,0xff654321]),4,2),true);
  assert.equal(paints,3);
  assert.deepEqual([canvas.width,canvas.height],[4,2]);
  next.dispose();
});

test("faint particle colour reuse requires a matching byte canvas",t=>{
  const prev=Object.getOwnPropertyDescriptor(globalThis,"matchMedia");
  Object.defineProperty(globalThis,"matchMedia",{configurable:true,value:()=>({matches:true})});
  t.after(()=>prev?Object.defineProperty(globalThis,"matchMedia",prev):delete globalThis.matchMedia);
  const make=(colorSpace,colorType)=>unityCanvas({getContext:()=>({
    getContextAttributes:()=>({colorSpace,colorType})
  })});
  const p3=make("display-p3","unorm8");
  p3.configure({gamut:"srgb"});
  assert.equal(p3.byteCanvas,false);
  p3.configure({gamut:"display-p3"});
  assert.equal(p3.byteCanvas,true);
  assert.equal(make("srgb","float16").byteCanvas,false);
  assert.equal(make("srgb","unorm8").byteCanvas,true);
  // Each representative must map to the original Canvas2D premultiplied
  // byte for every faint channel, including the shader's cutoff.
  for(let a=1;a<=16;a++)for(let c=0;c<256;c++){
    const premul=Math.round(c*a/255),straight=Math.round(premul*255/a);
    assert.equal(Math.round(straight*a/255),premul);
  }
});

test("playback presents one frame per refresh, skips stale bursts and cancels hidden frames",t=>{
  let time=0,id=0;
  const shown=[],callbacks=new Map();
  for(const [key,value] of Object.entries({
    requestAnimationFrame:fn=>{callbacks.set(++id,fn);return id;},
    cancelAnimationFrame:key=>callbacks.delete(key)
  })){
    const prev=Object.getOwnPropertyDescriptor(globalThis,key);
    Object.defineProperty(globalThis,key,{configurable:true,value});
    t.after(()=>{if(prev)Object.defineProperty(globalThis,key,prev);else delete globalThis[key];});
  }
  function tick(now){
    time=now;
    const batch=[...callbacks.values()];
    callbacks.clear();
    batch.forEach(fn=>fn(now));
  }
  const presenter=playbackPresenter(()=>time);
  const push=n=>presenter.push(()=>shown.push(n));
  push(1);push(2);tick(1);tick(5);
  assert.deepEqual(shown,[1]);
  tick(9);
  assert.deepEqual(shown,[1,2]);
  push(3);push(4);push(5);push(6);
  tick(13);
  assert.deepEqual(shown,[1,2,4]);
  tick(35);
  assert.deepEqual(shown,[1,2,4,6]);
  time=37;push(7);tick(39);
  assert.deepEqual(shown,[1,2,4,6,7],"a fresh frame can use the next high-refresh tick");
  push(8);presenter.clear();tick(50);
  assert.equal(callbacks.size,0);
  assert.deepEqual(shown,[1,2,4,6,7]);
  const order=[];
  for(let i=1;i<=5;i++)presenter.push(()=>order.push(i),()=>order.push(-i));
  tick(80);
  presenter.push(()=>order.push(6),()=>order.push(-6));
  presenter.clear();
  assert.deepEqual(order,[-1,-2,-3,-4,5,-6]);
  const timed=(n,due)=>presenter.push(()=>order.push(n),()=>order.push(-n),due);
  timed(7,105);timed(8,122);
  tick(100);
  assert.equal(order.at(-1),-6);
  tick(105);tick(121);
  assert.equal(order.at(-1),7);
  tick(122);
  assert.equal(order.at(-1),8);
  timed(9,139);timed(10,156);tick(160);
  assert.deepEqual(order.slice(-2),[-9,10],"late deltas stay in order");
  timed(11,185);timed(12,0);tick(164);
  assert.deepEqual(order.slice(-2),[-11,12],"direct manipulation bypasses the deadline");
});

test("delta playback negotiates explicitly and limits queued work on slow transfers",async t=>{
  let now=100,socket;
  for(const [key,value] of Object.entries({
    performance:{now:()=>now},
    WebSocket:class {
      constructor(url,protocol){this.protocol=protocol||"";this.readyState=1;socket=this;}
      send(){}
      close(){this.readyState=3;}
    }
  })){
    const previous=Object.getOwnPropertyDescriptor(globalThis,key);
    Object.defineProperty(globalThis,key,{value,configurable:true});
    t.after(()=>previous?Object.defineProperty(globalThis,key,previous):delete globalThis[key]);
  }
  const url="ws://127.0.0.1:12345/TICKET";
  const old=frameStream(url);
  assert.equal(old.delta,false);
  old.close();
  const stream=frameStream(url,true);
  assert.equal(socket.protocol,"onion.rgba.v1");
  const first=stream.send(new Float32Array(1));
  now+=18;
  const second=stream.send(new Float32Array(1));
  assert.equal(stream.lowLatency,true);
  now+=10;
  assert.equal(stream.lowLatency,false);
  socket.onmessage({data:42});
  assert.equal(await first,42);
  assert.equal(stream.lowLatency,true);
  stream.close();
  assert.equal(await second,null);
});

test("batch covers wait for the matching painted frame, not the draft upload or an older request",async t=>{
  const previous=globalThis.fetch;
  t.after(()=>globalThis.fetch=previous);
  let release;
  const first=new Promise(resolve=>{release=resolve;});
  let frames=0,paint=false;
  globalThis.fetch=async url=>({ok:true,arrayBuffer:async()=>{
    if(!frames++)await first;
    return new ArrayBuffer(0);
  }});
  const state={camera:{position:{},rotation:{},projectionMatrix:{elements:[]}},
    root:{position:{},rotation:{}},floor:{position:{},scale:{}},hairUp:{},
    lightingOptions:{lighting:{key:[1,1,1],fill:[1,1,1]},post:{enabled:false}}};
  const rig={names:new Map([["root",{matrixWorld:new Matrix4()}]])};
  const layout={boneCount:1,meshes:[],expressions:{},recovery:{joints:[{Name:"root",Index:0}]}};
  const session={version:0,groups:new Map()};
  const surface=nativeSurface([],rig,session,{dataset:{},clientWidth:400,clientHeight:240},{
    requestSize:()=>[400,240],draw:()=>paint
  },{url:"test",layout,onReady(){},onError:e=>{throw e;}});
  t.after(()=>surface.dispose());
  const original=surface.request(state);
  while(!frames)await Promise.resolve();
  session.version=1;
  let result;
  const pending=surface.waitForMaterial(1).then(ok=>{result=ok;});
  paint=true;release();await original;
  assert.equal(result,undefined);
  paint=false;await surface.request(state);
  assert.equal(result,undefined);
  paint=true;await surface.request(state);await pending;
  assert.equal(result,true);
  const stale=surface.waitForMaterial(2);
  surface.dispose();
  assert.equal(await stale,false);
});

test("pose packing reuses static bones but picks up edits on the same matrix",async t=>{
  const previous=globalThis.fetch;
  const sent=[],joint=new Matrix4(),decompose=joint.decompose.bind(joint);
  let calls=0;
  joint.decompose=(...args)=>{calls++;return decompose(...args);};
  globalThis.fetch=async(_,opts)=>{
    sent.push(opts.body.slice(48,58));
    return {ok:true,arrayBuffer:async()=>new ArrayBuffer(0)};
  };
  t.after(()=>globalThis.fetch=previous);
  const state={camera:{position:{},rotation:{},projectionMatrix:{elements:[]}},
    root:{position:{},rotation:{}},floor:{position:{},scale:{}},hairUp:{},
    lightingOptions:{lighting:{key:[1,1,1],fill:[1,1,1]},post:{enabled:false}}};
  const rig={names:new Map([["root",{matrixWorld:joint}]])};
  const layout={boneCount:1,meshes:[],expressions:{},recovery:{joints:[{Name:"root",Index:0}]}};
  const surface=nativeSurface([],rig,{version:-1},{dataset:{},clientWidth:400,clientHeight:240},{
    requestSize:()=>[400,240],draw:()=>true
  },{layout,onReady(){},onError:e=>{throw e;}});
  t.after(()=>surface.dispose());
  await surface.request(state);await surface.request(state);
  assert.equal(calls,1);
  assert.deepEqual(sent[0],sent[1]);
  joint.elements[14]=2.25;
  await surface.request(state);
  assert.equal(calls,2);
  assert.equal(sent[2][2],-2.25);
});

test("streamed playback keeps two ordered poses and falls back on disconnect",async t=>{
  const original=globalThis.WebSocket,fetch=globalThis.fetch;
  const sent=[],painted=[],errors=[];
  let socket,posts=0;
  globalThis.WebSocket=class {
    constructor(){socket=this;this.readyState=1;}
    send(data){sent.push(data.slice());}
    close(){this.readyState=3;}
  };
  globalThis.fetch=async()=>({ok:true,arrayBuffer:async()=>new Uint32Array([++posts]).buffer});
  t.after(()=>{globalThis.WebSocket=original;globalThis.fetch=fetch;});
  const layout={frameStream:"ws://127.0.0.1:12345/TICKET",boneCount:1,meshes:[],expressions:{},
    recovery:{joints:[{Name:"root",Index:0}]}};
  const rig={names:new Map([["root",{matrixWorld:new Matrix4()}]])};
  const canvas={dataset:{},clientWidth:800,clientHeight:600};
  const state={playing:true,camera:{position:{},rotation:{},projectionMatrix:{elements:[]}},
    root:{position:{},rotation:{}},floor:{position:{},scale:{}},hairUp:{},
    lightingOptions:{lighting:{key:[1,1,1],fill:[1,1,1]},post:{enabled:false}}};
  const surface=nativeSurface([],rig,{version:-1},canvas,{
    requestSize:()=>[800,600],draw:frame=>{painted.push(frame[0]);return true;}
  },{layout,onReady(){},onError:e=>errors.push(e)});
  t.after(()=>surface.dispose());
  await surface.request(state);
  const first=surface.request({...state,time:1}),second=surface.request({...state,time:2});
  await surface.request({...state,time:3});
  await surface.request({...state,time:4});
  assert.equal(sent.length,2);
  socket.onmessage({data:new Uint32Array([10]).buffer});await first;
  assert.deepEqual(sent.map(data=>data.at(-1)),[1,2,4]);
  socket.onmessage({data:new Uint32Array([20]).buffer});await second;
  socket.onclose();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(painted,[1,10,20,2]);
  assert.deepEqual(errors,[]);
});

test("switching away drops queued Unity poses and rejects late frames even after a fast return",async t=>{
  const requests=[],shown=[],errors=[];
  const canvas={dataset:{},clientWidth:800,clientHeight:600};
  const original=globalThis.document,fetch=globalThis.fetch;
  globalThis.document={getElementById:()=>({checked:false})};
  globalThis.fetch=(_,options)=>new Promise(resolve=>{
    const [width,height]=options.body.slice(38,40);
    requests.push({width,height,finish:()=>resolve({ok:true,arrayBuffer:async()=>new ArrayBuffer(0)})});
  });
  t.after(()=>{
    globalThis.fetch=fetch;
    if(original===undefined)delete globalThis.document;else globalThis.document=original;
  });
  const state={camera:{position:{},rotation:{},projectionMatrix:{elements:[]}},
    root:{position:{},rotation:{}},floor:{position:{},scale:{}},hairUp:{},
    lightingOptions:{lighting:{key:[1,1,1],fill:[1,1,1]},post:{enabled:false}}};
  const rig={names:new Map([["root",{matrixWorld:new Matrix4()}]])};
  const layout={boneCount:1,meshes:[],expressions:{},recovery:{joints:[{Name:"root",Index:0}]}};
  const surface=nativeSurface([],rig,{version:-1},canvas,{
    requestSize:()=>[800,600],draw:()=>{shown.push(true);return true;}
  },{layout,onError:e=>errors.push(e),onReady(){}});
  t.after(()=>surface.dispose());
  const first=surface.request(state);
  await surface.request(state);
  canvas.clientWidth=canvas.clientHeight=0;
  requests[0].finish();
  await first;
  assert.deepEqual(errors,[]);
  assert.equal(requests.length,1,"never send a hidden 0 × 0 viewport");
  assert.equal(shown.length,0);
  canvas.clientWidth=800;canvas.clientHeight=600;
  const previous=surface.request(state);
  await surface.request(state);
  surface.visible(false);
  surface.visible(true);
  await surface.request(state);
  requests[1].finish();
  await previous;
  assert.equal(shown.length,0);
  assert.equal(requests.length,3);
  requests[2].finish();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(shown.length,1);
  assert.deepEqual(errors,[]);
});

test("Unity reads only card texture headers until an editor thumbnail is requested",async t=>{
  const original=globalThis.fetch;
  t.after(()=>globalThis.fetch=original);
  const bytes=new Uint8Array(24),v=new DataView(bytes.buffer);
  v.setUint32(0,0x89504e47);v.setUint32(4,0x0d0a1a0a);v.setUint32(16,1024);v.setUint32(20,512);
  const read=unityTextureHeaders("card"),tex={textureId:"tex"};
  let calls=0;
  globalThis.fetch=async url=>{
    assert.ok(url.includes("header=1"));calls++;return new Response(bytes);
  };
  const meta=await read(tex);
  assert.equal(meta.width,1024);assert.equal(meta.height,512);
  assert.equal(await read(tex),meta);assert.equal(calls,1);
  assert.equal(await read({image:btoa("bad")}),null);
  v.setUint32(20,65535);
  assert.equal(await read({textureId:"too-large"}),null);
});

test("Unity iris parameters survive a disabled WebGL compile callback and retain independent tint alpha",async()=>{
  const source={id:"e",name:"cf_m_hitomi_00",shader:"xukmi/EyePlus",textures:[],colors:{_overcolor1:[.2,.4,.9,.35]},
    floats:{_rotation:-.014},edited:new Set()};
  const shading=createShading(new Map(),{game:"kk"},{});
  const mat=await shading.material(source,{role:"head",partIndex:0},"cf_Ohitomi_L02");
  mat.onBeforeCompile=()=>assert.fail("unexpected WebGL compile");
  const result=unityMaterial(mat,source,2,()=>-1);
  assert.equal(result.irisProfile,2);
  assert.equal(result.tilt,-.014);
  assert.deepEqual(result.highlightA,[.2,.4,.9,.35]);
  assert.equal(unityMaterial(mat,{...source,shader:"Shader Forge/main_alpha"},2,()=>-1).irisProfile,0);
  shading.dispose();
});
