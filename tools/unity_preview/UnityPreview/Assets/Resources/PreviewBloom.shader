Shader "Onion/PreviewBloom" {
 Properties {_MainTex("Source",2D)="black"{}}
 SubShader {
  Cull Off ZWrite Off ZTest Always
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _MainTex,_Glow;
  float4 _MainTex_TexelSize;
  float2 _Direction;
  float _Strength;
  float4 extract(v2f_img i):SV_Target{
    float3 c=tex2D(_MainTex,i.uv).rgb;
    float light=dot(c,float3(.299,.587,.114));
    float chroma=max(c.r,max(c.g,c.b))-min(c.r,min(c.g,c.b));
    float matte=smoothstep(.01,.05,distance(c,float3(230,242,251)/255));
    return float4(c*matte*smoothstep(.69,.99,light)*(.35+smoothstep(.02,.18,chroma)),1);
  }
  float4 blur(v2f_img i):SV_Target{
    float2 d=_Direction*_MainTex_TexelSize.xy;
    float3 c=tex2D(_MainTex,i.uv).rgb*.227027;
    c+=(tex2D(_MainTex,i.uv+d*1.384615).rgb+tex2D(_MainTex,i.uv-d*1.384615).rgb)*.316216;
    c+=(tex2D(_MainTex,i.uv+d*3.230769).rgb+tex2D(_MainTex,i.uv-d*3.230769).rgb)*.070270;
    return float4(c,1);
  }
  float4 screen(v2f_img i):SV_Target{
    float4 c=tex2D(_MainTex,i.uv);
    c.rgb+=(1-c.rgb)*tex2D(_Glow,i.uv).rgb*_Strength*.36;
    return c;
  }
  ENDCG
  Pass {
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment extract
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment blur
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment screen
   ENDCG
  }
 }
}
