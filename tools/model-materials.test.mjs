import {test} from "node:test";
import assert from "node:assert/strict";
import {resolveMaterials,shaderFamily,previewMaterial,useTessellatedFabric} from "../frontend/model-materials.js";
import {createMaterialSession} from "../frontend/model-material-session.js";

const mesh=(role,index)=>({
  name:"Mesh",enabled:true,clothesStates:["normal"],previewPart:{role,partIndex:index},
  materials:["id"],geometry:{groups:[{start:0,count:24,materialIndex:0}]}
});
function packet() {
  return {meshes:[mesh("accessory",2),mesh("accessory",3),mesh("clothesPart",2),mesh("head",0)],
    materials:[{id:"id",name:"Ribbon (Instance)",shader:"Shader Forge/main_opaque",
      textures:[{property:"_MainTex",texture:"original"}],colors:{_Color:[1,1,1,1]},floats:{}}]};
}
const target={name:"Ribbon",object:2,slot:2};
test("removal skips duplicate card overrides, preserves UVs and keeps shared originals",async()=>{
  const raw=packet(),images=new Map();
  const edit={...target,kind:"texture",property:"MainTex",texture:"17",scale:[2,3],offset:[.1,.2]};
  const view=resolveMaterials(raw,images,[edit,{...edit,texture:"18"},
    {...edit,property:"AlphaMask",texture:"19"}]);
  const first=view.meshes[0],source=view.sources.get(first.materials[0]);
  assert.equal(source.textures[0].texture,"me:18");
  const changes=["_MainTex","_AlphaMask"].map(property=>({kind:"texture",property,removeTexture:true}));
  const restored=previewMaterial(source,changes);
  assert.equal(restored.textures[0].texture,"original");
  assert.equal(restored.textures[1].texture,undefined);
  assert.deepEqual(restored.textures[0].scale,[2,3]);
  assert.deepEqual(restored.textures[0].offset,[.1,.2]);
  assert.equal(source.textures[0].texture,"me:18");
  const session=createMaterialSession({material:async()=>({userData:{}}),release(){},outline(){}},()=>{});
  const image={original:async()=>new Blob(["stock"])};
  session.texture=id=>{assert.equal(id,"original");return image;};
  session.register({material:[{userData:{}}]},first,view.sources);
  const group=session.groups.get("2/2/Ribbon"),binding=group.bindings[0];
  await session.apply(group,changes);
  assert.equal(binding.restored.get("_MainTex").image,image);
  assert.equal(binding.restored.get("_AlphaMask"),null);
  await session.apply(group,[]);
  assert.equal(binding.restored,undefined);
  assert.equal(binding.preview.textures[0].texture,"me:18");
  session.dispose();
});
test("only repository glove-slot coats over an existing top are opt-in",()=>{
  const p=packet();
  const coat={...mesh("clothes",4),object:"o_top_coat",liveSkin:{joints:["cf_s_spine03","cf_s_waist01"]}};
  p.meshes=[mesh("clothesPart",0),coat];
  const info={materialSlots:{"1/4":{external:true}}};
  const view=opts=>resolveMaterials(p,new Map(),[],opts);
  assert.equal(view(info).meshes.length,1);
  assert.ok(view(info).report.externalCoat);
  assert.equal(view({...info,externalCoat:true}).meshes.length,2);
  assert.equal(view({}).meshes.length,2);
  coat.object="o_gloves";
  assert.equal(view(info).meshes.length,2);
  coat.object="o_top_coat";
  p.meshes=[coat];
  assert.equal(view(info).meshes.length,1);
});
test("one-piece outfits suppress the separate lower layer but keep their own lower panel",()=>{
  const p=packet(),suit={...mesh("clothes",2),name:"upper"};
  p.meshes=[suit,{...suit,name:"lower"},{...mesh("clothes",3),name:"separate"},mesh("accessory",3)];
  const info={materialSlots:{"1/2":{onePiece:true}}};
  const rows=[{kind:"texture",object:1,slot:3,name:"Ribbon",property:"MainTex",texture:"42"}];
  const shown=resolveMaterials(p,new Map(),rows,info);
  assert.deepEqual(shown.meshes.map(m=>m.name),["upper","lower","Mesh"]);
  assert.equal(shown.diagnostics.inactive,1);
  assert.equal(shown.diagnostics.skipped,0);
  const unlocked={...info,clothingUnlocked:true};
  assert.deepEqual(resolveMaterials(p,new Map(),rows,unlocked).meshes.map(m=>m.name),
    ["upper","lower","separate","Mesh"]);
  p.meshes[2].enabled=false;
  assert.equal(resolveMaterials(p,new Map(),rows,unlocked).meshes.length,3);
  p.meshes[2].enabled=true;
  assert.equal(resolveMaterials(p,new Map(),rows,{}).meshes.length,4);
  p.meshes=p.meshes.slice(2);
  assert.equal(resolveMaterials(p,new Map(),[],info).meshes.length,2);
});
test("KK studio alpha replacement uses its own depth pass even at an early queue",()=>{
  const p=packet();
  p.materials[0].passState={write:0,queue:2450};
  const edit={...target,kind:"shader",value:"Shader Forge/main_item_studio_alpha",queue:1000};
  const pick=(game,value=edit.value)=>{
    const {sources,meshes}=resolveMaterials(p,new Map(),[{...edit,value}],{game});
    return sources.get(meshes[0].materials[0]);
  };
  assert.equal(pick("kk").passState.write,1);
  assert.equal(pick("kk").queue,1000);
  assert.equal(pick("kks").passState,undefined);
  assert.equal(pick("kk","Unknown").passState,undefined);
  assert.equal(p.materials[0].passState.write,0);
});
test("preview clothing visibility can ignore a hide without disabling maps or exposing other states",()=>{
  const p=packet(),top=p.meshes[2];
  p.meshes.push({...top,clothesStates:["half"]},{...top,enabled:false});
  const hide={kind:"renderer",object:1,slot:0,name:"Mesh",property:"0",value:0};
  const edits=[hide,{...hide,object:2,slot:2},{...hide,name:"missing"},
    {kind:"texture",object:1,slot:0,name:"Ribbon",property:"MainTex",texture:"42"}];
  const saved=resolveMaterials(p,new Map(),edits);
  assert.deepEqual(saved.report.clothingHides,["Mesh"]);
  assert.equal(saved.meshes.length,2);
  const shown=resolveMaterials(p,new Map(),edits,{clothingHides:false});
  assert.equal(shown.meshes.length,3);
  const restored=shown.meshes.find(m=>m.previewPart.role==="clothesPart");
  assert.equal(shown.sources.get(restored.materials[0]).textures[0].texture,"me:42");
  assert.deepEqual(shown.diagnostics.rows.map(r=>[r.indices,r.reason]),[
    [[0],"已关闭卡内服装隐藏设置"],[[2],"找不到同名渲染器"]]);
  assert.equal(resolveMaterials(p,new Map(),edits).meshes.length,2);
});
test("hair defaults respect renderer roles and can be disabled without mutating the packet",()=>{
  const p=packet(),s=p.materials[0];
  const base=[.2,.3,.4,1],decoration=[.9,.8,.7,1];
  s.hairComponent={slot:2,strand:true,baseColor:base,gloss:"shine"};
  const resolve=options=>resolveMaterials(p,new Map(),[],{hairAccessories:options}).sources.get("id");
  const settings={2:{match:true,gloss:true,color:decoration}};
  const a=resolve(settings);
  assert.deepEqual(a.colors._Color,base);
  assert.equal(a.textures.find(t=>t.property==="_HairGloss").texture,"shine");
  assert.equal(resolve(null).textures.length,1);
  assert.deepEqual(resolve(null).colors._Color,[1,1,1,1]);
  s.hairComponent={slot:2,decoration:true};
  assert.deepEqual(resolve(settings).colors._Color2,decoration);
  assert.equal(resolve(settings).textures.length,1);
});
test("unselected absent shoes in KK and KKS retain dormant edit indices",()=>{
  const edits=[7,8,7].map(slot=>({object:1,slot,name:"shoe",kind:"float",property:"alpha",value:.8}));
  const audit=info=>resolveMaterials(packet(),new Map(),edits,info).diagnostics;
  const kk={game:"kk",hasShoeChoice:true,shoes:1};
  assert.equal(audit(kk).inactive,2);
  assert.deepEqual(audit(kk).rows[0].indices,[0,2]);
  assert.equal(audit({...kk,shoes:0}).skipped,2);
  assert.equal(audit({...kk,game:"kks"}).skipped,1);
  assert.equal(audit({}).skipped,3);
});
test("renderer material arrays support copy chains before scoped sequential renames",()=>{
  const p=packet(),m=p.meshes[0];
  p.materials.push({...p.materials[0],id:"other",name:"Other"});
  m.materials.push("other");
  m.geometry.groups.push({start:24,count:12,materialIndex:1});
  const edits=[
    {...target,kind:"copy",value:"A"},
    {...target,name:"A",kind:"copy",value:"B"},
    {...target,name:"A",kind:"rename",renderer:"Mesh",value:"C"},
    {...target,name:"C",kind:"rename",renderer:"Mesh",value:"D"},
    {...target,name:"D",kind:"float",property:"alpha",value:.3},
    {...target,name:"B",kind:"texture",property:"MainTex",texture:"1"}
  ];
  const {meshes,sources,report}=resolveMaterials(p,new Map(),edits);
  assert.equal(report.matched,6);
  const mats=meshes[0].materials.map(id=>sources.get(id));
  assert.deepEqual(mats.slice(2).map(m=>m.name),["D","B"]);
  assert.equal(mats[2].floats._alpha,.3);
  assert.equal(mats[3].floats._alpha,undefined);
  assert.equal(mats[3].textures[0].texture,"me:1");
  assert.deepEqual(meshes[0].geometry.groups.map(g=>g.start),[0,24,24,24]);
  assert.deepEqual(meshes[1].materials,["id"]);
  assert.equal(m.geometry.groups.length,2);
});
test("front hair worn as an accessory inherits the plugin queue before explicit material edits",()=>{
  const p=packet();
  Object.assign(p.materials[0],{shader:"Shader Forge/main_hair_front",queue:2850});
  p.cardMaterialMap={id:"saved"};
  p.cardMaterials=[{id:"saved"}];
  const info={game:"kk",compatibility:{hairShadows:true}};
  function inspect(edits,settings=info){
    const r=resolveMaterials(p,new Map(),edits,settings);
    return r.meshes.map(item=>r.sources.get(item.materials[0]).queue);
  }
  assert.deepEqual(inspect([]),[2475,2475,2850,2850]);
  assert.deepEqual(inspect([{...target,kind:"shader",queue:3001}]),[3001,2475,2850,2850]);
  assert.deepEqual(inspect([],{game:"kk"}),[2850,2850,2850,2850]);
});
test("an explicit empty iris hides only the chosen side and keeps authored overlay passes",()=>{
  const p=packet();
  p.meshes=["cf_Ohitomi_L02","cf_Ohitomi_R02","cf_O_face"].map(name=>({...mesh("head",0),name}));
  const info={emptyPupils:{L:true}};
  assert.deepEqual(resolveMaterials(p,new Map(),[],info).meshes.map(m=>m.name),["cf_Ohitomi_R02","cf_O_face"]);
  assert.equal(resolveMaterials(p,new Map(),[],{...info,overlays:{EyeOverL:"a"}}).meshes.length,3);
  const edit={object:4,slot:0,name:"Ribbon",kind:"texture",property:"MainTex",texture:"7"};
  assert.equal(resolveMaterials(p,new Map(),[edit],info).meshes.length,3);
  assert.equal(resolveMaterials(p,new Map(),[]).meshes.length,3);
});
test("a collapsed accessory stays dormant without poisoning other mesh transforms",()=>{
  const p=packet();
  p.meshes[0].matrix=[0,0,0,0,0,0,0,0,0,0,0,0,2,3,4,1];
  p.meshes[1].matrix=p.meshes[0].matrix.slice();
  p.meshes[1].matrix[0]=p.meshes[1].matrix[5]=p.meshes[1].matrix[10]=1;
  const result=resolveMaterials(p,new Map(),[{...target,kind:"float",property:"alpha",value:1}]);
  assert.equal(result.meshes.length,3);
  assert.equal(result.meshes[0].previewPart.partIndex,3);
  assert.equal(result.diagnostics.inactive,1);
  assert.equal(result.diagnostics.rows[0].reason,"饰品缩放为零");
});
test("converted uniform renderer names respect the saved slot and disabled trim",()=>{
  const p=packet();
  p.meshes=p.meshes.slice(0,2);
  for(const item of p.meshes){item.previewPart.categoryNo=212;item.object="o_top_deco01_a";}
  const result=resolveMaterials(p,new Map(),[{kind:"renderer",object:2,slot:2,name:"CTA_o_top_deco01_a_",property:"0",value:0}]);
  assert.deepEqual(result.meshes.map(m=>m.previewPart.partIndex),[3]);
  assert.equal(result.report.matched,1);
});
test("displaced converted shirt fits over the inner layer with only its own waist trim",()=>{
  const p=packet();
  function garment(role,slot,categoryNo,object){
    const m=mesh(role,slot);
    m.previewPart.categoryNo=categoryNo;
    return {...m,object,liveSkin:{domain:"body"}};
  }
  const inner=garment("clothesPart",0,210,"o_inner_a");
  const outer=garment("accessory",11,105,"o_top_coat_a");
  const trim=garment("accessory",11,105,"cf_o_bot_waist_op01");
  const other=garment("accessory",12,105,"cf_o_bot_waist_op01");
  p.meshes=[inner,outer,trim,other];
  const edits=[[1,0],[2,11],[2,12]].flatMap(([object,slot])=>[
    {kind:"shader",value:"KKUTS_Tess"},
    {kind:"float",property:"TessExtrusionAmount",value:.002},
    {kind:"float",property:"HeightMapScale",value:-.01},
    ...["MainTex","NormalMap","DetailMask","HeightTex"].map(property=>({kind:"texture",property,texture:property}))
  ].map(row=>({...row,object,slot,name:"Ribbon"})));
  const draw=(rows=edits,game="kk")=>resolveMaterials(p,new Map(),rows,{game});
  const {meshes,sources}=draw();
  assert.deepEqual(meshes.map(m=>m.fitOverInner),[undefined,"overlay","waist",undefined]);
  assert.deepEqual(meshes.map(m=>useTessellatedFabric("kk",m,sources.get(m.materials[0]))),[true,true,false,false]);
  assert.equal(outer.fitOverInner,undefined);
  assert.equal(draw(edits,"kks").meshes[1].fitOverInner,undefined);
  for(const key of ["HeightTex","NormalMap","TessExtrusionAmount"])
    assert.equal(draw(edits.filter(e=>e.property!==key)).meshes[1].fitOverInner,undefined);
  assert.equal(draw(edits.map(e=>e.property==="HeightMapScale"?{...e,value:.01}:e)).meshes[1].fitOverInner,undefined);
  inner.enabled=false;
  assert.ok(draw().meshes.every(m=>!m.fitOverInner));
});
test("two cutout shirts replace only automatic top coverage and preserve explicit masks",()=>{
  const p=packet(),body=mesh("body",0),top=mesh("clothes",0),inner=mesh("accessory",12);
  for(const item of [top,inner]){item.previewPart.categoryNo=105;item.liveSkin={domain:"body"};}
  inner.object="o_inner_a";
  p.materials.push({id:"skin",name:"Body",textures:[{property:"_AlphaMask",texture:"stock",previewGarmentSlot:0}]});
  body.materials=["skin"];p.meshes=[top,inner,body];
  const edits=[[1,0],[2,12]].flatMap(([object,slot])=>[
    {object,slot,name:"Ribbon",kind:"texture",property:"MainTex",texture:String(slot)},
    {object,slot,name:"Ribbon",kind:"float",property:"Cutoff",value:.7}
  ]);
  const check=rows=>{
    const r=resolveMaterials(p,new Map(),rows);
    return [r.meshes[0].fitOverInner,r.sources.get(r.meshes[2].materials[0]).textures[0]?.texture];
  };
  assert.deepEqual(check(edits),["shirt",undefined]);
  assert.deepEqual(check(edits.slice(0,2)),[undefined,"stock"]);
  assert.deepEqual(check([...edits,{object:4,slot:0,name:"Body",kind:"texture",property:"AlphaMask",texture:"13"}]),["shirt","me:13"]);
  assert.equal(p.materials[1].textures[0].texture,"stock");
});
test("live edits keep all original properties immutable and use distinct draft maps",()=>{
  const source=packet().materials[0];
  const first={},second={};
  const result=previewMaterial(source,[
    {kind:"texture",property:"_MainTex",bitmap:first,scale:[2,1]},
    {kind:"texture",property:"_NormalMap",bitmap:second,offset:[0,.5]},
    {kind:"float",property:"_ShadowExtend",value:[.3]},
    {kind:"color",property:"_Color",value:[.1,.2,.3,1]},
    {kind:"shader",shader:"Standard",queue:2500}
  ]);
  assert.deepEqual(source,packet().materials[0]);
  assert.equal(result.textures[0].draft.bitmap,first);
  assert.notEqual(result.textures[0].texture,result.textures[1].texture);
  assert.deepEqual(result.textures[0].scale,[2,1]);
  assert.deepEqual(result.textures[1].offset,[0,.5]);
  assert.equal(result.floats._ShadowExtend,.3);
  assert.deepEqual(result.colors._Color,[.1,.2,.3,1]);
  assert.equal(result.shader,"Standard");
  assert.equal(result.queue,2500);
});

