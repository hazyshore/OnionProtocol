Shader "Onion/ClothDye" {
 Properties { _MainTex("Base",2D)="white"{} }
 SubShader { Pass {
 ZTest Always ZWrite Off Cull Off
 CGPROGRAM
 #pragma vertex vert_img
 #pragma fragment frag
 #include "UnityCG.cginc"
 sampler2D _MainTex;
 float _Curve,_Blend,_Footwear,_LegacyAtlas;
 fixed4 frag(v2f_img i):SV_Target{
    float4 col=tex2D(_MainTex,i.uv);
    if(_LegacyAtlas>.5)return float4(GammaToLinearSpace(col.rgb),col.a);
    float3 c=col.rgb;
    float low=min(min(c.r,c.g),c.b),high=max(max(c.r,c.g),c.b);
    float3 dye=lerp(lerp(c,smoothstep(.267,.832,c),.88),lerp(c,smoothstep(.285,.987,c),.95),smoothstep(.2,.5,high-low));
    float saturation=smoothstep(.06,.23,high-low);
    float3 tuned=max(0,dye-(1-dye)*float3(.095,.069,.012)*_Curve);
    col.rgb=lerp(c,lerp(lerp(dye,tuned,saturation),c,.91*smoothstep(.59,.89,low)),_Blend);
    // Leave headroom for the additive leather reflection before the KK LUT.
    // Scale the three channels together to preserve the painted hue.
    col.rgb*=1-.34*_Footwear*smoothstep(.14,.78,high);
    return col;
 }
 ENDCG
 }}
}
