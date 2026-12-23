import {shaderProfiles} from "./model-shader-profiles.js";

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

// Share the resolved uniforms between initial scene export and live edits.
// Material names select predefined profiles only, never executable code.
export function unityMaterial(mat,source,eye,tex){
  const get=k=>mat.unityParameters?.[k]?.value;
  const rgb=c=>c?.clone().convertLinearToSRGB().toArray()||[1,1,1];
  const flags=mat.defines;
  const kind=flags.OP_HAIR?1:flags.OP_SKIN?2:flags.OP_EYE?3:flags.OP_NATIVE_CLOTH?4:0;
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
    normalScale:mat.normalScale?.x??0,customNormal:!!flags.OP_ME_NORMAL,
    native:!!(flags.OP_NATIVE_HAIR||flags.OP_NATIVE_BODY||flags.OP_NATIVE_FACE),
    balance:!!flags.OP_BALANCE_SHADE,unlit:!!flags.OP_UNLIT,sheer:!!flags.OP_SHEER,linearMain:!!flags.OP_LINEAR_MAIN,
    paintedCloth:!!flags.OP_PAINTED_CLOTH,itemMask:!!flags.OP_ITEM_MASK,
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
  const data={aligned,irisProfile,expressionST,sourceCull:!!mat.userData.sourceCull,tilt:source.floats?._rotation??0,
    highlightA:irisProfile?eyeColor(1):null,highlightB:irisProfile?eyeColor(2):null,
    draw:unityDrawState(mat.userData.draw,source,eye),kind,eye,name:source.name,main:tex(mat.map),detail:tex(get(kind===1?"opDetail":"opClothDetail")),
    edits:["_Color","_ShadowColor","_alpha"].reduce((v,k,i)=>source.edited?.has(k)?v|(1<<i):v,0),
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