test("only the most recent material update can replace a slot, even if loading finishes out of order",async()=>{
  const {sources,meshes}=resolveMaterials(packet(),new Map());
  let finish;
  const disposed=[];
  const session=createMaterialSession({
    material:src=>src.queue===2100?new Promise(resolve=>{finish=resolve;}):{userData:{order:1}},
    release:m=>disposed.push(m),outline(){}
  },()=>{});
  const original={userData:{}};
  const objects=meshes.map(item=>{
    const mesh={material:[original]};
    session.register(mesh,item,sources);
    return mesh;
  });
  const group=session.groups.get("2/2/Ribbon");
  const pending=session.apply(group,[{kind:"shader",queue:2100}]);
  await session.apply(group,[{kind:"shader",shader:"KKUSS",queue:2200}]);
  const latest=objects[0].material[0];
  const stale={userData:{}};
  finish(stale);
  await pending;
  assert.deepEqual(disposed,[stale]);
  assert.equal(objects[0].material[0],latest);
  assert.equal(group.bindings[0].preview.shader,"KKUSS");
  assert.equal(group.bindings[0].preview.queue,2200);
  assert.equal(objects[1].material[0],original);
  await session.apply(group,[]);
  assert.equal(group.bindings[0].preview,group.bindings[0].source);
  assert.equal(objects[0].material[0],original);
  assert.deepEqual(disposed,[stale,latest]);
  session.dispose();
  assert.equal(session.groups.size,0);
});
test("edits stay in the selected slot and copies keep separate overrides",()=>{
  const source=packet(), images=new Map();
  const {meshes,sources,report}=resolveMaterials(source,images,[
    {...target,kind:"copy",value:"Ribbon.MECopy1"},
    {...target,kind:"texture",property:"MainTex",texture:"0",scale:[2,1],offset:[.1,0]},
    {...target,kind:"shader",name:"Ribbon.MECopy1",value:"xukmi/MainAlphaPlus",queue:3000},
    {...target,kind:"float",name:"Ribbon.MECopy1",property:"alpha",value:.4},
    {...target,kind:"color",property:"_Color",value:[.5,.8,.2,1]}
  ]);
  const [first,copy]=meshes[0].materials.map(id=>sources.get(id));
  assert.deepEqual(report,{matched:5,total:5,families:["xukmi"]});
  assert.equal(first.textures[0].texture,"me:0");
  assert.equal(first.textures[0].fallback,"original");
  assert.deepEqual(first.textures[0].scale,[2,1]);
  assert.deepEqual(first.textures[0].offset,[.1,0]);
  // CopyMaterial executes before the texture and colour lists.
  assert.equal(copy.textures[0].texture,"original");
  assert.equal(copy.textures[0].scale,undefined);
  assert.equal(images.get("me:0").textureId,"0");
  assert.deepEqual(first.colors._Color,[.5,.8,.2,1]);
  assert.deepEqual(copy.colors._Color,[1,1,1,1]);
  assert.equal(copy.queue,3000);
  assert.equal(copy.floats._alpha,.4);
  assert.equal(first.floats._alpha,undefined);
  assert.equal(meshes[0].geometry.groups[1].materialIndex,1);
  assert.equal(source.meshes[0].geometry.groups.length,1);
  for(const m of meshes.slice(1)) assert.deepEqual(m.materials,["id"]);
  assert.equal(sources.get("id").textures[0].texture,"original");
});
test("composite clothing maps to slot zero, renderer settings remain local",()=>{
  const {meshes,sources,report}=resolveMaterials(packet(),new Map(),[
    {object:1,slot:0,name:"Ribbon",kind:"shader",value:"KKUSSalpha"},
    {...target,name:"Mesh",kind:"renderer",property:"0",value:0},
    {object:4,slot:0,name:"Mesh",kind:"renderer",property:"2",value:0},
    {...target,slot:100,kind:"float",property:"alpha",value:.8}
  ]);
  assert.equal(meshes.length,3);
  assert.equal(sources.get(meshes[1].materials[0]).shader,"KKUSSalpha");
  assert.equal(meshes[2].receiveShadows,false);
  assert.equal(report.matched,3);
  assert.equal(report.total,4);
});
test("shader selection maps names to fixed profiles",()=>{
  for(const [name,expected] of [["KKUTS","KKUTS"],["KKUSSitem","KKUSS"],["IBL_Shader_alpha","IBL"],
    ["xukmi/SkinPlusReflect","xukmi"],["Shader Forge/main_hair","Unity"],["unknown","fallback"]]){
    assert.equal(shaderFamily(name),expected);
  }
});

