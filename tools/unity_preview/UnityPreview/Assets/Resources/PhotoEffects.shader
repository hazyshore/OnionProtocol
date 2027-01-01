Shader "Onion/PhotoEffects" {
 Properties { _MainTex ("Frame",2D)="black"{} }
 SubShader {
  Cull Off ZWrite Off ZTest Always
  CGINCLUDE
  #include "UnityCG.cginc"
  sampler2D _MainTex,_PhotoDepth,_MaskMap,_StarsMap,_SparkTiles;
  float4 _Tiles; // inverse grid size, tile search radius, enabled
  float _FallbackDepth;
  float4 _MainTex_TexelSize;
  float4 _Stars;       // gain, threshold, reach, angle
  float4 _LensFx;      // flare, aberration, grain, shafts
  float4 _LightUV;     // light centre, aspect, beam width
  float4 _Project;     // type, amount, scale, angle
  float4 _Character;   // rim, aura, hologram, dissolve
  float4 _Accent;      // linear colour, edge width
  float4 _View;        // projection scale and offset
  float4x4 _PhotoWorld;
  float4 _Clock;       // time, animated pattern phase, orthographic, height
  static const float3 luma=float3(.2126,.7152,.0722);
  float hash(float2 p){
    float3 v=frac(p.xyx*float3(.1031,.1030,.0973));
    v+=dot(v,v.yzx+33.33);
    return frac((v.x+v.y)*v.z);
  }
  float noise(float2 p){
    float2 id=floor(p),f=frac(p);f=f*f*(3-2*f);
    return lerp(lerp(hash(id),hash(id+float2(1,0)),f.x),
                lerp(hash(id+float2(0,1)),hash(id+1),f.x),f.y);
  }
  float2 rotate2(float2 p,float a){
    float s,c;sincos(a,s,c);
    return float2(c*p.x-s*p.y,s*p.x+c*p.y);
  }
  float depth(float2 uv){
    float z=tex2Dlod(_PhotoDepth,float4(uv,0,0)).r;
    return z< -128?-128-z:abs(z);
  }
  float alphaAt(float2 uv){return tex2Dlod(_MainTex,float4(saturate(uv),0,0)).a;}
  float water(float2 p,float time){
    // Intersect moving cell boundaries for thin, refracted bands of light.
    float2 cell=floor(p),f=frac(p);
    float d=8,e=8;
    [unroll] for(int y=-1;y<=1;y++) [unroll] for(int x=-1;x<=1;x++){
      float2 q=float2(x,y);
      float2 centre=q+.5+.38*sin(time+6.283*float2(hash(cell+q),hash(cell+q+17)));
      float dist=dot(centre-f,centre-f);
      e=min(e,max(d,dist));d=min(d,dist);
    }
    return 1-smoothstep(.004,.115,e-d);
  }
  float3 projection(float3 col,float3 w){
    float2 p=rotate2(w.xy+float2(.42,-.26)*w.z,(_Project.w-.5)*6.283)*(.45+_Project.z*2.65);
    float t=_Clock.y;
    float m=1;
    float3 waterLight=col;
    if(_Project.x<1.5){
      float2 pane=abs(frac(p*float2(1.9,1.27)+.2)-.5);
      m=1-smoothstep(.392,.49,max(pane.x,pane.y));
    }else if(_Project.x<2.5){
      p+=.055*float2(sin(t+p.y*3),cos(t*1.27+p.x*4));
      float leaves=.52*noise(p*3.1)+.30*noise(p*10+.3*sin(t))+.18*noise(p*24);
      m=smoothstep(.37,.61,leaves);
    }else if(_Project.x<3.5){
      p+=.084*sin(p.yx*5+t*.63);
      float caustic=water(p*3.5,t)+.42*water(p*5.9+4,-t*.8);
      waterLight=col*float3(.53,.83,1.05)+caustic*float3(.22,.48,.60);
    }else{
      float4 mask=tex2Dlod(_MaskMap,float4(frac(p+float2(.5,0)),0,0));
      m=mask.r;
    }
    float3 shade=col*lerp(float3(.25,.31,.45),float3(1.18,1.08,.99),m);
    return lerp(col,_Project.x==3?waterLight:shade,_Project.y);
  }
  // This pass sees the model before particles or camera bloom. Its output
  // remains premultiplied for the regular transparent composite.
  float4 surface(v2f_img i):SV_Target{
    float2 uv=i.uv;
    float4 f=tex2D(_MainTex,uv);
    float z=depth(uv);
    float3 col=f.rgb/max(.0001,f.a);
    float a=f.a;
    float inner=0,outer=0;
    if(_Character.x+_Character.y>0){
      float2 pixel=abs(_MainTex_TexelSize.xy);
      float span=(.001+.006*_Accent.w)*_Clock.w;
      [unroll] for(int k=0;k<8;k++){
        float2 dir=rotate2(float2(1,0),k*.785398)*pixel;
        float2 tap=uv+dir*max(1,span);
        inner=max(inner,max(1-alphaAt(tap),smoothstep(.05,.21,depth(tap)-z)));
        if(_Character.y>0){
          outer+=.066*alphaAt(tap)+.04*alphaAt(uv+dir*span*3)+.019*alphaAt(uv+dir*span*6);
        }
      }
    }
    if(a>.001){
      // Some custom transparent renderers supply coverage but no depth.
      // Use the actor plane rather than leaving unmodified floating ribbons.
      if(z>=29.99)z=_FallbackDepth;
      float2 xy=(uv*2-1+_View.zw)/_View.xy;
      float3 w=mul(_PhotoWorld,float4(xy*lerp(z,1,_Clock.z),-z,1)).xyz;
      if(_Project.x>.5&&_Project.y>0)col=projection(col,w);
      if(_Character.z>0){
        float scan=.5+.5*cos(uv.y*_Clock.w*1.55-_Clock.y*5);
        float bar=pow(saturate(1-abs(frac(w.y*.52-_Clock.y*.16)-.5)*6),3);
        float lum=dot(col,luma);
        col=lerp(col,_Accent.rgb*(.07+1.4*lum+.52*bar)*(.66+.4*scan),_Character.z);
        a*=1-_Character.z*(.28+.18*(1-scan));
      }
      col+=_Accent.rgb*inner*_Character.x*1.7;
      if(_Character.w>0){
        float2 p=(w.xy+w.z*.18)*10;
        float n=.62*noise(p)+.25*noise(p*3.1)+.13*noise(p*9);
        float d=saturate(.26*n+.74*saturate(w.y*.55))-_Character.w*1.02;
        a*=smoothstep(0,.022,d);
        col+=_Accent.rgb*3*(1-smoothstep(.012,.068,d));
      }
    }
    float aura=(1-f.a)*_Character.y*saturate(outer*1.8)*(1-_Character.w);
    return float4(col*a+_Accent.rgb*aura,a+aura);
  }
  float luminanceAt(float2 uv){
    float4 c=tex2Dlod(_MainTex,float4(uv,0,0));return dot(c.rgb,luma)*c.a;
  }
  // Isolated highlights only. Opposite neighbours reject bright edges,
  // flat white clothing and the uniform sky.
  float4 extract(v2f_img i):SV_Target{
    float2 d=abs(_MainTex_TexelSize.xy),p=i.uv;
    float4 c=tex2D(_MainTex,p);
    float l=dot(c.rgb,luma)*c.a, surround=0;
    [branch] if(l<=_Stars.y-.12)return float4(0,0,0,1);
    [unroll] for(int k=0;k<4;k++){
      float2 q=rotate2(float2(4.5,0),k*.785398)*d;
      surround+=max(luminanceAt(p+q),luminanceAt(p-q))*.25;
    }
    float peak=smoothstep(.06,.45,l-surround)*smoothstep(_Stars.y-.12,_Stars.y+.02,l);
    return float4(c.rgb*peak,1);
  }
  // Each cell covers 16x16 pixels of the actual quantized highlight
  // texture. Bilinear taps at four-texel intersections cannot cancel:
  // all channels are nonnegative. Clamp includes partial edge cells.
  float4 occupied(v2f_img i):SV_Target{
    float2 origin=floor(i.uv/_Tiles.xy)*16;
    float3 sum=0;
    [loop] for(int y=1;y<16;y+=2){
      [unroll] for(int x=1;x<16;x+=2){
        sum+=tex2Dlod(_MainTex,float4((origin+float2(x,y))*abs(_MainTex_TexelSize.xy),0,0)).rgb;
      }
    }
    return float4(step(.0001,dot(sum,float3(1,1,1))),0,0,1);
  }
  bool nearHighlight(float2 uv){
    if(_Tiles.w<.5)return true;
    float2 cell=floor(uv*abs(_MainTex_TexelSize.zw)/16);
    float coverage=0;
    // Test the entire reach of both rays, plus one pixel for interpolation.
    // One bilinear tap covers four neighbouring occupancy cells.
    [loop] for(float y=-_Tiles.z;y<=_Tiles.z;y+=2)
      [loop] for(float x=-_Tiles.z;x<=_Tiles.z;x+=2)
        coverage+=tex2Dlod(_SparkTiles,float4((cell+float2(x,y)+1)*_Tiles.xy,0,0)).r;
    return coverage>0;
  }
  float4 streak(v2f_img i):SV_Target{
    [branch] if(!nearHighlight(i.uv))return float4(0,0,0,1);
    float2 dir=rotate2(float2(1,0),_Stars.w*3.14159);
    float3 sum=0;
    [unroll] for(int k=0;k<2;k++){
      float2 stepUV=dir*abs(_MainTex_TexelSize.xy)*(.42+_Stars.z*_Clock.w*.00165);
      [unroll] for(int j=1;j<=18;j++){
        float2 delta=stepUV*j;
        float3 a=tex2Dlod(_MainTex,float4(saturate(i.uv+delta),0,0)).rgb;
        float3 b=tex2Dlod(_MainTex,float4(saturate(i.uv-delta),0,0)).rgb;
        sum+=(a+b)*pow(1-j/19.,1.6);
      }
      dir=float2(-dir.y,dir.x);
    }
    return float4(sum*.66,1);
  }
  float3 ghosts(float2 p,float2 source){
    float r=length(p-source);
    float3 sum=float3(1,.74,.42)*(.06/(.036+r*3)+.62*exp(-r*r*48));
    [unroll] for(int k=0;k<6;k++){
      float size=.018+.074*hash(k+5);
      float dist=length(p-source*(.57-k*.32))/size;
      float3 hue=.57+.43*cos(float3(0,2,4)+k*2.31);
      sum+=hue*(.09*(1-smoothstep(.8,1,dist))+.13*exp(-abs(dist-.92)*18));
    }
    return sum;
  }
  float3 rays(float2 p,float2 src,float2 uv){
    float2 delta=p-src;
    float theta=atan2(delta.x,-delta.y);
    float beams=.30+.51*noise(float2(theta*8,_Clock.y*.25))+.19*noise(float2(theta*33,_Clock.y*.43));
    float lit=0;
    [unroll] for(int j=1;j<=12;j++){
      float2 sampleUV=lerp(uv,_LightUV.xy,j/13.);
      lit+=step(29.99,depth(saturate(sampleUV)))/12.;
    }
    float cone=1-smoothstep(.10,.18+_LightUV.w*1.4,abs(theta+src.x*.94));
    return float3(1,.87,.65)*cone*beams*beams*lit*exp(-length(delta)*1.35)*1.55;
  }
  // Straight-alpha display frame. Never colour transparent margins with
  // grain or chromatic aberration.
  float4 lens(v2f_img i):SV_Target{
    float2 uv=i.uv,aspect=float2(_LightUV.z,1);
    float2 p=(uv-.5)*aspect,src=(_LightUV.xy-.5)*aspect;
    float4 c=tex2D(_MainTex,uv);
    if(_LensFx.y>0&&c.a>.01){
      float2 offset=(uv-.5)*.024*_LensFx.y*(.2+dot(p,p));
      float4 red=tex2Dlod(_MainTex,float4(saturate(uv+offset),0,0));
      float4 blue=tex2Dlod(_MainTex,float4(saturate(uv-offset),0,0));
      c.r=lerp(c.r,red.r,red.a);c.b=lerp(c.b,blue.b,blue.a);
    }
    if(_LensFx.z>0&&c.a>.01){
      float grain=hash(floor(i.pos.xy)+floor(_Clock.x*24)*11.23)-.5;
      c.rgb+=grain*.18*_LensFx.z;
    }
    float3 light=0;
    if(_Stars.x>0)light+=tex2D(_StarsMap,uv).rgb*_Stars.x*2.7;
    if(_LensFx.x>0)light+=ghosts(p,src)*_LensFx.x;
    if(_LensFx.w>0)light+=rays(p,src,uv)*_LensFx.w;
    float3 glow=1-exp(-light);
    float extra=(1-c.a)*max(glow.r,max(glow.g,glow.b));
    float3 rgb=c.a*(c.rgb+(1-c.rgb)*glow)+extra*light/max(.001,max(light.r,max(light.g,light.b)));
    return float4(rgb/max(.0001,c.a+extra),c.a+extra);
  }
  ENDCG
  Pass {
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment surface
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment extract
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment streak
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment lens
   ENDCG
  }
  Pass {
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment occupied
   ENDCG
  }
 }
}
