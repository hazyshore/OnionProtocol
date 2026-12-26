Shader "Onion/RendererPick" {
 Properties {
  _MainTex ("Composited frame",2D)="black"{}
  _Selection ("Visible selection",2D)="black"{}
 }
 SubShader {
  Cull Off
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _PickMap;
  float4 _PickST, _PickId;
  struct Pixel {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};
  Pixel vert(appdata_base v){
    Pixel o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy*_PickST.xy+_PickST.zw;
    return o;
  }
  float4 frag(Pixel i):SV_Target{
    clip(tex2D(_PickMap,i.uv).a-_PickId.w);
    return float4(_PickId.xyz,1);
  }
  float4 silhouette(Pixel i):SV_Target{
    clip(tex2D(_PickMap,i.uv).a-_PickId.w);
    return 1;
  }
  ENDCG
  Pass {
   ZWrite On ZTest LEqual Blend Off
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   ENDCG
  }
  Pass {
   ZWrite Off ZTest LEqual Blend Off
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment silhouette
   ENDCG
  }
  Pass {
   ZWrite Off ZTest Always Blend Off
   CGPROGRAM
   #pragma target 3.0
   #pragma vertex vert_img
   #pragma fragment outline
   sampler2D _MainTex,_Selection;
   float4 _SelectionStep;
   float4 outline(v2f_img i):SV_Target{
     float4 base=tex2D(_MainTex,i.uv);
     float center=tex2D(_Selection,i.uv).r;
     float around=0;
     [unroll] for(int k=0;k<12;k++){
       float2 d=float2(cos(k*.523598776),sin(k*.523598776))*_SelectionStep.xy;
       around=max(around,tex2D(_Selection,i.uv+d).r);
     }
     // Outer edge only, in display space after grading and bloom.
     float edge=saturate(around-center);
     float a=edge+base.a*(1-edge);
     float3 rgb=float3(1,.435,.035)*edge+base.rgb*base.a*(1-edge);
     return edge>0?float4(rgb/max(a,.00001),a):base;
   }
   ENDCG
  }
 }
}
