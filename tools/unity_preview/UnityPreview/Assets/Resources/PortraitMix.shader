Shader "Onion/PortraitMix" {
 Properties { _MainTex("Base",2D)="white"{} }
 SubShader { Pass {
 ZWrite Off ZTest Always Cull Off
 CGPROGRAM
 #pragma vertex vert_img
 #pragma fragment frag
 #include "UnityCG.cginc"
 sampler2D _MainTex,_Under,_Over,_Symbol;
 float _DrawSymbol;
 float4 _SymbolUV;
  float _HasUnder,_HasOver,_Gain,_Iris,_Baked;
 float4 frag(v2f_img i):SV_Target {
    float4 c=tex2D(_MainTex,i.uv);
    if(_DrawSymbol>.5){
      float2 p=i.uv*_SymbolUV.xy+_SymbolUV.zw;
      float4 b=tex2D(_Symbol,saturate(p));
      if(all(p>=0)&&all(p<=1))c.rgb=lerp(c.rgb,b.rgb,b.a);
      return c;
    }
    if(_Baked>.5)c.rgb=lerp(c.rgb,sqrt(max(c.rgb,0)),smoothstep(.18,.62,max(c.r,max(c.g,c.b))));
    float4 a=tex2D(_Under,i.uv),b=tex2D(_Over,i.uv);
    if(_Iris>.5){
      if(_HasUnder>.5){
        c.rgb=lerp(a.rgb,c.rgb,c.a);
        c.a=max(c.a,a.a);
      }
    }else c.rgb=lerp(c.rgb,a.rgb,a.a*_HasUnder);
    c.rgb=lerp(c.rgb,b.rgb,b.a*_HasOver);
    c.a=max(c.a,b.a*_HasOver);
    return float4(c.rgb*_Gain,c.a);
 }
 ENDCG
 }}
}
