// Match MaterialEditor data to the same object, slot and material as the game.
// Never evaluate shader text or URLs from a card. Mod names select local profiles.
import {eyeQueues,shaderProfiles} from "./model-shader-profiles.js";
import {azProfile} from "./model-az-profiles.js";
import {kkltProfile} from "./model-kklt-profiles.js";
export const packageProfile=(shader,game,version)=>azProfile(shader,game)||kkltProfile(shader,game,version);
// Unity can append a material copy suffix after the runtime instance tag.
const normalize=name=>String(name||"").replace(/\(Instance\)| Instance(?=\.|\s|$)/gi,"").trim();
export {normalize as materialName};
export const hasTextureOverride=tex=>typeof tex?.texture==="string"&&tex.texture.startsWith("me:");
export const textureID=(tex,edit)=>edit?.removeTexture&&hasTextureOverride(tex)?tex.fallback:tex?.texture;
const property=name=>"_"+String(name).replace(/^_+/,"");
const scope=(type,slot)=>type+"/"+slot;
// A matching replacement set supplies its own colours. Do not reapply
// the colour inherited from the original tights material to that atlas.
export function mappedUTSHosiery(game,part,source){
  return game==="kk"&&part.role==="clothes"&&[110,111].includes(part.categoryNo)&&
    source.shader==="KKUTSalpha"&&!source.copied&&
    ["_MainTex","_NormalMap","_ColorMask"].every(k=>source.edited?.has(k)&&
      source.textures.some(t=>t.property===k&&(t.texture?.startsWith("me:")||t.draft?.bitmap)));
}
export function materialScope(part) {
  switch (part.role) {
    case "head": case "body": return scope(4,0);
    case "clothesPart": return scope(1,0);
    case "clothes": return scope(1,part.partIndex);
    case "accessory": return scope(2,part.partIndex);
    case "hair": return scope(3,part.partIndex);
  }
  return null;
}

