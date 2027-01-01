Shader "Onion/PreviewParticles" {
 Properties {
   _MainTex ("Frame",2D)="black"{}
   _SrcBlend ("Source",Float)=1
   _DstBlend ("Destination",Float)=10
 }
 SubShader {
  Pass {
   Cull Off ZWrite Off ZTest Always
   Blend [_SrcBlend] [_DstBlend]
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert
   #pragma fragment frag
   #include "UnityCG.cginc"

   Texture2D<float> _ParticlesDepth;
   float4x4 _ParticlesView,_ParticlesProjection;
   float4 _ParticlesCenter; // world centre, floor
   float4 _ParticlesBox;    // periodic world volume, background luminance
   float4 _ParticlesMotion; // integrated fall, wind, seconds, focus distance
   float4 _ParticlesLook;   // size, near opacity, opacity, render height
   float3 _WindAxis;
   sampler2D _Sprite;
   float4 _Tint;      // linear RGB, emission
   float4 _Movement;  // integrated spin, flutter, flicker, random angle
   float4 _Variation; // size variation, defocus, texture enabled
   struct Particle {
     float4 pos:SV_POSITION;
     float2 uv:TEXCOORD0;
     nointerpolation float4 data:TEXCOORD1;
   };
   float random01(uint v){
     v^=v>>16;v*=0x7feb352du;v^=v>>15;v*=0x846ca68bu;v^=v>>16;
     return (v&0xffffffu)*(1./16777216.);
   }
   Particle vert(uint vertex:SV_VertexID){
     uint seed=vertex/6*11+17;
     uint k=vertex%6;
     float2 quad=float2(k==1||k==2||k==4?1:-1,k==2||k==4||k==5?1:-1);
     float3 p=float3(random01(seed),random01(seed+1),random01(seed+2))-.5;
     float phase=random01(seed+3)*6.283185;
     float size=random01(seed+4);
     float t=_ParticlesMotion.z;
     float wave=t*(.75+random01(seed+5)*1.38)+phase;
     // Vary the terminal velocity and flutter of each particle. Wrapping
     // outside the frustum keeps the same field alive across clip loops.
     float flutter=_Movement.y*2;
     float3 movement=_WindAxis*(_ParticlesMotion.y*(.8+.35*random01(seed+6))+flutter*(.026*sin(wave)+.046*sin(wave*.42)));
     movement.y+=-_ParticlesMotion.x*(.58+.55*size+.25*random01(seed+7))+.006*flutter*sin(wave*1.3);
     movement.z+=.024*flutter*cos(wave*.83);
     float3 world=_ParticlesCenter.xyz+(frac(p+(movement-_ParticlesCenter.xyz)/_ParticlesBox.xyz)-.5)*_ParticlesBox.xyz;
     float3 view=mul(_ParticlesView,float4(world,1)).xyz;
     float z=-view.z;
     float ratio=z/_ParticlesMotion.w;
     float edge=smoothstep(.23,.40,ratio)*(1-smoothstep(1.55,1.73,ratio));
     float nearWeight=1-smoothstep(.48,.91,ratio);
     float alpha=edge*smoothstep(0,.085,world.y-_ParticlesCenter.w)*_ParticlesLook.z;
     alpha*=lerp(_ParticlesLook.y,1,smoothstep(1.01,1.15,ratio));
     alpha*=lerp(.65,1,random01(seed+8))*(1-_Movement.z*(.5-.5*cos(wave*1.9)));
     // A small luminous core at the focal plane and a broad defocused
     // disk near the lens. Preserve subpixel flakes at low resolutions.
     float blur=saturate(nearWeight+.40*smoothstep(1.2,1.72,ratio))*_Variation.y;
     bool sprite=_Variation.z>.5;
     float radius=lerp(.0022,.00075+.0029*size*size,_Variation.x)*(.45+1.75*_ParticlesLook.x);
     radius=radius/max(.35,ratio)+nearWeight*nearWeight*.007*_Variation.y;
     if(sprite)radius=(.002+.035*_ParticlesLook.x*_ParticlesLook.x)*lerp(1,.4+size,_Variation.x)/max(.52,ratio);
     float pixels=radius*_ParticlesLook.w;
     alpha*=saturate(pixels*1.5)*(1-.53*nearWeight);
     // Neither sprite alpha nor snow coverage can exceed the vertex alpha.
     // Cull the entire quad before rasterizing near-camera and wrapped flakes.
     if(alpha<.003){
       Particle hidden=(Particle)0;
       hidden.pos=float4(0,0,0,1);
       return hidden;
     }
     float4 clipPos=mul(_ParticlesProjection,float4(view,1));
     float span=max(pixels,1.)*(sprite?1:2.6);
     float angle=phase*_Movement.w+_Movement.x*(.7+.6*random01(seed+9));
     float s,c;sincos(angle,s,c);
     float2 offset=sprite?float2(c*quad.x-s*quad.y,s*quad.x+c*quad.y):quad;
     clipPos.xy+=offset*span*2/_ParticlesLook.w*float2(abs(_ParticlesProjection._m00/_ParticlesProjection._m11),1)*clipPos.w;
     Particle o;
     o.pos=clipPos;o.uv=sprite?quad*.5+.5:quad*2.6;
     o.data=float4(z,alpha,blur,angle);
     return o;
   }
   float4 frag(Particle i):SV_Target{
     // Use the same tagged eye-space depths as the contact shadow pass.
     float d=_ParticlesDepth.Load(int3(i.pos.xy,0));
     float scene=d< -128?-d-128:abs(d);
     float a=i.data.y*smoothstep(0,.025,scene-i.data.x);
     float3 tint=_Tint.rgb*(1+3*_Tint.a);
     if(_Variation.z>.5){
       float4 rgba=tex2Dbias(_Sprite,float4(i.uv,0,i.data.z*3.2));
       clip(rgba.a*a-.003);
       return float4(rgba.rgb*tint,rgba.a)*a;
     }
     float r=length(i.uv);
     float soft=i.data.z;
     float angle=atan2(i.uv.y,i.uv.x)+i.data.w;
     float shape=1+(.14*cos(angle*6)+.07*cos(angle*3))*(1-soft);
     float core=1-smoothstep(.24-.20*soft,1.12+.45*soft,r/shape);
     float halo=exp(-1.05*r*r);
     float coverage=a*(.77*core+.23*halo);
     clip(coverage-.003);
     float3 ice=lerp(float3(.48,.68,.96),float3(1.15,1.20,1.26),core);
     // A cool edge remains legible against the light daytime sky.
     ice=lerp(ice,lerp(float3(.21,.38,.68),float3(.89,.95,1),core),_ParticlesBox.w);
     return float4(ice*tint*coverage,coverage);
   }
   ENDCG
  }
  // Diffusion moves RGB over most of the frame, even at zero coverage.
  // Read the final quantized bytes, after lens effects and target rounding.
  Pass {
   Cull Off ZWrite Off ZTest Always
   CGPROGRAM
   #pragma target 4.5
   #pragma vertex vert_img
   #pragma fragment canvasOutput
   #include "UnityCG.cginc"
   Texture2D<float4> _MainTex;
   float4 canvasOutput(v2f_img i):SV_Target{
     float4 c=_MainTex.Load(int3(i.pos.xy,0));
     if(c.a==0)return 0;
     // Same-gamut Canvas2D stores premultiplied bytes. Use one straight
     // RGB representation per equivalent faint colour for delta encoding.
     if(c.a<=16.5/255){
       float a=round(c.a*255);
       c.rgb=round(c.rgb*a)/a;
     }
     return c;
   }
   ENDCG
  }
 }
}