test("Unity object names control visibility without counting hidden surfaces as drawn",()=>{
  const source=packet();
  source.meshes[0].object="HairObject";
  const edits=[
    {...target,name:"HairObject",kind:"renderer",property:"0",value:0},
    {...target,kind:"texture",property:"MainTex",texture:"19"},
    {...target,kind:"float",property:"alpha",value:.7,name:"Plane"}
  ];
  const images=new Map();
  const {meshes,report,diagnostics}=resolveMaterials(source,images,edits);
  assert.equal(meshes.length,3);
  assert.equal(report.matched,1);
  assert.equal(diagnostics.inactive,1);
  assert.equal(diagnostics.skipped,1);
  assert.equal(images.size,0);
  assert.equal(diagnostics.rows.find(r=>r.name==="Plane").hint,"Ribbon");
});

test("a material appearing in multiple states only counts once",()=>{
  const source=packet();
  const other=mesh("accessory",2);
  other.clothesStates=["half"];
  source.meshes.unshift(other);
  const edits=[{...target,kind:"float",property:"alpha",value:.8}];
  const {report,diagnostics}=resolveMaterials(source,new Map(),edits);
  assert.equal(report.matched,1);
  assert.equal(diagnostics.inactive,0);
  assert.equal(diagnostics.skipped,0);
});
test("Maker snapshots require exact identities and split shared renderer instances",()=>{
  const p=packet();
  p.meshes[0].object="OnlyOne";
  const row={renderer:"OnlyOne",material:"Ribbon",shader:p.materials[0].shader,queue:3040,extend:.3,shadow:[.8,.9,1,1]};
  const {sources,meshes,report}=resolveMaterials(p,new Map(),[],{maker:[row]});
  const match=sources.get(meshes[0].materials[0]);
  assert.equal(report.maker,1);
  assert.equal(match.makerQueue,3040);
  assert.deepEqual(match.colors._ShadowColor,row.shadow);
  assert.equal(match.floats._ShadowExtend,.3);
  assert.equal(sources.get(meshes[1].materials[0]).queue,undefined);
  assert.equal(p.materials[0].floats._ShadowExtend,undefined);
  for (const rows of [[row,row],[{...row,shader:"other"}],[{...row,material:"other"}]]) {
    assert.equal(resolveMaterials(p,new Map(),[],{maker:rows}).report.maker,0);
  }
});
test("Maker sampling respects custom shadows and ignores out-of-range values",()=>{
  const p=packet();
  const row={renderer:"Mesh",material:"Ribbon",shader:p.materials[0].shader,queue:9000,extend:.7,shadow:[5,5,5,5]};
  const {sources,meshes}=resolveMaterials(p,new Map(),[{...target,kind:"float",property:"ShadowExtend",value:.15}],{maker:[row]});
  const match=sources.get(meshes[0].materials[0]);
  assert.equal(match.floats._ShadowExtend,.15);
  assert.equal(match.makerQueue,undefined);
  assert.equal(match.colors._ShadowColor,undefined);
});

