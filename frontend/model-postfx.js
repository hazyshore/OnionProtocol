import * as T from "./vendor/model/three.js";

// All intermediate targets use linear light and a transparent background.
// Keep the DOM sky and the preview controls out of the bright pass.
const vertexShader=`
varying vec2 coord;
void main() {
  coord=uv;
  gl_Position=vec4(position.xy,0.,1.);
}`;
const downsample=`
varying vec2 coord;
uniform sampler2D source;
uniform vec2 strideUV;
uniform float threshold, exposure, softCut;
uniform bool maker;
uniform vec3 whiteBalance;
vec3 extractBright(vec2 uv) {
  vec4 texel=texture2D(source,uv);
  vec3 c=texel.rgb;
  if(threshold< -1.5){
    vec3 lit=c*(maker?vec3(1.):exposure*whiteBalance)/max(.0001,texel.a);
    float cut=.02+.88*softCut*softCut;
    float mask=smoothstep(cut*.52,cut+.14,dot(lit,vec3(.2126,.7152,.0722)));
    return min(lit,vec3(1.4))*texel.a*mask;
  }
  if(threshold<0.) return c;
  // Apply exposure once to the source, before both bloom and tone mapping.
  // Threshold channels independently: warm highlights spill warm light even
  // when the green and blue channels sit just below the knee.
  c=min(c*exposure*whiteBalance,vec3(5.));
  float knee=max(.015,threshold*.09);
  vec3 x=clamp(c-threshold+knee,0.,2.*knee);
  return min(c,max(c-threshold,x*x/(4.*knee)));
}
void main() {
  vec2 d=strideUV;
  vec3 sum=extractBright(coord+d)+extractBright(coord-d);
  d.y=-d.y;
  sum+=extractBright(coord+d)+extractBright(coord-d);
  gl_FragColor=vec4(sum*.25,1.);
}`;

// Separable nine-tap Gaussian, paired samples via bilinear filtering.
const blur=`
varying vec2 coord;
uniform sampler2D source;
uniform vec2 strideUV;
void main(){
  vec3 c=texture2D(source,coord).rgb*.227027;
  vec2 a=strideUV*1.384615, b=strideUV*3.230769;
  c+=(texture2D(source,coord-a).rgb+texture2D(source,coord+a).rgb)*.316216;
  c+=(texture2D(source,coord-b).rgb+texture2D(source,coord+b).rgb)*.070270;
  gl_FragColor=vec4(c,1.);
}`;

const lookupCode=`
uniform sampler2D gameLookup;
uniform bool hasLookup;
// The game stores 32 blue slices horizontally, with red and green
// increasing along each slice. Sample texel centers before blending slices.
vec3 gameColour(vec3 rgb) {
  vec3 p=clamp(rgb,0.,1.)*31.;
  float slice=floor(p.b);
  vec2 uv=(p.rg+.5)/vec2(1024.,32.);
  vec3 a=texture2D(gameLookup,uv+vec2(slice/32.,0.)).rgb;
  vec3 b=texture2D(gameLookup,uv+vec2(min(31.,slice+1.)/32.,0.)).rgb;
  return mix(a,b,fract(p.b));
}
`;

