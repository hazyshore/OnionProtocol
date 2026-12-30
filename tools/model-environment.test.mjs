import {test} from "node:test";
import assert from "node:assert/strict";
import {garmentMaskBit,hiddenGarments,environment,partGroup,createPartGroups,previewGamut} from "../frontend/model-environment.js";

test("auto output follows the display in game style and keeps manual choices",()=>{
  const gl={drawingBufferColorSpace:"srgb"};
  assert.equal(previewGamut(gl,"auto",true),"display-p3");
  assert.equal(previewGamut(gl,"auto",false),"srgb");
  assert.equal(previewGamut(gl,"display-p3",false),"display-p3");
  assert.equal(previewGamut(gl,"srgb",true),"srgb");
});

test("output reports the actual buffer space when P3 is unavailable",()=>{
  for (const gl of [{},Object.freeze({drawingBufferColorSpace:"srgb"}),
    {get drawingBufferColorSpace(){return "srgb"},set drawingBufferColorSpace(v){}}]) {
    assert.equal(previewGamut(gl,"auto",true),"srgb");
  }
});

test("daylight is neutral, dusk is warm and night is cool with a continuous transition",()=>{
  const day=environment(), dusk=environment(.5), night=environment(1);
  assert.deepEqual(day.key,[1,1,1]);
  assert.deepEqual(day.fill,[1,1,1]);
  assert.equal(day.background,"");
  assert.ok(dusk.key[0]>dusk.key[2]);
  assert.ok(night.key[2]>night.key[0]);
  assert.ok(night.fill.every(v=>v<1));
  for (const field of ["key","fill"]) {
    assert.ok(environment(.5-1e-6)[field].every((v,i)=>Math.abs(v-dusk[field][i])<1e-5));
    assert.deepEqual(environment(.5,1.5)[field],dusk[field].map(x=>x*1.5));
  }
});

test("background comparisons keep the key, fill and light angle unchanged",()=>{
  for (const time of [0,.25,.5,.75,1]) {
    const base=environment(time,.84);
    const custom={css:"linear-gradient(120deg,#164374,#e2ebfc)",backdrop:.6};
    assert.deepEqual(environment(time,.84,custom),{...base,background:custom.css,backdrop:.6});
    for(const [mode,backdrop] of [["navy",0],["gray",.5],["scene",.5]]) {
      const fixed=environment(time,.84,mode);
      if(mode==="scene")assert.equal(fixed.background,"");
      assert.deepEqual(fixed.key,base.key);
      assert.deepEqual(fixed.fill,base.fill);
      assert.equal(fixed.height,base.height);
      assert.equal(fixed.backdrop,backdrop);
      assert.equal(fixed.background,environment(0,1,mode).background);
    }
  }
  assert.ok(environment(0).backdrop>environment(.5).backdrop);
  assert.ok(environment(.5).backdrop>environment(1).backdrop);
});

test("garment groups separate composite jackets, hair accessories and either shoe slot",()=>{
  assert.equal(partGroup({role:"clothesPart",categoryNo:210}),"top");
  assert.equal(partGroup({role:"clothesPart",categoryNo:211}),"jacket");
  assert.equal(partGroup({role:"clothesPart",categoryNo:212}),"decoration");
  assert.equal(partGroup({role:"accessory",categoryNo:212}),"decoration");
  assert.equal(partGroup({role:"accessory",categoryNo:211}),"jacket");
  for(const partIndex of [7,8]) assert.equal(partGroup({role:"clothes",partIndex}),"shoes");
  assert.equal(partGroup({role:"accessory",categoryNo:111}),"socks");
  assert.equal(partGroup({role:"accessory",categoryNo:122,asset:"abc_hair"}),"hair");
  assert.equal(partGroup({role:"accessory",categoryNo:122,asset:"abc_ribbon"}),"accessories");
  assert.equal(partGroup({role:"head"}),undefined);
  assert.equal(partGroup({role:"body"}),undefined);
});

test("group toggle remembers a mixed selection and reset respects trial hairstyle defaults",()=>{
  const parts=createPartGroups();
  const a={visible:true}, b={visible:true}, original={visible:false};
  parts.add({role:"accessory",categoryNo:121},a);
  parts.add({role:"accessory",categoryNo:128},b);
  parts.add({role:"hair"},original);
  assert.equal(parts.state("shoes"),null);
  assert.equal(parts.state("accessories"),"true");
  b.visible=false;
  assert.equal(parts.state("accessories"),"mixed");
  parts.toggle("accessories");
  assert.equal(parts.state("accessories"),"false");
  parts.toggle("accessories");
  assert.ok(a.visible&&!b.visible);
  parts.toggle("hair");
  assert.ok(original.visible);
  parts.reset();
  assert.ok(a.visible&&b.visible&&!original.visible);
});

test("Unity coverage follows the owning layer across toggle, partial visibility and reset",()=>{
  const parts=createPartGroups(),shirt={visible:true},sleeves={visible:true},lining={visible:true};
  parts.add({role:"clothesPart",categoryNo:210},shirt);
  parts.add({role:"clothesPart",categoryNo:210},sleeves);
  parts.add({role:"clothesPart",categoryNo:211},{visible:true});
  parts.add({role:"clothes",partIndex:2},lining);
  parts.add({role:"clothes",partIndex:1},{visible:true});
  assert.equal(hiddenGarments(parts),0);
  shirt.visible=false;assert.equal(hiddenGarments(parts),0);
  parts.toggle("jacket");parts.toggle("top");
  assert.equal(hiddenGarments(parts),garmentMaskBit(0));
  assert.equal(lining.visible,true);
  assert.equal(garmentMaskBit(null)|garmentMaskBit(-1)|garmentMaskBit(undefined),0);
  parts.toggle("bottom");assert.equal(hiddenGarments(parts),3);
  parts.toggle("top");assert.equal(hiddenGarments(parts),2);
  parts.reset();assert.equal(hiddenGarments(parts),0);
});
