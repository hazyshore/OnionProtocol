import {test} from "node:test";
import assert from "node:assert/strict";
import {parseCube,pngLut} from "../frontend/model-lut.js";
import {readRecipe} from "../frontend/model-filters.js";

const cube="TITLE \"identity\"\nLUT_3D_SIZE 2 # red first\n"+Array.from({length:8},(_,i)=>[i&1,(i>>1)&1,i>>2].join(" ")).join("\n");
test("LUT imports preserve red-fastest cube order, PNG row origin and slice boundaries",()=>{
  const bytes=parseCube(cube);
  const pixels=[];
  for(const g of [255,0])for(const b of [0,255])for(const r of [0,255])pixels.push(r,g,b,255);
  assert.deepEqual(pngLut(4,2,pixels),bytes);
  const get=(r,g,b)=>[...bytes.slice((g*1024+b*32+r)*3,(g*1024+b*32+r)*3+3)];
  assert.deepEqual(get(31,0,0),[255,0,0]);
  assert.deepEqual(get(0,31,31),[0,255,255]);
  assert.deepEqual(get(4,9,20),[33,74,165]);
  assert.deepEqual([...parseCube("DOMAIN_MAX 2 2 2\n"+cube).slice(-3)],[128,128,128]);
});
test("native and 64-step game LUTs have a common bottom-up RGB24 layout",()=>{
  for(const n of [32,64]){
    const data=new Uint8Array(n**3*4);
    data.set([1,2,3,255],(n-1)*n*n*4);
    data.set([4,5,6,255],(n*n-1)*4);
    const map=pngLut(n*n,n,data);
    assert.deepEqual([...map.slice(0,3)],[1,2,3]);
    assert.deepEqual([...map.slice(-3)],[4,5,6]);
  }
});
test("reject malformed, nonfinite, oversized or truncated LUTs",()=>{
  for(const v of ["",cube.slice(0,-1),cube+"\n1 2 3","DOMAIN_MIN 1 0 0\n"+cube,cube.replace("0 0 0","0 NaN 0"),"LUT_3D_SIZE 256"])assert.throws(()=>parseCube(v));
  assert.throws(()=>pngLut(32,32,[]));
});
test("preset format validates strength, mixing, and embedded custom LUT size",()=>{
  const recipe={format:"onion-lut-1",a:"Lut_Mono",b:"style:4",mix:50,strength:100};
  assert.deepEqual(readRecipe(JSON.stringify(recipe)),recipe);
  for(const change of [{a:""},{mix:-1},{b:{name:"bad",rgb:"AAA"}},{strength:101},{format:"other"}])
    assert.throws(()=>readRecipe(JSON.stringify({...recipe,...change})));
});