test("a HairFrontPlus substitution drops the prefab alpha queue but respects a saved queue",()=>{
  const src={id:"a",name:"front",shader:"Shader Forge/main_alpha",queue:3040,textures:[]};
  const change={kind:"shader",shader:"xukmi/HairFrontPlus"};
  assert.equal(previewMaterial(src,[change]).queue,2475);
  assert.equal(previewMaterial(src,[{...change,queue:3000}]).queue,3000);
  assert.equal(previewMaterial({...src,queue:3111},[change]).queue,2475);
  assert.equal(previewMaterial(src,[{...change,queue:3111}]).queue,3111);
  assert.equal(src.queue,3040);
});

test("KK swaps use profile defaults before authored overrides, preserving character eye queues",()=>{
  const edit={...target,kind:"shader",value:"KKUTShair"};
  const p=packet();
  p.materials[0].queue=3040;
  const {sources,meshes}=resolveMaterials(p,new Map(),[
    {...target,kind:"float",property:"ShadowExtend",value:.31},edit
  ],{game:"kk"});
  const m=sources.get(meshes[0].materials[0]);
  assert.equal(m.queue,2499);
  assert.equal(m.floats._ShadowExtend,.31);
  assert.equal(m.floats._SpecularPower,0);
  assert.ok(!m.edited.has("_SpecularPower"));
  p.materials[0].name="cf_m_hitomi_00";
  p.materials[0].queue=2902;
  const eye={...edit,object:4,slot:0,name:"cf_m_hitomi_00",value:"xukmi/EyePlus"};
  for(const [change,q] of [[eye,2902],[{...eye,queue:3500},3500]]){
    const v=resolveMaterials(p,new Map(),[change],{game:"kk"});
    assert.equal(v.sources.get(v.meshes[3].materials[0]).queue,q);
  }
});

