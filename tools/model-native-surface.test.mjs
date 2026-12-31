import test from "node:test";
import assert from "node:assert/strict";
import {alignedReason,nativeSurfacePlan,paintedHairTint,garmentShaderDraft,
  nativeBodyLayers,inheritBodyLayers,plusGarmentAtlas,duplicateDetail,legacyUtsAtlas} from "../frontend/model-unity-material.js";
import {faceMaterial,previewMaterial} from "../frontend/model-materials.js";
import {createMaterialSession} from "../frontend/model-material-session.js";

const garment={role:"clothes",categoryNo:109,guid:"sample"};
test("only KK UTS garments with ME colour atlases use the old upload transfer",()=>{
  const source={shader:"KKUTS",edited:new Set(["_MainTex"]),textures:[{property:"_MainTex",texture:"me:12"}]};
  for(const role of ["clothes","clothesPart"]){
    for(const shader of ["KKUTS","KKUTSalpha","KKUTS_Tess","KKUTSalpha_Tess"])
      assert.equal(legacyUtsAtlas("kk",{role},{...source,shader}),true);
  }
  for(const role of ["body","head","accessory","hair"])assert.ok(!legacyUtsAtlas("kk",{role},source));
  assert.ok(!legacyUtsAtlas("kks",garment,source));
  for(const patch of [{shader:"KKUTSitem"},{shader:"KKUSS"},{copied:true},{edited:new Set()},
    {textures:[{property:"_MainTex",texture:"generated"}]},{textures:[{property:"_NormalMap",texture:"me:12"}]}])
    assert.ok(!legacyUtsAtlas("kk",garment,{...source,...patch}));
});
test("ME skin layers keep masks and skin overlays on a single opaque body pass",()=>{
  const data={kind:2,main:0,mask:2,over:1,under:3,opacity:1,depthWrite:true,draw:{zTest:4,write:0,comp:8}};
  for(const property of ["_Set_HighColorMask","_Outline_Sampler","_NormalMask","_overtex1","_overtex2","_overtex3"]){
    const source={shader:"KKUTS",textures:[{property,texture:"me:7"}],edited:new Set([property])};
    const check=(patch={},part={role:"body"},src=source)=>nativeBodyLayers(part,src,{...data,...patch});
    assert.ok(check());
    for(const patch of [{main:-1},{blend:true},{depthWrite:false},{face:true},{opacity:.4},{draw:{zTest:4,write:32}}])
      assert.ok(!check(patch));
    for(const role of ["head","accessory","clothes"])assert.ok(!check({},{role}));
    for(const patch of [{copied:true},{textures:[]},{textures:[{property,texture:"stock"}]},{edited:new Set()},{shader:"Az/StandardSkin"}])
      assert.ok(!check({},undefined,{...source,...patch}));
  }
});
test("painted KKS Plus swaps do not tint the atlas with a duplicate, unedited prefab normal",()=>{
  const src={shader:"xukmi/MainOpaquePlusTess",edited:new Set(["shader","_MainTex"]),
    textures:[{property:"_MainTex",texture:"me:3"}]};
  assert.ok(plusGarmentAtlas("kks",garment,src));
  assert.ok(plusGarmentAtlas("kks",{role:"clothesPart"},{...src,shader:"xukmi/MainOpaquePlus"}));
  assert.ok(!plusGarmentAtlas("kk",garment,src));
  assert.ok(!plusGarmentAtlas("kks",{role:"accessory"},src));
  for(const patch of [{edited:new Set(["shader"])},{textures:[]},{shader:"xukmi/MainAlphaPlus"}])
    assert.ok(!plusGarmentAtlas("kks",garment,{...src,...patch}));
  const detail={name:"_DetailMask",index:8,uv:[1,1,0,0]},normal={...detail,name:"_NormalMap"};
  assert.equal(duplicateDetail(src,[detail,normal]),0);
  assert.equal(duplicateDetail(src,[detail]),-1);
  for(const patch of [{index:7},{uv:[2,1,0,0]}])
    assert.equal(duplicateDetail(src,[detail,{...normal,...patch}]),-1);
  for(const name of ["_NormalMap","_DetailMask"])
    assert.equal(duplicateDetail({...src,edited:new Set([name])},[detail,normal]),-1);
});
test("skin copies share native body maps only for matching atlases and coverage",()=>{
  const body={name:"cf_m_body",main:11,mask:2,over:1,under:-1,garmentBit:1,
    replacement:{shader:"KKUTS",props:[],maps:[{name:"_overtex2",index:23}]}};
  const check=(changes={},src={})=>{
    const patch={name:"DoNotEdit_cf_m_body",kind:2,main:11,mask:2,over:1,under:-1,garmentBit:1,
      depthWrite:true,opacity:1,draw:{zTest:4,write:0,comp:8},...changes};
    inheritBodyLayers(body,patch,{shader:"Koikano/main_skin",edited:new Set(["_rimV"]),floats:{_rimV:.4},...src});
    return patch.replacement;
  };
  assert.deepEqual(check().maps,body.replacement.maps);
  assert.deepEqual(check().props,[{name:"_rimV",scalar:.4}]);
  assert.deepEqual(body.replacement.props,[]);
  body.replacement.maps.push({name:"_Set_HighColorMask",index:30});
  body.replacement.props.push({name:"_HighColor",color:[.4,.5,.6,1]});
  assert.deepEqual(check().props,[{name:"_HighColor",color:[0,0,0,1]},{name:"_rimV",scalar:.4}]);
  assert.deepEqual(body.replacement.props[0].color,[.4,.5,.6,1]);
  assert.equal(check({},{edited:new Set(["_HighColor"])}),undefined);
  for(const change of [{name:"shirt"},{mask:-1},{main:1},{under:0},{over:4},{copied:true},{garmentBit:2}])
    assert.equal(check(change),undefined);
  for(const src of [{edited:new Set(["_MainTex"])},{explicitQueue:true},{shader:"KKUTSalpha"}])
    assert.equal(check({},src),undefined);
});
const head={role:"head"},face={defines:{OP_FACE:1},userData:{eyePass:0}};
const skin={id:"skin",name:"cf_m_face_00",shader:"KKUTS",textures:[{property:"_overtex2",texture:"blush"}],
  colors:{_overcolor2:[1,.7,.7,1]},edited:new Set(["shader","_MainTex"])};
