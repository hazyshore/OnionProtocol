import {test} from "node:test";
import assert from "node:assert/strict";
import {defaults,pluginRows,preparePreview} from "../frontend/model-plugins.js";
import {unityMaterial} from "../frontend/model-unity-material.js";
import {createShading} from "../frontend/model-shading.js";
import {applyAccessoryPhysics,applyDistributions} from "../frontend/model-compat.js";

test("accessory records bind to the exact slot, file and component without mutating the packet",()=>{
  const root={file:"CAB",component:"12345678901234567890",name:"strand",curves:{2:[[0,.5,0,0],[1,1,0,0]]}};
  const profile={identity:["accessory",21,"path","bundle","asset",root.file,root.component],axis:1,
    bones:[{parent:-1,parameters:[.1,.2,.4,.5,0]},{parent:0,parameters:[.2,.3,.5,.6,0]}]};
  const mesh=(slot,file)=>({previewPart:{role:"accessory",partIndex:slot},liveSkin:{dynamics:[{...profile,
    identity:["accessory",slot,"path","bundle","asset",file,root.component]}]}});
  const items=[mesh(21,"CAB"),mesh(22,"CAB"),mesh(21,"other"),mesh(21,"CAB")];
  const edits=[{name:"strand",slot:21,weight:0,axis:0,values:{2:.7}},{name:"missing",slot:21,weight:.9}];
  const packet=items[0].liveSkin;
  assert.equal(applyAccessoryPhysics(items,edits,[root]),1);
  const chain=i=>items[i].liveSkin.dynamics[0];
  assert.deepEqual(chain(0).bones[0].parameters,[.1,.2,.35,.5,0]);
  assert.deepEqual(chain(3).bones[1].parameters,[.2,.3,.7,.6,0]);
  assert.equal(chain(0).previewAxis,0);
  assert.equal(chain(0).previewWeight,0);
  assert.equal(chain(1).previewWeight,undefined);
  assert.equal(chain(2).previewWeight,undefined);
  assert.equal(packet.dynamics[0].previewWeight,undefined);
  assert.equal(applyDistributions([items[0]],[{slot:21,path:"strand",values:{0:.3}}]),1);
  assert.equal(chain(0).previewWeight,0);
});
test("nested accessory roots split only the verified palette and DBDE overrides DBE without doubling a curve",()=>{
  const parent={identity:["accessory",20,"path","bundle","asset","CAB","17"],
    bones:[-1,0,1,2,0].map(parent=>({parent}))};
  const skin={dynamics:[parent],dynamicBindings:{3:[0,"hair:1"],4:[0,"hair:3"],5:[0,"hair:4"]}};
  const item={source:{file:"CAB",pathId:"42"},rendererSource:{file:"CAB",pathId:"12"},
    previewPart:{role:"accessory",partIndex:20},liveSkin:skin};
  const wrong={...item,rendererSource:{file:"CAB",pathId:"99"}};
  const roots=[{component:"18",parent:"17",file:"CAB",name:"Child",parameters:[.5,.6,.7,1,.02],
    slots:[{renderer:"12",mesh:"42",index:3}],curves:{0:[[0,.5,0,0],[1,1,0,0]]}}];
  const data=[{name:"Child",slot:20,axis:3,weight:.8,values:{0:.4}}];
  assert.equal(applyAccessoryPhysics([wrong,item],data,roots),1);
  assert.equal(wrong.liveSkin.dynamics.length,1);
  assert.equal(skin.dynamics.length,1);
  assert.deepEqual(item.liveSkin.dynamicBindings,{3:[1,"hair:0"],4:[1,"hair:2"],5:[0,"hair:4"]});
  const child=item.liveSkin.dynamics[1];
  assert.deepEqual(child.bones.map(b=>b.parent),[-1,0,1]);
  assert.equal(child.bones[0].parameters[0],.2);
  assert.deepEqual(child.follow,{key:JSON.stringify(parent.identity),node:1});
  assert.equal(applyDistributions([item],[{slot:20,path:"parent/Child",clearAxis:true,curves:{0:[[0,.25,0,0]]}}]),1);
  const final=item.liveSkin.dynamics[1];
  assert.equal(final.previewAxis,0);assert.equal(final.previewWeight,.8);
  assert.equal(final.bones[0].parameters[0],.1);
});
test("plugin panel distinguishes active clothing fit from missing and disabled accessory physics",()=>{
  const card={compatibility:{fit:{source:"上衣",advanced:true,applied:true},accessoryPhysics:[{slot:21}],boneRoots:[{}]}};
  const rows=pluginRows(card,{...viewer,compatStats:{accessoryPhysics:1}},defaults);
  assert.match(rows.find(x=>x.key==="fit").label,/高级/);
  assert.match(rows.find(x=>x.key==="accessoryPhysics").label,/1 \/ 1/);
  assert.equal(preparePreview(card,{...defaults,accessoryPhysics:false}).compatibility.accessoryPhysics,null);
});

const info={hasMaterialEdits:true,overlays:{FaceOver:"face"},boneCount:3,
  objImport:{meshes:[{}]},hairAccessories:{5:{match:true,gloss:false,outline:[.1,.2,.3,1]}},
  hairColors:[[.3,.6,.9,1]],notes:["source"]};
const viewer={materialReport:{matched:4,total:7},objStats:{meshes:1},hairSlots:1};

