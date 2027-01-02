import {shaderProfiles} from "./model-shader-profiles.js";
import {earlyPlusAtlas} from "./model-draw-state.js";

// A shader-only swap can reuse the native garment's texture bindings.
// Texture edits need the general draft path, including UV-only changes.
export function garmentShaderDraft(part,source,changes){
  if(!["clothes","clothesPart"].includes(part?.role)||[107,108].includes(part.categoryNo)||
     !/^KKU(?:TS|SS)(?:alpha)?$/.test(source.shader)||source.copied||
     !changes.some(c=>c.kind==="shader"&&c.shader===source.shader)||changes.some(c=>c.kind==="texture"))return;
  const props=[],valid=name=>/^_[a-zA-Z0-9_]{1,80}$/.test(name);
  for(const name of new Set([...(source.shaderDefaults||[]),...(source.edited||[])])){
    if(!valid(name))continue;
    const color=source.colors?.[name],scalar=source.floats?.[name];
    if(Array.isArray(color)&&color.length===4&&color.every(Number.isFinite))props.push({name,color});
    else if(Number.isFinite(scalar))props.push({name,scalar});
  }
  const keywords=Object.entries(source.keywordEdits||{}).filter(([name])=>valid(name))
    .slice(0,128).map(([name,on])=>({name,on}));
  return {shader:source.shader,queue:source.queue??-1,props,keywords};
}

export function liningSurface(data,source){
  // A live material edit may explicitly switch the paired slot to Cull Off.
  if(["_Cull","_CullMode","_CullOption"].some(k=>source?.edited?.has(k)))return data;
  return data.draw?.cull===0?{...data,draw:{...data.draw,cull:2},sourceCull:true}:data;
}

// A second material can be an inset shell. For an explicitly uniform
// offset we can move the existing vertices without inventing tessellation
// or sampling an unrelated channel as a displacement map.
export function shellOffset(source){
  if(!source.copied||!/^xukmi\/.+Tess(?:Reflect)?$/i.test(source.shader)||
     !source.edited?.has("_DisplaceFull")||!source.edited?.has("_DisplaceMultiplier")||
     source.textures?.some(t=>t.property==="_DisplaceTex"&&t.texture))return 0;
  const distance=source.floats?._DisplaceFull*source.floats?._DisplaceMultiplier;
  return Number.isFinite(distance)?Math.max(-.03,Math.min(.03,distance)):0;
}

// -1 means the material inherits its shader's queue. Keep the synthetic
// stencil pair, split passes and explicit card overrides in their own order.
export function unityDrawState(draw,source,eye){
  if(!draw||source.queue!==-1||source.game==="kks"||eye||source.copied||
     source.insideFringe||source.fringeMask||source.makerQueue!=null)return draw;
  if(source.passState?.queue===draw.queue)return draw;
  const shader=source.shader==="toon_nose_lod0"?"Shader Forge/toon_nose_lod0":source.shader;
  if(!/^Shader Forge\/(main_skin|main_hair|main_alpha|main_item|toon_nose_lod0)$/.test(shader))return draw;
  const queue=shaderProfiles.get(shader)?.queue;
  return Number.isInteger(queue)&&queue>=1000&&queue<=5000?{...draw,queue}:draw;
}

// Body overlays are independent of the controller's composited skin atlas.
// Keep the aligned surface for ordinary skin, split passes and custom depth.
export function nativeBodyLayers(part,source,surface){
  return part?.role==="body"&&source.shader==="KKUTS"&&!source.copied&&surface.kind===2&&
    !surface.face&&!surface.eye&&!surface.blend&&surface.depthWrite&&surface.opacity===1&&
    surface.main>=0&&surface.draw?.zTest===4&&surface.draw.comp===8&&!surface.draw.write&&
    source.textures.some(t=>t.texture?.startsWith("me:")&&source.edited?.has(t.property)&&
      ["_Set_HighColorMask","_Outline_Sampler","_NormalMask","_overtex1","_overtex2","_overtex3"].includes(t.property));
}

// KKS Plus swaps keep the controller's shadow and specular settings. A
// packed prefab normal sometimes occupies both texture slots. Do not also
// use it as a colour mask unless the card assigned it or changed its UV.
export function plusGarmentAtlas(game,part,source){
  return game==="kks"&&["clothes","clothesPart"].includes(part?.role)&&
    /^xukmi\/MainOpaquePlus(?:Tess)?$/.test(source.shader)&&source.edited?.has("shader")&&
    source.edited.has("_MainTex")&&source.textures.some(t=>t.property==="_MainTex"&&t.texture?.startsWith("me:"));
}

