Shader "Onion/RendererPick" {
 Properties {
  _MainTex ("Composited frame",2D)="black"{}
  _Selection ("Selection (R full, G visible)",2D)="black"{}
 }
 SubShader {
  Cull Off
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _PickMap;
  float4 _PickST, _PickId;
  float4 _UVPoint, _UVTransform, _UVSize;
  struct Pixel {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;float2 raw:TEXCOORD1;};
  Pixel vert(appdata_base v){
    Pixel o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy*_PickST.xy+_PickST.zw;
    o.raw=v.texcoord.xy;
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
  float4 pickUV(Pixel i):SV_Target{
    clip(tex2D(_PickMap,i.uv).a-_PickId.w);
    // ARGBFloat retains the full 24-bit ID plus unclamped UV0. The texture
    // inspector applies its own transform, not necessarily _MainTex_ST.
    return float4(dot(round(_PickId.xyz*255),float3(1,256,65536)),i.raw,1);
  }
  float4 marker(Pixel i):SV_Target{
    float2 uv=i.raw*_UVTransform.xy+_UVTransform.zw;
    float2 delta=uv-_UVPoint.xy;
    delta=lerp(delta-round(delta),saturate(uv)-_UVPoint.xy,_UVPoint.zw);
    // Bound the footprint at grazing angles and retain a small target
    // when the surface projects to only a few screen pixels.
    float2 pixels=fwidth(uv)*_UVSize.xy;
    float radius=clamp(max(pixels.x,pixels.y)*_UVSize.z,.008,.045);
    float d=length(delta*_UVSize.xy)/radius;
    clip(tex2D(_PickMap,i.uv).a-_PickId.w);
    clip(1-d);
    return float4(0,0,1-d,1-d);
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
   ZWrite Off ZTest LEqual Blend Off ColorMask RG
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment silhouette
   ENDCG
  }
  Pass {
   // Hidden triangles must not erase visible coverage from other triangles.
   ZWrite Off ZTest Greater Blend Off ColorMask R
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
   #include "SelectionOutline.cginc"
   sampler2D _MainTex;
   float4 outline(v2f_img i):SV_Target{
     return selectionOutline(tex2D(_MainTex,i.uv),i.uv);
   }
   ENDCG
  }
  Pass {
   ZWrite On ZTest LEqual Blend Off
   CGPROGRAM
   #pragma target 3.0
   #pragma vertex vert
   #pragma fragment pickUV
   ENDCG
  }
  Pass {
   ZWrite Off ZTest LEqual ColorMask BA Blend One One BlendOp Max
   CGPROGRAM
   #pragma target 3.0
   #pragma vertex vert
   #pragma fragment marker
   ENDCG
  }
  Pass {
   ZWrite Off ZTest Greater ColorMask B Blend One One BlendOp Max
   CGPROGRAM
   #pragma target 3.0
   #pragma vertex vert
   #pragma fragment marker
   ENDCG
  }
 }
}
