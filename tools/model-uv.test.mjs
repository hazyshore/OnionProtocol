import {test} from "node:test";
import assert from "node:assert/strict";
import {traceUV,uvSize,containsUV,texturePoint} from "../frontend/model-uv.js";

function mesh(points,indices,groups){
  const uv={count:points.length,getX:i=>points[i][0],getY:i=>points[i][1]};
  return {geometry:{attributes:{uv},index:indices&&{array:indices},groups}};
}
function trace(bindings,options={}){
  const lines=[];
  const count=traceUV({bindings,transform:[1,1,0,0],...options},(...line)=>lines.push(line));
  assert.equal(count,lines.length);
  return lines;
}
test("UV wireframe respects renderer, submesh, lining ranges and shared edges",()=>{
  const a=mesh([[0,0],[1,0],[0,1],[1,1],[.1,.2]],[0,1,2,0,1,4,2,1,3],[
    {start:0,count:3,materialIndex:1},{start:3,count:3,materialIndex:0},
    {start:6,count:3,materialIndex:1,lining:true}
  ]);
  const b=mesh([[0,0],[1,0],[.5,.5]]);
  const bindings=[{mesh:a,index:1},{mesh:b,index:0}];
  assert.deepEqual(trace(bindings,{meshes:[a]}),[
    [0,1,1,1],[1,1,0,0],[0,0,0,1],[1,1,1,0],[1,0,0,0]
  ]);
  assert.equal(trace(bindings).length,8);
  assert.equal(trace([{mesh:b,index:1}]).length,0);
});
test("UV transform is applied before flipping V for the original PNG",()=>{
  const a=mesh([[0,0],[1,0],[1,1]]);
  assert.deepEqual(trace([{mesh:a,index:0}],{transform:[-.5,.5,.75,.25]}),[
    [.75,.75,.25,.75],[.25,.75,.25,.25],[.25,.25,.75,.75]
  ]);
});
test("repeat copies the original edge into both tiles without bridging the seam",()=>{
  const a=mesh([[.75,0],[1.25,0],[1,.5]]);
  const bindings=[{mesh:a,index:0}];
  assert.deepEqual(trace(bindings).slice(0,2),[[.75,1,1.25,1],[-.25,1,.25,1]]);
  assert.equal(trace(bindings,{wrapU:1}).length,3);
  assert.throws(()=>trace(bindings,{transform:[4096,1,0,0]}),/重复次数/);
  assert.equal(trace([{mesh:{},index:0}]).length,0);
});
test("UV export keeps original aspect and supports 4K without upscaling by default",()=>{
  assert.deepEqual(uvSize(512,1024,0),[512,1024]);
  assert.deepEqual(uvSize(512,1024,4096),[2048,4096]);
  assert.deepEqual(uvSize(1024,256,2048),[2048,512]);
});

test("pose picks match only the selected renderer and slot and use the open texture's ST",()=>{
  const a=mesh([[0,0],[1,0],[0,1]]),b=mesh([[0,0],[1,0],[0,1]]);
  const source={bindings:[{mesh:a,index:0},{mesh:b,index:0}],meshes:[a],transform:[-.5,.5,.75,.25]};
  const hit={mesh:a,index:0,uv:[.25,.5]};
  const point=texturePoint(source,hit);
  assert.deepEqual(point,[.625,.5]);
  assert.equal(containsUV(source,point),true);
  assert.equal(containsUV(source,[.25,.75]),false);
  assert.equal(texturePoint(source,{...hit,index:1}),null);
  assert.equal(texturePoint(source,{...hit,mesh:b}),null);
  assert.equal(texturePoint(source,null),null);
});
test("reverse lookup checks repeated islands, negative tiles and triangle interiors",()=>{
  const a=mesh([[.75,0],[1.25,0],[1,.5]]);
  const source={bindings:[{mesh:a,index:0}],transform:[1,1,-2,0]};
  const point=texturePoint(source,{mesh:a,index:0,uv:[1.125,.125]});
  assert.deepEqual(point,[.125,.125]);
  assert.ok(containsUV(source,point));
  assert.ok(containsUV(source,[.875,.125]));
  assert.ok(!containsUV(source,[.5,.1]));
  assert.ok(!containsUV({...source,wrapU:1},point));
  assert.ok(!containsUV({...source,transform:[0,1,0,0]},[0,.1]));
});
