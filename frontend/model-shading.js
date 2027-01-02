import {applyDrawState,earlyPlusAtlas,forwardState,splitEyeFringes} from "./model-draw-state.js";
import * as T from "./vendor/model/three.js";
import {shaderFamily,mappedUTSHosiery} from "./model-materials.js";
import {garmentGroup,garmentMaskBit,hiddenGarments,convertedBra} from "./model-environment.js";
import {modUniforms, modLighting, configureMod} from "./model-mod-shaders.js";

const color = (channels, fallback=[1,1,1]) =>
  new T.Color().fromArray(Array.isArray(channels) && channels.length>=3 ? channels : fallback).convertSRGBToLinear();
const value = v => ({value:v});

// Some head mods disable the stock whites and put both animated apertures
// in submeshes of cf_O_face. Only the sclera groups may write the stencil.
export function eyePass(mesh,material) {
  if (/^cf_Ohitomi_[LR]02(?:_\d+)?$/i.test(mesh)) return 2;
  if (/^cf_Ohitomi_[LR](?:_\d+)?$/i.test(mesh)) return 1;
  if(!/^cf_O_face$/i.test(mesh))return 0;
  // Do not confuse the shadow/outline (siromeO) with the moving aperture.
  return /^(?:(?:cf_h?m_)?sirome(?:2nd|inner)?(?:_\d+)?|(?:cf_m_face(?:_\d+)?_?)?(?:眼睛?白|白目|sclera|eye[_ ]?white)\d*)$/i.test(material)?1:0;
}

// DirectXTex can store painted albedos as linear PNGs. Decoding these
// samples as sRGB a second time crushes midtones. Respect profile overrides.
export function linearPng(bytes) {
  const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  if (v.byteLength<33 || v.getUint32(0)!==0x89504e47 || v.getUint32(4)!==0x0d0a1a0a) return false;
  let linear=false;
  for (let i=8;i+8<=v.byteLength;) {
    const size=v.getUint32(i),type=v.getUint32(i+4);
    if (type===0x49444154) return linear; // IDAT
    if (type===0x73524742 || type===0x69434350) return false; // sRGB, iCCP
    if (i+12+size>v.byteLength) break;
    if (type===0x67414d41 && size===4) linear=v.getUint32(i+8)===100000; // gAMA
    i+=size+12;
  }
  return false;
}
const uvTransforms=new Set(["opClothDetail","opDetail","opLines","opColourMask","opEmissionTex","opDye","opCaptureMask","opHighMap","opHighMask"]);

// The colour and depth passes must hide the same pixels. Otherwise covered
// surfaces still project dark spots onto the outer garment.
function applyCoverage(shader,u) {
  Object.assign(shader.uniforms,{opMask:u.opMask,opMaskChannels:u.opMaskChannels,opGarment:u.opGarment});
  shader.fragmentShader="uniform sampler2D opMask;\nuniform vec2 opMaskChannels;\nuniform float opGarment;\n"+
    shader.fragmentShader.replace("#include <alphamap_fragment>",`
      vec2 coverage=mix(vec2(1.),texture2D(opMask,vUv).rg,opMaskChannels);
      if (opGarment>.5 && coverage.x*coverage.y<.5) discard;
    `);
}

// Keep Three's skinning, alpha tests and colour management. Apply the character
// lighting in linear space before its output transform.
const uniforms = `
${modUniforms}
#include <shadowmask_pars_fragment>
uniform float opUseLookup;
uniform float opGlossGain;
uniform vec3 opKeyLight, opFillLight;
uniform float opShadows;
uniform float opShadowDepth, opShadowTone, opFeather;
uniform vec3 opAmbientShadow;
uniform vec3 opShade;
uniform float opThreshold;
uniform float opRampContrast;
uniform float opRim;
#ifdef OP_NATIVE_CLOTH
  uniform vec3 opClothChannels;
  uniform float opClothDetailGain, opClothSpecular, opTrimThreshold;
  uniform vec3 opClothSpecColour;
  #ifdef OP_TRIM_RAMP
    uniform sampler2D opTrimRamp;
  #endif
  // The worker has already composited the pattern and dye in the main
  // texture. Preserve their relative brightness through the display curve.
  vec3 clothDisplay(vec3 rgb, float shadowTint) {
    float low=min(min(rgb.r,rgb.g),rgb.b);
    float high=max(max(rgb.r,rgb.g),rgb.b);
    // A saturated shadow on muted cloth must not switch the material
    // to the contrast curve used for high-chroma dyes.
    float chroma=smoothstep(.20,.50,high-low)*(1.-shadowTint);
    vec3 fabric=mix(rgb,smoothstep(vec3(.267),vec3(.832),rgb),.88);
    // Use one continuous curve for all three channels of strong dyes.
    // Clamping the brightest channel to a fixed fraction flattened checks.
    vec3 dye=mix(rgb,smoothstep(vec3(.285),vec3(.987),rgb),.95);
    vec3 graded=mix(fabric,dye,chroma);
    return mix(graded,rgb,.91*smoothstep(.59,.89,low));
  }
#endif
#ifdef OP_NATIVE_BODY
  uniform vec3 opSkinShadow, opSkinGloss;
  uniform float opSkinPower, opSkinHeight, opSkinLines, opSkinShadowGain;
#endif
#ifdef OP_LAYER_UNDER
  uniform sampler2D opUnder;
#endif
#ifdef OP_LAYER_OVER
  uniform sampler2D opOver;
#endif
#ifdef OP_RAMP
  uniform sampler2D opRamp;
#endif
#ifdef OP_DETAILS
  uniform sampler2D opClothDetail;
#endif
#ifdef OP_LINEMASK
  uniform sampler2D opLines;
#endif
#ifdef OP_HAIR
  varying vec2 opGlossUV;
  uniform vec3 opHairUp;
  uniform vec2 opHairParallax;
  uniform float opHairPower, opHairSharpness;
  uniform vec3 opRoot;
  uniform vec3 opTip;
  uniform sampler2D opColourMask;
  uniform sampler2D opDetail;
  uniform sampler2D opGloss;
#endif
#ifdef OP_IRIS
  uniform vec2 opGlintY;
  uniform sampler2D opGlintA;
  uniform sampler2D opGlintB;
  uniform vec3 opGlintColourA;
  uniform vec3 opGlintColourB;
#endif
`;