test("rename targets one renderer, and keyword changes affect only its final name",()=>{
  const p=packet();
  p.meshes[0].object="Bow";
  p.meshes.push({...mesh("accessory",2),object:"Other"});
  const r=resolveMaterials(p,new Map(),[
    {...target,kind:"rename",renderer:"Bow",value:"Frill"},
    {...target,kind:"keyword",name:"Frill",property:"OUTLINE_ON",value:false},
    {...target,kind:"keyword",name:"Frill",property:"OLDHAIR_ON",value:true},
    {...target,kind:"color",name:"Frill",property:"Color",value:[1,0,0,1]}
  ]);
  const [a,b]=[0,4].map(i=>r.sources.get(r.meshes[i].materials[0]));
  assert.equal(a.name,"Frill");
  assert.equal(a.keywords,"_OLDHAIR_ON");
  assert.equal(a.keywordEdits._OUTLINE_ON,false);
  assert.deepEqual(a.colors._Color,[1,0,0,1]);
  assert.deepEqual(b.colors._Color,[1,1,1,1]);
  assert.equal(b.keywords,undefined);
  assert.equal(r.report.matched,4);
});

test("Unity trailing material slots repeat only the final submesh, including lash shadows",()=>{
  const p=packet();
  p.meshes.length=1;
  p.meshes[0].materials=["id","missing","rim","shadow"];
  p.meshes[0].geometry.groups.push({start:24,count:9,materialIndex:2});
  p.materials.push({...p.materials[0],id:"rim",name:"lash"}, {...p.materials[0],id:"shadow",name:"shadow"});
  const {meshes}=resolveMaterials(p,new Map());
  assert.deepEqual(meshes[0].geometry.groups,[
    {start:0,count:24,materialIndex:0},{start:24,count:9,materialIndex:1},{start:24,count:9,materialIndex:2}
  ]);
  assert.equal(p.meshes[0].geometry.groups.length,2);
  p.meshes[0].geometry.groups.push({start:33,count:6,materialIndex:3});
  assert.equal(resolveMaterials(p,new Map()).meshes[0].geometry.groups.length,3);
});