// KK's MaterialEditor uploads replacement PNGs through a colour render
// texture. Only its clothing albedo needs that extra transfer. Controller
// dyes, data masks and the KKS upload path retain their original encoding.
export function legacyUtsAtlas(game,part,source){
  return game==="kk"&&["clothes","clothesPart"].includes(part?.role)&&
    /^KKUTS(?:alpha)?(?:_Tess)?$/.test(source.shader)&&!source.copied&&
    !!source.edited?.has("_MainTex")&&source.textures.some(t=>t.property==="_MainTex"&&t.texture?.startsWith("me:"));
}
export function duplicateDetail(source,maps){
  if(source.edited?.has("_DetailMask")||source.edited?.has("_NormalMap"))return -1;
  const normal=maps.find(m=>m.name==="_NormalMap");
  if(!normal)return -1;
  return maps.findIndex(m=>m.name==="_DetailMask"&&m.index===normal.index&&
    m.uv.every((v,i)=>v===normal.uv[i]));
}

// A skin patch on tight clothing can share triangles with the body.
// Keep the same coverage and diffuse layers across their boundary.
export function inheritBodyLayers(body,patch,source){
  if(body?.replacement?.shader!=="KKUTS"||!/^c[fm]_m_body$/.test(body.name)||
     patch.name!=="DoNotEdit_"+body.name||patch.kind!==2||patch.copied||patch.replacement||
     patch.blend||!patch.depthWrite||patch.opacity!==1||patch.draw?.zTest!==4||patch.draw.comp!==8||patch.draw.write||
     !["main","under","over","mask","garmentBit"].every(k=>patch[k]===body[k])||
     !["Shader Forge/main_skin","Koikano/main_skin"].includes(source?.shader)||
     source.explicitQueue||source.makerQueue!=null)return;
  const props=[];
  for(const name of source.edited||[]){
    // Preserve independent scalar edits, but never replace an authored map,
    // colour, program or render state with the body's binding.
    if(!["_rimV","_rimpower","_SpecularPower"].includes(name)||!Number.isFinite(source.floats?.[name]))return;
    props.push({name,scalar:source.floats[name]});
  }
  // ChaCopyBodyMaterial copies the controller skin before ME applies the
  // body's extra KKUTS highlight. Repeating that highlight on the patch
  // creates a bright streak which stops abruptly at the garment edge.
  const spec=body.replacement;
  const inherited=spec.maps.some(m=>m.name==="_Set_HighColorMask")?
    [...spec.props.filter(p=>p.name!=="_HighColor"),{name:"_HighColor",color:[0,0,0,1]}]:spec.props;
  patch.replacement={...spec,props:[...inherited,...props]};
}

// ChaCopyBodyMaterial adds a second patch of skin to some garments.
// At equal depth Unity can draw it over the body or under it depending
// on allocation order. Give the original body the last equal-depth pass.
export function resolveBodyCopyQueue(body,patch,source){
  const queue=body?.draw?.queue;
  if(!body||!patch||!source||!/^c[fm]_m_body$/.test(body.name)||
     patch.name!=="DoNotEdit_"+body.name||patch.main!==body.main||!(body.main>=0)||
     source.shader!=="Shader Forge/main_skin"||source.queue!==-1||source.explicitQueue||
     source.makerQueue!=null||source.copied||source.edited?.size||
     queue!==shaderProfiles.get(source.shader)?.queue||!Number.isInteger(queue)||
     patch.draw?.queue!==queue||body.blend||patch.blend||!body.depthWrite||!patch.depthWrite||
     body.draw.zTest!==4||patch.draw.zTest!==4||body.draw.write||patch.draw.write)return;
  patch.draw={...patch.draw,queue:queue-1};
}

// A painted KKS hair accessory without a dye mask ignores the native
// colour property. Keep untouched atlases native. Use the same tint path
// for a live ME override and its saved equivalent.
export function paintedHairTint(game,part,source,data,tint){
  return game==="kks"&&part?.role==="accessory"&&!source.copied&&
    source.shader==="Shader Forge/main_hair"&&!data.eye&&data.kind===1&&!data.blend&&
    data.cutoff>0&&data.gradient<0&&source.edited?.has("_MainTex")&&
    source.textures.some(t=>t.property==="_MainTex"&&t.texture)&&
    source.textures.every(t=>!t.texture||t.property==="_MainTex")&&
    !!tint?.slice(0,3).some(v=>Math.abs(v-1)>1e-5);
}

