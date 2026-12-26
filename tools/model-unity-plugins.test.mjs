import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";

const window={};
runInNewContext(readFileSync(new URL("../frontend/model-unity-plugins.js",import.meta.url),"utf8"),{window});
const {link,toggle}=window.onionPluginSelection;
test("environment-only plugins and expected mixed entries are separate from failures",()=>{
  const {environment,inCategory,partialProblem}=window.onionPluginSelection;
  for(const [record,kind] of [[{block:"a · 仅限 CharaStudio.exe"},"studio"],
    [{block:"b · 仅限 KoikatuVR"},"vr"],[{kind:"patcher"},"host"],[{kind:"native"},"host"]]){
    const item={environment:environment(record)};
    assert.equal(item.environment,kind);
    assert.ok(inCategory("restricted",item)&&inCategory(kind,item));
  }
  assert.equal(environment({skipped:["a · 仅限 CharaStudio"],entries:1}),"");
  assert.equal(environment({kind:"error"}),"");
  const partial="partial:1/3 · 需要 Maker 界面";
  assert.ok(!partialProblem(partial,["gui · 需要 Maker 界面","studio · 仅限 CharaStudio","core · 入口已启动"]));
  assert.equal(partialProblem(partial,["gui · 需要 Maker 界面","broken · 初始化异常","core · 入口已启动"]),"初始化异常");
});
test("JetPack companion selection previews the closure without granting or enabling anything",()=>{
  const {companionPlan,graph}=window.onionPluginSelection;
  const records=["KK_JetPack","KK_LaunchPad","KK_PlusPack","WhateverTheFuck"].map((name,i)=>({
    key:"dll-"+i,file:name+".dll",gameEnabled:true,needs:i?["dll-0","api"]:["api"]
  }));
  Object.assign(records[0],{guid:"madevil.JetPack",version:"2.9.1.0"});
  const selected=new Set(["dll-0","api"]),deps=graph(records);
  const plan=()=>companionPlan(records,selected,{},deps);
  assert.deepEqual(Array.from(plan().added),["dll-1","dll-2","dll-3"]);
  assert.equal(selected.size,2);
  records[1].gameEnabled=false;
  assert.deepEqual(Array.from(plan().missing),["KK_LaunchPad.dll"]);
  records[1].gameEnabled=true;
  for(const key of plan().added)selected.add(key);
  assert.equal(plan(),null);
  records[0].version="3.0";
  selected.delete("dll-2");
  assert.equal(plan(),null);
});
test("adapter approvals are separate from select-all, links and dependency choices",()=>{
  const {reviewFiles,waitingForTrust}=window.onionPluginSelection;
  const review=(group,id)=>({group,token:id.repeat(64),sha:"a".repeat(64),path:"plugins/Example.dll"});
  const files=[review("core","1"),review("api","2"),review("bones","3"),review("local","4"),review("color","5"),review("api","!")];
  const enabled=new Set();
  const visible=()=>Array.from(reviewFiles(files,enabled),f=>f.group);
  assert.deepEqual(visible(),[]);
  toggle(enabled,{material:1,bones:1},"material",true);
  assert.deepEqual(visible(),["core","api","bones"]);
  assert.ok(!files.some(f=>enabled.has(f.token)));
  enabled.add("dll-example");
  assert.deepEqual(visible(),["core","api","bones","local"]);
  const pending=new Set(visible());
  assert.ok(waitingForTrust("api","error:KKAPI 等待确认信任",pending));
  assert.ok(waitingForTrust("material","error:依赖未就绪",pending));
  assert.ok(!waitingForTrust("color","error:找不到 ColorCorrector.dll",pending));
  assert.ok(!waitingForTrust("material","error:依赖未就绪",new Set()));
});
test("preview filters distinguish discovery, startup and libraries",()=>{
  const {inCategory}=window.onionPluginSelection;
  const plugin={added:true,candidate:true,started:false,library:false};
  assert.ok(inCategory("added",plugin));
  assert.ok(inCategory("candidate",plugin));
  assert.equal(inCategory("started",plugin),false);
  assert.equal(inCategory("library",plugin),false);
  assert.equal(inCategory("started",{started:true}),true);
  assert.equal(inCategory("library",{library:true}),true);
});
test("dependency diagnostics name only unavailable entries and retain the original cause",()=>{
  const {loadProblem}=window.onionPluginSelection;
  const needs=new Map([["consumer",["api","overlay","side","lib"]]]);
  const report={consumer:"error:依赖未就绪",api:"1.47",overlay:"error:初始化异常",side:"error:无法加载组件 XUnity.Common",lib:"library"};
  const label=k=>({overlay:"OverlayMods",side:"Sideloader"}[k]||k);
  assert.equal(loadProblem("consumer",report,needs,label),"依赖未就绪 · OverlayMods、Sideloader");
  assert.equal(loadProblem("side",report,needs,label),"无法加载组件 XUnity.Common");
  report.side="started";
  assert.equal(loadProblem("consumer",report,needs,label),"依赖未就绪 · OverlayMods");
  assert.equal(loadProblem("side",report,needs,label),"");
});
const keys=["api","material","bones","color","bpc","colliders"];
function valid(state,links){
  if(["material","bones","bpc","colliders"].some(k=>state.has(k)))assert.ok(state.has("api"));
  for(const a of keys)for(const b of keys){
    if(links[a]&&links[a]===links[b])assert.equal(state.has(a),state.has(b));
  }
}
test("Unity dependencies enable the API unit without changing independent colour settings",()=>{
  const current=new Set(["color"]);
  toggle(current,{},"material",true);
  assert.deepEqual(current,new Set(["api","color","material"]));
  toggle(current,{},"bones",true);
  toggle(current,{},"api",false);
  assert.deepEqual(current,new Set(["color"]));
});
test("linked plugins keep current and default selections independent",()=>{
  const current=new Set(["api","material"]),defaults=new Set(),links={};
  link([current,defaults],links,"material",1);
  link([current,defaults],links,"bones",1);
  assert.deepEqual(current,new Set(["api","bones","material"]));
  assert.equal(defaults.size,0);
  toggle(defaults,links,"bones",true);
  toggle(current,links,"material",false);
  assert.deepEqual(current,new Set(["api"]));
  assert.deepEqual(defaults,new Set(["api","material","bones"]));
});
test("all user groupings preserve transitive constraints on enable, disable and regroup",()=>{
  for(let mask=0;mask<4**keys.length;mask++){
    const links={},current=new Set(["color"]),defaults=new Set(keys);
    keys.forEach((k,i)=>link([current,defaults],links,k,Math.floor(mask/4**i)%4));
    valid(current,links);valid(defaults,links);
    for(const k of keys)for(const on of [false,true]){
      const next=new Set(on?current:defaults);
      toggle(next,links,k,on);
      valid(next,links);
      assert.equal(next.has(k),on);
      for(const n of keys){
        const copy=new Set(next),groups={...links};
        link([copy],groups,n,1);valid(copy,groups);
      }
    }
  }
});
test("a blank card can opt in to either physical adapter or link both",()=>{
  const now=new Set(),saved=new Set(),groups={};
  toggle(now,groups,"bpc",true);
  assert.deepEqual(now,new Set(["bpc","api"]));
  link([now,saved],groups,"bpc",3);link([now,saved],groups,"colliders",3);
  assert.deepEqual(now,new Set(["bpc","api","colliders"]));
  assert.equal(saved.size,0);
  toggle(saved,groups,"colliders",true);
  toggle(now,groups,"api",false);
  assert.equal(now.size,0);
  assert.deepEqual(saved,new Set(["api","bpc","colliders"]));
});

