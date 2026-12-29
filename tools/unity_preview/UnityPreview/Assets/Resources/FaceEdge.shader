// Draw only on the visible skin submesh, before translucent hair. The existing
// contact depth tags opaque skin as -128-z and eye surfaces as -z.
Shader "Onion/FaceEdge" {
 SubShader { Pass {
   Cull Off ZWrite Off ZTest LEqual ColorMask RGB
   Offset -1,-1
   Blend SrcAlpha OneMinusSrcAlpha
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert
   #pragma fragment frag
   #include "UnityCG.cginc"
   sampler2D _ContactDepth;
   float4 _ContactDepth_TexelSize;
   float2 _OpInkPixel;
   float _OpInkDensity,_InkWidth,_OpLinear;
   float3 _Ink,_OpFill;
   float4 vert(appdata_base v):SV_POSITION {return UnityObjectToClipPos(v.vertex);}
   float sampleDepth(float2 uv){return tex2Dlod(_ContactDepth,float4(uv,0,0)).r;}
   float4 frag(float4 pos:SV_POSITION):SV_Target {
     float2 uv=pos.xy/_ScreenParams.xy;
     float center=sampleDepth(uv);
     if(center>=-128 || _OpInkDensity<=0 || _OpInkPixel.x<=0)discard;
     float z=-center-128;
     float2 radius=_OpInkPixel*.72*_InkWidth;
     float edge=0;
     [unroll] for(int k=0;k<8;k++){
       float2 dir=float2(cos(k*.78539816),sin(k*.78539816));
       float other=sampleDepth(uv+dir*max(radius,_ContactDepth_TexelSize.xy));
       // Some heads include the neck in the same skin submesh. Keep its
       // depth break under the jaw, but reject eyes and nearer occluders.
       float behind=other<-128?-other-128:other;
       edge+=smoothstep(.009,.024,behind-z);
     }
     float strength=saturate(edge*.42)*saturate(radius.x*_ContactDepth_TexelSize.z);
     float3 ink=_Ink*_OpFill;
     if(_OpLinear<.5)ink=LinearToGammaSpace(ink);
     return float4(ink,strength*_OpInkDensity);
   }
   ENDCG
 }}
}