// Share the resolved uniforms between initial scene export and live edits.
// Material names select predefined profiles only, never executable code.
export function alignedReason(game,part,source,data){
  if(source.edited?.has("_Color")&&paintedHairTint(game,part,source,data,source.colors?._Color))return "paintedHairTint";
  if(game!=="kk"||!part||source.copied||data.eye)return;
  const shader=source.shader, edited=key=>source.edited?.has(key);
  // The native portrait path suppresses the stock outline to avoid extra
  // mouth and eyelid strokes. Preserve a face which depends on that contour.
  if(part.role==="head"&&data.face&&shader==="Shader Forge/main_skin"&&
     data.aligned.ink?.width>0&&source.floats?._outline>0&&
     (!edited("shader")||part.guid&&source.passState?.outline===true)&&
     !["_outline","_OutlineOn","_LineWidthS","_linewidth"].some(edited)&&
     source.keywordEdits?._OUTLINE_ON!==false)return "faceOutline";
  if(!edited("_MainTex"))return;
  const atlasOnly=source.textures.every(t=>!t.texture||t.property==="_MainTex");
  if(!atlasOnly)return;
  // A cutout fringe on a converted accessory needs its alpha test. The
  // original opaque hair pass can otherwise expose the whole atlas.
  if(part.role==="accessory"&&data.kind===1&&!data.blend&&data.cutoff>0&&
     /^(?:Shader Forge\/main_hair|Shader Forge\/main_hair_front)$/.test(shader))return "cutoutHair";
  if(!["clothes","clothesPart"].includes(part.role)||!part.guid||!data.blend)return;
  if(shader==="Shader Forge/main_alpha"&&!edited("shader")||
     shader==="Shader Forge/main_item_studio_alpha"&&edited("shader")&&data.depthWrite)
    return "layeredAlpha";
}

