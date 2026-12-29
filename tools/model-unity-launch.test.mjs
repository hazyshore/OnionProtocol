import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";
import {unityTextureHeaders} from "../frontend/model-unity-textures.js";

const source=readFileSync(new URL("../frontend/model-unity.js",import.meta.url),"utf8");

test("the embedded viewer uses the inline PNG header and fetches the original only for editing",async t=>{
  const raw=Buffer.alloc(5000);
  raw.write("89504e470d0a1a0a","hex");
  raw.writeUInt32BE(2048,16);
  raw.writeUInt32BE(512,20);
  const fetch=t.mock.method(globalThis,"fetch",async url=>{
    const query=new URL(url,"http://localhost").searchParams;
    assert.equal(query.get("id"),"this card");
    assert.equal(query.get("asset"),"packetTexture");
    assert.equal(query.get("offset"),"456");
    return new Response(raw);
  });
  const header=await unityTextureHeaders("this card")({image:raw.subarray(0,24).toString("base64"),packetOffset:456});
  assert.deepEqual([header.width,header.height],[2048,512]);
  assert.equal(fetch.mock.callCount(),0);
  assert.deepEqual(Buffer.from(await (await header.original()).arrayBuffer()),raw);
  assert.equal(fetch.mock.callCount(),1);
});

async function host(open) {
  const stops=[],parked=[],attached=[],errors=[],elements={};
  const get=id=>elements[id]??={dataset:{},style:{},setAttribute(){},toggleAttribute(){},
    removeAttribute(){},hasAttribute(){return false;}};
  const window={onionUnityPlugins:()=>({
    prepare:async()=>{},clear(){},report(){},sync(){},choices:()=>({enabled:[]}),parameters:()=>[]
  })};
  const listeners=new Set();
  window.runtime={EventsOn(name,f){
    assert.equal(name,"onion:model-opening");
    listeners.add(f);
    return ()=>listeners.delete(f);
  }};
  runInNewContext(source,{window,performance,fetch:async url=>({ok:true,json:async()=>({url})})});
  const current={};
  const api={ModelUnityReady:()=>true,ModelUnityOpen:open,ModelUnityStop:id=>stops.push(id),ModelUnityPark:id=>parked.push(id)};
  const controller=window.onionUnityController({api,get,current:()=>current,notice:e=>errors.push(e)});
  await controller.ready;
  const begin=id=>controller.preparing({id,game:"kk"},{bones:true});
  const attach=async launch=>{
    Object.assign(current,{viewer:{attachSurface:s=>attached.push(s?.url)},id:launch.id,game:"kk"});
    await controller.loaded(launch);
  };
  const opening=(file,id)=>listeners.forEach(f=>f(file,id,"kk"));
  return {controller,begin,attach,stops,parked,attached,errors,listeners,opening};
}

test("the cold player boots during the matching read, without attaching a partial card",async()=>{
  const started=Promise.withResolvers(),data=Promise.withResolvers(),calls=[];
  const h=await host(async id=>{calls.push(id);started.resolve();return "early";});
  const pending=h.controller.readCard("a.png",{},()=>data.promise);
  h.opening("other.png","other");
  h.opening("a.png","a");
  h.opening("a.png","duplicate");
  await started.promise;
  assert.deepEqual(calls,["a"]);
  assert.deepEqual(h.attached,[]);
  data.resolve({id:"a"});
  const {launch}=await pending;
  await h.attach(launch);
  assert.deepEqual(h.attached,["/model/unity?id=early"]);
  assert.equal(h.listeners.size,0);
});

test("late events from an earlier open of the same path cannot replace the new session",async()=>{
  const h=await host(async id=>id);
  const data=Promise.withResolvers();
  const pending=h.controller.readCard("a.png",{},()=>data.promise);
  h.opening("a.png","stale");
  await new Promise(resolve=>setImmediate(resolve));
  data.resolve({id:"current"});
  const {launch}=await pending;
  assert.equal(launch,undefined);
  await h.attach(h.begin("current"));
  assert.deepEqual(h.stops,["stale"]);
  assert.deepEqual(h.attached,["/model/unity?id=current"]);
  await assert.rejects(h.controller.readCard("b.png",{},async()=>{throw Error("invalid");}),/invalid/);
  assert.equal(h.listeners.size,0);
});

test("switching detaches the old surface, explicit stop terminates the replacement",async()=>{
  const h=await host(async id=>id);
  await h.attach(h.begin("old"));
  h.controller.release(true,true);
  await h.attach(h.begin("new"));
  assert.deepEqual(h.parked,["old"]);
  assert.deepEqual(h.stops,[]);
  assert.deepEqual(h.attached,["/model/unity?id=old","/model/unity?id=new"]);
  h.controller.release(true);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(h.stops,["new"]);
});

test("Unity starts before the viewer and attaches only once",async()=>{
  const calls=[];
  const h=await host(async(id,plugins,settings)=>{calls.push([id,settings.bones]);return "session";});
  const launch=h.begin("a");
  await launch.result;
  assert.deepEqual(calls,[["a",true]]);
  assert.deepEqual(h.attached,[]);
  await h.attach(launch);
  assert.deepEqual(h.attached,["/model/unity?id=session"]);
  assert.equal(calls.length,1);
});

test("a superseded launch stops its own session before the next open",async()=>{
  const started=Promise.withResolvers(),pending=Promise.withResolvers();
  const h=await host(async id=>{
    if(id==="a"){started.resolve();return pending.promise;}
    assert.deepEqual(h.stops,["old"]);
    return "new";
  });
  const old=h.begin("a");
  await started.promise;
  h.controller.release(true);
  const next=h.begin("b");
  pending.resolve("old");
  await h.attach(old);
  await h.attach(next);
  assert.deepEqual(h.attached,["/model/unity?id=new"]);
  assert.deepEqual(h.errors,[]);
});

test("early launch failure is reported to the correct viewer",async()=>{
  const h=await host(async()=>{throw Error("launch failed");});
  const launch=h.begin("a");
  await launch.result;
  await h.attach(launch);
  assert.match(h.errors[0],/launch failed/);
  assert.deepEqual(h.attached,[undefined]);
});
