// Explicit eye-space depth. A batch player has no persistent on-screen
// depth buffer once Camera.Render returns to the host readback code.
Shader "Onion/SurfaceDepth" {
 Properties {
  _MainTex ("Albedo",2D)="white"{}
  _OpCoverage ("Garment coverage",Float)=1
  _OpEyeSurface ("Eye surface",Float)=0
  _OpSolidFace ("Solid portrait skin",Float)=0
  _Mask ("Coverage",2D)="white"{}
  _Cut ("Alpha threshold", Float)=0.01
  _Cull ("Cull",Float)=0
  _alpha ("Opacity",Float)=1
  _Channels ("Channels",Vector)=(0,0,0,0)
 }
 SubShader {
  Tags {"RenderType"="Opaque"}
  Pass {
   ZWrite On Cull [_Cull]
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   #include "UnityCG.cginc"
   sampler2D _MainTex,_Mask;
   float4 _MainTex_ST,_Channels;
   float _OpCoverage,_OpEyeSurface,_OpSolidFace;
   float _Cut,_alpha;
   struct Varyings {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;float depth:TEXCOORD1;};
   Varyings vert(appdata_base v){
    Varyings o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy;
    o.depth=-UnityObjectToViewPos(v.vertex).z;
    return o;
   }
   float frag(Varyings i):SV_Target{
    float2 mask=lerp(1,tex2D(_Mask,i.uv).rg,_Channels.xy*_OpCoverage);
    clip(mask.x*mask.y-.5);
    clip(tex2D(_MainTex,TRANSFORM_TEX(i.uv,_MainTex)).a*_alpha-max(.3,_Cut));
    // Depth testing still uses projected Z. Tag the separate point-sampled
    // RFloat readback so the compositor can recognize painted eye surfaces.
    // Eye distances are at most 100 (cinematic far plane). Reserve a
    // disjoint negative interval for verified opaque native face skin.
    if(_OpSolidFace>.5)return -128-i.depth;
    return _OpEyeSurface>.5?-i.depth:i.depth;
   }
   ENDCG
  }
 }
}