export function shaderFamily(shader,game,version) {
  const name=(shader||"").trim().toLowerCase();
  if(azProfile(shader))return "AZ";
  if(kkltProfile(shader,game,version))return "KKLT";
  if (/kkuts|unitychan.*toon|unitytoon|uts2/.test(name)) return "KKUTS";
  if (/kkuss/.test(name)) return "KKUSS";
  if (/xukmi|(?:hair|skin|mainitem|mainalpha|mainopaque|eye\w*)plus/.test(name)) return "xukmi";
  if (/ibl[_ /-]?shader/.test(name)) return "IBL";
  if (/^(?:(?:shader forge|koikano)\/)?(?:main_|toon_)|^standard$|^unlit\//.test(name)) return "Unity";
  return "fallback";
}

function override(input,rows,id,images,used,name=input.name) {
  const result={...input,id,name,colors:{...input.colors},floats:{...input.floats},
    textures:input.textures.map(x=>({...x})),edited:new Set(input.edited)};
  // Shader defaults are applied before saved overrides, even when the card
  // decoder or a live edit supplies the properties in a different order.
  for (const row of rows.filter(r=>r.kind==="shader").concat(rows.filter(r=>r.kind!=="shader"))) {
    const k=property(row.property);
    switch (row.kind) {
      case "shader":
        if (row.value) {
          const pack=packageProfile(row.value,result.game,result.kkltVersion);
          const profile=pack||result.game!=="kks"&&shaderProfiles.get(row.value);
          // A replacement may come from another bundle. Do not carry the
          // prefab pass, default queue or an earlier swap's defaults into it.
          if(result.shader!==row.value){
            delete result.passState;
            // The replacement's forward pass writes depth even when its
            // transparent colour pass is queued before the body.
            if(profile&&row.value==="Shader Forge/main_item_studio_alpha")
              result.passState={write:1};
            if(result.profileQueue&&!result.explicitQueue)result.queue=-1;
          }
          result.shader=row.value;
          result.shaderDefaults=[];
          result.renderType=profile?.kind;
          result.profileQueue=row.queue==null&&!!profile;
          if(profile){
            if(row.value==="KKLT/Hitomi"&&row.object===4&&eyeQueues.has(normalize(name))){
              // ChaControl owns the foreground eye queue on the saved head.
              if(!(result.queue>=1000))result.queue=profile.queue;
            }else if(pack||!(row.object===4&&eyeQueues.has(normalize(name))))result.queue=profile.queue;
            for(const [key,v] of Object.entries(profile.defaults)){
              // Live edits start from an already resolved card. Its explicit
              // properties are applied after shader defaults on reload.
              if(input.edited?.has(key))continue;
              // KKLT leaves controller colours without an XML default intact.
              if(profile.inherited?.includes(key)&&input.colors?.[key])continue;
              if(Array.isArray(v))result.colors[key]=v.slice();
              else result.floats[key]=v;
              // Package shaders start with the Unity defaults, including HDR
              // values. Only author edits should override those in Unity.
              if(!pack)result.shaderDefaults.push(key);
            }
          }
        }
        delete result.makerQueue;
        if (row.queue!=null) {result.queue=row.queue;result.profileQueue=false;result.explicitQueue=row.queue>=1000&&row.queue<=5000;}
        result.edited.add("shader");
        break;
      case "keyword":{
        if(!/^_[A-Za-z0-9_]{1,80}$/.test(k)||typeof row.value!=="boolean")continue;
        const keys=new Set(String(result.keywords||"").split(/\s+/).filter(Boolean));
        if(row.value)keys.add(k);else keys.delete(k);
        result.keywords=[...keys].join(" ");
        result.keywordEdits={...result.keywordEdits,[k]:row.value};
        break;
      }
      case "color": result.colors[k]=row.value; result.edited.add(k); break;
      case "float": result.floats[k]=row.value; result.edited.add(k); break;
      case "texture": {
        let tex=result.textures.find(t=>t.property===k);
        if (!tex) { tex={property:k};result.textures.push(tex); }
        if(row.removeTexture){
          tex.texture=textureID(tex,row);
          delete tex.fallback;
          delete tex.draft;
        }else if (row.texture!=null) {
          const key="me:"+row.texture;
          images.set(key,{id:key,name:key,textureId:row.texture});
          if (!hasTextureOverride(tex)) tex.fallback=tex.texture;
          tex.texture=key;
        }
        if (row.scale) tex.scale=row.scale;
        if (row.offset) tex.offset=row.offset;
        if (row.draft) tex.draft=row.draft;
        if(!row.draft&&!row.removeTexture&&(row.scale||row.offset))tex.uvEdited=true;
        if(row.removeTexture&&!tex.uvEdited&&!row.scale&&!row.offset)result.edited.delete(k);
        else result.edited.add(k);
        break;
      }
      default: continue;
    }
    used.add(row);
  }
  return result;
}

// On face skin this channel is driven by the character's expression. A
// replacement texture defines its shape, not its opacity. Eyes and nails
// reuse the same property, so resolve it only after classifying the draw.
export function faceMaterial(source,part,mat,rate=0){
  if(part?.role!=="head"||!mat?.defines?.OP_FACE||mat.userData?.eyePass||source.copied)return source;
  return applyBlush(source,Number.isFinite(rate)&&rate>=0&&rate<=1?rate:0);
}
function applyBlush(source,rate){
  if(!/^(?:Az\/StandardSkin|KKLT\/Skin(?:Tess)?|Shader Forge\/main_skin|xukmi\/SkinPlus\w*|KKUTS(?:_Tess)?)$/.test(source.shader))return source;
  if(source.edited?.has("_overcolor2"))return source;
  const rgba=source.colors?._overcolor2;
  const hasMap=source.textures?.some(t=>t.property==="_overtex2"&&t.texture);
  if(!hasMap&&(!rgba||source.shader.startsWith("KKUTS")))return source;
  const rgb=rgba?.length===4?rgba.slice(0,3):[1,1,1];
  // Keep this separate from edited: changing an expression is not a
  // MaterialEditor record and must not make a card dirty.
  return {...source,faceBlushRate:rate,colors:{...source.colors,_overcolor2:[...rgb,rate]}};
}

export function previewMaterial(source,changes) {
  const rows=changes.map(c=>{
    if (c.kind==="texture") {
      if(c.removeTexture)return c;
      const original=source.textures.find(t=>t.property===c.property);
      return {...c,texture:c.bitmap?"draft:"+c.property:undefined,draft:{original,bitmap:c.bitmap}};
    }
    if(c.kind==="shader")return {...c,value:c.shader,queue:c.queue??(source.explicitQueue?source.queue:undefined)};
    return {...c,value:c.kind==="float"?c.value[0]:c.kind==="keyword"?!!c.value[0]:c.value};
  });
  const result=override(source,rows,source.id,new Map(),new Set());
  if(source.faceBlushRate==null)return result;
  delete result.faceBlushRate;
  return applyBlush(result,source.faceBlushRate);
}

// Large KKS tops are resolved in the isolated Unity player, after the
// worker packet has been built. Keep the original edit indices across
// both stages. Only properties implemented by the stock path are passed.
export function deferredTopEdits(edits){
  const allowed={
    texture:["_MainTex","_DetailMask","_NormalMap","_LineMask"],
    color:["_ShadowColor","_SpecularColor","_Color"],
    float:["_rimpower","_rimV","_SpecularPower","_Cutoff"]
  };
  const result=[];
  for(const [index,e] of edits.entries()){
    if(e.object!==1||e.slot!==0||!allowed[e.kind]?.includes(property(e.property)))continue;
    result.push({...e,index,property:property(e.property),name:normalize(e.name)});
  }
  return result;
}

export function recoveredTopMaterial(source,edits,images){
  const rows=edits.filter(e=>e.name===normalize(source.name));
  return override(source,rows,source.id,images,new Set());
}

export function reconcileTopEdits(report,indices){
  const hits=new Set(indices);
  let count=0;
  const pending=[];
  for(const row of report.rows){
    if(row.object!==1||row.slot!==0||row.inactive){pending.push(row);continue;}
    const rest=row.indices.filter(i=>!hits.has(i));
    count+=row.indices.length-rest.length;
    if(rest.length)pending.push({...row,indices:rest,count:rest.length});
  }
  if(count){
    report.rows=pending;
    report.matched+=count;
    report.skipped-=count;
    report.recovered=(report.recovered||0)+count;
  }
  return count;
}

// Tessellated garments need the same textures in the shared mesh plan and
// the Unity material pass. An accessory is eligible only after fitting it.
function tessellatedFabric(source){
  return source?.shader==="KKUTS_Tess"&&!source.copied&&source.edited?.has("shader")&&
    source.edited.has("_TessExtrusionAmount")&&source.edited.has("_MainTex")&&
    source.edited.has("_DetailMask")&&source.textures.some(t=>t.property==="_NormalMap"&&t.texture);
}

export function useTessellatedFabric(game,item,source){
  const role=item.previewPart?.role;
  return game==="kk"&&(role==="clothes"||role==="clothesPart"||
    role==="accessory"&&item.fitOverInner==="overlay")&&tessellatedFabric(source);
}

// A converted top can have a negative displacement map over a separately
// fitted shirt. Separate those two shells in the shaped pose, keeping the
// waist trim on the same slot outside the hem. Do not change skin coverage.
function resolveConvertedTops(meshes,sources){
  const bound=item=>item.liveSkin?.domain==="body"&&!item.objImport&&item.shadowCastingMode!==3;
  const uses=(item,check)=>item.geometry.groups.some(g=>g.count>0&&check(sources.get(item.materials[g.materialIndex])));
  const inner=meshes.some(item=>bound(item)&&item.previewPart.role!=="accessory"&&
    [105,200,210].includes(item.previewPart.categoryNo)&&/^o_inner_/i.test(item.object||item.name)&&
    uses(item,tessellatedFabric));
  if(!inner)return;
  const outer=meshes.filter(item=>bound(item)&&item.previewPart.role==="accessory"&&
    item.previewPart.categoryNo===105);
  const displaced=s=>s?.shader==="KKUTS_Tess"&&!s.copied&&s.edited?.has("_HeightMapScale")&&
    s.floats?._HeightMapScale<0&&s.edited.has("_MainTex")&&s.edited.has("_HeightTex")&&
    s.textures.some(t=>t.property==="_HeightTex"&&t.texture?.startsWith("me:"));
  const slots=new Set();
  for(const item of outer){
    if(!/^o_top_/i.test(item.object||item.name)||!uses(item,s=>displaced(s)&&tessellatedFabric(s)))continue;
    item.fitOverInner="overlay";
    slots.add(item.previewPart.partIndex);
  }
  for(const item of outer){
    if(slots.has(item.previewPart.partIndex)&&/^c[fm]_o_bot_.*_op/i.test(item.object||item.name)&&uses(item,displaced))
      item.fitOverInner="waist";
  }
}

// A ClothesToAccessories inner shirt and an independently cut outer shirt
// share neither the stock neckline nor its UV coverage. In this case use
// the fitted opaque surfaces for occlusion. Keep explicit mask overrides.
function resolveLayeredTops(meshes,sources){
  const cutShirts=meshes.filter(item=>item.previewPart.categoryNo===105&&item.liveSkin?.domain==="body"&&
    !item.objImport&&item.shadowCastingMode!==3&&item.materials.some(id=>{
      const source=sources.get(id);
      return source.edited?.has("_MainTex")&&source.edited.has("_Cutoff")&&
        source.textures.some(t=>t.property==="_MainTex"&&t.texture?.startsWith("me:"));
    }));
  if(!cutShirts.some(item=>item.previewPart.role==="accessory"&&/^o_inner_/i.test(item.object||item.name)))return;
  const tops=cutShirts.filter(item=>item.previewPart.role==="clothes"&&item.previewPart.partIndex===0);
  if(!tops.length)return;
  for(const item of tops)item.fitOverInner="shirt";
  for(const item of meshes){
    const {role,categoryNo}=item.previewPart;
    if(role==="accessory"&&(categoryNo===202||categoryNo===212)&&item.liveSkin?.domain==="body"&&
       /^o_cape_top_/i.test(item.object||item.name))item.fitOverInner="collar";
    if(role!=="body")continue;
    item.materials=item.materials.map(id=>{
      const source=sources.get(id);
      if(source.edited?.has("_AlphaMask"))return id;
      const textures=source.textures.filter(t=>!(t.property==="_AlphaMask"&&t.previewGarmentSlot===0));
      if(textures.length===source.textures.length)return id;
      const key=id+"/layered-top";
      sources.set(key,{...source,id:key,textures});
      return key;
    });
  }
}

// Only use a sampled value on the exact renderer/material/shader triple.
// A single source can be shared by different renderers. Split those instances
// so a matching renderer cannot silently change a different part of the model.
function applyMaker(meshes,sources,rows) {
  const key=(renderer,material,shader)=>JSON.stringify([renderer,material,shader]);
  const table=new Map(),bound=new Map();
  for (const row of rows) {
    const k=key(row.renderer,row.material,row.shader);
    table.set(k,table.has(k)?null:row);
  }
  for(const mesh of meshes) {
    const renderer=normalize(mesh.object||mesh.name);
    mesh.materials=mesh.materials.map(id=>{
      const src=sources.get(id);
      if(!src||!src.shader)return id;
      const row=table.get(key(renderer,normalize(src.name),src.shader));
      if(!row)return id;
      const variant=id+"/maker/"+JSON.stringify(renderer);
      if(bound.has(variant))return variant;
      const next={...src,id:variant,colors:{...src.colors},floats:{...src.floats}};
      if(Number.isInteger(row.queue)&&row.queue>=1000&&row.queue<=5000){
        next.makerQueue=row.queue;
      }
      if(!src.edited?.has("_ShadowColor")&&!src.edited?.has("_shadowcolor")&&
         row.shadow?.length===4&&row.shadow.every(v=>Number.isFinite(v)&&v>=0&&v<=2))
        next.colors._ShadowColor=row.shadow;
      if(!src.edited?.has("_ShadowExtend")&&Number.isFinite(row.extend)&&row.extend>=0&&row.extend<=1)
        next.floats._ShadowExtend=row.extend;
      sources.set(variant,next);
      bound.set(variant,row);
      return variant;
    });
  }
  return bound.size;
}

// Apply HairAccessoryCustomizer only to renderers listed in its prefab.
// Keep the input immutable so toggling the plugin restores the original slots.
function hairDefaults(source,info){
  const component=source.hairComponent,option=info.hairAccessories?.[component?.slot];
  if(!component||!option)return source;
  const colors={...source.colors};
  const set=(key,v)=>{
    if(Array.isArray(v)&&v.length===4&&v.every(Number.isFinite))colors[key]=v;
  };
  let textures=source.textures;
  if(component.strand){
    if(option.match){
      set("_Color",component.baseColor);
      set("_Color2",component.startColor);
      set("_Color3",component.endColor);
    }
    set("_LineColor",option.match?component.outlineColor:option.outline);
    if(option.gloss!=null){
      let gloss=textures.find(x=>x.property==="_HairGloss");
      textures=textures.filter(x=>x!==gloss);
      textures.push({property:"_HairGloss",scale:[1,1],offset:[0,0],...gloss,
        texture:option.gloss?component.gloss:null});
    }
  }
  if(component.decoration)for(const key of ["_Color","_Color2","_Color3"])set(key,option.color);
  return {...source,colors,textures,hairConfigured:true};
}

export function resolveMaterials(packet,images,edits=[],info={}) {
  const saved=new Map((packet.cardMaterials||[]).map(t=>[t.id,t]));
  const sources=new Map(packet.materials.map(t=>{
    const card=saved.get(packet.cardMaterialMap?.[t.id]);
    let source=hairDefaults(card ? {...t,...card} : t,info);
    // Pick the generated skin atlas before MaterialEditor. Keep the packet
    // immutable so toggling KSOX can return to the original without a reload.
    const under=source.skinUnder;
    if(under&&info.useOverlays!==false&&info.overlays?.[under.slot]&&images.has(under.texture)){
      source={...source,textures:source.textures.map(t=>
        t.property==="_MainTex"&&t.texture===under.base?{...t,texture:under.texture}:t)};
    }
    if(card?.shader&&card.shader!==t.shader)delete source.passState;
    if(info.game==="kks")source={...source,game:"kks"};
    else if(info.kkltVersion!==undefined)source={...source,kkltVersion:info.kkltVersion};
    return [t.id,source];
  }));
  const records=new Map(), operations=new Map(), used=new Set(), families=new Set(), unknown=new Set();
  for (const edit of edits) {
    const prefix=scope(edit.object,edit.slot)+"/";
    if(edit.kind==="copy"||edit.kind==="rename"){
      if(!operations.has(prefix))operations.set(prefix,{copy:[],rename:[]});
      operations.get(prefix)[edit.kind].push(edit);
      continue;
    }
    const key=prefix+normalize(edit.name);
    if (!records.has(key)) records.set(key,[]);
    records.get(key).push(edit);
  }
  const meshes=[], dormant=new Map(), slots=new Map(), importedSlots=new Set(), importedEdits=new Set();
  const clothingHides=new Set();
  // Some glove-slot mods are entire outer garments. A repository-only
  // layer can cover the installed shirt even though the game lacks it.
  const externalCoat=info.materialSlots?.["1/4"]?.external&&packet.meshes.some(m=>
    m.previewPart.role==="clothes"&&m.previewPart.partIndex===4&&
    /^(?:c[fm]_)?o_top_/i.test(m.object||m.name)&&
    m.liveSkin?.joints?.some(j=>/^cf_s_spine/.test(j))&&m.liveSkin.joints.some(j=>/^cf_s_waist/.test(j)))&&
    packet.meshes.some(m=>["clothes","clothesPart"].includes(m.previewPart.role)&&
      m.previewPart.partIndex===0&&m.enabled&&m.clothesStates.includes("normal"));
  const frontPasses=new Set();
  const bodyBindings=new Map();
  for(const b of info.accessoryBindings||[]){
    const key=JSON.stringify([b.file,b.renderer,b.mesh]);
    bodyBindings.set(key,bodyBindings.has(key)?null:b);
  }
  const missingSlots=new Set();
  // Clothing Unlocker overrides the coordinate restriction for this outfit.
  // Normal state, renderer visibility and card edits still apply to both layers.
  const onePiece=!info.clothingUnlocked&&info.materialSlots?.["1/2"]?.onePiece&&packet.meshes.some(m=>
    m.previewPart.role==="clothes"&&m.previewPart.partIndex===2&&m.clothesStates.includes("normal"));
  for (const original of packet.meshes) {
    const item={...original,materials:[]};
    if(bodyBindings.size&&item.previewPart.role==="accessory"&&!item.objImport&&!item.liveSkin&&
       item.skinning?.mode==="serialized-rest-pose"&&item.rendererSource?.file===item.source?.file){
      item.bodyBinding=bodyBindings.get(JSON.stringify([item.source?.file,item.rendererSource?.pathId,item.source?.pathId]));
    }
    const prefix=materialScope(item.previewPart)+"/";
    if (!slots.has(prefix)) slots.set(prefix,new Set());
    const normal=item.clothesStates.includes("normal");
    // Renderer names come from Unity GameObjects; the mesh asset can have
    // a different name. Keep the old mesh lookup for packets without object.
    const renderer=normalize(item.object || item.name);
    // ClothesToAccessories wraps the GameObject name, not the mesh or
    // material name. Resolve only inside the matching accessory slot.
    const part=item.previewPart;
    const converted=part.role==="accessory"&&(part.categoryNo>=105&&part.categoryNo<=112||
      [200,201,202,210,211,212].includes(part.categoryNo));
    const rendererEdits=records.get(prefix+renderer)||[];
    const wrapped=converted?records.get(prefix+"CTA_"+renderer+"_")||[]:[];
    for (const edit of [...wrapped,...rendererEdits]) {
      if (edit.kind!=="renderer") continue;
      if (!normal) {
        if(!dormant.has(edit))dormant.set(edit,"其他服装状态");
        continue;
      }
      // Ignore only an explicit clothing hide, never force the prefab on.
      if(edit.object===1&&edit.property==="0"&&edit.value===0){
        clothingHides.add(edit.name);
        if(info.clothingHides===false){dormant.set(edit,"已关闭卡内服装隐藏设置");continue;}
      }
      switch (edit.property) {
        case "0": item.enabled=!!edit.value; break;
        case "1": item.shadowCastingMode=edit.value; break;
        case "2": item.receiveShadows=!!edit.value; break;
        case "3": item.recalculateNormals=!!edit.value; break;
        case "4": dormant.set(edit,"角色加载跳过离屏更新设置"); continue;
        default: continue;
      }
      used.add(edit);
    }
    // A zero-scale accessory is an authored hidden slot. Decomposing this
    // matrix as a rigid transform would poison the full animation with NaNs.
    const collapsed=part.role==="accessory"&&item.matrix?.length===16&&
      [0,1,2,4,5,6,8,9,10].every(i=>item.matrix[i]===0);
    const covered=onePiece&&part.role==="clothes"&&part.partIndex===3;
    const omitCoat=externalCoat&&!info.externalCoat&&part.role==="clothes"&&part.partIndex===4;
    const hidden=!normal || !item.enabled || collapsed || covered || omitCoat;
    const reason=!normal?"其他服装状态":omitCoat?"外部仓库附加外套":covered?"连体衣装已覆盖":collapsed?"饰品缩放为零":"渲染器已隐藏";
    // Some prefabs contain null slots, even on valid skinned jackets.
    // Retain valid submeshes and remap their indices before adding copies.
    const remap=new Map(),ids=[];
    original.materials.forEach((id,index)=>{
      if(!sources.has(id))return;
      remap.set(index,ids.length);ids.push(id);
    });
    const groups=[];
    for(const group of item.geometry.groups){
      const index=remap.get(group.materialIndex);
      if(index==null){
        if(!hidden)missingSlots.add(item.name+" #"+group.materialIndex);
        continue;
      }
      groups.push({...group,materialIndex:index});
    }
    // Unity submits any trailing material slots on the last submesh. In
    // particular an upper lash and its shadow can share a single index range.
    // Use the original indices so a missing interior slot never shifts a pass.
    const last=item.geometry.groups.at(-1);
    if(last&&remap.has(last.materialIndex)&&last.count>0&&
       item.geometry.groups.every(g=>g.materialIndex<=last.materialIndex)){
      for(const [slot,index] of remap){
        if(slot>last.materialIndex)groups.push({...last,materialIndex:index});
      }
    }
    if(!groups.length&&item.geometry.groups.length)continue;
    if(!ids.length)continue;
    if(ids.length!==original.materials.length||groups.length!==item.geometry.groups.length)
      item.geometry={...item.geometry,groups:groups.slice()};
    const imported=normalize(item.objImport?.name);
    const entries=ids.map(id=>({id,name:imported||normalize(sources.get(id).name)}));
    // MaterialEditor mutates the renderer's material array in list order.
    // Copies can be copied again. A later rename sees earlier renames, but
    // never replays a row which preceded its own source.
    const ops=operations.get(prefix);
    if(ops){
      const mark=row=>hidden?dormant.set(row,reason):used.add(row);
      const byName=new Map(entries.map(e=>[e.name,e]));
      for(const row of ops.copy){
        const parent=byName.get(normalize(row.name)),name=normalize(row.value);
        if(!parent||!name)continue;
        mark(row);
        if(byName.has(name))continue;
        const copy={id:parent.id,name,original:name,parent};
        entries.push(copy);
        byName.set(name,copy);
      }
      for(const row of ops.rename){
        const target=normalize(row.renderer);
        if(target!==renderer&&!(converted&&target==="CTA_"+renderer+"_"))continue;
        const from=normalize(row.name),to=normalize(row.value);
        if(!to)continue;
        for(const entry of entries)if(entry.name===from){
          entry.name=to;
          mark(row);
        }
      }
    }
    for (const entry of entries) {
      const {id,name:actual,parent}=entry;
      let input=sources.get(id),sourceKey=id;
      // The worker already handles ordinary hair. Hair installed on an
      // accessory can retain the prefab's original queue. Scope this initial
      // value to the slot before the saved shader/queue changes are applied.
      if(info.game==="kk"&&part.role==="accessory"&&input.shader==="Shader Forge/main_hair_front"&&!input.explicitQueue){
        const fixedKey=JSON.stringify(["front",prefix,id]);
        frontPasses.add(fixedKey);
        if(info.compatibility?.hairShadows){
          if(!sources.has(fixedKey))sources.set(fixedKey,{...input,id:fixedKey,queue:2475});
          sourceKey=fixedKey;
          input=sources.get(fixedKey);
        }
      }
      const originalKey=prefix+normalize(input.name);
      if (imported && imported!==normalize(input.name)) {
        // The original renderer supplies the base shader and settings. The
        // renamed material then gets only this slot's exact ObjImport overrides.
        importedSlots.add(prefix);
        const baseRows=(records.get(originalKey)||[]).filter(r=>r.kind!=="renderer");
        if (!hidden) input=override(input,baseRows,prefix+id,images,used,imported);
        else input={...input,name:imported};
      }
      slots.get(prefix).add(actual);
      const rows=records.get(prefix+actual)||[];
      if (hidden) {
        for (const row of rows) if(row.kind!=="renderer")dormant.set(row,reason);
        continue;
      }
      if(parent){
        const copyKey=JSON.stringify(["copy",prefix,sourceKey,entry.original,actual,imported]);
        if (!sources.has(copyKey)) {
          const copy=override(input,rows,copyKey,images,used,actual);
          copy.copied=true;
          sources.set(copyKey,copy);
        }
        const base=sources.get(parent.key),layer=sources.get(copyKey);
        // HairFrontPlus draws outside the eye mask. Only cut the base when
        // a separate, earlier translucent pass covers the same geometry.
        if(groups.some(g=>g.materialIndex===parent.index&&g.start===groups.at(-1).start)&&
           /^xukmi\/HairFrontPlus(?:Tess)?(?:Reflect)?$/i.test(base.shader)&&
           /^xukmi\/MainItemStudioAlphaPlus(?:Tess)?$/i.test(layer.shader)&&
           layer.explicitQueue&&layer.queue>2500&&layer.queue<base.queue&&
           layer.floats._alpha>0&&layer.floats._alpha<1&&
           layer.textures.some(t=>t.property==="_MainTex"&&t.texture))
          base.fringeMask=true;
        entry.key=copyKey;
        // Appended material slots are drawn on the final valid submesh.
        if(groups.length)groups.push({...groups.at(-1),materialIndex:item.materials.length});
      }else{
        const renamed=actual!==normalize(input.name);
        entry.key=sourceKey;
        if(rows.length||imported||renamed){
          const key=imported||renamed ? JSON.stringify(["instance",prefix,id,actual,imported]) : prefix+id;
          if (!sources.has(key)) sources.set(key,override(input,rows,key,images,used,renamed?actual:input.name));
          entry.key=key;
        }
      }
      if (imported) for (const row of rows) if (used.has(row)) importedEdits.add(row);
      entry.index=item.materials.push(entry.key)-1;
    }
    if (hidden) continue;
    // A resolved "none" entry explicitly turns off the separate stock iris.
    // Keep the geometry for overlays and custom replacement textures.
    const side=/^cf_Ohitomi_([LR])02(?:_\d+)?$/i.exec(item.name)?.[1]?.toUpperCase();
    if(side&&entries.length===ids.length&&info.emptyPupils?.[side]&&
       !(info.useOverlays!==false&&["EyeOver","EyeUnder"].some(k=>info.overlays?.[k+side]||info.overlays?.[k]))&&
       item.materials.every(id=>!sources.get(id)?.edited?.has("_MainTex")))continue;
    if (entries.length!==ids.length) item.geometry={...item.geometry,groups};
    for (const id of item.materials) {
      const mat=sources.get(id);
      const family=shaderFamily(mat.shader,info.game,info.kkltVersion);
      if (family==="fallback" && mat.shader) unknown.add(mat.shader);
      else if (family!=="Unity") families.add(family);
    }
    meshes.push(item);
  }
  resolveLayeredTops(meshes,sources);
  if(info.game==="kk")resolveConvertedTops(meshes,sources);
  // Classify by individual record, never by number of meshes sharing it.
  // A dormant target is identifiable but did not participate in this draw.
  const rows=new Map();
  let inactive=0;
  for (const [index,edit] of edits.entries()) {
    if (used.has(edit)) continue;
    const prefix=scope(edit.object,edit.slot)+"/";
    const otherShoes=(info.game==="kk"||info.game==="kks")&&info.hasShoeChoice&&edit.object===1&&
      (info.shoes===0&&edit.slot===8||info.shoes===1&&edit.slot===7)&&!slots.has(prefix);
    const state=dormant.get(edit)||(otherShoes?"未选用这双鞋，可切换预览":undefined);
    if (state) inactive++;
    const kind=edit.kind==="renderer" ? "渲染器" : "材质";
    const key=JSON.stringify([prefix,kind,edit.name,state]);
    if (!rows.has(key)) {
      const available=slots.get(prefix);
      let reason=state;
      const target=info.materialSlots?.[scope(edit.object,edit.slot)];
      if(!reason&&!available&&info.materialSlots){
        if(!target)reason="当前方案没有此部件";
        else if(target.missing)reason="缺失或未能解析 Mod";
        else if(target.id===99999999)reason="未解析的物品编号";
        else reason="已选部件未返回网格";
      }
      if (!reason && !available) reason="未加载此槽位";
      if (!reason && importedSlots.has(prefix)) reason="与当前 ObjImport 网格名称不符";
      if (!reason && edit.kind==="renderer") reason="找不到同名渲染器";
      if (!reason) reason="槽位内没有同名材质";
      const hint=!state && available && kind==="材质" ? [...available].slice(0,3).join("、") : "";
      rows.set(key,{slot:edit.slot,object:edit.object,name:edit.name,reason,hint,target,count:0,inactive:!!state,indices:[]});
    }
    rows.get(key).indices.push(index);
    rows.get(key).count++;
  }
  const skipped=edits.length-used.size-inactive;
  const notes=[];
  if(missingSlots.size)notes.push("未找到材质，已跳过对应子网格 · "+[...missingSlots].slice(0,12).join("、"));
  if (skipped) notes.push("有 "+skipped+" 条材质或渲染器记录未定位，可查看匹配明细。");
  if (unknown.size) notes.push("以下 Shader 使用兼容材质近似 · "+[...unknown].slice(0,8).join("、"));
  const report={matched:used.size,total:edits.length,families:[...families]};
  if(externalCoat){
    report.externalCoat=true;
    if(!info.externalCoat)notes.push("游戏目录缺少附加外套，已保留原上衣。可在「插件」启用外部仓库外套。");
  }
  if(clothingHides.size)report.clothingHides=[...clothingHides];
  if(frontPasses.size)report.frontPasses=frontPasses.size;
  if(info.maker?.length)report.maker=applyMaker(meshes,sources,info.maker);
  return {sources,meshes,notes,report,diagnostics:{rows:[...rows.values()],inactive,skipped,imported:importedEdits.size}};
}
