import * as T from "./vendor/model/three.js";

// Fixed WebGL profiles for the shader families used by KK/KKS cards.
// No Unity programs, plugin assemblies or card-provided shader source are run.
export const modUniforms=`
#ifdef OP_ALPHA_LIMIT
  uniform float opAlphaLimit;
#endif
#ifdef OP_EXTRA_NORMAL
  uniform sampler2D opNormal2;
  uniform vec2 opNormalScale, opNormalOffset, opNormalPower;
#endif
#ifdef OP_MOD
  uniform float opSmooth, opMetal, opSpecular, opContrast, opDetailStrength, opOcclusion;
  uniform vec3 opSpecColour, opRimColour, opEmission;
  #ifdef OP_HIGH_MAP
    uniform sampler2D opHighMap;
  #endif
  #ifdef OP_HIGH_MASK
    uniform sampler2D opHighMask;
  #endif
  uniform float opRimPower, opRimGain;
  #ifdef OP_UTS
    uniform vec3 opShade2;
    uniform vec2 opSteps, opFeathers;
    #ifdef OP_KK_BANDS
      uniform vec2 opSystemShadow;
    #endif
  #endif
  #ifdef OP_CAPTURE
    uniform sampler2D opCapture;
    #ifdef OP_UTS_CAPTURE
      uniform vec4 opUtsCapture;
    #endif
    #ifdef OP_CAPTURE_MASK
      uniform sampler2D opCaptureMask;
    #endif
    uniform float opCaptureAngle, opCaptureStrength, opCaptureBlend;
  #endif
  #ifdef OP_EMISSION
    uniform sampler2D opEmissionTex;
  #endif
  #ifdef OP_MOVING_EMISSION
    uniform vec3 opPanner;
    uniform float opSeconds;
    uniform vec4 opAnimationST;
  #endif
  #ifdef OP_DYE
    uniform sampler2D opDye;
    uniform vec3 opDye2, opDye3;
  #endif
#endif
`;

export const modLighting=`
#ifdef OP_MOD
  // Two independent shade thresholds, each with its own feather width.
  #ifdef OP_UTS
    float halfLambert = .5+.5*light;
    vec2 feathers=max(opFeathers,vec2(opFeather*.5));
    #ifdef OP_KK_BANDS
      float systemShadow=clamp(.5+.5*opDirectShadow+opSystemShadow.y,.0001,1.);
      float illumination=halfLambert*mix(1.,systemShadow,opSystemShadow.x);
      vec2 opUtsBands=clamp((vec2(illumination)-opSteps)/feathers+1.,0.,1.);
      float first=opUtsBands.x*(2.-opUtsBands.x);
      float second=opUtsBands.y;
    #else
      float first = smoothstep(opSteps.x-feathers.x,opSteps.x,halfLambert)*shadow;
      float second = smoothstep(opSteps.y-feathers.y,opSteps.y,halfLambert)*shadow;
    #endif
    vec3 low=mix(opShade2,opShade,second);
    // Keep the authored UTS shade pair at the default depth.
    low=mix(vec3(1.),low,min(1.,opShadowDepth/.26));
    low*=mix(vec3(1.),opAmbientShadow,max(0.,opShadowDepth-.26));
    exposure=first;
    outgoingLight=base*mix(low,vec3(1.),first)*value+shine;
  #endif
  #ifdef OP_DYE
    vec3 dye=texture2D(opDye,vUv).rgb;
    outgoingLight*=mix(mix(vec3(1.),opDye2,dye.g),opDye3,dye.b);
  #endif
  #ifdef OP_DETAILS
    #if !defined(OP_FACE) && !defined(OP_NATIVE_CLOTH)
      outgoingLight*=1.-.32*details.g*opDetailStrength;
    #endif
  #endif
  outgoingLight*=mix(1.,opContrast,1.-exposure);
  float fresnel = pow(1.-facing,5.);
  vec3 f0 = mix(opSpecColour,base,opMetal);
  #ifdef OP_HIGH_MAP
    f0*=texture2D(opHighMap,vUv).rgb;
  #endif
  #ifdef OP_HIGH_MASK
    f0*=texture2D(opHighMask,vUv).r;
  #endif
  float glossPower = exp2(3.+opSmooth*7.);
  float opHighlight = pow(max(.0,dot(normal,H)),glossPower)*max(.0,light)*shadow;
  outgoingLight += f0*opSpecular*opHighlight*opGlossGain;
  #ifdef OP_SURFACE
    // Approximate a studio environment with a sky/ground reflection and a softbox.
    vec3 reflected=reflect(-V,normal);
    vec3 environment=mix(vec3(.18,.15,.16),vec3(.65,.78,.97),reflected.y*.5+.5);
    float strip=pow(max(dot(reflected,normalize(vec3(-.4,.8,.4))),0.),8.+opSmooth*60.);
    environment+=vec3(.94,.96,1.)*strip*opSmooth;
    outgoingLight=mix(outgoingLight,base*environment,opMetal*.62);
    outgoingLight+=environment*(.02+.12*fresnel)*opSmooth*opGlossGain;
    outgoingLight*=1.-opOcclusion*(1.-lit)*.45;
  #endif
  #ifdef OP_CAPTURE
    float ca=cos(opCaptureAngle), sa=sin(opCaptureAngle);
    vec3 right=normalize(vec3(V.z,0.,-V.x));
    vec3 up=cross(V,right);
    vec2 coord=mat2(ca,sa,-sa,ca)*vec2(dot(right,normal),dot(up,normal))*.495+.5;
    vec3 capture=texture2D(opCapture,coord).rgb;
    float maskWeight=1.;
    #ifdef OP_CAPTURE_MASK
      maskWeight=texture2D(opCaptureMask,vUv).r;
    #endif
    #ifdef OP_UTS_CAPTURE
      capture*=opUtsCapture.rgb;
      vec3 blended=mix(outgoingLight*capture,outgoingLight+capture,opUtsCapture.a);
      outgoingLight=mix(outgoingLight,blended,clamp(maskWeight*opCaptureStrength,0.,1.));
    #else
      vec3 factor=mix(outgoingLight,vec3(1.),opCaptureBlend);
      outgoingLight+=factor*capture*opCaptureStrength*maskWeight;
    #endif
  #endif
  outgoingLight += opRimColour*pow(1.-facing,opRimPower)*opRimGain;
  #ifdef OP_MOVING_EMISSION
    vec2 panned=(vUv+opPanner.xy*opSeconds)*opAnimationST.xy+opAnimationST.zw;
    float mask=texture2D(opEmissionTex,panned).r;
    float weight=max(min(mask,details.r),.5*(1.-details.r));
    vec3 dye=mix(2.*diffuse*weight,vec3(1.)-2.*(1.-diffuse)*(1.-weight),step(.5,diffuse));
    vec3 pigment=base*clamp(dye,0.,1.)/max(diffuse,vec3(.0001));
    outgoingLight+=pigment-base+pigment*(3.*opPanner.z*opPanner.z*details.r*(1.-details.g));
  #elif defined(OP_EMISSION)
    outgoingLight+=texture2D(opEmissionTex,vUv).rgb*opEmission;
  #else
    outgoingLight+=opEmission*base;
  #endif
  #ifdef OP_UNLIT
    outgoingLight=base;
  #endif
#endif
`;

