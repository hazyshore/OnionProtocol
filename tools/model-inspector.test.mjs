import {test} from "node:test";
import assert from "node:assert/strict";
import {groupProperties} from "../frontend/model-inspector.js";
import {createMaterialSession} from "../frontend/model-material-session.js";

test("inspector only exposes relevant sections and keeps unknown fields once",()=>{
  const groups=groupProperties({
    color:["_Color","_RimColor","_ShadowColor","_EmissionColor"],
    texture:["_MainTex","_MatCap","_NormalMap","_LineMask"],
    float:["_ZWrite","_rimpower","_rimpower","_unknownMod","_Glossiness","_BackLight","_LineWidthS"]
  }).flatMap(f=>f.groups);
  const names=id=>groups.find(g=>g.id===id)?.rows.map(r=>r.key);
  assert.deepEqual(names("main"),["_Color","_MainTex"]);
  assert.deepEqual(names("uv"),["_ST"]);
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
