import {test} from "node:test";
import assert from "node:assert/strict";
import {figureBounds,gradeFrame,coverHair} from "../frontend/model-cover.js";

test("game cover fits off-center silhouettes and excludes floor shadow",()=>{
 const bytes=new Uint8ClampedArray(12*10*4);
 const alpha=(x,y,n)=>bytes[4*(12*y+x)+3]=n;
 alpha(0,9,60);
 assert.equal(figureBounds(bytes,12,10),null);
 alpha(2,1,255);alpha(7,8,160);
 assert.deepEqual(figureBounds(bytes,12,10),{x:2,y:1,w:6,h:8});
});

test("stock frame grading preserves transparency and converts only visible colors",()=>{
 const px=new Uint8ClampedArray([30,40,50,0,128,128,128,160]);
 gradeFrame(px,true);
 assert.deepEqual([...px],[30,40,50,0,188,188,188,160]);
 const pink=new Uint8ClampedArray([238,92,121,255]);
 gradeFrame(pink,false);
 assert.equal(pink[3],255);
 assert.ok(pink[0]>pink[2]&&pink[2]>pink[1]);
});

test("cover model suppresses accessory hairstyles but keeps hats and actual garments",()=>{
 const make=(object,meshName,shader,categoryNo=121)=>({object,bindings:[{part:{role:"accessory",categoryNo},source:{shader},meshName}]});
 assert.equal(coverHair(make(2,"M_Hair","custom")),true);
 assert.equal(coverHair(make(2,"Bangs","KKLT/HairFront")),true);
 assert.equal(coverHair(make(2,"Bonnet","Shader Forge/main_item")),false);
 assert.equal(coverHair(make(2,"Chair","Shader Forge/main_item")),false);
 assert.equal(coverHair(make(1,"hair","KKLT/Hair")),false);
});
