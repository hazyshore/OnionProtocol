// KK's compiled shaders unpack tangent X from alpha. KKS supports
// either RG or AG. Convert only RGB normals, never an authored AG mask.
Shader "Onion/AzNormal" {
 Properties { _MainTex ("Normal map",2D)="white"{} }
 SubShader { Pass {
   ZTest Always ZWrite Off Cull Off
   CGPROGRAM
   #pragma target 3.0
   #pragma vertex vert_img
   #pragma fragment frag
   #include "UnityCG.cginc"
   sampler2D _MainTex;
   float4 frag(v2f_img i):SV_Target {
     // Uniform probes rather than a per-pixel guess avoid seams and
     // preserve steep normals. LOD clamps to zero on single level PNGs.
     float4 mean=.25*(tex2Dlod(_MainTex,float4(.25,.25,0,8))+
                       tex2Dlod(_MainTex,float4(.25,.75,0,8))+
                       tex2Dlod(_MainTex,float4(.75,.25,0,8))+
                       tex2Dlod(_MainTex,float4(.75,.75,0,8)));
     float4 n=tex2D(_MainTex,i.uv);
     if(mean.a>.99 && mean.b>.8 && mean.r>.18 && mean.r<.82)
       return float4(1,n.g,n.b,n.r);
     return n;
   }
   ENDCG
 }}
}
