// Blend the silhouette in display space after grading and bloom.
// R covers the full object and G only the part visible to the camera.
sampler2D _Selection;
float4 _SelectionStep;
float4 selectionOutline(float4 base,float2 uv){
    UNITY_BRANCH if(_SelectionStep.x<=0)return base;
    float4 sampleMask=tex2D(_Selection,uv);
    if(_SelectionStep.z>0 && sampleMask.b>0){
      // B is the full UV spot, A is its visible portion. A muted spot on
      // the far side guides the user when rotating a garment around.
      float spot=sampleMask.b;
      float3 ink=lerp(float3(.28,.025,.11),float3(1,.16,.38),smoothstep(.08,.22,spot));
      ink=lerp(ink,1,smoothstep(.64,.8,spot));
      float weight=smoothstep(0,.1,spot)*lerp(.38,1,smoothstep(0,.12,sampleMask.a));
      return lerp(base,float4(ink,1),weight);
    }
    float center=sampleMask.r;
    float2 around=0;
    [unroll] for(int k=0;k<12;k++){
      float2 d=float2(cos(k*.523598776),sin(k*.523598776))*_SelectionStep.xy;
      around=max(around,tex2D(_Selection,uv+d).rg);
    }
    // Both edges exclude the full interior, so an occluder never
    // introduces a seam across the selected object.
    float2 edges=saturate(around-center);
    float edge=lerp(edges.g,edges.r,.28);
    float a=edge+base.a*(1-edge);
    float3 rgb=float3(1,.435,.035)*edge+base.rgb*base.a*(1-edge);
    return edge>0?float4(rgb/max(a,.00001),a):base;
}