// The KK camera grades the exposed image before extracting highlights.
// Store premultiplied linear RGB so transparent pixels cannot leak into the blur.
const gradeScene=`
varying vec2 coord;
uniform sampler2D source;
uniform float exposure,grade;
uniform vec3 whiteBalance;
${lookupCode}
void main(){
  vec4 scene=texture2D(source,coord);
  vec3 c=max(vec3(0.),scene.rgb*exposure*whiteBalance/max(scene.a,.0001));
  vec3 encoded=clamp(1.055*pow(c,vec3(1./2.4))-.055,0.,1.);
  vec3 g=gameColour(encoded);
  vec3 corrected=g*(.012523+g*(.682171+.305306*g));
  gl_FragColor=vec4(mix(c,corrected,grade)*scene.a,scene.a);
}`;
const brightPass=`
varying vec2 coord;
uniform sampler2D source;
uniform float threshold;
void main(){
  gl_FragColor=vec4(max(texture2D(source,coord).rgb-threshold,vec3(0.)),1.);
}`;
const makerBlur=`
varying vec2 coord;
uniform sampler2D source;
uniform vec2 strideUV;
vec3 pairAt(float spacing){
  vec2 d=strideUV*spacing;
  return texture2D(source,coord+d).rgb+texture2D(source,coord-d).rgb;
}
void main(){
  vec3 c=.225*texture2D(source,coord).rgb;
  c+=.15*pairAt(1.)+.11*pairAt(2.)+.075*pairAt(3.)+.0525*pairAt(4.);
  gl_FragColor=vec4(c,1.);
}`;
const composite=`
varying vec2 coord;
uniform sampler2D source, depthMap, glowNear, glowFar, softCore, softWide;
uniform float softStrength, softVeil, softTint;
uniform bool maker;
${lookupCode}
uniform vec2 pixel, clipRange;
uniform float bloom, haloStrength, backdrop, exposure, contrast, saturation, vignette, grade;
uniform vec3 whiteBalance;
uniform float occlusion, focus, aperture, pixelRatio;
float depthAt(vec2 uv) {
  float d=texture2D(depthMap,uv).r;
  return clipRange.x*clipRange.y/mix(clipRange.y,clipRange.x,d);
}
float contact(float dz) {
  return smoothstep(.002,.018,dz)*(1.-smoothstep(.04,.13,dz));
}
void main() {
  vec4 scene=texture2D(source,coord);
  float z=depthAt(coord);
  float nearSurface=0.;
  if (z<clipRange.y*.98 && (occlusion>0. || aperture>0.)) {
    // Reject distant samples to avoid dark fringes against the empty sky.
    float radius=aperture*pixelRatio*smoothstep(.06,.48,abs(focus-z))*6.;
    vec4 soft=scene*2.;
    float weight=2.;
    for(int i=0;i<8;i++) {
      float theta=float(i)*.78539816;
      vec2 ray=vec2(cos(theta),sin(theta))*pixel*pixelRatio;
      if(occlusion>0.) nearSurface+=contact(z-depthAt(coord+ray*(3.+mod(float(i),2.)*3.)));
      if(radius>.35) {
        vec2 sampleUV=coord+ray*(radius/pixelRatio);
        // Don't smear an out-of-focus sleeve over a distant pleat or
        // through a gap in the silhouette.
        float w=1.-smoothstep(.015,.10,abs(depthAt(sampleUV)-z));
        soft+=texture2D(source,sampleUV)*w;
        weight+=w;
      }
    }
    if(radius>.35) scene=soft/weight;
  }
  float alpha=scene.a;
  vec3 c=scene.rgb/max(alpha,.0001);
  c*=1.-nearSurface*(occlusion/8.);
  if(!maker)c*=exposure*whiteBalance;
  vec3 halo=vec3(0.);
  if(bloom>0.) {
    vec3 core=texture2D(glowNear,coord).rgb;
    vec3 wide=texture2D(glowFar,coord).rgb;
    halo=mix(core,wide,.80)*bloom;
    // Keep fine ink and the detail of near-white areas. Increasing the
    // outer glow alone must not change opaque skin, eyes or clothing.
    float luminance=dot(c,vec3(.2126,.7152,.0722));
    vec3 headroom=clamp(1.-c,0.,1.);
    if(maker)c+=halo;
    else c+=mix(core,wide,.28)*bloom*headroom*mix(.12,.85,smoothstep(.04,.65,luminance));
  }
  // Roll off only the channels approaching clipping. A bright red
  // channel should not lower the other two across the entire face.
  vec3 excess=max(c-.98,vec3(0.));
  if(!maker)c=min(c,vec3(.98))+.02*excess/(.02+excess);
  vec3 display=sRGBTransferOETF(vec4(max(c,vec3(0.)),1.)).rgb;
  if(maker) {
    display=min(display,vec3(1.));
  } else if(grade>0. && hasLookup) {
    display=mix(display,gameColour(display),grade);
  } else if(grade>0.) {
    // Preserve luminance separation in cool shadows and give neutral
    // highlights a slight violet tint. Leave warm and saturated reds alone.
    float cool=smoothstep(.02,.24,display.b-display.r);
    float dark=1.-smoothstep(.04,.40,display.b);
    float span=max(max(display.r,display.g),display.b)-min(min(display.r,display.g),display.b);
    float pearl=smoothstep(.60,.89,display.g)*(1.-smoothstep(.025,.115,span));
    vec3 split=mix(vec3(.009,-.008,.016),vec3(-.025,-.05,.112),dark);
    display+=grade*(cool*split+pearl*vec3(.012,-.008,.022));
  }
  float luma=dot(display,vec3(.2126,.7152,.0722));
  display=mix(vec3(luma),display,saturation);
  display=clamp((display-.5)*contrast+.5,0.,1.);
  // Premultiplied colour over the CSS sky. Ease towards white over a
  // bright backdrop, so a halo can never turn into a dark coloured border.
  float peak=max(max(halo.r,halo.g),halo.b);
  float haze=(1.-alpha)*(.78-.35*backdrop)*(1.-exp(-peak*haloStrength*(maker?3.:20.)));
  vec3 glow=mix(halo/max(.0001,peak),vec3(1.),backdrop*.87);
  float gray=dot(glow,vec3(.2126,.7152,.0722));
  glow=clamp(mix(vec3(gray),glow,saturation),0.,1.);
  vec3 rgb=display*alpha+glow*haze;
  alpha+=haze;
  if(softStrength>0.){
    vec3 core=texture2D(softCore,coord).rgb,wide=texture2D(softWide,coord).rgb;
    vec3 light=mix(core,wide,.58);
    float energy=dot(light,vec3(.2126,.7152,.0722));
    vec3 tint=mix(light,vec3(energy),.45+.25*softVeil)*(1.+softTint*vec3(.34,-.10,-.14));
    float detail=mix(.22,1.,smoothstep(.025,.52,dot(display,vec3(.2126,.7152,.0722))));
    vec3 scatter=tint*(.85*detail+.35*softVeil)+mix(wide,vec3(dot(wide,vec3(.2126,.7152,.0722))),.6)*softVeil*.42;
    float preserve=1.-.44*smoothstep(.14,.72,energy);
    float fog=(1.-alpha)*(1.-exp(-softStrength*energy*(2.8+2.2*softVeil)));
    vec3 edgeLight=mix(tint/max(.0001,max(max(tint.r,tint.g),tint.b)),vec3(1.),.45+.35*backdrop);
    // Same chroma-preserving lift as UnityComposite. Keep the light
    // outside the silhouette independent of the surface correction.
    float high=max(display.r,max(display.g,display.b)),low=min(display.r,min(display.g,display.b));
    vec3 hue=display/max(.0001,high);
    float protect=smoothstep(.035,.28,(high-low)/max(.0001,high));
    vec3 screen=(1.-display)*(1.-exp(-softStrength*scatter*1.4));
    float lift=(1.-high)*(1.-exp(-softStrength*energy*(.8+.6*softVeil)));
    float lit=smoothstep(.025,.62,dot(display,vec3(.2126,.7152,.0722)));
    rgb+=preserve*lit*mix(screen,hue*lift,protect)*scene.a+edgeLight*fog;
    alpha+=fog;
  }
  vec2 pos=coord*2.-1.;
  float edge=vignette*smoothstep(.26,1.92,dot(pos,pos));
  gl_FragColor=vec4(rgb*(1.-edge),alpha+(1.-alpha)*edge);
}`;