// Lift the highlights and increase mid-tone separation in display space.
// Black, white and saturated colours retain their endpoints.
const lighting = `
{
  vec3 V = normalize(vViewPosition);
  vec3 L = normalize(directionalLights[0].direction);
  vec3 H = (L+V)*inversesqrt(max(dot(L+V,L+V),1.e-6));
  float reflection = clamp(dot(normal,H),0.,1.);
  float facing = clamp(dot(normal,V),0.,1.);
  float light = dot(normal,L);
  float shadow = mix(1.,getShadowMask(),opShadows);
  #if defined(OP_EMBLEM_CLOTH) || defined(OP_KK_BANDS)
    float opDirectShadow=shadow;
  #endif
  vec3 base = diffuseColor.rgb;
  #ifdef OP_NATIVE_CLOTH
    float shadeMatch=0.;
    #ifdef OP_BALANCE_SHADE
      // Compare channel differences, not brightness. Neutral piping and
      // cloth with a hue opposite the shadow tint retain their own shading.
      vec3 fabricHue=base/max(max(max(base.r,base.g),base.b),.025);
      vec3 dyeChroma=fabricHue-fabricHue.gbr;
      vec3 tintChroma=opShade-opShade.gbr;
      float agreement=dot(dyeChroma,tintChroma)*
        inversesqrt(max(.0001,dot(dyeChroma,dyeChroma)*dot(tintChroma,tintChroma)));
      shadeMatch=smoothstep(.55,.95,agreement)
                 *smoothstep(.04,.28,dot(dyeChroma,dyeChroma))
                 *smoothstep(.02,.14,dot(tintChroma,tintChroma));
    #endif
  #endif
  float width = .06 + opFeather;
  float lit;
  {
    float threshold=opThreshold;
    #ifdef OP_NATIVE_CLOTH
      // Use a broader shadow band on grazing folds than on the face.
      threshold+=.26*(1.+shadeMatch*min(1.,opShadowDepth/.26));
      shadow=smoothstep(.32-opFeather,.74+opFeather,shadow);
    #endif
    #ifdef OP_NATIVE_BODY
      threshold+=.35;
    #endif
    float coord = clamp(.5 + .5*(light-threshold)*opRampContrast,.01,.99);
    float halfPixel=min(.02,.35*fwidth(coord));
    #ifdef OP_RAMP
      // Widen the sample footprint on the actual game ramp.
      float footprint=halfPixel+opFeather*.5;
      float lod=log2(max(1.,footprint*float(textureSize(opRamp,0).x)));
      lit=.5*(textureLod(opRamp,vec2(coord-footprint*.5,.5),lod).r+
              textureLod(opRamp,vec2(coord+footprint*.5,.5),lod).r);
    #else
      float feather=max(.01,halfPixel+opFeather*.5);
      lit = smoothstep(.5-feather,.5+feather,coord);
    #endif
  }
  float edge = pow(1.-facing,3.0);
  float rim = edge*smoothstep(-0.25,0.6,light);
  rim *= opRim;
  vec3 shade = opShade;
  vec3 shine = vec3(0.);
  float value = 0.96+0.08*max(0.,light);
  #ifdef OP_DETAILS
    vec4 details = texture2D(opClothDetail,vUv);
  #endif
  #ifdef OP_NATIVE_CLOTH
    float trim=0.;
    float relief=0.;
    float seam=0.;
  #endif
  #ifdef OP_SKIN
    #ifdef OP_NATIVE_BODY
    {
      // The composited MainTex already includes the card's skin tint.
      // The native detail mask stores local highlights in R and shading in G.
      shade *= mix(vec3(1.),opSkinShadow,vec3(.82,.82,.67));
      // Soften projected shadows independently of the painted skin tones
      // and the light ramp. A hard clothing edge should not flatten the knee.
      shadow=mix(1.,smoothstep(.12-opFeather,.91+opFeather,shadow),opSkinShadowGain);
      value=1.;
      #ifdef OP_DETAILS
        base *= max(vec3(.12),1.-details.g*vec3(0.,1.46,1.28));
        shine += smoothstep(.16,.54,details.r)*opSkinPower*.43*opSkinGloss*lit*shadow
                 *smoothstep(.58,.96,reflection);
      #endif
      float spec=smoothstep(opSkinHeight,1.,reflection);
      shine+=opSkinGloss*spec*opSkinPower*.34*lit*shadow;
    }
    #else
    {
      shade = mix(shade,vec3(.98,.67,.64),.58);
      lit = smoothstep(-.23-width,.26+width,light);
      shadow = mix(1.,shadow,.74);
    }
    #endif
    #ifdef OP_FACE
      lit = mix(lit,1.,.40);
      shadow = mix(1.,shadow,.64);
      {
        #ifdef OP_SKINPLUS_BAKED
          // Soften the precomposed cheek/skin tint going into the game LUT.
          // Retain dark lip lines and the ungraded material path.
          if(opUseLookup>.5)base=mix(base,sqrt(max(base,vec3(0.))),smoothstep(.18,.62,max(base.r,max(base.g,base.b))));
        #endif
        // The green channel contains the lip seam, creases and nostril detail.
        #ifdef OP_DETAILS
          base *= mix(vec3(1.), vec3(.53,.19,.22),smoothstep(.03,.82,details.g));
          shine += vec3(.07,.04,.03)*details.r*smoothstep(.48,.96,reflection);
        #endif
        lit = mix(lit,1.,.45);
      }
    #endif
    #ifdef OP_LINEMASK
      float lineStrength=1.;
      #ifdef OP_NATIVE_BODY
        lineStrength=opSkinLines;
      #endif
      base *= 1.-texture2D(opLines,vUv).g*lineStrength*vec3(.18,.40,.38);
    #endif
    shine += rim * vec3(.15,.10,.08);
  #elif defined(OP_HAIR)
    #ifdef OP_HAIR_MASK
      vec3 mask = texture2D(opColourMask,vUv).rgb;
      base = mix(mix(base,opRoot,mask.g),opTip,mask.b);
    #endif
    #ifdef OP_HAIR_DETAIL
      float strand = texture2D(opDetail,vUv).g;
      base *= 1.-.66*strand;
    #endif
    // Approximate the strand direction by projecting the animated head's
    // up axis onto the surface. The reflected band can cross UV seams.
    vec3 upAxis = mat3(viewMatrix)*opHairUp;
    vec3 strandAxis = upAxis-normal*dot(upAxis,normal);
    strandAxis *= inversesqrt(max(dot(strandAxis,strandAxis),1.e-5));
    float alongHair = dot(strandAxis,H);
    float acrossHair = dot(cross(strandAxis,normal),H);
    float offset = alongHair+.32;
    float band = exp2(-opHairSharpness*offset*offset);
    #ifdef OP_STOCK_GLOSS
      band=0.;
    #endif
    float lobe = pow(reflection,3.)*smoothstep(-.05,.40,light);
    float gloss = 0.;
    #ifdef OP_HAIR_GLOSS
      vec2 glossUV=opGlossUV+vec2(-acrossHair,offset)*opHairParallax;
      // Derivatives of the original UV keep fine streaks from vanishing
      // when normals vary rapidly across a lock of hair.
      gloss = textureGrad(opGloss,glossUV,dFdx(opGlossUV),dFdy(opGlossUV)).r;
    #endif
    float strands=1.;
    #ifdef OP_HAIR_DETAIL
      strands=1.-.78*strand;
    #endif
    float highlight;
    {
      highlight = (.20*band*strands+gloss*1.25)*lobe*shadow*opHairPower;
      // Keep fringe colour readable where the strand normals turn inward.
      lit = mix(lit,1.,.38);
      shadow = mix(1.,shadow,.6);
    }
    shine = (sqrt(base)*.74+vec3(.20,.18,.17))*highlight + rim*vec3(.20,.19,.21);
    shade *= .88;
    value *= 1.-.22*edge;
  #elif defined(OP_EYE)
    lit = 1.;
    shadow = 1.;
    value = 1.;
    #ifdef OP_LASH
      if (opUseLookup<.5) base*=vec3(.54,.40,.40);
    #endif
    #if defined(OP_IRIS) && defined(USE_MAP)
      vec2 uv = vMapUv + .009*V.xy + .023*(normal.xy-H.xy);
      #ifdef OP_GLINT_A
        shine += opGlintColourA*texture2D(opGlintA,uv+vec2(0.,opGlintY.x)).a;
      #endif
      #ifdef OP_GLINT_B
        shine += opGlintColourB*texture2D(opGlintB,uv+vec2(0.,opGlintY.y)).a;
      #endif
      if(opUseLookup<.5)base = max(vec3(0.),base*1.10-.012);
    #endif
  #else
    float specular = pow(reflection,36.)*.052*shadow;
    shine = vec3(specular) + rim*vec3(.10,.11,.13);
    value *= 1.-.18*edge;
    {
      #ifdef OP_NATIVE_CLOTH
        // Packed clothing masks: reflective trim, painted folds, fine lines.
        // Sample before branching on any per-pixel mask to keep valid UV gradients.
        #ifdef OP_DETAILS
          trim=smoothstep(.08,.75,details.r)*opClothChannels.x;
          relief=details.g;
          seam=details.b*opClothChannels.y;
        #endif
        #ifdef OP_LINEMASK
          vec2 strokes=texture2D(opLines,vUv).rg;
          seam=max(seam,mix(strokes.g,strokes.r,opClothChannels.x));
        #endif
        seam*=opClothChannels.z;
        float trimLight=lit;
        #ifdef OP_TRIM_RAMP
          float u=clamp(.5+.5*(light-opTrimThreshold)*opRampContrast,.01,.99);
          trimLight=texture2D(opTrimRamp,vec2(u,.5)).r;
        #endif
        // Keep light on the cloth in bands. Colour its sheen with the
        // albedo so oblique folds don't acquire a white veil.
        value=1.;
        shine=(.021*pow(reflection,68.)+.036*rim)*base*lit;
        shine+=opClothSpecColour*opClothSpecular*pow(reflection,64.)*lit;
        vec3 tint=mix(sqrt(base),base*2.,.65);
        shine+=trim*(.07+.38*trimLight)*tint*smoothstep(.18,.99,reflection);
        shine*=shadow;
        lit=mix(lit,trimLight,trim);
      #else
        #ifdef OP_DETAILS
          base *= 1.-.47*details.g;
        #endif
        shine *= .28;
      #endif
    }
  #endif
  // Balance cool stock shadow colors before multiplying by the actual dye.
  // Keep warm skin undertones and authored MaterialEditor tints intact.
  #ifdef OP_BALANCE_SHADE
    float cool=smoothstep(.02,.26,shade.b-shade.r);
    float balance=.96;
    #ifdef OP_NATIVE_CLOTH
      // Keep some cool light in coloured cloth, less on white piping.
      balance=mix(.36,.90,smoothstep(.15,.74,min(min(base.r,base.g),base.b)));
    #endif
    shade=mix(shade,vec3(dot(shade,vec3(.2126,.7152,.0722))),cool*balance);
  #endif
  #ifdef OP_SKIN
    // The skin shader already combines two authored shadow tints.
    shade*=mix(vec3(1.),opAmbientShadow,max(0.,opShadowDepth-.26));
  #elif !defined(OP_EYE)
    shade*=mix(vec3(1.),opAmbientShadow,opShadowDepth);
  #endif
  #if defined(OP_NATIVE_CLOTH) && defined(OP_BALANCE_SHADE)
    {
      // The shaded band keeps the dominant dye channel. Attenuate the
      // others instead of multiplying all three by the same grey ambient.
      vec3 dominant=smoothstep(vec3(.55),vec3(.98),fabricHue*opShade);
      #if !defined(OP_SHEER) && !defined(OP_PAINTED_CLOTH) && !defined(OP_UNLIT)
        if(opUseLookup>.5)dominant=max(dominant,pow(clamp(fabricHue,0.,1.),vec3(.38))*smoothstep(.20,.70,max(base.r,max(base.g,base.b))));
      #endif
      float density=opShadowDepth*opShadowDepth*opShadowDepth;
      vec3 band=opShade*dominant*mix(vec3(1.),opAmbientShadow,density);
      shade=mix(shade,band,shadeMatch*(1.-trim));
    }
  #endif
  shade=mix(vec3(1.),shade,min(1.,opShadowDepth/.26));
  #ifdef OP_PAINTED_HAIR
    // A linear painted atlas already has dark roots and inner locks.
    // Retain the authored shadow colour without multiplying ambient twice.
    {
      shade=mix(mix(vec3(1.),opShade,min(1.,opShadowDepth/.26)),shade,smoothstep(.26,.85,opShadowDepth));
      value=mix(value,1.,.8);
      shine*=.35;
    }
  #endif
  #ifdef OP_PAINTED_CLOTH
    // Direct-colour import atlases already have painted folds and shadows.
    // Keep the shadow control available above the maker's default depth.
    shade=mix(vec3(1.),shade,.06+.94*smoothstep(.26,.85,opShadowDepth));
  #endif
  #ifdef OP_NATIVE_CLOTH
    if(opUseLookup>.5){
      float muted=1.-smoothstep(.08,.32,max(max(base.r,base.g),base.b)-min(min(base.r,base.g),base.b));
      shade=mix(shade,vec3(1.),muted*.79*(1.-smoothstep(.26,.85,opShadowDepth)));
    }
  #endif
  float exposure = lit * shadow;
  shine *= opGlossGain;
  outgoingLight = base * mix(shade,vec3(1.),exposure)*value + shine;
  ${modLighting}
  #if !defined(OP_UNLIT) && !defined(OP_EYE)
    vec3 warmth=exp2(opShadowTone*vec3(.50,.04,-.57));
    outgoingLight*=mix(vec3(1.),warmth,(1.-exposure)*min(1.,opShadowDepth/.26));
  #endif
  if (opUseLookup>.5) {
    #ifdef OP_NATIVE_CLOTH
      outgoingLight*=1.-clamp((relief*mix(.07,1.02,trim)+seam*.58)*opClothDetailGain,0.,.86);
    #endif
  } else {
    vec3 rgb = sRGBTransferOETF(vec4(max(outgoingLight,vec3(0.)),1.)).rgb;
    #ifdef OP_NATIVE_BODY
      rgb *= vec3(1.,.993,.998);
    #elif defined(OP_NATIVE_FACE)
      rgb *= vec3(1.012,.981,.988);
    #elif defined(OP_SKIN)
      rgb = rgb*vec3(1.03,1.00,1.025)+vec3(.012,.0,.01);
    #elif defined(OP_IRIS)
      rgb = rgb*vec3(1.04,.96,1.06)+vec3(.025,.0,.018);
    #elif defined(OP_NATIVE_HAIR)
      rgb = mix(rgb,smoothstep(vec3(.215),vec3(.985),rgb),.82);
      float pigment=smoothstep(.04,.30,max(max(rgb.r,rgb.g),rgb.b)-min(min(rgb.r,rgb.g),rgb.b));
      rgb *= mix(vec3(.94,.95,1.),vec3(.89,.83,.75),pigment);
      rgb = mix(vec3(dot(rgb,vec3(.22,.7,.08))),rgb,1.+.18*pigment);
    #elif defined(OP_HAIR)
      #ifndef OP_LINEAR_MAIN
      rgb = mix(rgb,smoothstep(vec3(.13),vec3(1.),rgb),.71);
      rgb *= vec3(.96,.865,.85);
      #endif
    #elif defined(OP_NATIVE_CLOTH)
      // Trim has its own ramp and often shares a material with the cloth.
      // Apply fine recesses last so that highlights cannot erase engravings.
      float shadowTint=shadeMatch*(1.-exposure)*min(1.,opShadowDepth/.26);
      // Applying the steep dye curve to an already shaded texel crushed
      // dark shoes and the shadowed folds of muted skirts to near-black.
      vec3 dyed=sRGBTransferOETF(vec4(max(base,vec3(0.)),1.)).rgb;
      float peak=max(max(dyed.r,dyed.g),dyed.b);
      float muted=1.-smoothstep(.10,.36,peak-min(min(dyed.r,dyed.g),dyed.b));
      vec3 graded=clothDisplay(rgb,shadowTint);
      vec3 indirect=clothDisplay(dyed,0.)*mix(vec3(1.),sqrt(max(shade,vec3(0.))),.45);
      float retain=muted*(1.-smoothstep(.25,.59,max(max(rgb.r,rgb.g),rgb.b)));
      #ifndef OP_SHEER
        graded=mix(graded,max(graded,max(rgb*.80,indirect*.88)),retain);
      #endif
      rgb=mix(graded,rgb,trim);
      // Keep the edge of a raised metal fitting distinct from the thread.
      rgb*=1.-.52*trim*(1.-smoothstep(.15,.82,facing));
      rgb*=1.-clamp((relief*mix(.25,1.02,trim)+seam*.58)*opClothDetailGain,0.,.86);
    #elif !defined(OP_EYE)
      rgb = mix(rgb,smoothstep(vec3(.19),vec3(.945),rgb),.76);
    #endif
    outgoingLight = sRGBTransferEOTF(vec4(clamp(rgb,0.,2.),1.)).rgb;
  }
  // Toon lighting replaces Three's Lambert output. Use the same daylight
  // controls here, preserving the original ramp and painted highlights.
  outgoingLight *= mix(opFillLight,opKeyLight,clamp(exposure*.72+rim*.2,0.,1.));
  #if defined(OP_EMBLEM_CLOTH) && defined(OP_RAMP)
    {
      vec3 pigment=diffuseColor.rgb*vec3(.788158,.866337,.980392);
      vec3 chroma=pigment/max(.00001,max(pigment.r,max(pigment.g,pigment.b)));
      vec3 tint=.4*(1.+chroma);
      vec3 ambient=mix(opAmbientShadow,vec3(1.),clamp(opShadowDepth,0.,1.));
      vec3 band=mix(2.*tint*ambient,1.-2.*(1.-tint)*(1.-ambient),step(vec3(.5),tint));
      float ramp=texture2D(opRamp,vec2(clamp(light,0.,1.),.5)).r;
      vec3 illum=max(.4+.6*opKeyLight,opAmbientShadow);
      outgoingLight=diffuseColor.rgb*mix(clamp(band,0.,1.),vec3(1.),ramp*opDirectShadow)*illum;
    }
  #endif
}
`;

