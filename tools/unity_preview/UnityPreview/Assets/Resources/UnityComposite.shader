Shader "Onion/UnityComposite" {
 Properties { _MainTex ("Frame",2D)="black"{} _Selection ("Selection",2D)="black"{} }
 SubShader {
  Cull Off ZWrite Off ZTest Always
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _MainTex,_Lookup,_NearMap,_FarMap;
  float4 _Mode,_Bloom,_Tone,_Balance,_Stride;
  float _LinearTransfer;
  static const float3 luma=float3(.2126,.7152,.0722);
  float3 lookup(float3 c){
    float3 p=saturate(c)*31;
    float2 uv=(p.rg+.5)/float2(1024,32);
    float slice=floor(p.b);
    // Slice boundaries have discontinuous gradients. Disable anisotropic
    // sampling across the atlas even with forced filtering in QualitySettings.
    float3 a=tex2Dlod(_Lookup,float4(uv+float2(slice/32,0),0,0)).rgb;
    float3 b=tex2Dlod(_Lookup,float4(uv+float2(min(31,slice+1)/32,0),0,0)).rgb;
    return lerp(a,b,frac(p.b));
  }
  float3 encode(float3 c){
    c=max(c,0);
    return lerp(c*12.92,1.055*pow(c,1./2.4)-.055,step(.0031308,c));
  }
  // Decode only the LDR fallback. Do not quantize MSAA and hair coverage
  // before the light and lookup passes.
  float4 prepare(v2f_img i):SV_Target{
    float4 f=tex2D(_MainTex,i.uv);
    float3 c=_LinearTransfer>.5?f.rgb:lerp(f.rgb/12.92,pow((f.rgb+.055)/1.055,2.4),step(.04045,f.rgb));
    if(_Mode.y>.5){
      c=c*_Tone.x*_Balance.xyz/max(f.a,.0001);
      float3 g=lookup(encode(c));
      // Invert the same piecewise sRGB transfer used before sampling the LUT.
      float3 graded=lerp(g/12.92,pow((g+.055)/1.055,2.4),step(.04045,g));
      c=lerp(c,graded,_Mode.w)*f.a;
    }
    return float4(c,f.a);
  }
  float3 bright(float2 uv){
    float3 c=tex2D(_MainTex,uv).rgb;
    if(_Stride.z<.5)return c;
    c=min(c*_Tone.x*_Balance.xyz,5);
    float k=max(.015,_Bloom.y*.09);
    float3 x=clamp(c-_Bloom.y+k,0,2*k);
    return min(c,max(c-_Bloom.y,x*x/(4*k)));
  }
  float4 reduce(v2f_img i):SV_Target{
    float2 d=_Stride.xy;
    float3 c=bright(i.uv+d)+bright(i.uv-d);
    d.y=-d.y;
    return float4((c+bright(i.uv+d)+bright(i.uv-d))*.25,1);
  }
  float4 threshold(v2f_img i):SV_Target{
    return float4(max(tex2D(_MainTex,i.uv).rgb-_Bloom.y,0),1);
  }
  float3 pairAt(float2 uv,float s){
    return tex2D(_MainTex,uv+s*_Stride.xy).rgb+tex2D(_MainTex,uv-s*_Stride.xy).rgb;
  }
  float4 makerBlur(v2f_img i):SV_Target{
    float2 p=i.uv;
    return float4(.225*tex2D(_MainTex,p).rgb+.15*pairAt(p,1)+.11*pairAt(p,2)+.075*pairAt(p,3)+.0525*pairAt(p,4),1);
  }
  float4 blur(v2f_img i):SV_Target{
    return float4(.227027*tex2D(_MainTex,i.uv).rgb+.316216*pairAt(i.uv,1.384615)+.070270*pairAt(i.uv,3.230769),1);
  }
  float4 displayColor(v2f_img i){
    float4 f=tex2D(_MainTex,i.uv);
    // Canvas ImageData consumes straight alpha, including with effects off.
    if(_Mode.x<.5){
      float3 straight=f.rgb/max(.0001,f.a);
      return float4(f.a>0?(_LinearTransfer>.5?encode(straight):straight):0,f.a);
    }
    bool maker=_Mode.y>.5;
    float3 c=f.rgb/max(.0001,f.a);
    if(!maker)c*=_Balance.xyz*_Tone.x;
    float3 halo=0;
    if(_Bloom.x>0){
      float3 core=tex2D(_NearMap,i.uv).rgb,wide=tex2D(_FarMap,i.uv).rgb;
      halo=lerp(core,wide,.80)*_Bloom.x;
      if(maker)c+=halo;
      else c+=lerp(core,wide,.28)*_Bloom.x*saturate(1-c)*lerp(.12,.85,smoothstep(.04,.65,dot(c,luma)));
    }
    float3 excess=max(c-.98,0);
    if(!maker)c=min(c,.98)+.02*excess/(.02+excess);
    float3 col=saturate(encode(c));
    if(!maker&&_Mode.w>0){
      if(_Mode.z>.5)col=lerp(col,lookup(col),_Mode.w);
      else{
        float cool=smoothstep(.02,.24,col.b-col.r),dark=1-smoothstep(.04,.40,col.b);
        float span=max(max(col.r,col.g),col.b)-min(min(col.r,col.g),col.b);
        float pearl=smoothstep(.60,.89,col.g)*(1-smoothstep(.025,.115,span));
        col+=_Mode.w*(cool*lerp(float3(.009,-.008,.016),float3(-.025,-.05,.112),dark)+pearl*float3(.012,-.008,.022));
      }
    }
    col=saturate((lerp(dot(col,luma),col,_Tone.z)-.5)*_Tone.y+.5);
    float peak=max(max(halo.r,halo.g),halo.b);
    float haze=(1-f.a)*(.78-.35*_Bloom.w)*(1-exp(-peak*_Bloom.z*(maker?3:20)));
    float3 glow=lerp(halo/max(.0001,peak),1,_Bloom.w*.87);
    glow=saturate(lerp(dot(glow,luma),glow,_Tone.z));
    float2 pos=i.uv*2-1;
    float edge=_Tone.w*smoothstep(.26,1.92,dot(pos,pos));
    float a=lerp(f.a+haze,1,edge);
    return float4((col*f.a+glow*haze)*(1-edge)/max(.0001,a),a);
  }
  #include "SelectionOutline.cginc"
  float4 finish(v2f_img i):SV_Target{
    return selectionOutline(displayColor(i),i.uv);
  }
  ENDCG
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment prepare
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment reduce
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment threshold
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment makerBlur
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment blur
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.0
   #pragma vertex vert_img
   #pragma fragment finish
   ENDCG
  }
 }
}