test("local files obey dependencies, user groups and cycles without coupling the two columns",()=>{
  const deps=window.onionPluginSelection.graph([
    {key:"dll-a",needs:["dll-b"]},{key:"dll-b",needs:["api","dll-a"]},{key:"dll-c",needs:[]}
  ]);
  const current=new Set(),defaults=new Set(),groups={};
  link([current,defaults],groups,"dll-c",5,deps);
  link([current,defaults],groups,"dll-a",5,deps);
  toggle(current,groups,"dll-c",true,deps);
  assert.deepEqual(current,new Set(["dll-a","dll-b","dll-c","api"]));
  toggle(current,groups,"api",false,deps);
  assert.equal(current.size+defaults.size,0);
});

test("motion filters separate sources, poses, controls and physics without modifying selections",()=>{
  const {purpose,inCategory}=window.onionPluginSelection;
  for(const [file,category] of [["PoseLib.KK.dll","pose"],["KKS_PoseTools.dll","pose"],
    ["AnimationLoader.Koikatu.dll","source"],["CharaAnime.dll","source"],
    ["Timeline.dll","timeline"],["KK_TimelineFlowControl.dll","timeline"],
    ["KKS_AnimationController.dll","control"],["KKSPE.dll","control"],
    ["KK_AdvIKPlugin.dll","control"],["KK_Colliders.dll","physics"]]){
    const item={purpose:purpose({file}),local:true};
    assert.equal(item.purpose.category,category,file);
    assert.ok(inCategory(category,item));
    assert.equal(inCategory("motions",item),category!=="physics");
    assert.equal(inCategory("builtin",item),false);
  }
  assert.equal(purpose({file:"unrelated.dll",guid:"org.fox.poselib"}).category,"pose");
  assert.equal(purpose({file:"AnimalTextures.dll"}),null);
  assert.equal(purpose({file:"AnimationCurveEditor.Old.dll"}),null);
});