// Native RGB can be paired with a contour or an alpha-only pass. These
// require a known forward state and cannot be applied to arbitrary layers.
export function nativeSurfacePlan(game,part,source,surface,reason,repeated=false){
  if(!["kk","kks"].includes(game)||!part||source.copied||surface.eye||source.insideFringe||
     surface.mask>=0||surface.draw?.write)return;
  const {shader,edited}=source;
  const changed=k=>!!edited?.has(k);
  if(["_ZTest","_ZWrite","_Cull","_SrcBlend","_DstBlend","_Stencil","_StencilRef",
      "_StencilComp","_StencilPass"].some(changed))return;
  const mapped=k=>source.textures?.some(t=>t.property===k&&t.texture);
  // MainAlphaPlus binds its own culling, cutoff and depth switches. Use its
  // native reflection maps for early cutouts. Late lace layers keep the
  // aligned shader's separate alpha blend over a transparent canvas.
  if(game==="kk"&&part.role==="accessory"&&shader==="xukmi/MainAlphaPlus"&&
     !reason&&!repeated&&surface.kind===0&&surface.blend&&surface.depthWrite&&
     surface.opacity===1&&surface.main>=0&&surface.under<0&&surface.over<0&&
     !surface.aligned?.depthFirst&&!surface.aligned?.sheer&&!source.runtimeClothes?.useColor&&
     surface.draw?.zTest===4&&surface.draw.src===5&&surface.draw.dst===10&&surface.draw.queue<=2500&&
     changed("shader")&&changed("_MainTex")&&!changed("_alpha")&&!changed("_Alpha")&&
     mapped("_MainTex")&&!mapped("_AlphaMask")){
    if(surface.cutoff===0&&earlyPlusAtlas(source))return {direct:true};
    if(surface.cutoff>0&&changed("_AlphaOptionZWrite")&&source.floats?._AlphaOptionZWrite===1&&
       source.floats._AlphaOptionCutoff===1)return {direct:true};
  }
  if(["_CullOption","_AlphaOptionZWrite","_Cutoff"].some(changed))return;
  if(game!=="kk"&&part.role!=="accessory")return;
  if(reason==="faceOutline"&&surface.main>=0&&surface.face&&shader==="Shader Forge/main_skin")return {contour:true};
  if(changed("_alpha"))return;
  if(surface.over>=0||surface.under>=0)return;
  // main_hair with a painted cutout atlas and no dye mask ignores the ME
  // tint on reload. Match the live cutout draft for explicitly tinted slots.
  if(reason==="cutoutHair"&&changed("_Color")&&surface.gradient<0&&
     source.colors?._Color?.slice(0,3).some(v=>Math.abs(v-1)>1e-5))return;
  if(reason==="cutoutHair"&&!repeated&&surface.depthWrite&&shader==="Shader Forge/main_hair"&&
     surface.main>=0&&!changed("shader"))return {cutout:true};
  if(reason==="cutoutHair"||surface.kind===1||!["clothes","clothesPart","accessory"].includes(part.role))return;
  // The clothing controller has already baked the dye mask into MainTex.
  // Keep the original leather reflection and normal response on footwear.
  if(game==="kk"&&part.role==="clothes"&&part.categoryNo===112&&shader==="xukmi/MainOpaquePlus"&&
     source.runtimeClothes?.useColor&&!reason&&!changed("shader")&&!changed("_MainTex")&&
     surface.opacity===1&&surface.depthWrite&&surface.main>=0&&surface.draw?.zTest===4&&
     surface.draw.queue<=2500&&!surface.aligned?.sheer&&!surface.aligned?.depthFirst&&
     mapped("_MainTex")&&mapped("_NormalMap")&&!mapped("_AlphaMask"))return {direct:true};
  if(surface.opacity!==1||!surface.depthWrite||surface.aligned?.depthFirst||surface.aligned?.sheer||
     surface.draw?.zTest!==4||source.runtimeClothes?.useColor)return;
  if(part.role==="accessory"&&!surface.blend&&shader==="Shader Forge/main_item"&&surface.aligned?.itemMask&&
     mapped("_ColorMask")&&!mapped("_AlphaMask")&&!changed("shader")&&
     (surface.main>=0||!mapped("_MainTex")&&!changed("_MainTex")))return {maskDye:true};
  if(part.role==="accessory"&&!surface.blend&&shader==="KKUTSitem"&&changed("shader")&&
     mapped("_MainTex")&&surface.main>=0&&!mapped("_AlphaMask"))return {direct:true};
  // A hair accessory can be switched from main_item to main_opaque by
  // MaterialEditor. Its old RGB dye mask does not replace the authored ramp.
  if(game==="kk"&&part.role==="accessory"&&part.categoryNo===122&&!surface.blend&&
     shader==="Shader Forge/main_opaque"&&changed("shader")&&changed("_AnotherRamp")&&
     mapped("_AnotherRamp")&&mapped("_MainTex")&&surface.main>=0&&!mapped("_AlphaMask"))return {direct:true};
  if(game!=="kk"||surface.main<0||!mapped("_MainTex")||mapped("_AlphaMask")||mapped("_ColorMask")||mapped("_ColMask"))return;
  // Equal-depth coverage must run once per surface. Do not infer a simple
  // opacity from studio layers, shared cutouts, or a custom blend equation.
  if(surface.blend){
    if(repeated||shader!=="Shader Forge/main_alpha"||surface.draw.cull!==0||
       surface.draw.src!==5||surface.draw.dst!==10||!(surface.draw.queue>2500)||
       !source.textures.every(t=>!t.texture||t.property==="_MainTex"))return;
    return {restoreAlpha:true};
  }
  if(reason||part.role==="clothes"&&[107,108,110,111].includes(part.categoryNo))return;
  if(shader==="Shader Forge/main_opaque"||shader==="Shader Forge/main_item"||
      shader==="Shader Forge/main_alpha"||shader==="KKUTSitem"&&changed("shader")||
      shader==="xukmi/MainOpaquePlus"&&mapped("_NormalMap")&&mapped("_ReflectionMapCap"))
    return {direct:true};
}

