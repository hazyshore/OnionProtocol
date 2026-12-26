Shader "Onion/TopPalette" {
 Properties { _MainTex("Fabric",2D)="white"{} }
 SubShader { Pass {
 ZTest Always ZWrite Off Cull Off
 CGPROGRAM
 #pragma vertex vert_img
 #pragma fragment frag
 #include "UnityCG.cginc"
 sampler2D _MainTex,_Channels;
 float4 _Dye0,_Dye1,_Dye2;
 float4 frag(v2f_img i):SV_Target{
    float4 tex=tex2D(_MainTex,i.uv);
    float3 mask=tex2D(_Channels,i.uv).rgb;
    float3 color=lerp(1,_Dye0.rgb,mask.r);
    color=lerp(color,_Dye1.rgb,mask.g);
    color=lerp(color,_Dye2.rgb,mask.b);
    return float4(color*tex.rgb,tex.a);
 }
 ENDCG
 }}
}