test("face skin uses the expression rate even with a custom blush texture, preserving explicit colors",()=>{
  for(const shader of ["KKUTS","KKUTS_Tess","Shader Forge/main_skin","xukmi/SkinPlus","xukmi/SkinPlusTess","Az/StandardSkin"]){
    for(const edited of [skin.edited,new Set(["_overtex2"])]){
      const src={...skin,shader,edited};
      for(const rate of [undefined,0,-1,2,NaN,Infinity])
        assert.deepEqual(faceMaterial(src,head,face,rate).colors._overcolor2,[1,.7,.7,0]);
      const result=faceMaterial(src,head,face,.3);
      assert.deepEqual(result.colors._overcolor2,[1,.7,.7,.3]);
      assert.equal(result.textures,skin.textures);
      assert.equal(result.edited.has("_overcolor2"),false);
      assert.equal(src.colors._overcolor2[3],1);
    }
    const manual={...skin,shader,edited:new Set(["_overcolor2","_overtex2"])};
    assert.equal(faceMaterial(manual,head,face,0),manual);
  }
  assert.deepEqual(faceMaterial({...skin,colors:{}},head,face).colors._overcolor2,[1,1,1,0]);
});
test("blush leaves eye highlights, nails, copies and unrelated shaders alone",()=>{
  for(const mat of [{defines:{}},...[1,2].map(eyePass=>({...face,userData:{eyePass}}))])
    assert.equal(faceMaterial(skin,head,mat),skin);
  for(const role of ["body","clothes","hair","accessory"])
    assert.equal(faceMaterial(skin,{role},face),skin);
  for(const patch of [{shader:"KKUTSeye"},{shader:"KKUTSalpha"},{shader:"Az/StandardEye"},{copied:true},
    {textures:[]},{shader:"Shader Forge/main_skin",textures:[],colors:{}}]){
    const src={...skin,...patch};
    assert.equal(faceMaterial(src,head,face),src);
  }
});
test("KK and KKS AZ face inspector agrees with the scene on load, shader swaps and explicit edits",()=>{
  for(const game of ["kk","kks"]){
    const swap={kind:"shader",shader:"Az/StandardSkin"};
    const source=previewMaterial({...skin,game},[swap,{kind:"texture",property:"_overtex2",bitmap:{}}]);
    assert.equal(source.colors._overcolor2[3],1);
    const session=createMaterialSession({},()=>{},.4);
    session.register({material:[face]},{name:"cf_O_face",previewPart:head,materials:["skin"]},new Map([["skin",source]]));
    const current=[...session.groups.values()][0].source;
    assert.deepEqual(current.colors._overcolor2,[1,1,1,.4]);
    assert.deepEqual(previewMaterial(current,[swap]).colors._overcolor2,[1,1,1,.4]);
    const value=[.2,.5,.9,0];
    const manual=previewMaterial(current,[swap,{kind:"color",property:"_overcolor2",value}]);
    assert.deepEqual(manual.colors._overcolor2,value);
    assert.equal(manual.faceBlushRate,undefined);
    assert.equal(session.version,0);
    session.dispose();
  }
});

