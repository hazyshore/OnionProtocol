// Legacy source-alpha blending also multiplies the source alpha channel.
// Return only the missing coverage of the visible depth-writing surface.
Shader "Onion/NativeCoverage" {
 Properties {
  _MainTex ("Albedo", 2D) = "white"{}
 }
 SubShader { Pass {
  Cull Off ZTest Equal ZWrite Off ColorMask A Blend One One
  CGPROGRAM
  #pragma vertex vert
  #pragma fragment frag
  #include "UnityCG.cginc"
  sampler2D _MainTex;
  float4 _MainTex_ST;
  struct Pixel {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};
  Pixel vert(appdata_base v){
    Pixel o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=TRANSFORM_TEX(v.texcoord,_MainTex);
    return o;
  }
  float4 frag(Pixel i):SV_Target{
    float a=saturate(tex2D(_MainTex,i.uv).a);
    // Original alpha is a*a + dst*(1-a). Add a - a*a exactly once.
    return float4(0,0,0,a*(1-a));
  }
  ENDCG
 }
 // KKLT Hair writes the cutout ramp into alpha even for opaque RGB.
 // Only samples that actually wrote depth should cover the background.
 Pass {
  Cull Off ZTest Equal ZWrite Off ColorMask A Blend Off
  CGPROGRAM
  #pragma vertex vert
  #pragma fragment frag
  #include "UnityCG.cginc"
  float4 vert(appdata_base v):SV_POSITION { return UnityObjectToClipPos(v.vertex); }
  float4 frag():SV_Target { return float4(0,0,0,1); }
  ENDCG
 }
 }
}
