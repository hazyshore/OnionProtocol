Shader "Hidden/Onion/SkinFinish" {
 Properties { _FinishBias ("Depth bias",Float)=0 }
 SubShader {
  Pass {
   // Only shade a skin fragment if the original shader actually wrote it.
   // Leave alpha, stencil and depth intact for the native portrait and hair.
   // Screen the additional lobe against the current native/Mod highlight
   // instead of adding a second white peak to already glossy skin.
   // Actor reverses winding for native slots, while compatibility bodies
   // are double-sided. The scene depth test already selects the visible side.
   Cull Off ZWrite Off ZTest Equal ColorMask RGB Blend OneMinusDstColor OneMinusSrcAlpha
   Offset [_FinishBias],[_FinishBias]
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   #pragma target 3.5
   #include "UnityCG.cginc"
   float4 _FinishSurface; // detail, smoothness, reflection, scatter
   float4 _FinishEdge;    // rim, matcap, face, imported maps
   float3 _OpLight, _OpKey, _OpFill;
   float4 _OpShade;
   float _FinishScale;
   sampler2D _FinishPores, _FinishNormal, _FinishCap, _FinishDirection;
   struct SkinPixel {
    float4 pos:SV_POSITION;
    float3 world:TEXCOORD0;
    float3 normal:TEXCOORD1;
    float2 uv:TEXCOORD2;
   };
   SkinPixel vert(appdata_base v){
    SkinPixel o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.world=mul(unity_ObjectToWorld,v.vertex).xyz;
    o.normal=UnityObjectToWorldNormal(v.normal);
    o.uv=v.texcoord.xy;
    return o;
   }
   float3 safeUnit(float3 v){return v*rsqrt(max(dot(v,v),1e-9));}
   float4 frag(SkinPixel i):SV_Target{
    float3 n=safeUnit(i.normal);
    float3 v=safeUnit(_WorldSpaceCameraPos-i.world);
    if(dot(n,v)<0)n=-n;
    float3 l=safeUnit(_OpLight);
    float3 h=safeUnit(v+l);
    float face=_FinishEdge.z;
    // Keep grain attached to the skinned UVs. Use the imported map's
    // original repeat count independently of the built-in grain density.
    float2 uv=i.uv*lerp(float2(16,12.8),float2(6,6),face)/_FinishScale;
    float4 pore=tex2D(_FinishPores,uv);
    float4 fine=tex2D(_FinishPores,float2(-uv.y,uv.x)*1.73+.317);
    float footprint=max(length(ddx(uv)),length(ddy(uv)))*256;
    float detail=_FinishSurface.x*(1-smoothstep(2.5,9,footprint));
    // Derivatives work on skinned meshes even if the mod omitted tangents.
    float3 dx=ddx(i.world),dy=ddy(i.world);
    float2 ux=ddx(i.uv),uy=ddy(i.uv);
    float3 a=cross(dy,n),b=cross(n,dx);
    float3 t=safeUnit(a*ux.x+b*uy.x),bt=safeUnit(a*ux.y+b*uy.y);
    float2 baseSlope=pore.rg*2-1;
    float2 fineSlope=float2(fine.g-.5,.5-fine.r)*2;
    float2 bump=baseSlope+fineSlope*.425;
    float2 custom=tex2D(_FinishNormal,i.uv*float2(3,2.4)/_FinishScale).rg*2-1;
    bump=lerp(bump,bump*.48+custom*1.3,_FinishEdge.w);
    float2 grain=tex2D(_FinishDirection,i.uv).rg*2-1;
    float3 axis=safeUnit(t+grain.y*bt);
    // Only perturb reflections. Keep warm scattering, rim and the main
    // light on the smooth surface so colour never follows the grain.
    bump*=rsqrt(1+dot(bump,bump)*2);
    float polish=_FinishSurface.y,reflection=_FinishSurface.z;
    // A smooth, reflective finish resolves the small highlights of the
    // surface film. Leave the matte and soft presets on the broad lobe.
    float wet=smoothstep(.54,.84,polish)*smoothstep(.18,.54,reflection);
    // A cotangent is a product of two screen derivatives. At close range
    // its squared length can drop below 1e-14, far below safeUnit's floor.
    // Restore the unit directions for the film even on high-DPI displays.
    float3 filmT=safeUnit(t),filmB=safeUnit(bt);
    float3 local=safeUnit(n+(bump.x*t-bump.y*bt)*detail*.18);
    float nl=dot(n,l),nv=saturate(dot(n,v));
    float nh=saturate(dot(local,h));
    float lit=smoothstep(-.14,.78,nl);
    float3 light=max(0,_OpKey)*lit+max(0,_OpFill)*.24;
    float power=exp2(3.6+polish*5.0);
    float aniso=dot(axis,h);
    float stretch=aniso*aniso*_FinishEdge.w*.17;
    float spec=pow(saturate(nh-stretch),power);
    float edge=pow(1-nv,3.0)*smoothstep(.02,.33,nv);
    // The narrow lobe moves with the key light. Resolve it with the UV
    // normal, then broaden it as the pixel footprint covers more texels.
    float blur=smoothstep(1.5,6,footprint);
    // Favour the finer octave up close. As it filters out, retain the
    // broader relief instead of amplifying subpixel noise.
    float2 filmSlope=lerp(baseSlope*.48+fineSlope,baseSlope,blur);
    filmSlope=lerp(filmSlope,filmSlope*.48+custom*1.3,_FinishEdge.w);
    filmSlope*=rsqrt(1+dot(filmSlope,filmSlope)*2);
    float3 film=safeUnit(n+(filmSlope.x*filmT-filmSlope.y*filmB)*detail*.24);
    float sharpness=exp2(6.5+polish*3.8);
    float core=pow(saturate(dot(film,h)-stretch),sharpness*lerp(1,.58,blur));
    core*=lerp(1,.78,blur);
    float3 viewN=mul((float3x3)UNITY_MATRIX_V,lerp(local,film,wet));
    float2 capUV=viewN.xy*.495+.5;
    // Filter the panels at the smooth footprint. Derivatives of the noisy
    // UV itself would blur out their reflections exactly at a bright spot.
    float2 smoothUV=mul((float3x3)UNITY_MATRIX_V,lerp(local,n,wet)).xy*.495+.5;
    float3 cap=tex2Dgrad(_FinishCap,capUV,ddx(smoothUV),ddy(smoothUV)).rgb;
    float gloss=clamp(_OpShade.x,0,2);
    // Keep a soft halo around the tighter reflections of the studio panels.
    float3 panel=cap*cap;
    panel*=panel;
    float3 shine=gloss*(reflection*(spec*lerp(.13+.3*polish,.22,wet)+core*wet*.96)
                      +_FinishEdge.y*lerp(cap*.39,cap*.25+panel*1.12,wet));
    // Approximate a warm, broad subsurface lobe near the terminator.
    float wrap=saturate(1-abs(nl-.08)*1.5);
    float scatter=_FinishSurface.w*(.055*wrap*wrap+.035*edge);
    float3 soft=scatter*float3(1,.39,.23)*(_OpKey+.35*_OpFill);
    float3 rim=edge*_FinishEdge.x*(.26+.48*lit)*(_OpKey+_OpFill*.4);
    rim+=wet*gloss*_FinishEdge.x*pow(1-nv,9)*smoothstep(.01,.16,nv)*(_OpKey+_OpFill*.4)*2.6;
    // Bounded, signed relief keeps some detail outside the highlight.
    // Never stamp a cavity mask into the underlying skin colour.
    float relief=(pore.b-.5)*.72+(fine.b-.5)*.28;
    float limit=.075*detail;
    float delta=clamp((dot(local,l)-nl)*.32+relief*detail*.24,-limit,limit)*(1-wet);
    float3 rgb=shine*light+soft+rim+max(0,delta)*light;
    return float4(min(rgb,lerp(.72,1,wet)),saturate(scatter*.7+max(0,-delta)));
   }
   ENDCG
  }
 }
 Fallback Off
}