test("object selection maps submeshes to materials and never hides another renderer with a shared material",()=>{
  const session=createMaterialSession({},()=>{});
  const sources=new Map([["a",{name:"cloth"}],["b",{name:"trim"}]]);
  const part={role:"accessory",partIndex:19};
  const item={previewPart:part,name:"Surface",object:"Sign (Instance)",materials:["a","b"]};
  const first={userData:{},material:[{},{}]},second={userData:{},material:[{},{}]};
  session.register(first,item,sources);
  session.register(second,{...item,object:"Elsewhere"},sources);
  const hit=session.byMesh.get(first);
  assert.equal(hit.slots[1],"2/19/trim");
  assert.equal(hit.target.name,"Sign");
  assert.equal(session.groups.get(hit.slots[1]).bindings.length,2);
  session.visibility(hit.target,true);
  assert.equal(first.userData.meHidden,true);
  assert.equal(second.userData.meHidden,undefined);
  session.visibility(hit.target,false);
  assert.equal(first.userData.meHidden,false);
  session.disabled([{...item,clothesStates:["normal"],object:"Other"}],[{kind:"renderer",object:2,slot:19,name:"Other",property:"0",value:0}]);
  assert.equal(session.objects.get("r/2/19/Other").hidden,true);
  session.dispose();
});
test("live MaterialEditor keyword flags are boolean and undo leaves the source intact",()=>{
  const source={id:"a",name:"paint",textures:[],keywords:"_ON"};
  const changed=previewMaterial(source,[{kind:"keyword",property:"_ON",value:[0]},{kind:"keyword",property:"_OTHER",value:[1]}]);
  assert.equal(changed.keywords,"_OTHER");
  assert.equal(changed.keywordEdits._ON,false);
  assert.equal(source.keywords,"_ON");
});

