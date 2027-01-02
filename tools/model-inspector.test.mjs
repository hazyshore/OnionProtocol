import {test} from "node:test";
import assert from "node:assert/strict";
import {groupProperties} from "../frontend/model-inspector.js";
import {createMaterialSession} from "../frontend/model-material-session.js";
import {objectHierarchy} from "../frontend/model-object-editor.js";
import {materialPNGError,shaderChoices} from "../frontend/model-material-editor.js";
import {splitColor,joinColor,toHSV,fromHSV} from "../frontend/model-material-dialogs.js";

test("texture import accepts standalone PNGs and rejects card payloads, truncated chunks and oversized images",()=>{
  const png=Uint8Array.from(Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=","base64"));
  const check=bytes=>materialPNGError(bytes.buffer);
  assert.equal(check(png),null);
  for(const bytes of [png.slice(0,8),png.slice(0,-1),new Uint8Array([...png,100,0,0,0,...png])]){
    assert.equal(check(bytes),"model.me_drop_invalid");
  }
  const header=new DataView(png.buffer);
  header.setUint32(16,8193);
  assert.equal(check(png),"model.me_drop_dimensions");
  header.setUint32(16,8192);header.setUint32(20,4097);
  assert.equal(check(png),"model.me_drop_dimensions");
  header.setUint32(20,4096);
  assert.equal(check(png),null);
  header.setUint32(33,0xffffffff);
  assert.equal(check(png),"model.me_drop_invalid");
});

test("material wheel preserves hue on grayscale and round trips normalized RGB",()=>{
  assert.deepEqual(toHSV([0,0,0],237),[237,0,0]);
  assert.deepEqual(toHSV([1,1,1],120),[120,0,1]);
  assert.deepEqual(fromHSV(120,1,1),[0,1,0]);
  assert.deepEqual(fromHSV(240,1,1),[0,0,1]);
  for(const rgb of [[0.17,0.9,0.77],[0.4,0,1],[1,0.1,0.75],[0.6,0.2,0.1],[0,0,0],[1,1,1]]){
    const result=fromHSV(...toHSV(rgb));
    assert.ok(result.every((v,i)=>Math.abs(v-rgb[i])<1e-12));
  }
});

test("editing opacity preserves exact HDR channels and gain leaves opacity alone",()=>{
  const rgba=[3.54321,0.1234567,-0.04,0.992];
  const {channels,stops}=splitColor(rgba);
  assert.equal(stops,2);
  assert.deepEqual(joinColor(channels,stops),rgba);
  channels[3]=0.25;
  assert.deepEqual(joinColor(channels,stops),[...rgba.slice(0,3),0.25]);
  assert.deepEqual(joinColor([1,0.5,0.25,0.1],-1),[0.5,0.25,0.125,0.1]);
  assert.equal(splitColor([0,0,0,1]).stops,0);
});

test("shader picker offers replacements even when the current material has a full shader name",()=>{
  for(const original of ["Shader Forge/main_alpha","Shader Forge/main_skin","KKUTS","Custom/Body"]){
    const choices=shaderChoices(original,[original,"Custom/Body","KKUSS",null]);
    const names=[...choices.values()].flat();
    assert.equal(names[0],original);
    assert.equal(new Set(names).size,names.length);
    for(const name of ["KKUTS","KKUSS","KKUTSalpha","KKUSSalpha"])
      assert.ok(names.slice(0,5).includes(name));
    for(const name of ["Custom/Body","xukmi/SkinPlus","Shader Forge/main_alpha","Standard"])
      assert.ok(names.includes(name));
  }
});

test("hierarchy separates face and body, preserving repeated renderer names across slots",()=>{
  const body={object:4,slot:0,label:"身体"},face={object:4,slot:0,label:"面部"};
  const first={object:2,slot:0,label:"饰品 1",name:"Ribbon"};
  const last={...first,slot:20,label:"饰品 21",dormant:true,hidden:true};
  const coat={object:1,slot:0,label:"上衣"},hair={object:3,slot:1,label:"前发"};
  const objects=[body,face,last,coat,first,hair];
  const tree=objectHierarchy(objects.values());
  assert.deepEqual(tree.map(b=>b.label),["身体","面部","饰品","衣装","头发"]);
  assert.equal(tree[2].items[0],first);
  assert.equal(tree[2].items[1],last);
  assert.equal(objects[2],last);
});

test("inspector only exposes relevant sections and keeps unknown fields once",()=>{
  const groups=groupProperties({
    color:["_Color","_RimColor","_ShadowColor","_EmissionColor"],
    texture:["_MainTex","_MatCap","_NormalMap","_LineMask"],
    float:["_ZWrite","_rimpower","_rimpower","_unknownMod","_Glossiness","_BackLight","_LineWidthS","_UVSec"]
  }).flatMap(f=>f.groups);
  const names=id=>groups.find(g=>g.id===id)?.rows.map(r=>r.key);
  assert.deepEqual(names("main"),["_Color","_MainTex"]);
  assert.deepEqual(names("uv"),["_UVSec"]);
  assert.deepEqual(names("rim"),["_RimColor","_rimpower"]);
  assert.deepEqual(names("ink"),["_LineMask","_LineWidthS"]);
  assert.deepEqual(names("back"),["_BackLight"]);
  assert.deepEqual(names("other"),["_unknownMod"]);
  assert.equal(names("fade"),undefined);
  assert.equal(groups.flatMap(g=>g.rows).length,15);
  assert.deepEqual(groupProperties({}),[]);
});

test("renderer outline follows selection without tinting material or writing a draft",()=>{
  let frames=0;
  const session=createMaterialSession({},()=>frames++);
  const mesh=()=>({userData:{},material:[{}]});
  const left=mesh(),right=mesh(),second=mesh();
  const a={meshes:[left,right]},b={meshes:[second]};
  session.outline(a);session.outline(a);
  assert.equal(frames,1);
  assert.equal(left.userData.meFocus,true);
  assert.equal(right.userData.meFocus,true);
  session.outline(b);
  assert.equal(left.userData.meFocus,undefined);
  assert.equal(right.userData.meFocus,undefined);
  assert.equal(second.userData.meFocus,true);
  assert.equal(session.version,0);
  session.dispose();
  assert.equal(second.userData.meFocus,undefined);
  assert.equal(frames,2);
});