// A second, back-facing pass expands the skinned silhouette in screen space.
// Sharing the skeleton keeps the line attached even on swinging strands.
const inkVertex = `
#include <common>
#include <skinning_pars_vertex>
uniform vec2 opPixel;
uniform float opLine;
uniform float opLineScale;
varying vec2 opUV;
void main() {
  opUV=uv;
  #include <beginnormal_vertex>
  #include <skinbase_vertex>
  #include <skinnormal_vertex>
  #include <begin_vertex>
  #include <skinning_vertex>
  vec4 clip = projectionMatrix * modelViewMatrix * vec4(transformed,1.);
  vec3 direction = normalize(normalMatrix * objectNormal);
  clip.xy += direction.xy * opPixel * clip.w * opLine * opLineScale;
  clip.z += .00024*clip.w;
  gl_Position = clip;
}
`;
const inkFragment = `
uniform vec3 ink;
uniform vec3 opFillLight;
varying vec2 opUV;
#ifdef OP_MASKED_INK
  uniform sampler2D opInkMap;
  uniform vec2 opInkScale, opInkOffset;
  uniform float opInkCutoff;
#endif
#ifdef OP_MASK
  uniform sampler2D opMask;
  uniform vec2 opMaskChannels;
  uniform float opGarment;
#endif
void main() {
  #ifdef OP_MASK
    vec2 coverage=mix(vec2(1.),texture2D(opMask,opUV).rg,opMaskChannels);
    if (opGarment>.5 && coverage.x*coverage.y<.5) discard;
  #endif
  vec3 stroke=ink;
  #ifdef OP_MASKED_INK
    vec4 dye=texture2D(opInkMap,opUV*opInkScale+opInkOffset);
    if (dye.a<opInkCutoff) discard;
    #ifdef OP_DYED_INK
      stroke*=dye.rgb;
    #endif
  #endif
  gl_FragColor = vec4(stroke*opFillLight,1.);
  #include <colorspace_fragment>
}
`;

// Composite before alpha clipping: a card may deliberately have a fully
// transparent stock iris and draw both eyes exclusively through overlays.
const overlayLayers=`
  #if defined(OP_LAYER_UNDER) || defined(OP_LAYER_OVER)
    #if defined(OP_IRIS_LAYER) && defined(USE_MAP)
      vec2 layerUV = vMapUv;
    #else
      vec2 layerUV = vUv;
    #endif
    #ifdef OP_LAYER_UNDER
      vec4 underLayer = texture2D(opUnder,layerUV);
      #ifdef OP_SKIN
        diffuseColor.rgb = mix(diffuseColor.rgb,underLayer.rgb,underLayer.a);
      #else
        diffuseColor.rgb = mix(underLayer.rgb,diffuseColor.rgb,diffuseColor.a);
        diffuseColor.a = max(diffuseColor.a,underLayer.a);
      #endif
    #endif
    #ifdef OP_LAYER_OVER
      vec4 overLayer = texture2D(opOver,layerUV);
      #ifdef OP_CLOTH_OVERRIDE
        diffuseColor = vec4(0.);
      #endif
      #if defined(OP_LINEAR_ALPHA) && defined(OP_CLOTH_OVERRIDE)
        diffuseColor = overLayer;
      #else
        diffuseColor.rgb = mix(diffuseColor.rgb,overLayer.rgb,overLayer.a);
        #ifdef OP_LINEAR_ALPHA
          diffuseColor.a += (1.-diffuseColor.a)*overLayer.a;
        #else
          diffuseColor.a = max(diffuseColor.a,overLayer.a);
        #endif
      #endif
    #endif
  #endif
  #ifdef OP_ALPHA_LIMIT
    diffuseColor.a = min(diffuseColor.a,opAlphaLimit);
  #endif
`;

