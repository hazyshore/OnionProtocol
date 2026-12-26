import test from "node:test";
import assert from "node:assert/strict";
import {unityDrawState} from "../frontend/model-unity-material.js";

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
