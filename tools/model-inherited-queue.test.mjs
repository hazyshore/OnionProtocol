import test from "node:test";
import assert from "node:assert/strict";
import {unityDrawState,resolveBodyCopyQueue} from "../frontend/model-unity-material.js";

test("Unity inherits stock queues only when the material requests the shader default",()=>{
  const draw=Object.freeze({queue:2000,zTest:4,src:5,dst:10});
  for(const [shader,queue] of [["Shader Forge/main_alpha",3040],["Shader Forge/main_item",2450],
    ["Shader Forge/main_skin",2350],["toon_nose_lod0",3000]]){
    const source={shader,queue:-1};
    assert.deepEqual(unityDrawState(draw,source,0),{...draw,queue});
    for(const special of [{queue:3500},{queue:0},{queue:undefined},{game:"kks"},{shader:"Mod/Alpha"},
      {insideFringe:true},{copied:true},{makerQueue:2474},{fringeMask:true}]){
      assert.equal(unityDrawState(draw,{...source,...special},0),draw);
    }
    for(const eye of [1,2])assert.equal(unityDrawState(draw,source,eye),draw);
  }
});

test("equal-depth garment skin patches resolve before their original body",()=>{
  const draw=Object.freeze({queue:2350,zTest:4,write:0});
  const body=Object.freeze({name:"cf_m_body",main:0,draw,depthWrite:true,blend:false});
  const copy={...body,name:"DoNotEdit_cf_m_body"};
  const source={shader:"Shader Forge/main_skin",queue:-1};
  const patch={...copy};
  resolveBodyCopyQueue(body,patch,source);
  assert.deepEqual(patch.draw,{...draw,queue:2349});
  assert.equal(body.draw,draw);
  for(const changes of [{queue:2350},{explicitQueue:true},{makerQueue:2350},{edited:new Set(["shader"])},{shader:"Mod/Skin"},{copied:true}]){
    const other={...copy};
    resolveBodyCopyQueue(body,other,{...source,...changes});
    assert.equal(other.draw,draw);
  }
  for(const changes of [{name:"stock"},{main:1},{blend:true},{depthWrite:false},{draw:{...draw,queue:2450}},{draw:{...draw,write:1}}]){
    const other={...copy,...changes},before=other.draw;
    resolveBodyCopyQueue(body,other,source);
    assert.equal(other.draw,before);
  }
});