test("a garment shader draft sends the selected profile with author overrides and falls back for texture changes",()=>{
  const original={name:"coat",shader:"Shader Forge/main_alpha",game:"kk",queue:3040,textures:[],
    floats:{_Cutoff:.17},edited:new Set(["_Cutoff"])};
  for(const shader of ["KKUTS","KKUSS","KKUTSalpha","KKUSSalpha"]){
    const edits=[{kind:"shader",shader},{kind:"keyword",property:"_ON",value:[1]}];
    const src=previewMaterial(original,edits);
    const spec=garmentShaderDraft(garment,src,edits);
    assert.equal(spec.shader,shader);
    assert.equal(spec.queue,src.queue);
    assert.equal(spec.props.find(x=>x.name==="_Cutoff").scalar,.17);
    assert.deepEqual(spec.keywords,[{name:"_ON",on:true}]);
    assert.equal(garmentShaderDraft({role:"body"},src,edits),undefined);
    assert.equal(garmentShaderDraft(garment,src,[...edits,{kind:"texture",property:"_MainTex"}]),undefined);
    assert.equal(garmentShaderDraft(garment,src,edits.slice(1)),undefined);
  }
  const saved={...original,explicitQueue:true,queue:3017};
  assert.equal(previewMaterial(saved,[{kind:"shader",shader:"KKUTS"}]).queue,3017);
  assert.equal(previewMaterial(saved,[{kind:"shader",shader:"KKUTS",queue:2450}]).queue,2450);
});
const texture={property:"_MainTex",texture:"me:1"};
const material={shader:"Shader Forge/main_alpha",textures:[texture],edited:new Set(["_MainTex"])};
const surface={kind:4,opacity:1,blend:true,depthWrite:true,main:3,mask:-1,over:-1,under:-1,
  aligned:{},draw:{src:5,dst:10,cull:0,zTest:4,queue:3040}};
function plan(part=garment,src=material,s=surface,repeated=false,game="kk"){
  return nativeSurfacePlan(game,part,src,s,alignedReason(game,part,src,s),repeated);
}

test("head accessories with an authored opaque ramp use the replacement instead of the previous dye mask",()=>{
  const part={role:"accessory",categoryNo:122};
  const hair={shader:"Shader Forge/main_opaque",edited:new Set(["shader","_AnotherRamp"]),
    textures:[texture,{property:"_ColorMask",texture:"dye"},{property:"_AnotherRamp",texture:"me:8"}]};
  const s={...surface,blend:false,kind:0};
  assert.deepEqual(plan(part,hair,s),{direct:true});
  assert.equal(plan({...part,categoryNo:128},hair,s),undefined);
  assert.equal(plan(part,{...hair,edited:new Set(["shader"])},s),undefined);
  assert.equal(plan(part,hair,{...s,blend:true}),undefined);
  assert.equal(plan(part,hair,{...s,mask:1}),undefined);
  assert.equal(plan(part,hair,s,false,"kks"),undefined);
});

