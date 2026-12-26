import {test} from "node:test";
import assert from "node:assert/strict";
import {sections,sculptChanges} from "../frontend/model-sculpt.js";

test("KK/KKS Custom indices correspond to the maker groups",()=>{
 const labels=k=>sections[k].flatMap(([,s])=>s.split(" "));
 const face=labels("face"),body=labels("body");
 assert.equal(face.length,52);assert.equal(body.length,44);
 assert.deepEqual([face[0],face[19],face[33],face[51],body[0],body[14],body[43]],
  ["面部宽度","眉毛上下","眼睛角度","耳朵下部形状","身高","肩部宽度","前臂"]);
});
test("draft leaves authored precision and untouched accessory slots alone",()=>{
 const base={face:[.233333333,1.25],body:[.4999],slots:[{type:123,source:0,index:0,id:5}]};
 const state=structuredClone(base);
 assert.deepEqual(sculptChanges(base,state),{shapes:[],slots:[]});
 state.face[1]=.36;
 state.slots.push({...state.slots[0],index:1});
 assert.deepEqual(sculptChanges(base,state),{shapes:[{area:"face",index:1,value:.36}],slots:[{type:123,source:0,index:1,id:5}]});
 assert.equal(base.slots.length,1);
 assert.equal(base.face[1],1.25);
});
