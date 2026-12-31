// Raw atlas samples, explicit transfer functions. Linear-light match for frontend/model-shading.js.
Shader "Onion/AlignedToon" {
 Properties {
  _MainTex ("Albedo",2D)="white"{}
  [HideInInspector] _expression ("Iris expression",2D)="black"{}
  [HideInInspector] _exppower ("Expression weight",Float)=0
  [HideInInspector] _OpEyeTiles ("Eye atlas",Vector)=(0,0,0,0)
  [HideInInspector] _OpEyeAnim ("Eye motion",Vector)=(0,0,0,0)
  _Color ("Tint",Vector)=(1,1,1,1)
  _ShadowColor ("Shadow",Vector)=(1,1,1,1)
  _alpha ("Opacity",Float)=1
  _Detail ("Detail",2D)="black"{}
  _Channels ("Mask channels",Vector)=(0,0,0,0)
  _OpCoverage ("Garment coverage",Float)=1
  [HideInInspector] _OpEyeSurface ("Eye surface",Float)=0
  _Mask ("Mask",2D)="white"{}
  _Under ("Under",2D)="black"{}
  _Over ("Over",2D)="black"{}
  [HideInInspector] _OverlayParams ("Composite",Vector)=(0,0,1,0)
  [HideInInspector] _OpEmblem ("Emblem cloth",Float)=0
  [HideInInspector] _AlphaRimV ("Main alpha rim",Float)=-1
  [HideInInspector] _OpFringeAlpha ("In-mask alpha",Float)=-1
  [HideInInspector] _OpShellOffset ("Normal displacement",Float)=0
  [HideInInspector] _OpDepthFirst ("Depth before colour",Float)=0
  _Gradient ("Gradient",2D)="black"{}
  _Gloss ("Gloss",2D)="black"{}
  _GlintA ("Glint A",2D)="black"{}
  _GlintB ("Glint B",2D)="black"{}
  _Ref ("EyeStencil",Float)=0
  _Comp ("Test",Float)=8
  _Pass ("Write",Float)=0
  _ZTest ("Depth",Float)=4
  _ZWrite ("Depth write",Float)=1
  _Cull ("Cull",Float)=0
  _Src ("Source",Float)=5
  _Dst ("Destination",Float)=10
  _ReadMask ("Stencil read",Float)=255
  _WriteMask ("Stencil write",Float)=255
  _Offset ("Bias",Float)=0
  _DyeTex ("Dye",2D)="black"{}
  _EmitTex ("Emission",2D)="black"{}
  _MatCap ("Reflection",2D)="black"{}
  _MatCapMask ("Reflection mask",2D)="white"{}
  _HighMap ("Highlight colour",2D)="white"{}
  _HighMask ("Highlight mask",2D)="white"{}
  _Ramp ("Light ramp",2D)="white"{}
  _TrimRamp ("Trim ramp",2D)="white"{}
  _Lines ("Lines",2D)="black"{}
  _NormalTex ("Normal",2D)="bump"{}
 }
 SubShader {
  Tags {"Queue"="Geometry" "RenderType"="Opaque"}
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _MainTex,_Mask;
  float4 _MainTex_ST,_Channels;
  float4 _OpGaze;
  float _OpSeconds;
  float4 _Panner;
  float _GazeSide;
  float2 _GlintY;
   float _OpCoverage;
  float _alpha,_Cut,_OpShellOffset;
  float4 _OverlayParams;
  float _OpEmblem;
  float _OpFringeAlpha;
  void coverage(float2 uv){
    float2 mask=lerp(1,tex2D(_Mask,uv).rg,_Channels.xy*_OpCoverage);
    clip(mask.x*mask.y-.5);
  }
  float3 linearRGB(float3 v){
    return lerp(v/12.92,pow(max(0,(v+.055)/1.055),2.4),step(.04045,v));
  }
  float3 displayRGB(float3 v){
    v=max(0,v);
    return lerp(12.92*v,1.055*pow(v,1./2.4)-.055,step(.0031308,v));
  }
  float3 _OpKey,_OpFill,_OpLight,_OpAmbient,_OpHairUp;
  float4 _OpShade; // gloss, depth, temperature, edge softness
  float4 _OpClothLight; // KK lookup blend and unattenuated depth
  float _OpUseLookup,_OpSkinShadow,_OpLinear;
  float3 encodeFrame(float3 v){return _OpLinear>.5?v:saturate(displayRGB(v));}
  ENDCG
  Pass {
   Tags {"LightMode"="Always"}
   ZWrite On ZTest LEqual Cull Back ColorMask 0
   CGPROGRAM
   #pragma vertex depthVertex
   #pragma fragment depthFragment
   float _OpDepthFirst;
   float4 depthVertex(appdata_base v):SV_POSITION{
    v.vertex.xyz+=v.normal*_OpShellOffset;
    return _OpDepthFirst>.5?UnityObjectToClipPos(v.vertex):float4(0,0,0,1);
   }
   float4 depthFragment():SV_Target{return 0;}
   ENDCG
  }
  Pass {
   Name "ONION_BASE"
   Tags {"LightMode"="ForwardBase"}
   Cull [_Cull] ZTest [_ZTest] ZWrite [_ZWrite]
   Offset [_Offset],[_Offset]
   Blend [_Src] [_Dst], One OneMinusSrcAlpha
   Stencil { Ref [_Ref] Comp [_Comp] Pass [_Pass] ReadMask [_ReadMask] WriteMask [_WriteMask] }
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   #pragma target 4.0
   #pragma multi_compile_fwdbase nolightmap nodirlightmap nodynlightmap novertexlight
   #include "AutoLight.cginc"
   sampler2D _Detail,_Under,_Over,_Gradient,_Gloss,_GlintA,_GlintB,_Ramp,_TrimRamp,_NormalTex,_Lines;
   float4 _Detail_ST,_Gradient_ST,_Gloss_ST,_NormalTex_ST,_Lines_ST,_Ramp_TexelSize;
   float3 _Color,_Root,_Tip,_ShadowColor,_GlintColorA,_GlintColorB;
   float4 _IrisProfile,_HighlightA,_HighlightB;
   float4 _Flags,_Band,_Maps,_Hair,_Skin,_Cloth,_ClothSpec,_Mod,_ModRim;
   float _EdgeExtend,_DyedCloth,_TintedCloth,_PlusHosiery;
   float _PlusBody,_PlusAlbedo,_AlphaRimV,_SrgbNormal;
   Texture2D _DyeTex,_EmitTex,_MatCap,_MatCapMask,_expression;
   float _exppower;
   float4 _OpEyeTiles,_OpEyeAnim,_expression_ST;
   float4 _MatCapMask_ST;
   Texture2D _HighMap,_HighMask;
   float4 _HighMap_ST,_HighMask_ST;
   SamplerState sampler_DyeTex;
   float4 _UTS,_Reflect,_Features,_DyeTex_ST,_EmitTex_ST,_UtsCapture;
   float4 _SystemShadow;
   float3 _Shade2,_Dye2,_Dye3;
   float3 _SkinShadow,_SkinGloss,_ModSpec,_EmissionTint,_RimColour;
   float _Kind,_UnderOn,_OverOn,_Face,_Amount,_Lash,_Iris,_Sheer,_LinearMain,_PaintedCloth,_StockGloss;
   struct Output {
    float4 pos:SV_POSITION;
    float2 uv:TEXCOORD0;
    float3 normal:TEXCOORD1;
    float2 hair:TEXCOORD2;
    float3 world:TEXCOORD3;
    float4 glintUV:TEXCOORD5;
    SHADOW_COORDS(4)
   };
   Output vert(appdata_full v){
    Output o;
    v.vertex.xyz+=v.normal*_OpShellOffset;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy;
    o.glintUV=float4(v.texcoord1.xy,v.texcoord2.xy);
    o.hair=TRANSFORM_TEX(v.texcoord1,_Gloss);
    o.normal=UnityObjectToWorldNormal(v.normal);
    o.world=mul(unity_ObjectToWorld,v.vertex).xyz;
    TRANSFER_SHADOW(o)
    return o;
   }
   float3 mappedNormal(Output i,float3 n){
    if(_Maps.z==0)return n;
    float2 uv=TRANSFORM_TEX(i.uv,_NormalTex);
    float4 packed=tex2D(_NormalTex,uv);
    // ME exports the green component of a packed skin normal as colour.
    // X is stored in alpha and must not undergo a transfer function.
    if(_SrgbNormal>.5)packed.g=linearRGB(packed.rgb).g;
    float red=lerp(1,packed.r,_Maps.w);
    // In packed AG maps with G repeated across RGB, alpha already holds X.
    if(_PlusHosiery>.5&&packed.a<.999&&max(abs(packed.r-packed.g),abs(packed.b-packed.g))<.002)red=1;
    float2 xy=(float2(red*packed.a,packed.g)*2-1)*float2(1,-1)*_Maps.z;
    float3 x=ddx(i.world),y=ddy(i.world);
    float3 s=cross(y,n),t=cross(n,x);
    float2 u=ddx(uv),v=ddy(uv);
    float3 tangent=s*u.x+t*v.x,bitangent=s*u.y+t*v.y;
    // Orient the derivative frame independently of screen Y and handedness.
    float signUV=dot(s,x)<0?-1:1;
    float inv=signUV*rsqrt(max(1e-16,max(dot(tangent,tangent),dot(bitangent,bitangent))));
    return normalize(n*sqrt(saturate(1-dot(xy,xy)))+(tangent*xy.x+bitangent*xy.y)*inv);
   }
   float3 clothDisplay(float3 rgb,float shadowTint){
    float low=min(min(rgb.r,rgb.g),rgb.b),high=max(max(rgb.r,rgb.g),rgb.b);
    float chroma=smoothstep(.20,.50,high-low)*(1-shadowTint);
    float3 fabric=lerp(rgb,smoothstep(.267,.832,rgb),.88);
    float3 dye=lerp(rgb,smoothstep(.285,.987,rgb),.95);
    return lerp(lerp(fabric,dye,chroma),rgb,.91*smoothstep(.59,.89,low));
   }
   float4 frag(Output i):SV_Target {
    coverage(i.uv);
    float2 gaze=_GazeSide<.5?0:(_GazeSide<1.5?_OpGaze.xy:_OpGaze.zw);
    if(_OpEyeTiles.w>.5){
      float2 grid=max(1,_OpEyeTiles.xy);
      float frame=fmod(floor(max(0,_OpSeconds)*max(1,_OpEyeTiles.z)*grid.x*grid.y),grid.x*grid.y);
      float2 cell=float2(fmod(frame,grid.x),grid.y-1-floor(frame/grid.x));
      float2 local=i.uv-.5;
      float angle=_OpSeconds*_OpEyeAnim.z*6.2831853;
      float2 p=float2(cos(angle)*local.x-sin(angle)*local.y,sin(angle)*local.x+cos(angle)*local.y);
      p=p*(1+_OpEyeAnim.y*sin(6.2831853*_OpSeconds*_OpEyeAnim.x))+.5;
      clip(min(min(p.x,p.y),min(1-p.x,1-p.y)));
      float4 layer=tex2D(_MainTex,(cell+p)/grid);
      clip(layer.a-.001);
      return float4(_OpLinear>.5?linearRGB(layer.rgb):layer.rgb,layer.a);
    }
    float2 irisUV=i.uv;
    if(_IrisProfile.x>.5){
      float sn,cs;
      sincos(-6.283185307*_IrisProfile.y,sn,cs);
      float2 p=i.uv-.5;
      irisUV=.5+cs*p+sn*float2(-p.y,p.x);
    }
    float2 uv=TRANSFORM_TEX(irisUV,_MainTex)+gaze;
    float4 map=tex2D(_MainTex,uv);
    float3 itemTint=linearRGB(_Color);
    if(_Features.z>1.5){
      // Apply the three saved item colours before toon lighting. A zero
      // primary channel leaves untinted areas and the other dyes intact.
      float3 mask=_DyeTex.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_DyeTex)).rgb;
      itemTint=lerp(lerp(lerp(float3(1,1,1),itemTint,mask.r),_Dye2,mask.g),_Dye3,mask.b);
    }
    float3 base=(_LinearMain>.5?map.rgb:linearRGB(map.rgb))*itemTint;
    float alpha=map.a*_alpha;
    float2 layerUV=(_Iris>.5||_GazeSide>.5)?uv:i.uv;
    if(_UnderOn>.5){
      float4 under=tex2D(_Under,layerUV);
      if(_Kind==2)base=lerp(base,linearRGB(under.rgb),under.a);
      else {base=lerp(linearRGB(under.rgb),base,alpha);alpha=max(alpha,under.a);}
    }
    if(_OverOn>.5){
      float4 over=tex2D(_Over,layerUV);
      if(_OverlayParams.x>.5){base=0;alpha=0;}
      base=lerp(base,linearRGB(over.rgb),_OverlayParams.x*_OverlayParams.y>.5?1:over.a);
      alpha=_OverlayParams.y>.5?alpha+(1-alpha)*over.a:max(alpha,over.a);
    }
    if(_IrisProfile.x>.5 && _Iris>.5){
      float2 up=TRANSFORM_TEX(i.glintUV.xy,_MainTex)+gaze+float2(0,_GlintY.x);
      float2 down=TRANSFORM_TEX(i.glintUV.zw,_MainTex)+gaze+float2(0,_GlintY.y);
      float4 a=_HighlightA*(tex2D(_GlintA,up).a*_IrisProfile.z);
      float4 b=_HighlightB*(tex2D(_GlintB,down).a*_IrisProfile.w);
      bool plus=_IrisProfile.x>1.5;
      float4 hi=plus?1-(1-a)*(1-b):max(a,b);
      float opacity=saturate(hi.a);
      base=linearRGB(lerp(displayRGB(base),hi.rgb,opacity));
      alpha=plus?saturate(alpha+opacity):max(alpha,opacity);
    }
    if(_exppower>0&&_GazeSide>.5){
      float2 symbol=(irisUV+gaze)*_expression_ST.xy+_expression_ST.zw;
      float4 mark=_expression.Sample(sampler_DyeTex,saturate(symbol));
      mark.a*=all(symbol>=0)&&all(symbol<=1)?1:0;
      base=lerp(base,linearRGB(mark.rgb),saturate(_exppower*mark.a));
    }
    alpha=min(alpha,_OverlayParams.z);
    clip(alpha-max(.001,_Cut));
    alpha=_OpFringeAlpha>=0?_OpFringeAlpha:lerp(1,alpha,_Flags.w);
    float3 V=normalize(_WorldSpaceCameraPos-i.world), L=normalize(_OpLight), H=normalize(L+V);
    float3 n=normalize(i.normal);
    if(dot(n,V)<0)n=-n;
    n=mappedNormal(i,n);
    float reflection=saturate(dot(n,H)),facing=saturate(dot(n,V)),light=dot(n,L);
    float shadow=SHADOW_ATTENUATION(i),systemShadow=shadow;
    bool cloth=_Kind==4,hair=_Kind==1,skin=_Kind==2,eye=_Kind==3;
    if(_OpEmblem>.5){
      // Painted emblems use a diffuse ramp and a half-saturation tint.
      // They carry neither a fabric normal map nor a specular pass.
      float3 pigment=base*float3(.788158,.866337,.980392);
      float3 chroma=pigment/max(.00001,max(pigment.r,max(pigment.g,pigment.b)));
      float3 tint=.4*(1+chroma);
      float3 ambient=lerp(_OpAmbient,1,saturate(_OpShade.y));
      float3 shade=lerp(2*tint*ambient,1-2*(1-tint)*(1-ambient),step(.5,tint));
      float ramp=tex2D(_Ramp,float2(saturate(dot(normalize(i.normal),L)),.5)).r;
      float3 lightColor=max(.4+.6*_OpKey,_OpAmbient);
      return float4(encodeFrame(base*lerp(saturate(shade),1,ramp*shadow)*lightColor),1);
    }
    bool native=_Flags.x>.5,body=skin&&native&&_Face<.5;
    bool hosiery=_PlusHosiery>.5&&_Flags.w>.5;
    // Only dyed, ramp-lit fabric inherits the game shadow band. Painted
    // atlases, transparent layers and edited shadow tints keep their paths.
    float3 shade=linearRGB(_ShadowColor);
    float3 hue=base/max(.025,max(max(base.r,base.g),base.b));
    float match=0;
    if(cloth&&_Flags.y>.5){
      float3 a=hue-hue.gbr,b=shade-shade.gbr;
      float agreement=dot(a,b)*rsqrt(max(.0001,dot(a,a)*dot(b,b)));
      match=smoothstep(.55,.95,agreement)*smoothstep(.04,.28,dot(a,a))*smoothstep(.02,.14,dot(b,b));
    }
    // MaterialEditor can set just a texture on an otherwise stock shader.
    // Its presence alone does not imply a custom lighting model.
    float stock=(cloth&&_Maps.x>.5&&_Flags.y>.5&&_Flags.z<.5&&_Flags.w<.5&&
      _Sheer<.5&&_PaintedCloth<.5&&_UTS.z<=0&&_Features.y<.5)?_OpClothLight.x:0;
    // The lookup can wash out the ramp on both replacement atlases and
    // pale dyed cloth. Keep the original handling on dark areas and trim.
    // Extent controls where the ramp falls, never whether the cloth has
    // shadow colour. Narrow ramps on pale base fabric still need the tint.
    float broad=smoothstep(.64,.79,_EdgeExtend);
    float previewDye=(_OpClothLight.x>0)?_DyedCloth:broad;
    float dyedBand=stock*previewDye*(1-_OverlayParams.x*_OverOn);
    float dyeLevel=min(min(base.r,base.g),base.b);
    float lightDye=max(_OverlayParams.x*_OverOn*smoothstep(.56,.92,dyeLevel),
                       dyedBand*smoothstep(.50,.84,dyeLevel));
    float fabric=stock*max(match,lightDye*smoothstep(.04,.22,shade.b-shade.r));
    // With a near-white card tint, halving the slider and then fading the
    // neutral cloth ramp a second time loses the sleeve folds under the LUT.
    // Keep the authored colour and threshold, with no stock hue correction.
    float tintBand=(_TintedCloth>.5&&_Maps.x>.5&&_UTS.z<=0&&_Features.y<.5)?
      _OpClothLight.x*smoothstep(.76,.91,min(shade.r,min(shade.g,shade.b)))*
      smoothstep(.46,.72,dyeLevel):0;
    float bodyBand=(body&&_Maps.x>.5)?_OpClothLight.x*broad:0;
    // Plus uses its own ramp shift and contrast. Avoid attenuating the
    // slider twice when a body material inherits the skin textures.
    float plusBand=(body&&_PlusBody>.5&&_Maps.x>.5)?_OpClothLight.x:0;
    // Skin already mixes two authored shadow tints before grading. A full
    // fabric correction here over-saturates the shaded side of the body.
    float depth=lerp(_OpShade.y,_OpClothLight.y,max(max(.40*bodyBand,plusBand),max(fabric,tintBand)));
    float feather=_OpShade.w,density=saturate(depth/.26);
    float width=.06+feather;
    float lit;
    {
      float threshold=_Band.x+(body?.35:0);
      if(hosiery)threshold=.38-.46*_Band.x;
      if(cloth){
        float bias=lerp(.26,.18,fabric);
        threshold+=bias+.26*match*density;
        shadow=smoothstep(.32-feather,.74+feather,shadow);
      }
      // Express high ShadowExtend values in the signed N.L domain.
      // Sample the actual ramp so the band follows the light as it rotates.
      // Smooth skin normals give a broader transition than folded cloth.
      float extent=min(.72,(body?.80:.88)*(2*_EdgeExtend-1));
      // In the preview, keep narrow cloth ramps on the visible side of
      // the surface. Broad folds retain the original signed transition.
      if(cloth&&_OpClothLight.x>0)extent=max(extent,.40+.16*_EdgeExtend);
      threshold=lerp(threshold,extent,max(bodyBand,dyedBand*lightDye));
      threshold=lerp(threshold,clamp(.71-_Band.x,-.45,.85),plusBand);
      float coord=clamp(.5+.5*(light-threshold)*_Band.y,.01,.99);
      float footprint=min(.02,.35*fwidth(coord))+feather*.5;
      if(_Maps.x>.5){
        float lod=log2(max(1.,footprint*_Ramp_TexelSize.z));
        lit=.5*(tex2Dlod(_Ramp,float4(coord-.5*footprint,.5,0,lod)).r+tex2Dlod(_Ramp,float4(coord+.5*footprint,.5,0,lod)).r);
      }else {float f=max(.01,footprint);lit=smoothstep(.5-f,.5+f,coord);}
    }
    float edge=pow(1-facing,3),rim=edge*smoothstep(-.25,.6,light)*_Band.z;
    float3 shine=0;
    float value=.96+.08*max(0,light);
    float3 detail=tex2D(_Detail,TRANSFORM_TEX(i.uv,_Detail)).rgb;
    float2 strokes=tex2D(_Lines,TRANSFORM_TEX(i.uv,_Lines)).rg;
    float trim=0,seam=0;
    if(skin){
      if(body){
        // Both fields specify shadow colours. Multiplying the two linear
        // tints before the Maker LUT clips the green channel on silhouettes.
        if(_OpUseLookup>.5){
          shade=lerp(shade,_SkinShadow,.5);
          // The KK lookup adds saturation again after the two skin tints.
          shade=lerp(shade,dot(shade,float3(.2126,.7152,.0722)),.24*plusBand);
        }
        else shade*=lerp(1,_SkinShadow,float3(.82,.82,.67));
        shadow=lerp(1,smoothstep(.12-feather,.91+feather,shadow),_OpSkinShadow);
        value=1;
        base*=max(.12,1-detail.g*float3(0,1.46,1.28));
        shine+=_SkinGloss*_Skin.x*lit*shadow*(.43*smoothstep(.16,.54,detail.r)*smoothstep(.58,.96,reflection)+.34*smoothstep(_Skin.y,1,reflection));
      }else{
        shade=lerp(shade,float3(.98,.67,.64),.58);
        lit=smoothstep(-.23-width,.26+width,light);
        shadow=lerp(1,shadow,.74);
      }
      if(_Face>.5){
        lit=lerp(lit,1,.40);shadow=lerp(1,shadow,.64);
        {
          if(_Skin.w>.5 && _OpUseLookup>.5)
            base=lerp(base,sqrt(max(base,0)),smoothstep(.18,.62,max(base.r,max(base.g,base.b))));
          base*=lerp(1,float3(.53,.19,.22),smoothstep(.03,.82,detail.g));
          shine+=float3(.07,.04,.03)*detail.r*smoothstep(.48,.96,reflection);
          lit=lerp(lit,1,.45);
        }
      }
      base*=1-strokes.g*(body?_Skin.z:1)*float3(.18,.40,.38);
      shine+=rim*float3(.15,.10,.08);
    }else if(hair){
      float3 grad=tex2D(_Gradient,TRANSFORM_TEX(i.uv,_Gradient)).rgb;
      base=lerp(lerp(base,linearRGB(_Root),grad.g),linearRGB(_Tip),grad.b);
      base*=1-.66*detail.g;
      float3 axis=_OpHairUp-n*dot(_OpHairUp,n);
      axis*=rsqrt(max(dot(axis,axis),1e-5));
      float along=dot(axis,H)+.32,across=dot(cross(axis,n),H);
      float band=exp2(-_Hair.x*along*along)*(1-.78*detail.g);
      if(_StockGloss>.5)band=0;
      float lobe=pow(reflection,3)*smoothstep(-.05,.40,light);
      float gloss=tex2Dgrad(_Gloss,i.hair+float2(across,along)*_Hair.yz,ddx(i.hair),ddy(i.hair)).r;
      float highlight=(.20*band+gloss*1.25)*lobe*shadow*_Amount;
      {lit=lerp(lit,1,.38);shadow=lerp(1,shadow,.6);}
      shine=(sqrt(max(0,base))*.74+float3(.20,.18,.17))*highlight+rim*float3(.20,.19,.21);
      shade*=.88;value*=1-.22*edge;
    }else if(eye){
      lit=1;shadow=1;value=1;
      if(_Lash>.5&&_OpUseLookup<.5)base*=float3(.54,.4,.4);
      if(_Iris>.5&&_IrisProfile.x<.5){
        float2 glint=uv+mul((float3x3)UNITY_MATRIX_V,.009*V+.023*(n-H)).xy;
        shine=linearRGB(_GlintColorA)*tex2D(_GlintA,glint+float2(0,_GlintY.x)).a
             +linearRGB(_GlintColorB)*tex2D(_GlintB,glint+float2(0,_GlintY.y)).a;
        if(_OpUseLookup<.5)base=max(0,base*1.10-.012);
      }
    }else{
      shine=pow(reflection,36)*.052*shadow+rim*float3(.10,.11,.13);
      value*=1-.18*edge;
      if(cloth){
        trim=smoothstep(.08,.75,detail.r)*_Cloth.x;
        seam=max(detail.b*_Cloth.y,lerp(strokes.g,strokes.r,_Cloth.x))*_Cloth.z;
        float trimLight=lit;
        if(_Maps.y>.5)trimLight=tex2D(_TrimRamp,float2(clamp(.5+.5*(light-_Band.w)*_Band.y,.01,.99),.5)).r;
        value=1;
        shine=(.021*pow(reflection,68)+(_AlphaRimV<0?.036*rim:0))*base*lit;
        shine+=_ClothSpec.rgb*_ClothSpec.w*pow(reflection,64)*lit;
        shine+=trim*(.07+.38*trimLight)*lerp(sqrt(max(0,base)),base*2,.65)*smoothstep(.18,.99,reflection);
        shine*=shadow;lit=lerp(lit,trimLight,trim);
      }else if(hosiery){
        value=1;
        base*=1-.47*detail.g;
        shine=0;
      }else{base*=1-.47*detail.g;shine*=.28;}
    }
    if(_Flags.y>.5){
      float cool=smoothstep(.02,.26,shade.b-shade.r),balance=.96;
      if(cloth)balance=lerp(.36,.90,smoothstep(.15,.74,min(min(base.r,base.g),base.b)));
      shade=lerp(shade,dot(shade,float3(.2126,.7152,.0722)),cool*balance*(1-fabric));
    }
    if(!eye)shade*=lerp(1,_OpAmbient,skin?max(0,depth-.26)+.20*plusBand*min(.26,depth):depth);
    if(cloth&&_Flags.y>.5){
      float3 original=linearRGB(_ShadowColor);
      // A pale dye already carries a coloured shadow. Preserve its hue
      // through the lookup without darkening the diffuse colour twice.
      float3 pale=lerp(1,original,.83)*lerp(1,_OpAmbient,max(0,depth-.26));
      shade=lerp(shade,pale,fabric*lightDye);
      float3 dominant=smoothstep(.55,.98,hue*original);
      // Preserve the secondary dye channels of bright fabrics. On pastels
      // the dominant-channel cutoff alone can reduce a shadow to pure blue.
      float pastel=smoothstep(.20,.70,max(base.r,max(base.g,base.b)))*stock;
      dominant=max(dominant,pastel*pow(saturate(hue),.38));
      shade=lerp(shade,original*dominant*lerp(1,_OpAmbient,depth*depth*depth),match*(1-trim));
    }
    shade=lerp(1,shade,density);
    if(hair&&_Hair.w>.5){
      shade=lerp(lerp(1,linearRGB(_ShadowColor),density),shade,smoothstep(.26,.85,depth));
      value=lerp(value,1,.8);
      shine*=.35;
    }
    if(cloth&&_PaintedCloth>.5)shade=lerp(1,shade,.06+.94*smoothstep(.26,.85,depth));
    if(cloth&&_OpUseLookup>.5){
      float muted=1-smoothstep(.08,.32,max(max(base.r,base.g),base.b)-min(min(base.r,base.g),base.b));
      shade=lerp(shade,1,muted*.79*(1-smoothstep(.26,.85,depth))*(1-fabric)*(1-.33*tintBand));
    }
    float exposure=lit*shadow;
    float3 result=base*lerp(shade,1,exposure)*value+shine*_OpShade.x;
    // KK main_alpha carries a coloured grazing band, separate from the ink
    // pass. Measure inward distance in projected normal space. Keep the
    // author's cool/warm shadow hue even when pale cloth was neutralised.
    if(cloth&&_AlphaRimV>=0&&_Band.z>0){
      float inset=1-sqrt(saturate(1-facing*facing));
      float reach=_Band.z/(_Band.z+2*_AlphaRimV*(1+_Band.z));
      float spread=max(.001,.5*fwidth(inset)+feather);
      float band=1-smoothstep(.78*reach-spread,reach+spread,inset);
      float3 source=linearRGB(_ShadowColor);
      float luma=dot(source,float3(.2126,.7152,.0722));
      float3 tint=source/lerp(1,luma,.60);
      // The compatibility lookup already deepens pastels. Let the material
      // underneath show through sheer weave without changing pixel coverage.
      float strength=.70*saturate(_OpClothLight.y/.26)*saturate(_Band.z*5);
      if(_Flags.w>.5)strength*=lerp(.15,1,smoothstep(.65,1,alpha));
      result*=lerp(1,tint,band*strength);
    }
    if(_ModRim.w>.5){
      if(_UTS.z>0){
        float2 f=max(_UTS.zw,feather*.5);
        float2 bands=smoothstep(_UTS.xy-f,_UTS.xy,.5+.5*light)*shadow;
        if(_SystemShadow.z>.5){
          float strength=clamp(.5+.5*systemShadow+_SystemShadow.y,.0001,1);
          float illumination=(.5+.5*light)*lerp(1,strength,_SystemShadow.x);
          bands=saturate((illumination-_UTS.xy)/f+1);
          bands.x*=2-bands.x;
        }
        float3 low=lerp(_Shade2,linearRGB(_ShadowColor),bands.y);
        low=lerp(1,low,density)*lerp(1,_OpAmbient,max(0,depth-.26));
        exposure=bands.x;
        result=base*lerp(low,1,exposure)*value+shine*_OpShade.x;
      }
      if(_Features.z>.5&&_Features.z<1.5){
        float3 dye=_DyeTex.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_DyeTex)).rgb;
        result*=lerp(lerp(1,_Dye2,dye.g),_Dye3,dye.b);
      }
      if(!cloth&&_Face<.5)result*=1-.32*detail.g*_ModRim.z;
      result*=lerp(1,_Mod.w,1-exposure);
      float3 highlight=lerp(_ModSpec,base,_Mod.y);
      if(skin&&_UTS.z>0){
        highlight*=linearRGB(_HighMap.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_HighMap)).rgb);
        highlight*=_HighMask.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_HighMask)).r;
      }
      // Use a single dye-tinted, broad highlight on sheer fabric.
      float exponent=exp2(3+_Mod.x*7);
      if(hosiery){highlight*=.44*base;exponent=sqrt(exponent);}
      result+=highlight*_Mod.z*pow(reflection,exponent)*max(0,light)*shadow*_OpShade.x;
      float3 view=mul((float3x3)UNITY_MATRIX_V,V);
      float3 normal=mul((float3x3)UNITY_MATRIX_V,n);
      if(_Features.x>.5){
        float3 r=reflect(-view,normal);
        float3 env=lerp(float3(.18,.15,.16),float3(.65,.78,.97),r.y*.5+.5);
        env+=float3(.94,.96,1)*pow(saturate(dot(r,normalize(float3(-.4,.8,.4)))),8+_Mod.x*60)*_Mod.x;
        result=lerp(result,base*env,_Mod.y*.62)+env*(.02+.12*pow(1-facing,5))*_Mod.x*_OpShade.x;
        result*=1-_Reflect.w*(1-lit)*.45;
      }
      if(_Features.y>.5){
        float3 right=normalize(float3(view.z,0,-view.x));
        float2 rc=float2(dot(right,normal),dot(cross(view,right),normal));
        rc=(rc*cos(_Reflect.x)+float2(-rc.y,rc.x)*sin(_Reflect.x))*.495+.5;
        float3 cap=linearRGB(_MatCap.Sample(sampler_DyeTex,rc).rgb);
        float maskWeight=_MatCapMask.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_MatCapMask)).r;
        if(_UtsCapture.w>=0){
          cap*=_UtsCapture.rgb;
          float3 blended=lerp(result*cap,result+cap,_UtsCapture.w);
          result=lerp(result,blended,saturate(maskWeight*_Reflect.y));
        }else result+=lerp(result,1,_Reflect.z)*cap*_Reflect.y*maskWeight;
      }
      result+=_RimColour*pow(1-facing,_ModRim.x)*_ModRim.y;
      if(_Panner.w>.5){
        float2 panned=(i.uv+_Panner.xy*_OpSeconds)*_EmitTex_ST.xy+_EmitTex_ST.zw;
        float mask=_EmitTex.Sample(sampler_DyeTex,panned).r;
        float weight=max(min(mask,detail.r),.5*(1-detail.r));
        float3 tint=linearRGB(_Color);
        float3 dye=lerp(2*tint*weight,1-2*(1-tint)*(1-weight),step(.5,tint));
        float3 pigment=base*saturate(dye)/max(tint,.0001);
        result+=pigment-base+pigment*(3*_Panner.z*_Panner.z*detail.r*(1-detail.g));
      }else result+=_EmissionTint*(_Features.w>.5?linearRGB(_EmitTex.Sample(sampler_DyeTex,TRANSFORM_TEX(i.uv,_EmitTex)).rgb):base);
    }
    if(_Flags.z>.5)result=base;
    else if(!eye)result*=lerp(1,exp2(_OpShade.z*float3(.50,.04,-.57)),(1-exposure)*density);
    if(_OpUseLookup>.5){
      if(hair&&_PlusAlbedo>.5){
        // Restore pigment contrast lost under the lookup while preserving
        // neutral strands, highlights and the original channel ordering.
        float lo=min(result.r,min(result.g,result.b));
        float hi=max(result.r,max(result.g,result.b));
        float range=hi-lo;
        float3 pigment=sqrt(saturate((result-lo)/max(.04,range)));
        float strength=smoothstep(.03,.23,range/max(.12,hi))*(1-smoothstep(.42,.92,hi));
        result+=.35*_OpClothLight.x*pigment*result*strength;
      }
      if(cloth)result*=1-clamp((detail.g*lerp(.07,1.02,trim)+seam*.58)*_Cloth.w,0,.86);
    }else{
      float3 rgb=displayRGB(result);
      if(body)rgb*=float3(1,.993,.998);
      else if(skin&&native)rgb*=float3(1.012,.981,.988);
      else if(skin)rgb=rgb*float3(1.03,1,1.025)+float3(.012,0,.01);
      else if(_Iris>.5)rgb=rgb*float3(1.04,.96,1.06)+float3(.025,0,.018);
      else if(hair&&native){
        rgb=lerp(rgb,smoothstep(.215,.985,rgb),.82);
        float pigment=smoothstep(.04,.30,max(max(rgb.r,rgb.g),rgb.b)-min(min(rgb.r,rgb.g),rgb.b));
        rgb*=lerp(float3(.94,.95,1),float3(.89,.83,.75),pigment);
        rgb=lerp(dot(rgb,float3(.22,.7,.08)),rgb,1+.18*pigment);
      }else if(hair){
        // A painted linear albedo already contains the artist's hair ramp.
          if(_LinearMain<.5)rgb=lerp(rgb,smoothstep(.13,1,rgb),.71)*float3(.96,.865,.85);
      }
      else if(cloth){
        float3 dyed=displayRGB(base);
        float peak=max(max(dyed.r,dyed.g),dyed.b);
        float muted=1-smoothstep(.10,.36,peak-min(min(dyed.r,dyed.g),dyed.b));
        float3 graded=clothDisplay(rgb,match*(1-exposure)*density);
        float3 indirect=clothDisplay(dyed,0)*lerp(1,sqrt(max(shade,0)),.45);
        float retain=muted*(1-smoothstep(.25,.59,max(max(rgb.r,rgb.g),rgb.b)));
        if(_Sheer<.5)graded=lerp(graded,max(graded,max(rgb*.80,indirect*.88)),retain);
        rgb=lerp(graded,rgb,trim);
        rgb*=1-.52*trim*(1-smoothstep(.15,.82,facing));
        rgb*=1-clamp((detail.g*lerp(.25,1.02,trim)+seam*.58)*_Cloth.w,0,.86);
      }else if(!eye)rgb=lerp(rgb,smoothstep(.19,.945,rgb),hosiery?.60:.76);
      result=linearRGB(max(rgb,0));
    }
    result*=lerp(_OpFill,_OpKey,saturate(exposure*.72+rim*.2));
    // Keep headroom for the underlying surface before the KK lookup and
    // bloom. A white translucent texel plus specular can otherwise clip
    // all three channels even though the blend uses the correct alpha.
    if(_Sheer>.5&&_OpClothLight.x>0&&_Flags.w>.5){
      float coverage=4*alpha*saturate(1-alpha);
      float white=smoothstep(.55,.95,min(base.r,min(base.g,base.b)));
      float3 diffuse=min(result,1);
      result=lerp(result,diffuse*.78,white*coverage*_OpClothLight.x);
    }
    return float4(encodeFrame(result),alpha);
   }
   ENDCG
  }
  Pass {
   Name "ONION_INK"
   Tags {"LightMode"="Always"}
   Cull Off ZWrite On
   Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
   Stencil { Ref [_Ref] Comp [_Comp] Pass Keep ReadMask [_ReadMask] WriteMask 0 }
   CGPROGRAM
   #pragma vertex vertInk
   #pragma fragment fragInk
   #pragma target 3.0
   float3 _Ink;
   float _InkWidth,_DyeInk,_MaskInk;
   float2 _OpInkPixel;
   float _OpInkDensity;
   struct Stroke {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;float facing:TEXCOORD1;};
   Stroke vertInk(appdata_base v){
    Stroke o;
    v.vertex.xyz+=v.normal*_OpShellOffset;
    o.uv=v.texcoord.xy;
    o.pos=UnityObjectToClipPos(v.vertex);
    if(_InkWidth<=0||_OpInkPixel.x<=0||_OpInkDensity<=0){o.pos=float4(0,0,-1,0);o.facing=1;return o;}
    float3 n=UnityObjectToWorldNormal(v.normal);
    o.facing=dot(n,WorldSpaceViewDir(v.vertex));
    float2 dir=mul((float3x3)UNITY_MATRIX_V,n).xy;
    o.pos.xy+=dir*_OpInkPixel*float2(1,_ProjectionParams.x)*o.pos.w*_InkWidth;
    #ifdef UNITY_REVERSED_Z
     o.pos.z-=.00012*o.pos.w;
    #else
     o.pos.z+=.00012*o.pos.w;
    #endif
    return o;
   }
   float4 fragInk(Stroke i):SV_Target{
    clip(-i.facing);coverage(i.uv);
    float3 ink=_Ink;
    if(_DyeInk>.5 || _MaskInk>.5){
      float4 dye=tex2D(_MainTex,TRANSFORM_TEX(i.uv,_MainTex));
      clip(dye.a-_Cut);
      if(_DyeInk>.5)ink*=linearRGB(dye.rgb);
    }
    return float4(encodeFrame(ink*_OpFill),_OpInkDensity);
   }
   ENDCG
  }
  // Explicit command buffer only. The native cloth may already own depth.
  // A solid body under it still blocks the background. Match ONION_BASE's
  // skin masks and cutout, with the camera's own MSAA sample positions.
  Pass {
   Name "ONION_BODY_COVERAGE"
   Tags {"LightMode"="OnionBodyCoverage"}
   Cull [_Cull] ZTest Always ZWrite Off ColorMask A Blend Off
   CGPROGRAM
   #pragma vertex bodyVertex
   #pragma fragment bodyAlpha
   struct BodySample {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};
   BodySample bodyVertex(appdata_base v){
    BodySample o;
    v.vertex.xyz+=v.normal*_OpShellOffset;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy;
    return o;
   }
   float4 bodyAlpha(BodySample i):SV_Target{
    coverage(i.uv);
    clip(tex2D(_MainTex,TRANSFORM_TEX(i.uv,_MainTex)).a*_alpha-max(.001,_Cut));
    return float4(0,0,0,1);
   }
   ENDCG
  }
  Pass {
   Tags {"LightMode"="ShadowCaster"}
   Cull [_Cull] ZWrite On
   CGPROGRAM
   #pragma vertex vertShadow
   #pragma fragment fragShadow
   #pragma multi_compile_shadowcaster
   struct ShadowOut {V2F_SHADOW_CASTER;float2 uv:TEXCOORD1;};
   ShadowOut vertShadow(appdata_base v){
    ShadowOut o;
    v.vertex.xyz+=v.normal*_OpShellOffset;
    o.uv=v.texcoord.xy;
    TRANSFER_SHADOW_CASTER_NORMALOFFSET(o)
    return o;
   }
   float4 fragShadow(ShadowOut i):SV_Target{
    coverage(i.uv);
    clip(tex2D(_MainTex,TRANSFORM_TEX(i.uv,_MainTex)).a*_alpha-max(.001,_Cut));
    SHADOW_CASTER_FRAGMENT(i)
   }
   ENDCG
  }
 }
}