test("KK Plus accessory cutouts use native reflections only with an explicit early depth pass",()=>{
  const part={role:"accessory",categoryNo:124};
  const src={...material,shader:"xukmi/MainAlphaPlus",floats:{_AlphaOptionZWrite:1,_AlphaOptionCutoff:1},
    edited:new Set(["shader","_MainTex","_AlphaOptionZWrite","_AlphaOptionCutoff","_Cutoff","_CullOption"])};
  const s={...surface,kind:0,cutoff:.01,draw:{...surface.draw,queue:2500}};
  assert.deepEqual(plan(part,src,s),{direct:true});
  for(const patch of [{draw:{...s.draw,queue:2515}},{cutoff:0},{mask:0},{over:1},{opacity:.5},{depthWrite:false}])
    assert.equal(plan(part,src,{...s,...patch}),undefined);
  for(const key of ["_Alpha","_ZWrite","_Stencil","_SrcBlend"])
    assert.equal(plan(part,{...src,edited:new Set([...src.edited,key])},s),undefined);
  assert.equal(plan(part,{...src,textures:[]},s),undefined);
  assert.equal(plan(part,src,s,true),undefined);
  assert.equal(plan(part,src,s,false,"kks"),undefined);
});

test("dyed Plus shoes retain their native normal and reflection maps without overriding edits",()=>{
  const shoes={role:"clothes",categoryNo:112,partIndex:8};
  const source={shader:"xukmi/MainOpaquePlus",runtimeClothes:{useColor:true},
    textures:[texture,{property:"_NormalMap",texture:"normal"}]};
  const s={...surface,kind:0,draw:{...surface.draw,queue:2450}};
  assert.deepEqual(plan(shoes,source,s),{direct:true});
  assert.equal(plan(garment,source,s),undefined);
  assert.equal(plan(shoes,{...source,edited:new Set(["_MainTex"])},s),undefined);
  assert.equal(plan(shoes,source,{...s,mask:1}),undefined);
  assert.equal(plan(shoes,source,{...s,opacity:.7}),undefined);
  assert.equal(plan(shoes,source,s,false,"kks"),undefined);
});

test("native coverage is limited to unmasked depth-writing alpha with the known blend equation",()=>{
  assert.deepEqual(plan(),{restoreAlpha:true});
  assert.equal(plan(garment,material,surface,true),undefined);
  assert.equal(plan(garment,material,surface,false,"kks"),undefined);
  for(const patch of [{mask:2},{under:0},{over:4},{depthWrite:false},{opacity:.9},{main:-1},{eye:1},
    {aligned:{sheer:true}},{aligned:{depthFirst:true}},...[{src:1},{dst:0},{write:128},{cull:2},{zTest:8},{queue:2300}].map(x=>({draw:{...surface.draw,...x}}))]){
    assert.equal(plan(garment,material,{...surface,...patch}),undefined);
  }
  for(const key of ["_ZTest","_ZWrite","_StencilRef","_Cull","_alpha","_Cutoff","_SrcBlend","_DstBlend"]){
    assert.equal(plan(garment,{...material,edited:new Set(["_MainTex",key])}),undefined);
  }
  const studio={...material,shader:"Shader Forge/main_item_studio_alpha",edited:new Set(["shader","_MainTex"])};
  assert.equal(plan(garment,studio),undefined);
});

