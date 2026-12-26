import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";

const window={};
runInNewContext(readFileSync(new URL("../frontend/model-axis.js",import.meta.url),"utf8"),{window});
const {project,views}=window.onionViewAxis;

test("each axis preset turns its signed arrow toward the front position",()=>{
  const front={x:0,y:0,depth:1};
  for(const [index,pair] of [["front","back"],["side","left"],["top","bottom"]].entries()){
    for(const [negative,name] of pair.entries()){
      const dir=project(...views[name])[index];
      for(const key of ["x","y","depth"])
        assert.ok(Math.abs(dir[key]*(negative?-1:1)-front[key])<.002,name);
    }
  }
});

test("orbit is orthonormal in camera space, with true foreshortening and Z up",()=>{
  const [x,y,z]=project(.2,.35);
  assert.ok(x.x<0&&x.y>0&&x.depth>.9);
  assert.ok(y.x>.95&&y.y>0);
  assert.ok(z.x===0&&z.y<-.9);
  for(let i=-36;i<=36;i++)for(let j=-18;j<=18;j++){
    const basis=project(i*Math.PI/36,j*Math.PI/36);
    for(let k=0;k<3;k++){
      const {x,y,depth}=basis[k];
      assert.ok(Math.abs(Math.hypot(x,y,depth)-1)<1e-8);
      const next=basis[(k+1)%3];
      assert.ok(Math.abs(x*next.x+y*next.y+depth*next.depth)<1e-8);
    }
  }
});
