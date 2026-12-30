// Whitelisted Unity material enums. These are Three.js public numeric constants
// (our reduced vendor build only re-exports a subset of the symbolic names).
const depth=[1,0,2,4,3,6,7,5,1]; // disabled, never, less, equal, LE, greater, NE, GE, always
const factors=[200,201,208,202,209,204,203,206,207,210,205];
const tests=[519,512,513,514,515,516,517,518,519];
const operations=[7680,0,7681,7682,7683,5386,34055,34056];
const eyeBit=128;
// HairFrontPlus has complementary forward passes. The second one tests
// the same atlas cutoff, then outputs constant coverage inside the eye
// stencil. Only plan this when an earlier pass really writes the mask.
export function splitEyeFringes(items,sources,eyePass,game){
  if(game!=="kk")return 0;
  let mask=Infinity,iris=Infinity;
  for(const item of items){
    if(item.shadowCastingMode===3)continue;
    for(const g of item.geometry.groups){
      const s=sources.get(item.materials[g.materialIndex]);
      if(!s||!Number.isFinite(s.queue)||s.queue<1000)continue;
      const pass=eyePass(item.name,s.name);
      if(pass===1&&/^(?:Shader Forge\/)?toon_eyew_lod0$|^xukmi\/EyeW?Plus$/i.test(s.shader))mask=Math.min(mask,s.queue);
      if(pass===2)iris=Math.min(iris,s.queue);
    }
  }
  let count=0;
  for(const item of items){
    const extras=[];
    for(const [index,id] of [...item.materials].entries()){
      const s=sources.get(id);
      if(!s||s.fringeMask||s.insideFringe||s.copied||s.shader!=="xukmi/HairFrontPlus"||
         !(s.queue>Math.max(mask,iris))||!Number.isFinite(s.floats?._transparency)||
         ["_Stencil","_StencilRef","_StencilComp","_StencilPass","_SrcBlend","_DstBlend","_ZWrite"].some(k=>s.edited?.has(k)))continue;
      const groups=item.geometry.groups.filter(g=>g.materialIndex===index&&g.count>0);
      if(!groups.length)continue;
      const outside=JSON.stringify(["fringe-out",id]),inside=JSON.stringify(["fringe-in",id]);
      sources.set(outside,{...s,id:outside,fringeMask:true,pairedFringe:true});
      sources.set(inside,{...s,id:inside,insideFringe:true,pairedFringe:true});
      item.materials[index]=outside;
      const slot=item.materials.push(inside)-1;
      for(const g of groups)extras.push({...g,materialIndex:slot});
      count++;
    }
    if(extras.length)item.geometry={...item.geometry,groups:[...item.geometry.groups,...extras]};
  }
  return count;
}
// Read numeric pass fields or bounded material-property references only.
// Explicit edits and the dedicated iris/fringe passes take precedence.
export function forwardState(source){
  const state=source.passState;
  if(!state)return null;
  const result={};
  for(const [key,max] of [["cull",2],["test",8],["write",1],["src",10],["dst",10],["queue",5000]]){
    const raw=state[key];
    const n=typeof raw==="string"&&/^_[A-Za-z0-9_]{1,80}$/.test(raw)?source.floats?.[raw]:raw;
    if(Number.isInteger(n)&&n>=(key==="queue"?1000:0)&&n<=max)result[key]=n;
  }
  return result;
}

// A zero cutoff doesn't disable MainAlphaPlus's default ZWrite. On early
// double-sided, painted accessories the back can otherwise cover the front.
// Leave layered, masked and deliberately translucent materials alone.
export function earlyPlusAtlas(source){
  const f=source.floats,edits=source.edited;
  return source.shader==="xukmi/MainAlphaPlus"&&source.queue>=1000&&source.queue<=2500&&
    f?._Cutoff===0&&f._CullOption===0&&f._AlphaOptionZWrite!==0&&f._AlphaOptionCutoff!==0&&
    edits?.has("shader")&&edits.has("_MainTex")&&edits.has("_Cutoff")&&edits.has("_CullOption")&&
    !["_Alpha","_alpha","_ZWrite","_ZTest","_SrcBlend","_DstBlend"].some(k=>edits.has(k))&&
    source.textures?.some(t=>t.property==="_MainTex"&&t.texture)&&
    source.textures.every(t=>!t.texture||t.property==="_MainTex");
}

