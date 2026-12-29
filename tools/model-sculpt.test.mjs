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

test("衣装可以和捏脸同一份草稿提交，整套含空槽，单件不误清空",async()=>{
 const {garmentFromCard}=await import("../frontend/model-assembly.js");
 const base={face:[.5],slots:[],outfit:Array(9).fill(null)};
 const source={ids:[1,4,0,0,0,6,7,8,9],token:"version"};
 const state=structuredClone(base);
 state.face[0]=.62;
 state.outfit=garmentFromCard("one.png",source,-1);
 assert.equal(state.outfit.length,9);
 assert.equal(state.outfit[2].id,0);
 assert.throws(()=>garmentFromCard("two.png",source,2),/保留原部件/);
 state.outfit[1]=garmentFromCard("two.png",source,1)[0];
 state.outfit[8]={index:8,id:1,guid:"local",name:"display-only"};
 state.outfit[0]=null;
 const d=sculptChanges(base,state);
 assert.equal(d.garments.length,8);
 assert.deepEqual(d.garments[0],{index:1,path:"two.png",id:4,token:"version"});
 assert.deepEqual(d.garments.at(-1),{index:8,id:1,guid:"local"});
 assert.deepEqual(d.shapes,[{area:"face",index:0,value:.62}]);
 assert.deepEqual(d.slots,[]);
});

test("发型、饰品和衣装独立保存，饰品优先填空槽",async()=>{
 const {firstFreeSlot,importedPart}=await import("../frontend/model-assembly-parts.js");
 const base={face:[.2],slots:[{index:0,type:123},{index:1,type:120}]};
 const state=structuredClone(base);
 assert.equal(firstFreeSlot(state.slots),1);
 assert.equal(firstFreeSlot(Array(512).fill({type:123})),-1);
 const source={outfit:2,token:"src"};
 state.slots[1]={index:1,type:121,id:57,source:-1,import:importedPart("source.png",source,5)};
 state.hairEdits=[null,{index:1,label:"前发",id:4,import:importedPart("source.png",source,1)},null,{index:3,id:0}];
 const changes=sculptChanges(base,state);
 assert.equal(changes.slots[0].import.index,5);
 assert.equal(changes.slots[0].index,1);
 assert.deepEqual(changes.hair,[{index:1,id:4,import:{index:1,path:"source.png",outfit:2,token:"src"}},{index:3,id:0}]);
 assert.equal(changes.garments,undefined);
 assert.equal(firstFreeSlot(state.slots),2);
});

test("添加物体优先使用空饰品槽，满槽时扩展，不覆盖已有饰品",async()=>{
 const {itemTarget}=await import("../frontend/model-part-library.js");
 const ctx={state:{slots:[{type:121},{type:120},{type:122}]}};
 const asset={type:123,id:25,guid:"pack"};
 assert.deepEqual(itemTarget(asset,7,ctx),{object:2,slot:1,label:"饰品槽 02"});
 ctx.state.slots=Array(20).fill({type:121});
 assert.equal(itemTarget(asset,8,ctx).slot,20);
 ctx.state.slots=Array(512).fill({type:123});
 assert.throws(()=>itemTarget(asset,7,ctx),/已满/);
});

test("鞋子只能替换指定的室内或室外鞋，两双鞋编号相同也按 GUID 区分",async()=>{
 const {itemTarget}=await import("../frontend/model-part-library.js");
 const ctx={base:{garments:[0,0,0,0,0,0,0,1,1],hair:[0,0,0,0]},
  state:{slots:[],outfit:[],hairEdits:[]},parts:[{role:"clothes",index:7,name:"布鞋"}],
  info:{materialSlots:{"1/7":{guid:"indoor",id:1},"1/8":{guid:"outdoor",id:1}}}};
 const shoe={type:112,id:1,guid:"INDOOR"};
 assert.deepEqual(itemTarget(shoe,7,ctx),{object:1,slot:7,label:"室内鞋",previous:"布鞋",same:true});
 assert.deepEqual(itemTarget(shoe,8,ctx),{object:1,slot:8,label:"室外鞋",previous:"outdoor",same:false});
 ctx.state.outfit[8]={index:8,guid:"other",id:2,name:"另一双"};
 assert.equal(itemTarget(shoe,8,ctx).previous,"另一双");
 assert.throws(()=>itemTarget(shoe,6,ctx),/室内鞋/);
 assert.equal(itemTarget({type:105},7,ctx).object,1);
 assert.equal(itemTarget({type:103},8,ctx).object,3);
 assert.deepEqual(ctx.state.slots,[]);
});
