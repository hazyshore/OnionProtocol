Shader "Onion/GarmentMask" {
 Properties { _MainTex ("Visibility",2D)="white"{} }
 SubShader { Pass {
  Cull Off ZWrite Off ZTest Always
  Blend DstColor Zero
  CGPROGRAM
  #pragma vertex vert_img
  #pragma fragment frag
  #include "UnityCG.cginc"
  sampler2D _MainTex;
  float4 frag(v2f_img i):SV_Target { return tex2D(_MainTex,i.uv); }
  ENDCG
 }}
}
