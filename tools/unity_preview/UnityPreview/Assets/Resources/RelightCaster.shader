Shader "Hidden/Onion/RelightCaster" {
 SubShader {
  Pass {
   ZWrite On ZTest LEqual Cull Off
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   #include "UnityCG.cginc"
   sampler2D _RLMain,_RLMask;
   float4 _RLTransform,_RLClip;
   struct Pixel { float4 pos:SV_POSITION; float2 uv:TEXCOORD0; float z:TEXCOORD1; };
   Pixel vert(appdata_base v){
    Pixel o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy;
    o.z=-UnityObjectToViewPos(v.vertex).z;
    return o;
   }
   float frag(Pixel i):SV_Target{
    float2 mask=lerp(1,tex2D(_RLMask,i.uv).rg,_RLClip.xy);
    clip(mask.x*mask.y-.5);
    clip(tex2D(_RLMain,i.uv*_RLTransform.xy+_RLTransform.zw).a-_RLClip.z);
    if(_RLClip.w>1.5)return -128-i.z;
    return _RLClip.w>.5?-i.z:i.z;
   }
   ENDCG
  }
 }
 Fallback Off
}
