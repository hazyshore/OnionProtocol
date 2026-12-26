import {test} from "node:test";
import assert from "node:assert/strict";
import {azNames,azProfile} from "../frontend/model-az-profiles.js";
import {previewMaterial,shaderFamily} from "../frontend/model-materials.js";

const base={id:"id",shader:"Shader Forge/main_item",textures:[{property:"_MainTex",texture:"card"}],floats:{},colors:{},queue:-1};
test("AZ catalog keeps all four groups and native shader defaults for both editions",()=>{
  assert.equal(new Set(azNames).size,26);
  for (const game of ["kk","kks"])for(const shader of azNames){
    const p=azProfile(shader,game);
    assert.ok(p.textures.includes("_MainTex"));
    assert.ok(p.queue>=1000&&p.queue<=5000);
    assert.equal(shaderFamily(shader),"AZ");
    const m=previewMaterial({...base,game},[{kind:"shader",shader}]);
    assert.equal(m.shader,shader);
    assert.equal(m.queue,p.queue);
    assert.equal(m.textures[0].texture,"card");
    assert.deepEqual(m.shaderDefaults,[]);
    for(const [k,v] of Object.entries(p.defaults))assert.deepEqual((Array.isArray(v)?m.colors:m.floats)[k],v);
  }
});
test("ME overrides survive a legacy AZ shader change, including zero and queue",()=>{
  for(const shader of ["Az/StandardCutoff","Az/StandardAlpha","Az/StandardAlphaAlt"]){
    const m=previewMaterial(base,[{kind:"float",property:"_Cutoff",value:[0]},
      {kind:"shader",shader,queue:3104},{kind:"color",property:"_BaseColor",value:[.3,.4,.5,0]},
      {kind:"texture",property:"_MainTex",scale:[2,3],offset:[0,.5]}]);
    assert.equal(m.floats._Cutoff,0);assert.equal(m.queue,3104);
    assert.deepEqual(m.colors._BaseColor,[.3,.4,.5,0]);
    assert.deepEqual(m.textures[0].scale,[2,3]);assert.deepEqual(m.textures[0].offset,[0,.5]);
  }
  assert.equal(shaderFamily("Az/StandardDebug"),"fallback");
  assert.equal(azProfile("Az/Unknown"),undefined);
  assert.equal(base.shader,"Shader Forge/main_item");
});