test("KKLT Hitomi keeps independent iris textures, colours and offsets across ME edits",()=>{
  const eyes=["L","R"].map((side,i)=>({
    id:"iris"+side,name:"cf_m_hitomi_"+side,offset:[i ? .04 : -.04,0],
    color:i?[.12,.82,1,1]:[1,.24,.14,1]
  }));
  const card={
    meshes:eyes.map(({id},i)=>({...mesh("head",0),name:i?"cf_Ohitomi_R02":"cf_Ohitomi_L02",materials:[id]})),
    materials:eyes.map(({id,name,offset})=>({id,name,game:"kk",shader:"Shader Forge/toon_eye_lod0",
      textures:[{property:"_MainTex",texture:id,offset}],colors:{},floats:{}}))
  };
  const rows=eyes.flatMap(({name,color},i)=>[
    {kind:"shader",value:"KKLT/Hitomi",queue:2474},
    {kind:"color",property:"Color",value:color},
    {kind:"texture",property:"MainTex",texture:String(50+i)}
  ].map(edit=>({...edit,name,object:4,slot:0})));
  for(const count of [5,6]){
    const result=resolveMaterials(card,new Map(),rows.slice(0,count),{game:"kk"});
    const [left,right]=result.meshes.map(m=>result.sources.get(m.materials[0]));
    const replaced=previewMaterial(left,[{kind:"texture",property:"_MainTex",bitmap:{}}]);
    assert.equal(replaced.textures[0].texture,"me:draft:_MainTex");
    assert.equal(left.textures[0].texture,"me:50");
    assert.equal(right.textures[0].texture,count===5?"irisR":"me:51");
    for(const [i,m] of [replaced,right].entries()){
      assert.deepEqual(m.colors._Color,eyes[i].color);
      assert.deepEqual(m.textures[0].offset,eyes[i].offset);
      assert.equal(m.queue,2474);
    }
  }
});