export function postSettings(settings={}) {
  const limit=(n,def,min=0,max=1)=>Number.isFinite(n)?Math.max(min,Math.min(max,n)):def;
  return {
    enabled:settings.enabled!==false,
    softStrength:limit(settings.softGlow?.[0],0),
    softSpread:limit(settings.softGlow?.[1],0),
    softCut:limit(settings.softGlow?.[2],0),
    softVeil:limit(settings.softGlow?.[3],0),
    softTint:limit(settings.softGlow?.[4],.5)*2-1,
    maker:settings.maker===true,
    bloom:settings.bloom===false?0:limit(settings.gain,.22,0,2),
    threshold:limit(settings.threshold,.81,0,1.5),
    haloStrength:limit(settings.haloStrength,1,0,2),
    backdrop:limit(settings.backdrop,1),
    grade:limit(settings.grade,0),
    radius:limit(settings.radius,1,.3,2.5),
    exposure:2**limit(settings.exposure,0,-2,2),
    temperature:limit(settings.temperature,0,-1,1),
    contrast:limit(settings.contrast,1,.5,1.5),
    saturation:limit(settings.saturation,1,0,2),
    vignette:limit(settings.vignette,.10),
    occlusion:limit(settings.occlusion,.13),
    aperture:limit(settings.aperture,0)
  };
}

