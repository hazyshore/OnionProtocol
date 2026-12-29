// Composite transparent materials and MSAA coverage in linear space.
// Legacy clients expect an sRGB surface. Modern compositing stays linear.
Shader "Onion/DisplaySurface" {
 Properties {
  _MainTex ("Frame",2D)="black"{}
  _OpaqueCoverage ("Opaque coverage",2D)="black"{}
 }
 SubShader {
  Pass {
   Cull Off ZWrite Off ZTest Always
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment frag
   #pragma target 4.0
   #pragma multi_compile_local __ OP_ADVANCED_LIGHT
   #include "UnityCG.cginc"
   sampler2D _MainTex;
   sampler2D _EyeDepth;
   sampler2D _OpaqueCoverage;
   float4 _MainTex_TexelSize,_EyeDepth_TexelSize;
   float _Supersample;
   float4 _Clip,_Step,_Footprint,_Ground,_Lens;
   float4x4 _ToWorld;
   float _OpLinear,_MakerComposite,_LinearTransfer;
   float3 _OpFill;
   float eyeDepth(float2 uv){
    return tex2Dlod(_EyeDepth,float4(uv,0,0)).r;
   }
   float distanceOf(float tagged){
    return tagged<-128?-tagged-128:abs(tagged);
   }
   #if defined(OP_ADVANCED_LIGHT)
   sampler2D _RelightFactors;
   float4 _RelightAO;
   // Filter the lighting, not the scene colour. Reject neighbouring skin,
   // garment and silhouette depths so pigment and lashes remain sharp.
   float3 relight(float3 rgb,float alpha,float2 uv,float4 center){
    float3 sum=center.rgb*2;
    float weight=2;
    [unroll] for(int k=0;k<8;k++){
      float2 delta=float2(cos(k*.78539816),sin(k*.78539816))*(k%2==0?1:1.414214);
      float4 tap=tex2Dlod(_RelightFactors,float4(uv+delta*abs(_EyeDepth_TexelSize.xy),0,0));
      float w=(1-smoothstep(.003,.024,abs(tap.a-center.a)))*(k%2==0?1:.65);
      sum+=w*tap.rgb;
      weight+=w;
    }
    float3 f=sum/weight;
    float coverage=smoothstep(.28,.97,alpha);
    float shade=1-(1-.85*f.x)*(1-.64*f.y);
    float3 dark=rgb*(1-coverage*shade*(center.a<0?.62:1)*float3(.89,.97,1));
    float3 bounce=lerp(float3(1,1,1),saturate(rgb),.28)*(.45+.55*_OpFill);
    return dark+max(0,1-dark)*bounce*(coverage*lerp(f.z,center.z,.32)*.54);
   }
   #endif
   bool insideFace(float2 uv){
    // The contact buffer is single sampled. Leave MSAA silhouette pixels alone.
    float2 d=_EyeDepth_TexelSize.xy;
    return eyeDepth(uv+d)<-128 && eyeDepth(uv-d)<-128 &&
           eyeDepth(uv+float2(d.x,-d.y))<-128 && eyeDepth(uv+float2(-d.x,d.y))<-128;
   }
   // Cast a view ray onto the same foot plane as the common turntable.
   float ground(float2 uv){
    float2 p=(uv*2-1+_Lens.zw)/_Lens.xy;
    float3 ray=mul((float3x3)_ToWorld,float3(p,-1));
    float3 origin=mul(_ToWorld,float4(0,0,0,1)).xyz;
    if(abs(ray.y)<.0001)return 0;
    float t=(_Ground.y-origin.y)/ray.y;
    if(t<=0||t>_Clip.y)return 0;
    float2 spot=(origin.xz+ray.xz*t-_Ground.xz)*2/max(.01,_Footprint.xy);
    float r=dot(spot,spot);
    return .19*exp(-r*5)+.25*exp(-r*29);
   }
   // Use a slightly wider footprint only across the silhouette. Each tap
   // interpolates four high-resolution samples. Keep opaque detail sharp.
   float4 silhouetteFilter(sampler2D source,float2 uv){
    float2 d=_MainTex_TexelSize.xy*.70;
    return .25*(tex2Dlod(source,float4(uv+d,0,0))+tex2Dlod(source,float4(uv-d,0,0))+
                tex2Dlod(source,float4(uv+float2(d.x,-d.y),0,0))+tex2Dlod(source,float4(uv+float2(-d.x,d.y),0,0)));
   }
   // Low-pass the 2x2 grid before the look-up table. A partial perceptual
   // average preserves narrow ink strokes next to a bright texel without
   // adding overshoot on either side. Leave transparent colour premultiplied.
   float4 resolveDetail(float4 center,float2 uv){
    float2 d=_MainTex_TexelSize.xy*.63;
    float4 a=tex2Dlod(_MainTex,float4(uv+d,0,0));
    float4 b=tex2Dlod(_MainTex,float4(uv-d,0,0));
    float4 c=tex2Dlod(_MainTex,float4(uv+float2(d.x,-d.y),0,0));
    float4 e=tex2Dlod(_MainTex,float4(uv+float2(-d.x,d.y),0,0));
    float4 avg=(a+b+c+e)*.25;
    if(avg.a<.999||center.a<.999)return silhouetteFilter(_MainTex,uv);
    float3 mean=.25*(sqrt(max(0,a.rgb))+sqrt(max(0,b.rgb))+sqrt(max(0,c.rgb))+sqrt(max(0,e.rgb)));
    float3 resolved=lerp(avg.rgb,mean*mean,.60);
    // Recover local fabric and lash contrast without sharpening the outer
    // silhouette. Limit correction to the range of the original samples.
    float2 dx=float2(_MainTex_TexelSize.x*2,0);
    float2 dy=float2(0,_MainTex_TexelSize.y*2);
    float4 around=.25*(tex2Dlod(_MainTex,float4(uv+dx,0,0))+tex2Dlod(_MainTex,float4(uv-dx,0,0))+
                       tex2Dlod(_MainTex,float4(uv+dy,0,0))+tex2Dlod(_MainTex,float4(uv-dy,0,0)));
    if(around.a>.999){
      float3 lo=min(min(a.rgb,b.rgb),min(c.rgb,e.rgb));
      float3 hi=max(max(a.rgb,b.rgb),max(c.rgb,e.rgb));
      float3 detail=clamp(.18*(resolved-around.rgb),-.022,.022);
      resolved=clamp(resolved+detail,lo,hi);
    }
    return float4(resolved,center.a);
   }
   float4 frag(v2f_img i):SV_Target{
    float4 c=tex2D(_MainTex,i.uv);
    if(_Step.x>0){
      float lineWidth=_Clip.z;
      float shadowGain=_Footprint.z*saturate(_Clip.w/.26);
      float tagged=eyeDepth(i.uv);
      float z=distanceOf(tagged);
      float opaque=tex2Dlod(_OpaqueCoverage,float4(i.uv,0,0)).r;
      if(_Supersample>.5){
        c=resolveDetail(c,i.uv);
        if(c.a<.999)opaque=silhouetteFilter(_OpaqueCoverage,i.uv).r;
      }
      // Hair outlines can overwrite alpha over an opaque face. Keep the
      // straight colour by compensating premultiplied RGB before the LUT.
      if(tagged<-128 && c.a>0 && c.a<1 && insideFace(i.uv)){
        c.rgb/=c.a;
        c.a=1;
      }
      // SrcAlpha/OneMinusSrcAlpha gives a*a + dst.a*(1-a) for
      // legacy garments. RGB already contains the correct skin/fabric mix.
      // Transparent layers cannot lower the coverage of the opaque pass.
      c.a=max(c.a,opaque);
      float nearContact=0,edge=0;
      if(c.a>.02){
        // A short depth break picks up collar, eyelid and overlapping
        // strand edges. Broader samples affect only nearby surfaces.
        [unroll] for(int k=0;k<8;k++){
          float2 d=float2(cos(k*.78539816),sin(k*.78539816))*_Step.xy;
          float2 offset=i.uv+d*max(.65,lineWidth*1.25);
          float silhouette=max(0,c.a-tex2Dlod(_MainTex,float4(offset,0,0)).a);
          // The replacement depth buffer omits some native transparent
          // submeshes. Their borders are not contours on the skin.
          edge+=silhouette;
          float gap=z-distanceOf(eyeDepth(i.uv+d*(k%2==0?3:6)));
          nearContact+=smoothstep(.002,.018,gap)*(1-smoothstep(.04,.13,gap));
        }
        // Game-style surfaces already have projected silhouette outlines
        // and the face includes painted line work. Avoid drawing them twice.
        float ink=_MakerComposite>.5?0:saturate(edge*.22)*saturate(lineWidth);
        c.rgb*=1-ink*float3(.65,.78,.76);
        // The painted shadow under the upper lid is already in the eye
        // atlas. A second contact shadow obscures the pupil and glints.
        float contactStrength=_MakerComposite>.5?_Footprint.w:1.45*_Footprint.w+.18*shadowGain;
        if(tagged>=0||tagged<-128){
          #if defined(OP_ADVANCED_LIGHT)
          float4 factors=tex2Dlod(_RelightFactors,float4(i.uv,0,0));
          if(factors.a!=0&&c.a>.28){
            contactStrength*=1-smoothstep(0,.25,_RelightAO.x);
            c.rgb=relight(c.rgb,c.a,i.uv,factors);
          }
          #endif
          c.rgb*=1-saturate(nearContact*.125*contactStrength*(1-_Step.z));
        }
      }
      if(c.a<1&&shadowGain>0){
        float a=ground(i.uv)*(1-c.a)*shadowGain;
        c.rgb+=a*float3(.03,.07,.13)*_OpFill;
        c.a+=a;
      }
    }
    if(_LinearTransfer>.5)return float4(max(0,c.rgb),saturate(c.a));
    if(_OpLinear>.5)c.rgb=lerp(12.92*c.rgb,1.055*pow(max(0,c.rgb),1./2.4)-.055,step(.0031308,c.rgb));
    return saturate(c);
   }
   ENDCG
  }
  Pass {
   Cull Off ZWrite Off ZTest Always
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment coverage
   #include "UnityCG.cginc"
   sampler2D _MainTex;
   float coverage(v2f_img i):SV_Target { return tex2D(_MainTex,i.uv).a; }
   ENDCG
  }
  Pass {
   Cull Off ZWrite Off ZTest Always
   CGPROGRAM
   #pragma vertex vert_img
   #pragma fragment lightingFactors
   #pragma target 4.0
   #include "UnityCG.cginc"
   #include "PreviewLighting.cginc"
   ENDCG
  }
 }
}
