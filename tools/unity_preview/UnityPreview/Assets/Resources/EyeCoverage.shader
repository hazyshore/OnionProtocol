// Restore only coverage for accepted opaque pixels. Sclerae use LEqual;
// depth-writing cutouts must match the stored surface exactly.
Shader "Onion/EyeCoverage" {
 Properties {
  _ZTest("Depth test",Float)=4
  _MainTex("Coverage",2D)="white"{}
  _Cutoff("Coverage threshold",Float)=.5
 }
 SubShader { Pass {
   ZWrite Off ZTest [_ZTest] Cull Off ColorMask A Blend Off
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
   float _Cutoff;
   float4 frag(Pixel i):SV_Target{
     clip(tex2D(_MainTex,i.uv).a-max(_Cutoff,.001));
     return float4(0,0,0,1);
   }
   ENDCG
 }
 Pass {
   // The native AZ sclera does not set the preview iris aperture bit.
   Cull Off ZWrite Off ZTest LEqual ColorMask 0
   Stencil { Ref 128 WriteMask 128 Comp Always Pass Replace }
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment mask
   #include "UnityCG.cginc"
   sampler2D _MainTex;
   float4 _MainTex_ST;
   float _Cutoff;
   float4 mask(v2f_img i):SV_Target {
     clip(tex2D(_MainTex,TRANSFORM_TEX(i.uv,_MainTex)).a-max(.001,_Cutoff));
     return 0;
   }
   ENDCG
 }}
}