export function unityMaterial(mat,source,eye,tex){
  const get=k=>mat.unityParameters?.[k]?.value;
  const rgb=c=>c?.clone().convertLinearToSRGB().toArray()||[1,1,1];
  const flags=mat.defines;
  const kind=flags.OP_HAIR?1:flags.OP_SKIN?2:flags.OP_EYE?3:flags.OP_NATIVE_CLOTH?4:0;
  // Keep the authored ramp extent separate from the compatibility threshold.
  // Bodies and generated clothing dyes use different masks from face shading.
  const extend=source.floats?._ShadowExtend;
  const rampSurface=flags.OP_NATIVE_BODY||flags.OP_NATIVE_CLOTH&&source.runtimeClothes?.useColor;
  const standardRamp=!!rampSurface&&source.game!=="kks"&&Number.isFinite(extend)&&!mat.transparent&&
    !source.copied&&!flags.OP_UNLIT&&!flags.OP_SHEER&&!flags.OP_PAINTED_CLOTH&&
    !["_AnotherRamp","_rampshift","_rampcontrast"].some(k=>source.edited?.has(k));
  const tinted=!!(source.edited?.has("_ShadowColor")||source.edited?.has("_shadowcolor"));
  // An edited shadow colour replaces the stock tint, not the light ramp.
  // Zero is a valid extent. Keep eligibility independent from band width.
  const dyedCloth=standardRamp&&!tinted&&!!flags.OP_NATIVE_CLOTH;
  const tintedCloth=standardRamp&&tinted&&!!flags.OP_NATIVE_CLOTH&&source.shader==="Shader Forge/main_opaque";
  // An imported garment can include socks, straps and shoes on one atlas.
  // Select by the resolved shader, including live edits, never by slot.
  const rimV=source.floats?._rimV;
  const mainAlpha=kind===4&&!eye&&source.game!=="kks"&&source.shader==="Shader Forge/main_alpha"&&
    !source.copied&&!flags.OP_UNLIT&&Number.isFinite(rimV)&&Number.isFinite(source.floats._rimpower);
  // Export the resolved surface parameters after card tints, overlays and edits.
  // Colours in this block are linear, unlike the legacy game material fields.
  const v=k=>get(k)?.toArray();
  const st=m=>m?[...m.repeat.toArray(),...m.offset.toArray()]:[1,1,0,0];
  const aligned={shellOffset:shellOffset(source),stockGloss:!!flags.OP_STOCK_GLOSS,
    depthFirst:!!mat.userData.depthFirst,
    insideFringe:mat.userData.fringeAlpha!=null,fringeAlpha:mat.userData.fringeAlpha??0,
    alphaReduction:flags.OP_ALPHA_LIMIT?1-get("opAlphaLimit"):0,
    clothOverride:!!flags.OP_CLOTH_OVERRIDE,linearAlpha:!!flags.OP_LINEAR_ALPHA,
    ramp:tex(get("opRamp")),trimRamp:tex(get("opTrimRamp")),lines:tex(get("opLines")),normal:tex(mat.normalMap),
    detailST:st(get(kind===1?"opDetail":"opClothDetail")),linesST:st(get("opLines")),normalST:st(mat.normalMap),
    gradientST:st(get("opColourMask")),glossST:st(get("opGloss")),
    normalScale:mat.normalScale?.x??0,customNormal:!!flags.OP_ME_NORMAL,srgbNormal:!!flags.OP_SRGB_NORMAL,
    native:!!(flags.OP_NATIVE_HAIR||flags.OP_NATIVE_BODY||flags.OP_NATIVE_FACE),
    balance:!!flags.OP_BALANCE_SHADE,unlit:!!flags.OP_UNLIT,sheer:!!flags.OP_SHEER,linearMain:!!flags.OP_LINEAR_MAIN,
    paintedCloth:!!flags.OP_PAINTED_CLOTH,itemMask:!!flags.OP_ITEM_MASK,
    mainAlpha,rimV:mainAlpha?Math.min(1,Math.max(0,rimV)):0,
    plusHosiery:!!flags.OP_PLUS_HOSIERY,
    plusBody:!!flags.OP_PLUS_BODY,plusAlbedo:!!flags.OP_PLUS_ALBEDO,
    edgeExtend:standardRamp&&!tinted?Math.min(1,Math.max(0,extend)):0,dyedCloth,tintedCloth,
    band:[get("opThreshold"),get("opRampContrast"),get("opRim"),get("opTrimThreshold")??0],
    skinShadow:v("opSkinShadow"),skinGloss:v("opSkinGloss"),
    skin:[get("opSkinPower")??0,get("opSkinHeight")??.985,get("opSkinLines")??1,flags.OP_SKINPLUS_BAKED?1:0],
    hair:[get("opHairSharpness")??110,...(v("opHairParallax")??[0,0]),flags.OP_PAINTED_HAIR?1:0],
    cloth:[...(v("opClothChannels")??[0,1,1]),get("opClothDetailGain")??1],
    clothSpec:[...(v("opClothSpecColour")??[1,1,1]),get("opClothSpecular")??0],
    ink:mat.userData.ink,
    mod:flags.OP_MOD?[get("opSmooth"),get("opMetal"),get("opSpecular"),get("opContrast")]:null,
    spec:v("opSpecColour"),emission:v("opEmission"),panner:v("opPanner"),rimColour:v("opRimColour"),
    steps:v("opSteps"),feathers:v("opFeathers"),shade2:v("opShade2"),systemShadow:v("opSystemShadow"),surface:!!flags.OP_SURFACE,
    capture:tex(get("opCapture")),dye:tex(get("opDye")),emissionMap:tex(get("opEmissionTex")),
    utsCapture:flags.OP_UTS_CAPTURE?Array.from(get("opUtsCapture")):undefined,
    highMaps:flags.OP_HIGH_MAP||flags.OP_HIGH_MASK?[tex(get("opHighMap")),tex(get("opHighMask"))]:undefined,
    highST:flags.OP_HIGH_MAP?st(get("opHighMap")):undefined,
    highMaskST:flags.OP_HIGH_MASK?st(get("opHighMask")):undefined,
    captureMask:tex(get("opCaptureMask")),captureMaskST:st(get("opCaptureMask")),maskedCapture:!!flags.OP_CAPTURE_MASK,
    dyeST:st(get("opDye")),emissionST:st(get("opEmissionTex")),dye2:v("opDye2"),dye3:v("opDye3"),
    reflection:[get("opCaptureAngle")??0,get("opCaptureStrength")??0,get("opCaptureBlend")??0,get("opOcclusion")??0],
    modRim:[get("opRimPower")??1,get("opRimGain")??0,get("opDetailStrength")??0,0]
  };
  // KK eye shaders rotate only the iris. Glints have independent UVs,
  // tints and opacity. Keep the straight RGBA colours until the player.
  const irisProfile=kind===3&&/^(?:Shader Forge\/)?toon_eye_lod0$/.test(source.shader)?1:
    kind===3&&source.shader==="xukmi/EyePlus"?2:0;
  // MaterialEditor can replace the stock eye program after ChaControl has
  // assigned both highlights. These two passes have no _overtex samplers.
  // Keep pupil motion and its overlay UV domain independent of glint maps.
  const skipGlints=kind===3&&/^Shader Forge\/(main_alpha|main_item_emission)$/.test(source.shader);
  const eyeColor=n=>{
    const c=source.colors?.["_overcolor"+n];
    return [c?.[0]??1,c?.[1]??1,c?.[2]??1,c?.[3]??.75];
  };
  const expression=source.textures?.find(t=>t.property==="_expression");
  const expressionST=expression?[...(expression.scale||[1,1]),...(expression.offset||[0,0])]:null;
  const meAlbedo=!!source.edited?.has("_MainTex")&&!!source.textures?.some(t=>t.property==="_MainTex"&&t.texture?.startsWith("me:"));
  const data={aligned,irisProfile,expressionST,meAlbedo,sourceCull:!!mat.userData.sourceCull,tilt:source.floats?._rotation??0,
    highlightA:irisProfile?eyeColor(1):null,highlightB:irisProfile?eyeColor(2):null,
    draw:unityDrawState(mat.userData.draw,source,eye),kind,eye,name:source.name,main:tex(mat.map),detail:tex(get(kind===1?"opDetail":"opClothDetail")),
    edits:["_Color","_ShadowColor","_alpha"].reduce((v,k,i)=>source.edited?.has(k)?v|(1<<i):v,0),
    bodyMasks:mat.userData.bodyMasks?.flatMap(({bit,map})=>[bit,tex(map)]),
    mask:tex(get("opMask")),garmentBit:mat.userData.garmentBit||0,channels:get("opMaskChannels")?.toArray()||[1,1],
    under:tex(get("opUnder")),over:tex(get("opOver")),gradient:tex(get("opColourMask")),gloss:tex(get("opGloss")),
    root:rgb(get("opRoot")),tip:rgb(get("opTip")),color:rgb(mat.color),shadow:rgb(get("opShade")),
    uv:[...(mat.map?.repeat.toArray()||[1,1]),...(mat.map?.offset.toArray()||[0,0])],
    opacity:mat.opacity,cutoff:mat.alphaTest,blend:mat.transparent,depthWrite:mat.depthWrite,
    order:mat.userData.order||0,face:!!flags.OP_FACE,iris:!!flags.OP_IRIS,amount:get("opHairPower")??0,
    gazeSide:mat.userData.gazeSide||0,glintY:v("opGlintY"),
    glintA:skipGlints?-1:tex(get("opGlintA")),glintB:skipGlints?-1:tex(get("opGlintB")),
    glintColorA:rgb(get("opGlintColourA")),glintColorB:rgb(get("opGlintColourB")),
    copied:!!source.copied,trim:get("opClothChannels")?.x||0};
  return data;
}