export async function previewLookup(id){
  if(!id)return null;
  try{
    const response=await fetch("/model/data?asset=grade&id="+encodeURIComponent(id),{cache:"no-store"});
    if(response.status!==200)return null;
    const rgb=new Uint8Array(await response.arrayBuffer());
    if(rgb.length!==32*32*32*3)return null;
    return lookupMap(rgb);
  }catch{return null;}
}

function lookupMap(rgb){
    const data=new Uint8Array(1024*32*4);
    for(let i=0,j=0;i<rgb.length;i+=3,j+=4){
      data[j]=rgb[i];data[j+1]=rgb[i+1];data[j+2]=rgb[i+2];data[j+3]=255;
    }
    const map=new T.Texture({data,width:1024,height:32});
    map.isDataTexture=true;map.flipY=false;map.generateMipmaps=false;
    map.minFilter=map.magFilter;map.needsUpdate=true;
    return map;
}

export function createPostFX(renderer,lookup=null) {
  const screen=new T.Scene(), screenCamera=new T.OrthographicCamera(-1,1,1,-1,0,1);
  const value=v=>({value:v});
  const u={source:value(null),depthMap:value(null),glowNear:value(null),glowFar:value(null),
    softCore:value(null),softWide:value(null),gameLookup:value(lookup),hasLookup:value(!!lookup),
    strideUV:value(new T.Vector2()),pixel:value(new T.Vector2()),clipRange:value(new T.Vector2()),
    pixelRatio:value(1),focus:value(1),whiteBalance:value(new T.Vector3(1,1,1))};
  let settings=postSettings(), targets=null, unavailable=false;
  for (const k of Object.keys(settings)) u[k]=value(settings[k]);
  const shader=fragmentShader=>new T.ShaderMaterial({vertexShader,fragmentShader,uniforms:u,
    blending:T.NoBlending,depthTest:false,depthWrite:false,toneMapped:false});
  const reduce=shader(downsample), smooth=shader(blur), finish=shader(composite);
  const gradePass=shader(gradeScene),extract=shader(brightPass),diffuse=shader(makerBlur);
  const quad=new T.Mesh(new T.PlaneGeometry(2,2),finish);
  quad.frustumCulled=false;
  screen.add(quad);

  function release() {
    if (!targets) return;
    for (const rt of Object.values(targets)) rt.dispose();
    targets=null;
    for (const key of ["source","depthMap","glowNear","glowFar","softCore","softWide"]) u[key].value=null;
  }

  function allocate(w,h) {
    release();
    const gl=renderer.getContext();
    const hdr=renderer.extensions.has("EXT_color_buffer_float");
    for(const type of hdr?[T.HalfFloatType,T.UnsignedByteType]:[T.UnsignedByteType]){
      const target=(scale)=>new T.WebGLRenderTarget(Math.max(1,Math.ceil(w/scale)),Math.max(1,Math.ceil(h/scale)),
        {type,depthBuffer:false,stencilBuffer:false});
      const depth=new T.DepthTexture(w,h,T.UnsignedInt248Type);
      depth.format=T.DepthStencilFormat;
      const main=new T.WebGLRenderTarget(w,h,{type,depthTexture:depth,stencilBuffer:true,
        samples:w*h>4000000?0:Math.min(4,renderer.capabilities.maxSamples)});
      targets={main,near:target(2),nearTemp:target(2),far:target(4),farTemp:target(4)};
      renderer.setRenderTarget(main);
      const valid=gl.checkFramebufferStatus(gl.FRAMEBUFFER)===gl.FRAMEBUFFER_COMPLETE;
      renderer.setRenderTarget(null);
      if(valid) return;
      release();
    }
    unavailable=true;
  }

  function pass(material,input,target,x,y) {
    quad.material=material;
    u.source.value=input.texture;
    u.strideUV.value.set(x/input.width,y/input.height);
    renderer.setRenderTarget(target);
    renderer.render(screen,screenCamera);
  }

  function draw(scene,camera,focus) {
    const {width:w,height:h}=renderer.domElement;
    if (!settings.enabled || unavailable || !w || !h) return renderer.render(scene,camera);
    if (!targets || targets.main.width!==w || targets.main.height!==h) allocate(w,h);
    if (!targets) return renderer.render(scene,camera);
    const {main,near,nearTemp,far,farTemp}=targets;
    renderer.setRenderTarget(main);
    renderer.render(scene,camera);
    const ratio=renderer.getPixelRatio();
    const maker=settings.maker&&u.hasLookup.value;
    u.maker.value=maker;
    let input=main;
    if(maker){
      targets.graded??=new T.WebGLRenderTarget(w,h,{type:main.texture.type,depthBuffer:false,stencilBuffer:false});
      input=targets.graded;
      pass(gradePass,main,input,0,0);
    }
    if (maker&&settings.bloom>0) {
      u.threshold.value=-1;
      pass(reduce,input,near,.5,.5);
      pass(reduce,near,far,.5,.5);
      u.threshold.value=settings.threshold;
      pass(extract,far,farTemp,0,0);
      // Two quarter-resolution iterations. Offsets in the camera are
      // expressed as a fraction of the viewport height, independent of DPI.
      for(const spread of [2,3]){
        const spacing=far.height*settings.radius*spread/512;
        pass(diffuse,farTemp,far,0,spacing);
        pass(diffuse,far,farTemp,spacing,0);
      }
      u.glowNear.value=u.glowFar.value=farTemp.texture;
    } else if (settings.bloom>0) {
      const spread=settings.radius*ratio;
      u.threshold.value=settings.threshold;
      pass(reduce,main,near,.5,.5);
      pass(smooth,near,nearTemp,spread,0);
      pass(smooth,nearTemp,near,0,spread);
      u.threshold.value=-1;
      pass(reduce,near,far,.5,.5);
      pass(smooth,far,farTemp,spread*2.15,0);
      pass(smooth,farTemp,far,0,spread*2.15);
      u.glowNear.value=near.texture;
      u.glowFar.value=far.texture;
    } else {
      u.glowNear.value=u.glowFar.value=input.texture;
    }
    if(settings.softStrength>0){
      // The same two radii as the Unity compositor, scaled to viewport height.
      const temp=scale=>new T.WebGLRenderTarget(Math.ceil(w/scale),Math.ceil(h/scale),
        {type:main.texture.type,depthBuffer:false,stencilBuffer:false});
      const core=targets.softCore??=temp(4),coreTemp=targets.coreTemp??=temp(4);
      const wide=targets.softWide??=temp(8),wideTemp=targets.wideTemp??=temp(8);
      const reach=.28+1.6*settings.softSpread;
      const span=Math.max(.45,core.height*reach/172);
      u.threshold.value=-2;
      pass(reduce,input,core,1,1);
      pass(smooth,core,coreTemp,span,0);
      pass(smooth,coreTemp,core,0,span);
      u.threshold.value=-1;
      pass(reduce,core,wide,.5,.5);
      for(const divisor of [135,84]){
        const step=Math.max(.55,wide.height*reach/divisor);
        pass(diffuse,wide,wideTemp,step,0);
        pass(diffuse,wideTemp,wide,0,step);
      }
      u.softCore.value=core.texture;u.softWide.value=wide.texture;
    }
    u.depthMap.value=main.depthTexture;
    u.clipRange.value.set(camera.near,camera.far);
    u.pixel.value.set(1/w,1/h);
    u.pixelRatio.value=ratio;
    u.focus.value=focus;
    pass(finish,input,null,0,0);
  }

  let pair,mix,custom;
  return {draw,configure(next) {
    if(pair!==next.filter?.pair||mix!==next.filter?.mix){
      pair=next.filter?.pair;mix=next.filter?.mix;
      custom?.dispose();
      custom=null;
      if(pair){
        const rgb=new Uint8Array(pair.length/2);
        for(let i=0;i<rgb.length;i++)rgb[i]=Math.round(pair[i]*(1-mix)+pair[i+rgb.length]*mix);
        custom=lookupMap(rgb);
      }
      u.gameLookup.value=custom||lookup;
      u.hasLookup.value=!!u.gameLookup.value;
    }
    settings=postSettings(next);
    for (const [k,v] of Object.entries(settings)) u[k].value=v;
    const t=settings.temperature;
    u.whiteBalance.value.set(2**(.37*t),2**(.035*t),2**(-.40*t));
    if (!settings.enabled) release();
  },dispose(){
    release();
    custom?.dispose();
    lookup?.dispose();
    quad.geometry.dispose();
    for (const mat of [reduce,smooth,finish,gradePass,extract,diffuse]) mat.dispose();
  }};
}