const clamp=(x,low=0,high=1)=>Math.min(high,Math.max(low,x));

export async function configureMod({input,mat,family,u,slot,bind,color,value,changed}) {
  const name=input.shader||"";
  const mod=["KKUTS","KKUSS","IBL","xukmi"].includes(family);
  const useMod=!!input.edited || mod || /^unlit\//i.test(name);
  const f=input.floats||{}, c=input.colors||{};
  const tex=(...keys)=>keys.map(slot).find(t=>t?.texture);
  const set=(key,v)=>{u[key]=value(v);};
  const flag=key=>{mat.defines[key]=1;};
  const pick=(keys,fallback)=>keys.map(k=>f[k]).find(x=>Number.isFinite(x))??fallback;
  const extra=tex("_NormalMapDetail","_NormalMap2");
  if ((useMod || mat.defines.OP_NATIVE_BODY || mat.defines.OP_NATIVE_CLOTH) && extra && mat.normalMap && extra!==tex("_NormalMap","_BumpMap","_NormalMap2")) {
    await bind("opNormal2","OP_EXTRA_NORMAL",extra.texture,false,extra);
    set("opNormalScale",new T.Vector2().fromArray(extra.scale||[1,1]));
    set("opNormalOffset",new T.Vector2().fromArray(extra.offset||[0,0]));
    const strength=clamp(f._DetailNormalMapScale??.25,0,2);
    set("opNormalPower",new T.Vector2(strength,-strength));
  }
  if (!useMod) return;
  flag("OP_MOD");
  if (/^unlit\//i.test(name)) flag("OP_UNLIT");
  const blend=/studio_alpha|alpha.?plus|ibl.*alpha|kk(?:uss|uts)alpha|transparent|glass/i.test(name);
  // HairFrontPlus uses local fringe transparency. Its cutout pass still
  // writes depth. Global blending here darkens the back of overlapping cards.
  const fringe=/^xukmi\/HairFrontPlus$/i.test(name)&&input.queue===2475&&
    !changed("_SrcBlend")&&!changed("_DstBlend")&&!changed("_ZWrite");
  // KK main_skin exposes _alpha_a/_alpha_b only. A stale _alpha from a
  // different shader must not turn solid face skin into a blended pass.
  const solidFace=mat.defines.OP_FACE&&name==="Shader Forge/main_skin"&&!input.copied;
  const opacity=changed("_alpha")&&!solidFace ? f._alpha : changed("_Alpha") && blend ? f._Alpha :
    changed("_transparency") && mat.defines.OP_HAIR && !fringe ? 1.-clamp(f._transparency)*.5 : 1;
  // Stock hair uses RGB tint channels. Its fringe mask and the studio
  // layer's separate _alpha control coverage, even with zero tint alpha.
  const tintOnly=/^Shader Forge\/main_hair(?:_front)?$/i.test(name) ||
    /^Shader Forge\/main_item_studio_alpha$/i.test(name)&&changed("_alpha");
  const alpha=!tintOnly&&changed("_Color") ? c._Color[3] : 1;
  const queue=input.queue??-1;
  mat.userData.order=queue>=0 ? (queue-2000)/1000 : 0;
  const cutout=input.renderType==="TransparentCutout"&&f._Cutoff>0&&
    !changed("_SrcBlend")&&!changed("_DstBlend")&&!changed("_ZWrite");
  if (blend || (queue>=3000&&!cutout) || opacity<1 || input.copied) {
    mat.opacity=clamp(opacity*alpha);
    mat.transparent=true;
    // Stock and mod hair shaders can use a late queue even for solid
    // strands. Preserve explicit blend/cutoff, copy and ZWrite choices.
    const solidHair=mat.defines.OP_HAIR&&!blend&&
      /(?:\/(?:main_hair|hair_main_sun)(?:_front)?|\/Hair(?:Front)?Plus(?:Tess)?(?:Reflect)?|^KK(?:UTS|USS)hair(?:_Tess)?)$/i.test(name);
    // An alpha shader substitution alone does not imply that the order of
    // triangles in a cutout atlas is back-to-front (e.g. a sewn-on pocket).
    const layeredCutout=mat.defines.OP_PAINTED_CLOTH&&/main_item_studio_alpha$/i.test(name)&&
      f._Cutoff>0&&(queue<0||input.profileQueue)&&!changed("_SrcBlend")&&!changed("_DstBlend");
    mat.depthWrite=!!(solidHair||layeredCutout)&&!input.copied&&mat.opacity===1&&
      !(changed("_ZWrite")&&f._ZWrite===0);
    mat.alphaTest=changed("_Cutoff")||layeredCutout&&mat.depthWrite ? clamp(f._Cutoff,0,.999) : mat.depthWrite ? .38 : .005;
    mat.forceSinglePass=true;
    if (input.copied) {
      mat.polygonOffset=true;
      mat.polygonOffsetFactor=-1;
      mat.polygonOffsetUnits=-1;
      mat.userData.order+=.001;
    }
  }
  if (family==="KKUTS") {
    flag("OP_UTS");
    // The alpha pass limits coverage after sampling. A multiplier would
    // also fade every already translucent texel along a hem.
    if(input.game!=="kks"&&/^KKUTSalpha$/i.test(name)&&Number.isFinite(f._Tweak_transparency)&&f._Tweak_transparency<0){
      flag("OP_ALPHA_LIMIT");
      set("opAlphaLimit",clamp(1+f._Tweak_transparency));
    }
    u.opShade.value=color(c._1st_ShadeColor||c._ShadowColor,[.84,.79,.86]);
    set("opShade2",c._2nd_ShadeColor?color(c._2nd_ShadeColor):u.opShade.value.clone().multiplyScalar(.78));
    set("opSteps",new T.Vector2(clamp(f._1st_ShadeColor_Step??.64),clamp(f._2nd_ShadeColor_Step??.35)));
    set("opFeathers",new T.Vector2(clamp(f._1st_ShadeColor_Feather??.12,.001),clamp(f._2nd_ShadeColor_Feather??.08,.001)));
    if(input.game!=="kks"&&/^KKUTS(?:alpha|hair|item)?$/.test(name)){
      // These four KK forward passes use two linear ramps. The first
      // shade participates in both blends. Do not borrow _ShadowColor
      // from the replaced vanilla shader as the UTS first shade.
      const alpha=name==="KKUTSalpha";
      flag("OP_KK_BANDS");
      u.opShade.value=color(c._1st_ShadeColor,[.75,.75,.75]);
      set("opShade2",color(c._2nd_ShadeColor,[.6,.6,.6]));
      set("opSteps",new T.Vector2(clamp(f._1st_ShadeColor_Step??.5),clamp(f._2nd_ShadeColor_Step??(alpha?0:.8))));
      set("opFeathers",new T.Vector2(clamp(f._1st_ShadeColor_Feather??(alpha?.0001:.04),.0001),
        clamp(f._2nd_ShadeColor_Feather??(alpha?.0001:.1),.0001)));
      set("opSystemShadow",new T.Vector2(clamp(f._Set_SystemShadowsToBase??1),clamp(f._Tweak_SystemShadowsLevel??0,-1,1)));
    }
  }
  const surface=family==="KKUSS"||family==="IBL"||f._UseKKMetal>0;
  if (surface) flag("OP_SURFACE");
  set("opSmooth",clamp(pick(["_Smoothness","_Glossiness","_HighColor_Power"],.45)));
  set("opMetal",clamp(f._Metallic??0));
  set("opSpecular",mat.defines.OP_NATIVE_BODY || mat.defines.OP_NATIVE_CLOTH ? 0 : clamp(pick(["_SpecularPower","_Is_SpecularToHighColor"],surface ? .16 : 0),0,2));
  set("opSpecColour",color(c._SpecularColor||c._HighColor||c._GlossColor));
  if(family==="KKUTS"&&mat.defines.OP_SKIN&&f._Is_SpecularToHighColor>0){
    const high=tex("_HighColor_Tex"),mask=tex("_Set_HighColorMask");
    if(high)await bind("opHighMap","OP_HIGH_MAP",high.texture,true,high);
    if(mask)await bind("opHighMask","OP_HIGH_MASK",mask.texture,false,mask);
  }
  set("opContrast",1.-.5*clamp(f._ShadowPower??0));
  set("opDetailStrength",clamp(f._DetailMaskScale??0,0,2));
  set("opOcclusion",clamp(f._Occlusion??0));
  set("opRimColour",color(c._KKPRimColor||c._RimLightColor||c._RimColor));
  set("opRimPower",clamp(f._RimLight_Power??f._FresnelPower??3,.25,12));
  set("opRimGain",clamp(f._UseKKPRim>0 ? (f._KKPRimIntensity??1)*.03 : (f._RimLight??0)*.16,0,.6));
  const capture=tex("_MatCap_Sampler","_MatCap","_ReflectionMapCap");
  if (capture) {
    await bind("opCapture","OP_CAPTURE",capture.texture,true,capture);
    const mask=tex("_Set_MatcapMask","_Set_MatCapMask");
    if(mask&&family==="KKUTS")await bind("opCaptureMask","OP_CAPTURE_MASK",mask.texture,false,mask);
    set("opCaptureAngle",(f._ReflectRotation??0)*Math.PI/180);
    // Reflective is a feature switch on Plus shaders, not a gain of 100%.
    const strength=family==="xukmi" ? .15*clamp(f._Reflective??1) : .25;
    set("opCaptureStrength",clamp(pick(["_MatcapAlpha","_MatCap","_ReflectionVal"],strength),0,2));
    set("opCaptureBlend",clamp(f._ReflectiveMulOrAdd??.55));
    // UTS stores the operation separately from the enable/strength value.
    // A white multiplicative capture is neutral, including at full coverage.
    if(family==="KKUTS"&&Number.isFinite(f._Is_BlendAddToMatCap)){
      const tint=color(c._MatCapColor,[1,1,1]);
      flag("OP_UTS_CAPTURE");
      set("opUtsCapture",new Float32Array([tint.r,tint.g,tint.b,clamp(f._Is_BlendAddToMatCap)]));
    }
  }
  const emission=tex("_EmissionMap","_EmissionMask","_Emissive_Tex");
  const power=clamp((f._Emission??(emission ? 1 : 0))*(f._EmissionBoost??1),0,4);
  set("opEmission",color(c._EmissionColor||c._Emissive_Color||c._Color).multiplyScalar(power));
  const motion=tex("_AnimationMask");
  if(name==="Shader Forge/main_item_emission"&&motion&&mat.defines.OP_DETAILS){
    await bind("opEmissionTex","OP_EMISSION",motion.texture,false,motion);
    if(u.opEmissionTex){
      flag("OP_MOVING_EMISSION");
      set("opPanner",new T.Vector3(clamp(f._UPanner||0,-10,10),clamp(f._VPanner||0,-10,10),clamp(f._EmissionPower||0,0,4)));
      set("opAnimationST",new Float32Array([...(motion.scale||[1,1]),...(motion.offset||[0,0])]));
    }
  }else if (emission && power) await bind("opEmissionTex","OP_EMISSION",emission.texture,true,emission);
  const dye=tex("_ColorMask");
  if (!mat.defines.OP_HAIR && dye && (changed("_Color2")||changed("_Color3"))) {
    await bind("opDye","OP_DYE",dye.texture,false,dye);
    set("opDye2",color(c._Color2));
    set("opDye3",color(c._Color3));
  }
}