test("native face contour supports a face overlay but leaves explicit outlines and eye layers untouched",()=>{
  const head={role:"head"},skin={...material,shader:"Shader Forge/main_skin",floats:{_outline:1}};
  const s={...surface,face:true,kind:2,blend:false,over:2,aligned:{ink:{width:1}}};
  assert.deepEqual(plan(head,skin,s),{contour:true});
  assert.equal(plan(head,{...skin,edited:new Set(["_LineWidthS"])},s),undefined);
  assert.equal(plan(head,skin,{...s,eye:2}),undefined);
  const mod={...head,guid:"custom"};
  const same={...skin,passState:{outline:true},edited:new Set(["shader","_alpha"])};
  assert.deepEqual(plan(mod,same,s),{contour:true});
  assert.equal(plan(mod,{...same,passState:undefined},s),undefined);
  assert.equal(plan(mod,{...same,edited:new Set(["_linewidth"])},s),undefined);
  assert.equal(plan(mod,{...same,keywordEdits:{_OUTLINE_ON:false}},s),undefined);
});

test("a repeated fringe is not treated like a single alpha cutout",()=>{
  const part={role:"accessory"},hair={...material,shader:"Shader Forge/main_hair"};
  const s={...surface,kind:1,blend:false,cutoff:.5};
  assert.deepEqual(plan(part,hair,s),{cutout:true});
  const tinted={...hair,edited:new Set(["_MainTex","_Color"]),colors:{_Color:[.5,.2,.8,1]}};
  assert.equal(plan(part,tinted,{...s,gradient:-1}),undefined);
  assert.deepEqual(plan(part,{...tinted,colors:{_Color:[1,1,1,1]}},{...s,gradient:-1}),{cutout:true});
  assert.equal(plan(part,hair,s,true),undefined);
  assert.equal(plan(part,hair,{...s,depthWrite:false}),undefined);
  assert.equal(plan(part,{...hair,shader:"Shader Forge/main_hair_front"},s),undefined);
});

test("a tint-only item uses shader white only when the missing albedo was never overridden",()=>{
  const part={role:"accessory"},src={shader:"Shader Forge/main_item",textures:[{property:"_ColorMask",texture:"dye"}]};
  const s={...surface,kind:0,main:-1,blend:false,aligned:{itemMask:true}};
  for(const game of ["kk","kks"])assert.deepEqual(plan(part,src,s,false,game),{maskDye:true});
  assert.equal(plan(part,{...src,edited:new Set(["_MainTex"])},s),undefined);
  assert.equal(plan(part,{...src,textures:[texture,...src.textures]},s),undefined);
  assert.equal(plan(part,src,{...s,aligned:{}}),undefined);
});

test("direct programs exclude unverified toon surfaces and recolourable clothing",()=>{
  const part={role:"accessory"},s={...surface,blend:false},src={...material,shader:"KKUTSitem",edited:new Set(["shader"])};
  assert.deepEqual(plan(part,src,s,false,"kks"),{direct:true});
  assert.equal(plan(part,{...src,shader:"KKUTS"},s),undefined);
  assert.equal(plan(part,{...material,runtimeClothes:{useColor:true}},s),undefined);
  assert.equal(plan(part,{...src,shader:"xukmi/MainOpaquePlus"},s),undefined);
});

test("painted KKS accessory tint uses the same route on edit and reopen",()=>{
  const part={role:"accessory",partIndex:20},s={...surface,kind:1,blend:false,cutoff:.5,gradient:-1};
  const source={...material,shader:"Shader Forge/main_hair"},tint=[.4,.7,.2,1];
  const saved={...source,colors:{_Color:tint},edited:new Set(["_MainTex","_Color"])};
  assert.equal(paintedHairTint("kks",part,source,s,tint),true);
  assert.equal(alignedReason("kks",part,saved,s),"paintedHairTint");
  assert.equal(alignedReason("kks",part,source,s),undefined);
  assert.equal(paintedHairTint("kks",part,source,s,[1,1,1,1]),false);
  assert.equal(paintedHairTint("kks",{role:"hair"},source,s,tint),false);
  assert.equal(paintedHairTint("kks",part,{...source,textures:[texture,{property:"_ColorMask",texture:"dye"}]},s,tint),false);
  assert.equal(paintedHairTint("kks",part,source,{...s,blend:true},tint),false);
});