test("KSOX face and body underlays switch independently and leave upper layers intact",()=>{
  const card={overlays:{FaceUnder:"a",BodyUnder:"b",FaceOver:"c",BodyOver:"d",EyeOverL:"e"}};
  const state={...defaults,faceUnder:false};
  const next=preparePreview(card,state);
  assert.deepEqual(next.overlays,{BodyUnder:"b",FaceOver:"c",BodyOver:"d",EyeOverL:"e"});
  assert.equal(preparePreview(card,{...defaults,bodyUnder:false}).overlays.FaceUnder,"a");
  assert.equal(preparePreview(card,defaults).overlays.BodyUnder,"b");
  const rows=pluginRows(card,{...viewer,compatStats:{skinUnderlays:{BodyUnder:"atlas"}}},state);
  assert.equal(rows.find(r=>r.key==="faceUnder").active,false);
  assert.match(rows.find(r=>r.key==="bodyUnder").label,/合成/);
  assert.ok(!pluginRows(card,viewer,{...defaults,overlays:false}).some(r=>r.key==="bodyUnder"));
});

test("preview adapters are independent and do not mutate the original packet or next card",()=>{
  const state={...defaults,materials:false,hair:false,objects:false};
  const preview=preparePreview(info,state);
  assert.equal(preview.useOverlays,true);
  assert.equal(preview.objImport,null);
  assert.equal(preview.hairAccessories,null);
  preview.notes.push("temporary");
  assert.deepEqual(info.notes,["source"]);
  assert.deepEqual(pluginRows(info,viewer,state).map(r=>r.active),[false,true,false,true,false]);
  assert.ok(pluginRows(info,viewer,defaults).every(r=>r.active));
  assert.ok(pluginRows({},viewer,defaults).every(r=>!r.available&&!r.active));
});

test("a rig fallback is reported as inactive even if ABMX was requested",()=>{
  const row=pluginRows({...info,boneFallback:true},viewer,defaults).find(r=>r.key==="bones");
  assert.equal(row.active,false);
  assert.match(row.label,/回退/);
});

test("hair settings apply to matching accessory slots only and preserve explicit material edits",async t=>{
  const shading=createShading(new Map(),info,{});
  t.after(()=>shading.dispose());
  const source={id:"strand",name:"strand",shader:"Shader Forge/main_hair",
    textures:[],colors:{_Color:[1,1,1,1]},floats:{_specular:.75}};
  const load=async(slot,mat=source)=>{
    const material=await shading.material(mat,{role:"accessory",partIndex:slot});
    const shader={uniforms:{},vertexShader:"#include <uv_vertex>",fragmentShader:"#include <opaque_fragment>"};
    material.onBeforeCompile(shader);
    return [material.color,shader.uniforms.opHairPower?.value];
  };
  const [tint,power]=await load(5);
  assert.ok(tint.r<tint.g && tint.g<tint.b);
  assert.equal(power,0);
  assert.equal((await load(4))[1],.75);
  const [edited,gain]=await load(5,{...source,id:"edit",edited:new Set(["_Color","_specular"])});
  assert.equal(edited.r,1);
  assert.equal(gain,.75);
  assert.equal((await load(5,{...source,id:"ornament",shader:"Shader Forge/main_opaque"}))[0].r,1);
  assert.equal(shading.hairSlots.size,1);
});
test("historical captures never enter the default material path",()=>{
  const card={...info,maker:[{queue:3010}]};
  assert.equal(preparePreview(card,defaults).maker,null);
  assert.equal(preparePreview(card,{materials:true}).maker,null);
  assert.equal(preparePreview(card,{...defaults,maker:true}).maker,card.maker);
  assert.equal(preparePreview(card,{...defaults,maker:true,materials:false}).maker,null);
  assert.equal(pluginRows(card,viewer,defaults).find(x=>x.key==="maker").active,false);
});

test("ChaAlphaMask follows the owning garment, composes with tops and respects ME overrides",async t=>{
  const info={game:"kk",compatibility:{bodyMasks:{5:"coverage-cha-5",6:"coverage-cha-6"}}};
  const source={id:"skin",name:"cf_m_body",shader:"Shader Forge/main_skin",
    textures:[],colors:{_Color:[1,1,1,1]},floats:{_alpha_a:0,_alpha_b:0}};
  const load=async(data,material=source)=>{
    const images=new Map([["me:3",{id:"me:3",textureId:"me:3"}]]);
    const shading=createShading(images,data,{},true,1,image=>({width:8,height:8,index:{"me:3":3,"coverage-cha-5":5,"coverage-cha-6":6,"coverage-BodyMask":10}[image.textureId]}));
    t.after(()=>shading.dispose());
    const mat=await shading.material(material,{role:"body",partIndex:0});
    return unityMaterial(mat,material,0,map=>map?.image?.index??-1);
  };
  const active=await load(preparePreview(info,{}));
  assert.equal(active.mask,5);
  assert.equal(active.garmentBit,32);
  assert.deepEqual(active.channels,[1,0]);
  assert.deepEqual(active.bodyMasks,[64,6]);
  assert.equal((await load(preparePreview(info,{coverage:false}))).mask,-1);
  const top=await load({...info,compatibility:{...info.compatibility,coverage:{BodyMask:"coverage-BodyMask"}}});
  assert.equal(top.mask,10);
  assert.deepEqual(top.bodyMasks,[32,5,64,6]);
  const manual=await load(info,{...source,edited:new Set(["_AlphaMask"]),textures:[{property:"_AlphaMask",texture:"me:3"}]});
  assert.equal(manual.mask,3);
  assert.equal(manual.bodyMasks,undefined);
});