export function applyDrawState(mat,source,eye=0,layeredFringe=false) {
  const f=source.floats||{}, edited=k=>source.edited?.has(k);
  const read=(key,max,def)=>edited(key)&&Number.isInteger(f[key])&&f[key]>=0&&f[key]<=max?f[key]:def;
  // D3D11 Forward pass state. The alpha copy uses its own depth switch,
  // independent of the opaque base it inherited in MaterialEditor.
  const studio=/^xukmi\/MainItemStudioAlphaPlus$/i.test(source.shader);
  // A late main_alpha iris follows translucent facial decals. Keep the
  // white stencil early and use mesh depth so nearer hair still wins.
  const lateEye=eye===2&&!layeredFringe&&source.explicitQueue&&Number.isInteger(source.queue)&&
    source.queue>=3000&&source.queue<=5000&&source.shader==="Shader Forge/main_alpha";
  const eyeWhite=/^xukmi\/EyeWPlus$/i.test(source.shader);
  // These KKUTS forward passes bind _CullMode, not the vanilla _Cull.
  // Keep the serialized default even if no card edit was required.
  const uts=/^KKUTS(?:hair|item|alpha)?$/i.test(source.shader)&&source.game!=="kks";
  const alpha=/^KKUTSalpha$/i.test(source.shader);
  const cull=uts?(Number.isInteger(f._CullMode)&&f._CullMode>=0&&f._CullMode<=2?f._CullMode:alpha?2:0):
    read("_CullOption",2,read("_Cull",2,studio||/^(KKUSSalpha|IBL_Shader_alpha)$/i.test(source.shader)&&source.game!=="kks"?2:0));
  const state={cull,zTest:read("_ZTest",8,4),src:5,dst:10,ref:0,comp:8,pass:0,read:127,write:0};
  mat.side=[2,1,0][cull];
  if(edited("_Cutoff")&&Number.isFinite(f._Cutoff))mat.alphaTest=Math.min(1,Math.max(0,f._Cutoff));
  if(edited("_SrcBlend")||edited("_DstBlend")){
    state.src=read("_SrcBlend",10,5);
    state.dst=read("_DstBlend",10,10);
    if(state.dst===9)state.dst=10; // saturate is a source factor only
    const opaque=state.src===1&&state.dst===0;
    if(!mat.transparent&&!opaque)mat.depthWrite=false;
    mat.transparent=!opaque;
    if(!opaque){
      mat.blending=5; // CustomBlending
      mat.blendSrc=factors[state.src];mat.blendDst=factors[state.dst];
      mat.blendSrcAlpha=201;mat.blendDstAlpha=205;
      mat.forceSinglePass=true;
    }else mat.depthWrite=true;
  }
  if(studio)mat.depthWrite=!!read("_AlphaOptionZWrite",1,1);
  if(eyeWhite)mat.depthWrite=false;
  mat.depthWrite=!!read("_ZWrite",1,Number(mat.depthWrite));
  // A biased depth-writing copy would reject its own later base pass.
  if(studio&&source.copied&&mat.depthWrite)mat.polygonOffset=false;
  // Bit 7 belongs to the eyelids. Mask user-authored stencil effects to
  // the lower seven bits, so a decal cannot punch a hole for the iris.
  if(eye){
    state.ref=state.read=eyeBit;
    if(eye===1){
      state.write=eyeBit;state.pass=2;
    }else{
      state.comp=3;state.zTest=lateEye?4:8;mat.depthWrite=false;
    }
    mat.userData.eyePass=eye;
    if(lateEye){mat.transparent=true;mat.forceSinglePass=true;}
  }else if(["_Stencil","_StencilRef","_StencilComp","_StencilPass"].some(edited)){
    state.ref=read("_StencilRef",255,read("_Stencil",255,0))&127;
    state.comp=read("_StencilComp",8,8);state.pass=read("_StencilPass",7,0);
    state.read=read("_StencilReadMask",255,127)&127;
    state.write=read("_StencilWriteMask",255,127)&127;
  }else if(layeredFringe&&source.pairedFringe&&source.shader==="xukmi/HairFrontPlus"){
    state.ref=state.read=eyeBit;
    state.comp=source.insideFringe?3:6;
    mat.alphaTest=Math.max(0,Math.min(1,Number.isFinite(f._Cutoff)?f._Cutoff:.5));
    mat.depthWrite=true;
    mat.transparent=true;
    mat.forceSinglePass=true;
    mat.opacity=1;
    if(source.insideFringe){
      state.src=read("_src",10,5);state.dst=read("_dst",10,10);
      if(state.dst===9)state.dst=10;
      mat.blending=5;mat.blendSrc=factors[state.src];mat.blendDst=factors[state.dst];
      mat.blendSrcAlpha=201;mat.blendDstAlpha=205;
      mat.userData.fringeAlpha=1-Math.max(0,Math.min(1,f._transparency));
    }
  }else if(layeredFringe&&source.fringeMask&&!source.pairedFringe){
    state.ref=state.read=eyeBit;
    state.comp=6;
  }else if(layeredFringe&&/^xukmi\/EyeWPlus(?:Tess)?$/i.test(source.shader)&&
           /eyeline|mayuge/i.test(source.name)&&source.queue>2442){
    // Extend the bit only after the dedicated iris has been clipped.
    state.ref=state.read=state.write=eyeBit;
    state.pass=2;
  }
  if(state.pass||state.comp!==8){
    mat.stencilWrite=true;mat.stencilRef=state.ref;mat.stencilWriteMask=state.write;
    mat.stencilFuncMask=state.read;mat.stencilFunc=tests[state.comp];mat.stencilZPass=operations[state.pass];
  }
  const authored=!eye&&!source.copied&&!source.insideFringe&&!source.fringeMask&&source.makerQueue==null?forwardState(source):null;
  if(authored){
    if(authored.test!=null&&!edited("_ZTest"))state.zTest=authored.test;
    // For unprofiled shaders use the serialized forward pass. The stock
    // compatibility shaders already implement their own coverage rules.
    if(!studio&&!uts&&!layeredFringe&&!mat.defines?.OP_HAIR&&!mat.defines?.OP_SKIN&&
       !mat.defines?.OP_EYE&&!mat.defines?.OP_NATIVE_CLOTH&&!source.shader?.startsWith("Shader Forge/")){
      if(authored.cull!=null&&!edited("_CullOption")&&!edited("_Cull")&&!edited("_CullMode")){
        state.cull=authored.cull;
        mat.side=[2,1,0][state.cull];
        mat.userData.sourceCull=authored.cull!==0;
      }
      if(authored.write!=null&&!edited("_ZWrite")&&!edited("_AlphaOptionZWrite"))mat.depthWrite=!!authored.write;
      if(authored.src!=null&&authored.dst!=null&&authored.dst!==9&&!edited("_SrcBlend")&&!edited("_DstBlend")){
        // The preview outputs straight colour even for premultiplied source passes.
        state.src=authored.src===1&&authored.dst===10?5:authored.src;
        state.dst=authored.dst;
        // ZWrite and blending are independent. A depth-writing alpha pass
        // can still need partial coverage from its texture.
        mat.transparent=state.src!==1||state.dst!==0;
        if(mat.transparent&&!edited("_Cutoff")&&!edited("_alphaTest")&&
           source.floats?._Cutoff==null&&source.floats?._alphaTest==null)
          mat.alphaTest=.005;
      }
    }
  }
  mat.depthTest=state.zTest!==0 && !(state.zTest===8&&!mat.depthWrite);
  mat.depthFunc=depth[state.zTest];
  if(!mat.depthTest)mat.depthWrite=false;
  const q=source.queue===-1&&authored?.queue!=null?authored.queue:source.queue;
  const explicit=Number.isInteger(q)&&q>=1000&&q<=5000;
  state.queue=eye&&!lateEye?2440+eye:explicit?q:mat.transparent?3000:2000;
  // A late native queue alone never turns an opaque atlas into a blend.
  // Preserve the preview shader's depth class and the eye stencil sequence.
  const sample=source.makerQueue;
  if(!eye&&Number.isInteger(sample)&&sample>=1000&&sample<=5000&&
     (sample>2500)===(state.queue>2500))state.queue=sample;
  else if(source.copied&&!source.explicitQueue)state.queue=Math.min(5000,state.queue+1);
  mat.userData.draw=state;
  mat.userData.shader=source.shader||"";
  mat.userData.name=source.name;
  mat.userData.copy=!!source.copied;
  return state;
}

// Three ordinarily assigns one order to the entire mesh. MaterialEditor
// copies and multi-material heads share meshes but have independent queues.
export function sortDraws(a,b) {
  const transparent=a.material.transparent;
  const queue=item=>item.material.userData.draw?.queue??((transparent?3000:2000)+item.renderOrder);
  return a.groupOrder-b.groupOrder||queue(a)-queue(b)||
    (transparent?b.z-a.z:a.material.id-b.material.id||a.z-b.z)||a.id-b.id;
}
