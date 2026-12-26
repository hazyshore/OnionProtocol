import {test} from "node:test";
import assert from "node:assert/strict";
import {accessoryLink,slotColors,slotRows} from "../frontend/model-slot-material.js";

test("a hidden renderer remains selectable beside visible materials in the same accessory slot",()=>{
 const hair={object:2,slot:20,materials:new Set(["2/20/Hair"])};
 const hat={object:2,slot:20,materials:new Set(),dormant:true,hidden:true};
 const group={object:2,slot:20,key:"2/20/Hair",source:{colors:{}}};
 const groups=new Map([[group.key,group]]);
 let object,active;
 const link=accessoryLink({session:{objects:new Map([["hat",hat],["hair",hair]]),groups},
  inspector:{choose(o,k){object=o;active=groups.get(k)},toggle(o){o.hidden=!o.hidden}},
  locked:()=>false,current:()=>({object,active,source:active?.source})});
 assert.equal(link(20).row.target,hair);
 link(20).choose(0);
 const selected=link(20);
 assert.equal(selected.row.target,hat);
 assert.equal(selected.row.group,null);
 assert.equal(active,undefined);
 selected.toggle();
 assert.equal(hat.hidden,false);
 assert.equal(link(20).row.target,hat);
 selected.choose(1);
 assert.equal(link(20).row.group,group);
});

test("slot 21 keeps its exact renderer and submaterial even when another slot has identical names",()=>{
 const source={shader:"Shader Forge/main_hair",colors:{_Color:[1,1,1,.35],_Color2:[1,1,1,1]}};
 const groups=new Map(),objects=new Map();
 for(const slot of [2,20,201]){
  const target={object:2,slot,name:"Hair",materials:new Set()};
  objects.set(slot,target);
  for(const name of ["front","pin"]){
   const key="2/"+slot+"/"+name;
   groups.set(key,{key,object:2,slot,source});
   target.materials.add(key);
  }
 }
 const session={groups,objects};
 assert.deepEqual(slotRows(session,20).map(r=>r.group.key),["2/20/front","2/20/pin"]);
 assert.equal(slotRows(session,0).length,0);
 let object,active,edit;
 const link=accessoryLink({session,inspector:{choose(o,k){object=o;active=groups.get(k)}},
  locked:()=>false,hex:()=>"#ffffff",current:()=>({object,active,source,delta:()=>edit}),
  update(k,v){edit=v}});
 const a=link(20);
 assert.equal(active.key,"2/20/front");
 a.choose(1);assert.equal(active.key,"2/20/pin");
 a.colors[0].set("#ff0000");assert.equal(edit,undefined);
 const b=link(20);b.colors[0].set("#ff0000");
 assert.deepEqual(edit.value,[1,0,0,.35]);
 assert.equal(b.colors[0].changed,true);
 b.colors[0].reset();assert.equal(edit,null);
});
test("quick colors honour the saved spelling and ignore non-colour vectors",()=>{
 const colors={_Color:[1,1,1,1],_LiquidTiling:[0,0,1,1],_ShadowColor:[1,1,1,1],_shadowcolor:[0,0,0,1]};
 assert.deepEqual(slotColors({shader:"main_hair",colors,edited:new Set(["_shadowcolor"])}),[["_Color","发色"],["_shadowcolor","阴影"]]);
 assert.deepEqual(slotColors({shader:"flat",colors:{}}),[]);
 assert.deepEqual(slotColors({shader:"Shader Forge/main_hair",edited:new Set(["_MainTex"]),
   textures:[{property:"_MainTex",texture:"card"}],colors:{_Color:[1,1,1,1],_Color2:[1,1,1,1],_Color3:[1,1,1,1]}}),[["_Color","发色"]]);
});