export function createShading(images, info, globals, useEdits=true, maxAnisotropy=1, textureSource=null) {
  const shifts=[new T.Vector2(),new T.Vector2()];
  const opSeconds=value(0);
  function orientEyes(shift){
    shifts[0].fromArray(shift);
    shifts[1].fromArray(shift,2);
  }
  let haveWhite=true,haveIris=true,merged=false,layeredFringe=false;
  const garments=(info.useOverlays??useEdits)?info.compatibility?.garments||{}:{};
  const garmentSets=new Map(),appliedGarments=new Set();
  let primaryFace;
  function setupEyes(items,sources){
    haveWhite=haveIris=merged=layeredFringe=false;
    splitEyeFringes(items,sources,eyePass,info.game);
    primaryFace=null;
    garmentSets.clear();
    appliedGarments.clear();
    for(const item of items){
      if(item.shadowCastingMode===3)continue;
      // The plugin uses Normal01/02, falling back to Alpha01/02 only
      // when the normal pair has no first renderer.
      const key=item.previewPart?.role+"/"+item.previewPart?.partIndex;
      if(garments[key]){
        const group=sources.get(item.materials[0])?.runtimeClothes?.group;
        if(group===1||group===3&&!garmentSets.has(key))garmentSets.set(key,group);
      }
      if(item.name==="cf_O_face"){
        const first=sources.get(item.materials[item.geometry.groups[0]?.materialIndex]);
        // The head's first skin slot may be named cf_<model>_face_00,
        // cf_m_<model>_face_00 or simply cf_m_face_00.
        if(first?.skinUnder?.slot==="FaceUnder"||
           /^(?:kks-)?main-skin$/.test(first?.sourceProfile)&&/^c[fm]_.+_face_\d+$/i.test(first.name))
          primaryFace=first.id;
      }
      for(const group of item.geometry.groups){
        const surface=sources.get(item.materials[group.materialIndex]);
        const pass=eyePass(item.name,surface?.name);
        if(surface?.fringeMask)layeredFringe=true;
        if(pass===2)haveIris=true;
        if(pass===1){haveWhite=true;if(item.name==="cf_O_face")merged=true;}
      }
    }
  }
  const overlays=(info.useOverlays??useEdits) ? info.overlays||{} : {};
  const hairSlots=new Set(),skinUnderlays={};
  const textures=new Map(), surfaces=new Map(), lines=new Map(), depths=new Map(), outlines=new Map();
  let disposed=false;
  const noLine=new T.ShaderMaterial({visible:false});
  const garmentDepth=new T.MeshDepthMaterial({colorWrite:false,depthWrite:true});
  const failed=new Set();
  let pixelBudget=64*1024*1024;
  let remaining;
  const opUseLookup=value(0), opShadows=value(1), opLine=value(.85), opPixel=value(new T.Vector2());
  const opHairUp=value(new T.Vector3(0,1,0)), opGlossGain=value(1);
  const ambient=globals?.values?._ambientshadowG;
  const opAmbientShadow=value(new T.Color().fromArray(ambient||[.019,.027,.039]));
  const opShadowDepth=value(ambient?.[3]??.26), opShadowTone=value(0), opFeather=value(0);
  const opSkinShadowGain=value(.08);
  const opKeyLight=value(new T.Color(0xffffff)), opFillLight=value(new T.Color(0xffffff));
  const coverage=new Map(),layeredMasks=new Map();
  // The WebGL fallback shares a single sampler across colour, outline and
  // depth. The ImageBitmaps have already been flipped during decoding.
  function combineMasks(mat,u,extra){
    const layers=[{bit:mat.userData.garmentBit,map:u.opMask.value},...extra];
    const canvas=document.createElement("canvas");
    for(const key of ["width","height"])canvas[key]=Math.min(2048,Math.max(...layers.map(x=>x.map.image[key])));
    const ctx=canvas.getContext("2d"),map=new T.Texture(canvas);
    map.flipY=false;
    u.opMask.value=map;
    u.opGarment=value(1);
    let previous=-1;
    function update(hidden){
      if(previous===hidden)return;
      previous=hidden;
      ctx.globalCompositeOperation="source-over";
      ctx.fillStyle="white";
      ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.globalCompositeOperation="multiply";
      for(const layer of layers)if(!(layer.bit&hidden))
        ctx.drawImage(layer.map.image,0,0,canvas.width,canvas.height);
      map.needsUpdate=true;
    }
    update(0);
    layeredMasks.set(mat,update);
    mat.addEventListener("dispose",()=>{layeredMasks.delete(mat);map.dispose();});
  }

  async function cachedTexture(id, srgb=false, transform=null) {
    let image=images.get(id);
    if (image?.imageRef) image=images.get(image.imageRef);
    if (!image?.image && !image?.blob && !image?.textureId) return null;
    const key=JSON.stringify([image.id||id,srgb,transform?.scale||[1,1],transform?.offset||[0,0]]);
    if (textures.has(key)) return textures.get(key);
    const options={imageOrientation:"flipY",premultiplyAlpha:"none",colorSpaceConversion:"none"};
    let bitmap,linear=false;
    if (textureSource) {
      // The offline scene exporter consumes encoded images without a DOM.
      bitmap=await textureSource(image);
      if (!bitmap) {
        failed.add(id);
        return cachedTexture(transform?.fallback,srgb,null);
      }
      linear=srgb && !!bitmap.linear;
    } else if (image.textureId) {
      // Keep room for late-loaded accessory and garment masks. Small maps
      // return their unused share to the textures still waiting to decode.
      remaining??=new Set([...images.values()].map(t=>t.textureId).filter(Boolean).concat(Object.values(overlays),Object.values(garments).map(g=>g.texture).filter(Boolean)));
      const share=pixelBudget/Math.max(1,remaining.size);
      remaining.delete(image.textureId);
      const fallback=()=>cachedTexture(transform?.fallback,srgb,null);
      if (failed.has(id)) return fallback();
      try {
        if (pixelBudget<=0) throw Error("贴图内存预算已用完");
        const url=new URLSearchParams({asset:"texture",id:info.id,texture:image.textureId});
        const response=await fetch("/model/data?"+url,{cache:"no-store"});
        if (!response.ok) throw Error("贴图不可用");
        const blob=await response.blob();
        if (srgb) linear=linearPng(new Uint8Array(await blob.slice(0,65536).arrayBuffer()));
        const original=await createImageBitmap(blob,options);
        const pixels=original.width*original.height;
        const ratio=Math.min(1,2048/Math.max(original.width,original.height),Math.sqrt(share/pixels));
        if (ratio<1) {
          const resizeWidth=Math.max(1,Math.floor(original.width*ratio));
          const resizeHeight=Math.max(1,Math.floor(original.height*ratio));
          original.close();
          bitmap=await createImageBitmap(blob,{...options,resizeWidth,resizeHeight,resizeQuality:"high"});
        } else bitmap=original;
        pixelBudget-=bitmap.width*bitmap.height;
      } catch(error) {
        failed.add(id);
        (info.notes??=[]).push("贴图 "+image.textureId+" · "+error.message+"，使用原贴图");
        return fallback();
      }
    } else {
      const blob=image.blob || new Blob([Uint8Array.from(atob(image.image),c=>c.charCodeAt(0))]);
      bitmap=await createImageBitmap(blob,options);
    }
    if (disposed || textures.has(key)) {bitmap.close?.();return textures.get(key);}
    const map=new T.Texture(bitmap);
    if (linear) map.userData.linearAlbedo=true;
    else if (srgb) map.colorSpace=T.SRGBColorSpace;
    if (!image.wrapU) map.wrapS=T.RepeatWrapping;
    if (!image.wrapV) map.wrapT=T.RepeatWrapping;
    map.repeat.fromArray(transform?.scale||[1,1]);
    map.offset.fromArray(transform?.offset||[0,0]);
    map.needsUpdate=true;
    textures.set(key,map);
    return map;
  }

  async function material(input, part, meshName="", live=false) {
    const family=shaderFamily(input.shader,info.game,info.kkltVersion);
    const hair=(part.role==="hair"&&!input.hairDecoration) || /kk(?:uts|uss)hair|main.hair|hair\w*plus|hair_main_sun/i.test(input.shader) ||
      family==="KKLT"&&/^KKLT\/Hair(?:Front)?$/.test(input.shader);
    const accessory=hair && part.role==="accessory" ? info.hairAccessories?.[part.partIndex] : null;
    if (accessory) hairSlots.add(part.partIndex);
    const irisMaterial=/hitomi|^legacy-eye$/i.test(input.name) || input.sourceProfile==="legacy-eye" || /eyeplus|^kkutseye$/i.test(input.shader);
    let pass=eyePass(meshName,input.name);
    if(merged&&!haveIris&&pass===1&&irisMaterial&&meshName!=="cf_O_face")pass=2;
    // An EyePlus shader can also be assigned to the whites. Applying a
    // second copy of the pupil overlay there bypasses the iris UV transform.
    const iris=pass===2||(pass!==1&&irisMaterial);
    // With no stencil producer an Equal test would reject every iris pixel.
    // Fall back to the actual mesh depth, never an unmasked always-on-top pass.
    const depthOnly=pass===2&&!haveWhite;
    if(depthOnly)pass=0;
    const eye=!!pass||iris||/sirome|eyeline|mayuge|noseline|eyewhite/i.test(input.name);
    const face=!eye&&((primaryFace!=null&&input.id===primaryFace)||/^c[fm]_m_face/i.test(input.name));
    const bodyPatch=/^DoNotEdit_c[fm]_m_body$/i.test(input.name)&&["clothes","clothesPart"].includes(part.role);
    const skin=face || part.role==="body" || bodyPatch || input.sourceProfile==="main-skin";
    const side=iris ? (/hitomi_R/i.test(meshName)?"R":"L") : "";
    const bra=convertedBra(part,meshName);
    const key=input.id+"|"+part.role+"|"+part.partIndex+"|"+side+"|"+pass+(bra?"|bra":"");
    if (!live && surfaces.has(key)) return surfaces.get(key);
    // Never mutate the shared texture transform or cached material of a
    // different slot. Draft maps share pixels, but own their UV transforms.
    const localMaps=[], textureSlots=new Map();
    async function resolveTexture(id,srgb,transform) {
      if (!transform?.draft) return cachedTexture(id,srgb,transform);
      const {bitmap,original}=transform.draft;
      const map=bitmap ? new T.Texture(bitmap) : (await cachedTexture(id,srgb,original))?.clone();
      if (!map) return null;
      if (bitmap && srgb) map.colorSpace=T.SRGBColorSpace;
      if (bitmap) map.wrapS=map.wrapT=T.RepeatWrapping;
      map.repeat.fromArray(transform.scale||[1,1]);
      map.offset.fromArray(transform.offset||[0,0]);
      map.needsUpdate=true;
      localMaps.push(map);
      return map;
    }
    async function texture(id,srgb=false,transform=null) {
      const map=await resolveTexture(id,srgb,transform);
      if (id && transform?.property) {
        const image=map?.image;
        textureSlots.set(transform.property,{
          status:!image?"贴图不可用":failed.has(id)?"已回退到原贴图":image.thumbnail?"Unity 贴图":"已载入",
          width:image?.width,height:image?.height
        });
      }
      return map;
    }
    const slot=name=>input.textures.find(t=>t.property===name);
    const main=slot("_MainTex")||slot("_BaseMap");
    const map=await texture(main?.texture,true,main);
    const changed=name=>input.edited?.has(name);
    const hairIndex=part.role==="hair"&&!input.preserveHairTint?part.partIndex:accessory?.match&&!input.hairConfigured?0:null;
    const cardTint=hairIndex!=null && !changed("_Color") && !changed("_Albedo") ? info.hairColors?.[hairIndex] : null;
    // Some custom accessories ship with a hair shader and a fully painted
    // albedo. MaterialEditor may replace that shader with main_alpha while
    // leaving the prefab's sample hair tint in _Color, _Color2 and _Color3.
    const original=input.colors?._Color;
    const paintedSlot=part.role==="accessory"&&part.categoryNo===122&&input.sourceProfile==="main-hair"&&
      !slot("_ColorMask")?.texture&&map&&!input.copied&&!changed("_Color")&&!changed("_Albedo")&&
      !changed("_MainTex")&&!changed("_Color2")&&!changed("_Color3")&&
      original?.length>=3&&["_Color2","_Color3"].every(k=>original.slice(0,3).every((v,i)=>v===input.colors[k]?.[i]));
    const slotTint=paintedSlot?info.accessoryTints?.[part.partIndex]:null;
    const tint=color(cardTint||slotTint||(changed("_Albedo")?input.colors._Albedo:original));
    // A saved, fully painted MainTex replaces the generated tint. Applying the
    // stock hair/skin dye a second time darkens imported hair accessories.
    // main_item uses _Color through the RGB dye mask. Clothing ports
    // often retain the material template's tints on a fully painted atlas.
    const garmentItem=["clothes","clothesPart"].includes(part.role)&&
      /^(?:Shader Forge|Koikano)\/main_item(?:_emission)?$/i.test(input.shader);
    const paintedItem=garmentItem&&!slot("_ColorMask")?.texture&&!input.runtimeClothes;
    const replaced=changed("_MainTex")&&map&&!failed.has(main?.texture)&&
      (main?.texture?.startsWith("me:")||main?.draft?.bitmap);
    const mappedHose=replaced&&mappedUTSHosiery(info.game,part,input);
    const baked=map && !changed("_Color") && !changed("_Albedo") &&
      (mappedHose||paintedItem||/runtime|character-/.test(images.get(main.texture)?.name) ||
       (changed("_MainTex") && (skin || ((hair || part.role==="accessory" || input.runtimeClothes) && !slot("_ColorMask")?.texture))));
    const mat=new T.MeshLambertMaterial({color:baked?0xffffff:tint,map,side:T.DoubleSide,
      alphaTest:input.floats?._Cutoff ?? input.floats?._alphaTest ?? .38});
    mat.userData.textureSlots=textureSlots;
    if (!live) surfaces.set(key,mat);
    else mat.addEventListener("dispose",()=>localMaps.forEach(map=>map.dispose()));
    const u={opUseLookup,opShadows,opKeyLight,opFillLight,opGlossGain,opSeconds,opShade:value(color(changed("_shadowcolor")?input.colors._shadowcolor:input.colors?._ShadowColor,[.82,.84,.94]))};
    Object.assign(u,{opAmbientShadow,opShadowDepth,opShadowTone,opFeather});
    const transforms=[];
    const rampShift=input.floats?._rampshift??0;
    u.opThreshold=value(Math.max(-.45,Math.min(.55,1.-(input.floats?._ShadowExtend??.66)*1.34-rampShift)));
    u.opRampContrast=value(Math.max(.1,Math.min(4,(input.floats?._rampcontrast??.625)*1.6)));
    u.opRim=value(Math.min(1.5,Math.max(0,input.floats?._rimpower??.6)));
    mat.defines={...mat.defines,USE_UV:1};
    if (map?.userData.linearAlbedo) mat.defines.OP_LINEAR_MAIN=1;
    if(face&&baked&&/^xukmi\/SkinPlus(?:Tess)?(?:Reflect)?$/i.test(input.shader)&&
       images.get(main.texture)?.name==="character-face"&&!changed("_MainTex")&&
       !overlays.FaceOver&&input.colors?._Color?.[0]>.8)
      mat.defines.OP_SKINPLUS_BAKED=1;
    async function bind(name,flag,id,srgb=false,source) {
      const transform=source || (id && input.textures.find(t=>t.texture===id));
      const map=await texture(id,srgb,transform);
      if (!map) return;
      mat.defines[flag]=1;
      u[name]=value(map);
      if (uvTransforms.has(name) && (transform?.scale || transform?.offset)) {
        transforms.push(name);
        mat.defines[name+"_UV"]=1;
        u[name+"Scale"]=value(map.repeat);
        u[name+"Offset"]=value(map.offset);
      }
    }
    let line=color(input.colors?._LineColor,[.32,.26,.32]);
    // Custom heads can put a renamed skin first and use cf_m_face* for
    // eyelids, decals and even deliberately blank replacement slots.
    const layer=iris?"Eye":face?(!primaryFace||input.id===primaryFace?"Face":""):bodyPatch||/^c[fm]_m_body/i.test(input.name)?"Body":
      /mayuge/i.test(input.name)?"Eyebrow":/eyeline.*up/i.test(input.name)?"Eyeline":"";
    // MaterialEditor replaces the already composited atlas. Offset-only
    // changes, and failed replacements using a fallback, retain its layers.
    if (layer && part.role!=="accessory" && !replaced) {
      const atlas=failed.has(main?.texture)?main?.fallback:main?.texture;
      const skinSlot=layer==="Face"||layer==="Body"?layer+"Under":null;
      for (const kind of ["Under","Over"]) {
        const id=overlays[layer+kind+side]||overlays[layer+kind];
        if (!id) continue;
        // Only skip the underlay that is already inside this exact atlas.
        if(kind==="Under"&&skinSlot&&map&&input.skinUnder?.slot===skinSlot&&input.skinUnder.texture===atlas){
          if(!live)skinUnderlays[skinSlot]="atlas";
          continue;
        }
        images.set(id,{id,name:id,textureId:id});
        await bind("op"+kind,"OP_LAYER_"+kind.toUpperCase(),id,true);
        if(!live&&kind==="Under"&&skinSlot&&u.opUnder)skinUnderlays[skinSlot]??="layer";
        if (iris) mat.defines.OP_IRIS_LAYER=1;
      }
    }
    const garmentKey=part.role+"/"+part.partIndex;
    const garment=garments[garmentKey],first=garmentSets.get(garmentKey);
    const group=input.runtimeClothes?.group;
    const applyGarment=garment&&first&&(group===first||group===first+1)&&!replaced&&!input.copied&&!layer&&map;
    const clearGarment=applyGarment&&garment.override&&garment.texture==="";
    if(applyGarment&&garment.texture){
      const id=garment.texture;
      images.set(id,{id,name:id,textureId:id});
      await bind("opOver","OP_LAYER_OVER",id,true);
      if(u.opOver){
        appliedGarments.add(garmentKey);
        if(garment.override)mat.defines.OP_CLOTH_OVERRIDE=1;
        if(garment.linear)mat.defines.OP_LINEAR_ALPHA=1;
        mat.defines.OP_GARMENT_LAYER=1;
      }
    }
    const coverageName=part.role==="body"&&/^c[fm]_m_body/i.test(input.name)?"BodyMask":
      (part.role==="clothes"&&part.partIndex===2||bra)?"BraMask":
      part.role==="clothesPart"&&part.partIndex===0?"InnerMask":null;
    const coverageId=coverageName&&info.compatibility?.coverage?.[coverageName];
    let mask=slot("_AlphaMask");
    const explicitMask=String(mask?.texture).startsWith("me:")||mask?.draft?.bitmap;
    if(coverageId&&!explicitMask){
      images.set(coverageId,{id:coverageId,name:coverageName,textureId:coverageId});
      mask={...mask,texture:coverageId,fallback:mask?.texture,previewGarmentSlot:0};
    }
    // A ChaAlphaMask belongs to the garment, not necessarily the top.
    // Explicit ME replacements retain ownership of their own AlphaMask.
    const bodyMasks=coverageName==="BodyMask"&&!explicitMask?
      Object.entries(info.compatibility?.bodyMasks||{}):[];
    if(bodyMasks.length&&(!mask?.texture||mask.previewGarmentSlot==null)){
      const [owner,id]=bodyMasks.shift();
      images.set(id,{id,name:coverageName,textureId:id});
      mask={property:"_AlphaMask",texture:id,previewGarmentSlot:+owner};
    }
    // A custom head can keep the stock lid and eye renderers for shape
    // animation but suppress their pixels using the prefab skin mask.
    // The mask must also gate the aperture stencil and shadow pass.
    const headMask=part.role==="head" && input.sourceProfile==="main-skin" &&
      (input.floats?._alpha_a!=null||input.floats?._alpha_b!=null);
    if (mask?.texture && (mask.previewGarmentSlot!=null || changed("_AlphaMask") || headMask)) {
      await bind("opMask","OP_MASK",mask.texture,false,mask);
      // KK hair masks carry strand coverage in red. Green can be entirely
      // black, unlike a two-channel body mask driven by the clothing state.
      const strandMask=info.game==="kk"&&hair&&mask.previewGarmentSlot==null&&
        /^(?:Shader Forge\/main_hair(?:_front)?|xukmi\/Hair(?:Front)?Plus(?:Tess)?(?:Reflect)?)$/i.test(input.shader);
      u.opMaskChannels=value(new T.Vector2(input.floats?._alpha_a??1,input.floats?._alpha_b??(strandMask?0:1)));
      // PPCAM and ChaAlphaMask use scalar visibility, even when the
      // original material had both alpha channels disabled.
      if((mask.texture==="coverage-ppcam-top"||String(mask.texture).startsWith("coverage-cha-"))&&!changed("_alpha_a")&&!changed("_alpha_b"))
        u.opMaskChannels.value.set(1,0);
      mat.userData.garmentBit=garmentMaskBit(mask.previewGarmentSlot);
      if(bodyMasks.length&&u.opMask){
        const layers=[];
        for(const [owner,id] of bodyMasks){
          images.set(id,{id,name:coverageName,textureId:id});
          const map=await texture(id);
          if(map)layers.push({bit:garmentMaskBit(+owner),map});
        }
        if(layers.length)mat.userData.bodyMasks=layers;
      }
      const garment=garmentGroup(mask.previewGarmentSlot);
      if (garment && !coverage.has(garment)) coverage.set(garment,value(1));
      u.opGarment=coverage.get(garment)||value(1);
      if(!textureSource&&mat.userData.bodyMasks)combineMasks(mat,u,mat.userData.bodyMasks);
      if (u.opMask) {
        const depth=new T.MeshDepthMaterial({depthPacking:T.RGBADepthPacking});
        depth.defines={USE_UV:1};
        depth.onBeforeCompile=shader=>applyCoverage(shader,u);
        depths.set(mat,depth);
      }
    }
    if (/emblem/i.test(input.name)) {
      mat.polygonOffset=true;
      mat.polygonOffsetFactor=-1;
      mat.polygonOffsetUnits=-2;
    }
    const native=family==="Unity" && !input.copied && /^(?:Shader Forge\/|koikano\/)?main_/i.test(input.shader);
    if (native && !skin && !eye && !changed("_ShadowColor") && !changed("_shadowcolor")) mat.defines.OP_BALANCE_SHADE=1;
    // SkinPlus inherits the body's detail, ramp, skin tint and specular
    // controls. Keep them separate from the face and generic item lighting.
    const plusBody=info.game==="kk"&&!input.copied&&input.sourceProfile==="main-skin"&&
      /^xukmi\/SkinPlus(?:Tess)?(?:Reflect)?$/i.test(input.shader);
    const body=(native||plusBody)&&part.role==="body"&&!face&&!eye&&!hair;
    if (body) {
      mat.defines.OP_NATIVE_BODY=1;
      if(plusBody)mat.defines.OP_PLUS_BODY=1;
      u.opSkinShadowGain=opSkinShadowGain;
      // Both stock skin programs can carry a stale _skinshadow value in
      // the prefab. Do not multiply it into the controller's own ramp.
      const sunshine=input.shader==="Koikano/main_skin"&&info.game==="kks";
      const kkExtent=info.game==="kk"&&input.shader==="Shader Forge/main_skin"&&
        changed("_ShadowExtend")&&!changed("_rampshift");
      const controllerRamp=sunshine?1:kkExtent?Math.max(0,u.opThreshold.value)/.55:0;
      const skinTint=color(input.colors?._skinshadow,[1,.82,.76]);
      if(controllerRamp&&!changed("_skinshadow"))skinTint.lerp(color([1,1,1]),controllerRamp);
      u.opSkinShadow=value(skinTint);
      // Both renderers add .35 for the skin ramp. Avoid shifting the
      // terminator again when the controller already supplied its extent.
      if(Number.isFinite(input.floats?._ShadowExtend))u.opThreshold.value-=.35*controllerRamp;
      u.opSkinGloss=value(color(input.colors?._SpecularColor,[.88,.88,.88]));
      u.opSkinPower=value(Math.max(0,Math.min(1,input.floats?._SpecularPower??.2)));
      u.opSkinHeight=value(Math.max(.5,Math.min(.9999,input.floats?._SpeclarHeight??.985)));
      u.opSkinLines=value(Math.max(0,Math.min(1,input.floats?._linetexon??1)));
    } else if (native && face) mat.defines.OP_NATIVE_FACE=1;
    else if (native && hair) mat.defines.OP_NATIVE_HAIR=1;
    else if (native && !skin && !eye && ["clothes","clothesPart"].includes(part.role)) mat.defines.OP_NATIVE_CLOTH=1;
    const cloth=!!mat.defines.OP_NATIVE_CLOTH;
    // A saved texture-only pass already carries its painted lighting.
    // Don't reapply the generic garment ramp and specular lobe on top.
    if(cloth&&info.game==="kk"&&input.shader==="Shader Forge/main_texture"&&
       changed("_MainTex")&&map&&!changed("_ShadowColor")&&!changed("_shadowcolor")&&
       !changed("_ShadowExtend")&&!slot("_DetailMask")?.texture){
      mat.defines.OP_PAINTED_CLOTH=1;
      mat.defines.OP_UNLIT=1;
    }
    if(cloth&&part.guid&&input.sourceProfile==="main-alpha"&&map&&
       !input.runtimeClothes&&!input.colors?._Color&&!changed("_MainTex")&&
       !changed("_ShadowColor")&&!changed("_shadowcolor")&&!changed("_ShadowExtend")&&
       input.floats?._ShadowExtend<.5&&input.textures.every(t=>!t.texture||t.property==="_MainTex"))
      mat.defines.OP_PAINTED_CLOTH=1;
    // Native hosiery stores coverage in the dyed MainTex alpha. Keep its
    // fractional values so the leg underneath contributes to the final tint.
    // A set can put its garters in tights (110) and the actual stockings
    // in socks (111). Use the shader's coverage for both clothing slots.
    const hosiery=part.categoryNo===110||part.categoryNo===111;
    if(cloth&&hosiery&&/main_alpha$/i.test(input.shader)){
      mat.defines.OP_SHEER=1;
      mat.transparent=true;
      mat.depthWrite=false;
      mat.forceSinglePass=true;
      if(!changed("_Cutoff"))mat.alphaTest=.005;
    }
    const trimRamp=cloth && input.floats?._DetailRLineR>0 && slot("_DetailMask")?.texture;
    const fullRamp=input.floats?._AnotherRampFull>0 || (!trimRamp && changed("_AnotherRamp"));
    if (fullRamp)
      await bind("opRamp","OP_RAMP",slot("_AnotherRamp")?.texture || globals?.textures?._RampG);
    else if (body || (!skin && !eye)) await bind("opRamp","OP_RAMP",slot("_RampG")?.texture||globals?.textures?._RampG);
    if (body || face || changed("_DetailMask") || changed("_DetailMaskScale") || (!skin && !hair && !eye)) await bind("opClothDetail","OP_DETAILS",slot("_DetailMask")?.texture);
    if (skin || cloth) await bind("opLines","OP_LINEMASK",slot("_LineMask")?.texture);
    if (cloth) {
      const f=input.floats||{};
      const unit=n=>Math.min(1,Math.max(0,n));
      const channels=new T.Vector3(unit(f._DetailRLineR??0),unit(f._DetailBLineG??1),unit(f._linetexon??1));
      u.opClothChannels=value(channels);
      u.opClothDetailGain=value(Math.max(0,Math.min(2,f._DetailMaskScale??1)));
      u.opTrimThreshold=value(Math.max(-.45,Math.min(.55,1.-(f._ShadowExtendAnother??.66)*1.34-rampShift)));
      u.opClothSpecColour=value(color(input.colors?._SpecularColor));
      u.opClothSpecular=value(f._SpecularHighlights===0 ? 0 : unit(f._SpecularPower??0));
      if (trimRamp && !fullRamp && u.opClothDetail) {
        await bind("opTrimRamp","OP_TRIM_RAMP",slot("_AnotherRamp")?.texture);
      }
      // The inner shirt and outer sleeve of a composite top can be nearly
      // coplanar at grazing angles. Bias the shirt, leaving the jacket and
      // its emblem at their original depth.
      if (part.role==="clothesPart" && part.categoryNo===210) {
        mat.polygonOffset=true;
        mat.polygonOffsetFactor=1;
        mat.polygonOffsetUnits=3;
      }
      // Improve oblique checks and seams without a negative LOD bias.
      const anisotropy=Math.min(4,maxAnisotropy);
      for (const tex of [map,u.opClothDetail?.value,u.opLines?.value]) {
        if (tex && tex.anisotropy<anisotropy) {
          tex.anisotropy=anisotropy;
          tex.needsUpdate=true;
        }
      }
    }
    if (hair) {
      mat.defines.OP_HAIR=1;
      const f=input.floats||{};
      const bounded=(x,def)=>Number.isFinite(x)?Math.max(0,Math.min(2,x)):def;
      u.opHairUp=opHairUp;
      u.opHairPower=value(accessory?.gloss===false && !changed("_specular") ? 0 : bounded(f._specular,1));
      u.opHairSharpness=value(20+100*Math.min(1,bounded(f._SpeclarHeight,.9)));
      const parallax=f._SpeclarSwitch===0?0:1;
      u.opHairParallax=value(new T.Vector2(.06*bounded(f._SpeclarPallaxU,1),.045*bounded(f._SpeclarPallaxV,1)).multiplyScalar(parallax));
      const gradient=input.hairConfigured?{root:input.colors._Color2,tip:input.colors._Color3,outline:input.colors._LineColor}:
        hairIndex!=null && info.hairTints?.[hairIndex];
      u.opRoot=value(changed("_Color2") ? color(input.colors._Color2) : gradient?.root ? color(gradient.root) : tint);
      u.opTip=value(changed("_Color3") ? color(input.colors._Color3) : gradient?.tip ? color(gradient.tip) : tint);
      const outline=gradient?.outline||accessory?.outline;
      if (outline && !changed("_LineColor")) line=color(outline);
      // Reused hair accessories can have a painted albedo but no dye data.
      // In that case the stock gradient would replace painted tips with white.
      // HairAccessoryCustomizer can keep only the outline settings. With
      // colour matching off, neutral prefab dyes are not a white gradient.
      const neutralStrand=info.game==="kk"&&input.hairComponent?.strand&&accessory?.match===false&&
        changed("_AlphaMask")&&[u.opRoot.value,u.opTip.value].every(c=>c.r>.995&&c.g>.995&&c.b>.995);
      const paintedHair=part.role==="accessory"&&changed("_MainTex")&&main?.texture?.startsWith("me:")&&
        (!gradient||neutralStrand)&&!changed("_ColorMask")&&!changed("_Color2")&&!changed("_Color3")&&
        tint.r>.995&&tint.g>.995&&tint.b>.995;
      const neutralUTS=info.game==="kk"&&input.shader==="KKUTShair"&&part.role==="accessory"&&replaced&&
        !changed("_ColorMask")&&[tint,u.opRoot.value,u.opTip.value].every(c=>c.r>.995&&c.g>.995&&c.b>.995);
      if(!paintedHair&&!neutralUTS)await bind("opColourMask","OP_HAIR_MASK",slot("_ColorMask")?.texture);
      await bind("opDetail","OP_HAIR_DETAIL",slot("_DetailMask")?.texture);
      const prefix=input.id.split("/")[0]+"/";
      const gloss=input.hairConfigured?slot("_HairGloss")?.texture:slot("_HairGloss")?.texture || [...images.values()].find(t=>t.id?.startsWith(prefix)&&/_mh$/i.test(t.name))?.id;
      // A painted cutout atlas without a gloss mask already contains its
      // highlight. Do not add the procedural stock hair band after a UTS swap.
      if((neutralUTS||paintedSlot&&!slot("_DetailMask")?.texture)&&/^KKUTShair$/i.test(input.shader)&&!gloss&&
         !changed("_specular")&&!changed("_HighColor_Power")&&accessory?.gloss!==true)
        u.opHairPower.value=0;
      if(map?.userData.linearAlbedo&&/^xukmi\/Hair(?:Front)?Plus/i.test(input.shader)&&
         !gloss&&!slot("_DetailMask")?.texture&&!changed("_specular")&&!changed("_SpecularHairPower")){
        u.opHairPower.value=0;
        if(changed("_MainTex")&&!slot("_ColorMask")?.texture)mat.defines.OP_PAINTED_HAIR=1;
      }
      await bind("opGloss","OP_HAIR_GLOSS",gloss);
      // Untinted, precoloured Plus hair with a detail map has no separate
      // stock dye gradient or gloss atlas.
      if(info.game==="kk"&&!input.copied&&/^xukmi\/Hair(?:Front)?Plus$/i.test(input.shader)&&
         map&&!map.userData.linearAlbedo&&u.opDetail&&!u.opColourMask&&!u.opGloss&&
         tint.r>.995&&tint.g>.995&&tint.b>.995&&!changed("_MainTex")&&!changed("_Color"))
        mat.defines.OP_PLUS_ALBEDO=1;
      // The stock gloss atlas defines the specular lobe. A second
      // procedural band at the same UV would count its highlight twice.
      if(native&&u.opGloss&&info.game==="kk")mat.defines.OP_STOCK_GLOSS=1;
      u.opGlossScale=value(new T.Vector2().fromArray(slot("_HairGloss")?.scale||[1,1]));
      u.opGlossOffset=value(new T.Vector2().fromArray(slot("_HairGloss")?.offset||[0,0]));
    } else if (eye) {
      mat.defines.OP_EYE=1;
      if (/eyeline/.test(input.name)) {
        mat.defines.OP_LASH=1;
        if(input.floats?._ZWrite===0){
          mat.transparent=true;
          mat.depthWrite=false;
          mat.forceSinglePass=true;
          if(!changed("_Cutoff"))mat.alphaTest=Math.max(.005,input.floats._alphaTest??.005);
        }
      }
      if(iris&&map&&shifts[input.runtimeGaze?.side]){
        mat.userData.gazeSide=input.runtimeGaze.side+1;
        u.opGaze=value(shifts[input.runtimeGaze.side]);
        mat.defines.OP_GAZE=1;
      }
      if (iris && !info.hideEyeHighlight && input.keywordEdits?._ISHIGHLIGHT_ON!==false) {
        mat.defines.OP_IRIS=1;
        u.opGlintY=value(new T.Vector2().fromArray(input.runtimeGaze?.highlight??[0,0]));
        for (const [i,k] of [[1,"A"],[2,"B"]]) {
          const rgba=input.colors?.["_overcolor"+i];
          u["opGlintColour"+k]=value(color(rgba).multiplyScalar(rgba?.[3]??.75));
          await bind("opGlint"+k,"OP_GLINT_"+k,slot("_overtex"+i)?.texture);
        }
      }
    } else if (skin) {
      mat.defines.OP_SKIN=1;
      if (face) mat.defines.OP_FACE=1;
      // Prevent coincident cloth and skin surfaces from flickering.
      if (!face) {
        mat.polygonOffset=true;
        mat.polygonOffsetFactor=1;
        mat.polygonOffsetUnits=2;
      }
    }
    // Stock skin exposes both a prefab normal and the controller's packed
    // _NormalMask. An explicit mask replaces the prefab, not a second ME edit.
    const maskSlot=slot("_NormalMask");
    const maskNormal=body&&changed("_NormalMask")&&!changed("_NormalMap")&&!changed("_BumpMap")&&
      (maskSlot?.texture?.startsWith("me:")||maskSlot?.draft?.bitmap);
    const normal=[slot("_NormalMap"),slot("_BumpMap"),slot("_NormalMap2")].find(t=>t?.texture);
    if (body || (!skin && !hair && !eye) || changed("_NormalMap") || changed("_BumpMap") || changed("_NormalMapDetail") || changed("_DetailNormalMapScale")) {
      const mask=maskNormal&&await texture(maskSlot.texture,true,maskSlot);
      const packed=mask&&!failed.has(maskSlot.texture);
      const custom=!packed&&normal?.texture?.startsWith("me:");
      mat.normalMap=packed?mask:await texture(normal?.texture,false,normal);
      if (mat.normalMap) {
        if(packed&&mat.normalMap.colorSpace===T.SRGBColorSpace)mat.defines.OP_SRGB_NORMAL=1;
        // Unity's packed DXT5nm normals store X in alpha and Y in green.
        const intensity=Math.max(-3,Math.min(3,input.floats?._NormalScale??input.floats?._NormalMapScale??
          (cloth ? input.floats?._BumpScale??1 : body && !custom ? .68 : family==="KKUTS" && !skin && !eye && !hair && custom && input.floats?._Is_NormalMapToBase>1 ? input.floats._Is_NormalMapToBase : .32)));
        mat.normalScale.set(intensity,-intensity);
        if (custom) mat.defines.OP_ME_NORMAL=1;
      }
    }
    await configureMod({input,mat,family,u,slot,bind,color,value,changed});
    // Vanilla Plus binds its forward depth write to _AlphaOptionZWrite
    // (default on). Keep the cutoff and blend so openings still show the
    // layers underneath when the native shader is unavailable.
    // Accessories can contain both faces of the same ornament in a single
    // submesh. Honour the author's depth switch even on a blended layer.
    if(info.game==="kk"&&!hosiery&&mat.transparent&&!input.copied&&
       /^xukmi\/MainAlphaPlus(?:Tess)?$/i.test(input.shader)&&
       !changed("_SrcBlend")&&!changed("_DstBlend")&&input.floats?._AlphaOptionCutoff!==0){
      const item=part.role==="accessory"&&!hair&&!skin&&!eye&&!input.insideFringe;
      if(mat.alphaTest>0&&(part.role==="clothes"||part.role==="clothesPart"||item&&changed("_AlphaOptionZWrite")))
        mat.depthWrite=input.floats?._AlphaOptionZWrite!==0;
      if(item&&mat.opacity===1&&mat.alphaTest===0&&!mat.defines.OP_SHEER&&earlyPlusAtlas(input))
        mat.depthWrite=true;
    }
    // A late queue and alpha blending do not imply ZWrite Off. Keep the
    // prefab's depth-writing pass for overlapping panels on the same atlas.
    if((info.game==="kk"&&(cloth||part.role==="accessory")||info.game==="kks"&&cloth&&replaced)&&part.guid&&
       mat.transparent&&!mat.depthWrite&&mat.opacity===1&&!input.copied&&!mat.defines.OP_SHEER&&
       /^Shader Forge\/main_(?:alpha|item_studio_alpha)$/.test(input.shader)&&
       !["_ZWrite","_AlphaOptionZWrite","_SrcBlend","_DstBlend"].some(changed)&&
       forwardState(input)?.write===1)mat.depthWrite=true;
    // Stock items use RGB as three ordered tint masks. This is independent
    // of whether MaterialEditor saved overrides for the second/third tint.
    const itemMask=slot("_ColorMask");
    if((garmentItem||(part.role==="accessory"||input.hairDecoration)&&/^Shader Forge\/main_item(?:_emission)?$/i.test(input.shader)) && !input.runtimeClothes &&
       !hair && !skin && !eye && itemMask?.texture &&
       (!changed("_MainTex")||changed("_ColorMask")||changed("_Color2")||changed("_Color3")) &&
       (input.colors?._Color2||input.colors?._Color3)){
      if(!u.opDye)await bind("opDye","OP_DYE",itemMask.texture,false,itemMask);
      if(u.opDye?.value){
        mat.defines.OP_ITEM_MASK=1;
        u.opDye2=value(color(input.colors._Color2));
        u.opDye3=value(color(input.colors._Color3));
      }
    }
    applyDrawState(mat,input,pass,layeredFringe&&haveWhite&&haveIris);
    if(clearGarment){
      // KCOX can clear an outfit slot without providing a replacement.
      // Clear coverage as well, including the depth and shadow passes.
      appliedGarments.add(garmentKey);
      mat.defines.OP_GARMENT_LAYER=1;
      mat.opacity=0;
      mat.alphaTest=Math.max(mat.alphaTest,.001);
    }
    // Plus replacements retain the garment's coverage and fabric highlight.
    if(hosiery&&part.role==="clothes"&&info.game!=="kks"&&!input.copied&&mat.transparent&&
       /^xukmi\/MainAlphaPlus(?:Tess)?$/i.test(input.shader)&&!mat.defines.OP_SURFACE&&
       !mat.defines.OP_CAPTURE&&!changed("_SrcBlend")&&!changed("_DstBlend"))
      mat.defines.OP_PLUS_HOSIERY=1;
    mat.userData.depthFirst=!clearGarment&&info.game==="kk"&&mat.transparent&&!eye&&
      /^(KKUTSalpha|IBL_Shader_alpha)$/.test(input.shader)&&!changed("_ZWrite");
    if(input.insideFringe&&mat.userData.fringeAlpha==null)mat.visible=false;
    if(mat.userData.fringeAlpha!=null)mat.defines.OP_FRINGE_ALPHA=1;
    if(!textureSource&&cloth&&info.game==="kk"&&input.shader==="Shader Forge/main_emblem_clothes"){
      // The Unity exporter identifies this pass from its replacement name.
      mat.defines.OP_EMBLEM_CLOTH=1;
      mat.side=0;
      mat.userData.draw.cull=2;
      mat.alphaTest=Math.pow(.5,1/.3);
    }
    if(depthOnly){
      mat.depthTest=true;mat.depthFunc=3;mat.userData.draw.zTest=4;
      mat.userData.irisDepthOnly=true;
    }
    if (mat.defines.OP_EXTRA_NORMAL) {
      const extra=slot("_NormalMapDetail")?.texture||slot("_NormalMap2")?.texture;
      if (images.get(extra)?.format===12) mat.defines.OP_DETAIL_AG=1;
    }
    // Both initial Unity export and interactive edits consume this typed
    // parameter set directly. No shader patching or compile callback is needed.
    mat.unityParameters=u;
    mat.onBeforeCompile=shader=>{
      Object.assign(shader.uniforms,u);
      if(mat.userData.fringeAlpha!=null){
        shader.uniforms.opFringeAlpha=value(mat.userData.fringeAlpha);
        shader.fragmentShader="uniform float opFringeAlpha;\n"+shader.fragmentShader.replace(
          "#include <alphatest_fragment>","#include <alphatest_fragment>\ndiffuseColor.a=opFringeAlpha;");
      }
      if(u.opGaze)shader.vertexShader="uniform vec2 opGaze;\n"+shader.vertexShader.replace(
        "#include <uv_vertex>","#include <uv_vertex>\nvMapUv+=opGaze;");
      if (hair) {
        shader.vertexShader=`
          attribute vec2 opHairUV;
          varying vec2 opGlossUV;
          uniform vec2 opGlossScale;
          uniform vec2 opGlossOffset;
        `+shader.vertexShader.replace("#include <uv_vertex>","#include <uv_vertex>\nopGlossUV=opHairUV*opGlossScale+opGlossOffset;");
      }
      if (u.opMask) applyCoverage(shader,u);
      shader.fragmentShader=shader.fragmentShader
        .replace("#include <shadowmap_pars_fragment>","#include <shadowmap_pars_fragment>\n"+uniforms)
        .replace("#include <map_fragment>","#include <map_fragment>\n"+overlayLayers)
        .replace("#include <opaque_fragment>",lighting+"\n#include <opaque_fragment>");
      if (mat.normalMap) {
        shader.fragmentShader=shader.fragmentShader.replace("#include <normal_fragment_maps>",`
          vec4 packedNormal=texture2D(normalMap,vNormalMapUv);
          #ifdef OP_ME_NORMAL
            vec2 xy=(vec2(packedNormal.r*packedNormal.a,packedNormal.g)*2.-1.)*normalScale;
          #else
            vec2 xy=(packedNormal.ag*2.-1.)*normalScale;
          #endif
          #ifdef OP_EXTRA_NORMAL
            vec4 detailNormal=texture2D(opNormal2,vUv*opNormalScale+opNormalOffset);
            // Native DXT5nm is AG. Multiplying its red by alpha would
            // turn a neutral (0.5,0.5) normal into a permanent sideways tilt.
            #ifdef OP_DETAIL_AG
              xy+=(detailNormal.ag*2.-1.)*opNormalPower;
            #else
              xy+=(vec2(detailNormal.r*detailNormal.a,detailNormal.g)*2.-1.)*opNormalPower;
            #endif
          #endif
          normal=normalize(tbn*vec3(xy,sqrt(max(0.,1.-dot(xy,xy)))));
        `);
      }
      for (const name of transforms) {
        shader.fragmentShader="uniform vec2 "+name+"Scale, "+name+"Offset;\n"+
          shader.fragmentShader.replaceAll("texture2D("+name+",vUv)","texture2D("+name+",vUv*"+name+"Scale+"+name+"Offset)");
      }
    };
    const outlineEnabled=(input.keywordEdits?._OUTLINE_ON??(input.floats?._OutlineOn!==0 && (!cloth || input.floats?._outline!==0)))
      && (!changed("_LineWidthS")||input.floats._LineWidthS>0);
    const fringeInk=input.fringeMask&&mat.depthWrite&&mat.opacity===1;
    if (outlineEnabled && !clearGarment && !eye && (!mat.transparent||fringeInk) && !input.copied && !/tooth|tang|emblem/i.test(input.name)) {
      const ink=changed("_LineColor") ? line : skin ? color([.50,.29,.31]) : line.lerp(tint,.34).multiplyScalar(.26);
      const nativeWidth=native ? (input.floats?._linewidth??.5)*2 : 1;
      const width=changed("_LineWidthS") ? input.floats._LineWidthS*2 : input.floats?._OutlineAdjust??nativeWidth;
      const opLineScale=value(Math.min(3,Math.max(0,width))*(fringeInk?.5:1));
      const visibility=mat.defines.OP_MASK ? {opMask:u.opMask,opMaskChannels:u.opMaskChannels,opGarment:u.opGarment} : {};
      const defines=mat.defines.OP_MASK ? {OP_MASK:1} : {};
      // Clip transparent texels independently of outline colour modulation.
      if (map && (fringeInk || cloth || part.role==="accessory" ||
          (part.role==="head"&&changed("_MainTex")&&!u.opOver&&!u.opUnder))) {
        defines.OP_MASKED_INK=1;
        if(cloth && !changed("_LineColor"))defines.OP_DYED_INK=1;
        Object.assign(visibility,{opInkMap:value(map),opInkScale:value(map.repeat),
          opInkOffset:value(map.offset),opInkCutoff:value(mat.alphaTest)});
      }
      mat.userData.ink={colour:ink.toArray(),width:opLineScale.value,dyed:!!defines.OP_DYED_INK,masked:!!defines.OP_MASKED_INK};
      const stroke=new T.ShaderMaterial({uniforms:{ink:value(ink),opPixel,opLine,opLineScale,opFillLight,...visibility},
        defines,vertexShader:inkVertex,fragmentShader:inkFragment,side:T.BackSide});
      if(fringeInk){
        stroke.transparent=true;
        stroke.userData.draw=mat.userData.draw;
        stroke.stencilWrite=mat.stencilWrite;stroke.stencilWriteMask=0;
        stroke.stencilRef=mat.stencilRef;stroke.stencilFunc=mat.stencilFunc;
        stroke.stencilFuncMask=mat.stencilFuncMask;
      }
      lines.set(mat,stroke);
    }
    return mat;
  }

  function outline(mesh) {
    // The first pass of these alpha shaders writes geometry depth only,
    // without sampling the main atlas. Draw it immediately before its own
    // colour group, not ahead of every transparent item in the scene.
    if(mesh.material.some(m=>m.userData.depthFirst)){
      mesh.onBeforeRender=function(renderer,scene,camera,geometry,material,group){
        if(!material.userData.depthFirst||!group)return;
        this.modelViewMatrix.multiplyMatrices(camera.matrixWorldInverse,this.matrixWorld);
        renderer.renderBufferDirect(camera,scene,geometry,garmentDepth,this,group);
      };
    }
    outlines.get(mesh)?.removeFromParent();
    outlines.delete(mesh);
    mesh.customDepthMaterial=mesh.material.length===1 ? depths.get(mesh.material[0]) : undefined;
    const mats=mesh.material.map(m=>lines.get(m)||noLine);
    if (mats.every(m=>m===noLine)) return;
    const line=mesh.isSkinnedMesh ? new T.SkinnedMesh(mesh.geometry,mats) : new T.Mesh(mesh.geometry,mats);
    if (mesh.isSkinnedMesh) {
      line.bindMode=mesh.bindMode;
      line.bind(mesh.skeleton,mesh.bindMatrix);
    }
    line.frustumCulled=false;
    line.renderOrder=2;
    mesh.add(line);
    line.visible=opLine.value>0;
    outlines.set(mesh,line);
  }

  function configure({useLookup=false,shadows,line,lighting,parts,gloss=1,shadowDepth=ambient?.[3]??.26,shadowTone=0,softness=0,skinShadow=.08}) {
    opSkinShadowGain.value=Math.max(0,Math.min(1,skinShadow));
    opShadowDepth.value=Math.max(0,Math.min(1,shadowDepth));
    opShadowTone.value=Math.max(-1,Math.min(1,shadowTone));
    opFeather.value=Math.max(0,Math.min(1,softness))*.24;
    opGlossGain.value=Math.max(0,Math.min(2,gloss));
    opKeyLight.value.fromArray(lighting.key);
    opFillLight.value.fromArray(lighting.fill);
    for (const [group,uniform] of coverage) uniform.value=parts.state(group)==="false"?0:1;
    if(layeredMasks.size){
      const hidden=hiddenGarments(parts);
      for(const update of layeredMasks.values())update(hidden);
    }
    opUseLookup.value=useLookup?1:0;
    opLine.value=line;
    opShadows.value=shadows ? 1 : 0;
    for (const mesh of outlines.values()) mesh.visible=line>0;
  }

  function release(mat) {
    for (const cache of [lines,depths]) {
      cache.get(mat)?.dispose();
      cache.delete(mat);
    }
    mat.dispose();
  }

  function dispose() {
    disposed=true;
    noLine.dispose();
    for (const texture of textures.values()) {
      texture.image.close?.();
      texture.dispose();
    }
    garmentDepth.dispose();
    for (const mat of surfaces.values()) mat.dispose();
    for (const mat of lines.values()) mat.dispose();
    for (const mat of depths.values()) mat.dispose();
  }
  function orientHair(restUp,headMatrix,modelMatrix) {
    opHairUp.value.copy(restUp).transformDirection(headMatrix).transformDirection(modelMatrix);
  }
  return {material,setupEyes,outline,configure,release,dispose,orientHair,orientEyes,opSeconds,hairSlots,skinUnderlays,appliedGarments,hairUp:opHairUp.value,resize(w,h){opPixel.value.set(2/w,2/h);}};
}

