// Gamma output, built-in pipeline. This is an independent material approximation.
Shader "Onion/PreviewToon" {
 Properties {
  _MainTex ("Albedo",2D)="white"{}
  _Color ("Tint",Color)=(1,1,1,1)
  _ShadowColor ("Shadow",Color)=(1,1,1,1)
  _alpha ("Opacity",Float)=1
  _Detail ("Detail",2D)="black"{}
  _Mask ("Mask",2D)="white"{}
  _Under ("Under",2D)="black"{}
  _Over ("Over",2D)="black"{}
  _Gradient ("Gradient",2D)="black"{}
  _Gloss ("Gloss",2D)="black"{}
  _GlintA ("Glint A",2D)="black"{}
  _GlintB ("Glint B",2D)="black"{}
  _Ref ("EyeStencil",Float)=0
  _Comp ("Test",Float)=8
  _Pass ("Write",Float)=0
  _ZTest ("Depth",Float)=4
  _ZWrite ("Depth write",Float)=1
  _Offset ("Bias",Float)=0
 }
 SubShader {
  Tags {"Queue"="Geometry" "RenderType"="Opaque"}
  Pass {
   Cull Off
   ZTest [_ZTest] ZWrite [_ZWrite]
   Offset [_Offset],[_Offset]
   Blend SrcAlpha OneMinusSrcAlpha
   Stencil { Ref [_Ref] Comp [_Comp] Pass [_Pass] }
   CGPROGRAM
   #pragma vertex vert
   #pragma fragment frag
   #pragma target 3.0
   #include "UnityCG.cginc"
   sampler2D _MainTex,_Detail,_Mask,_Under,_Over,_Gradient,_Gloss;
   float4 _MainTex_ST,_Color,_Root,_Tip,_ShadowColor,_Channels;
   float _alpha;
   sampler2D _GlintA,_GlintB;
   float3 _GlintColorA,_GlintColorB;
   float _Kind,_Cut,_UnderOn,_OverOn,_Face,_Trim,_Amount,_Lash,_Iris,_Custom;
   struct Output { float4 pos:SV_POSITION; float2 uv:TEXCOORD0; float3 normal:TEXCOORD1; float2 hair:TEXCOORD2; };
   Output vert(appdata_full v){
    Output o;
    o.pos=UnityObjectToClipPos(v.vertex);
    o.uv=v.texcoord.xy;
    o.hair=v.texcoord1.xy;
    o.normal=UnityObjectToWorldNormal(v.normal);
    return o;
   }
   float4 frag(Output i):SV_Target {
    float2 coverage=lerp(float2(1,1),tex2D(_Mask,i.uv).rg,_Channels.xy);
    clip(coverage.r*coverage.g-.5);
    float2 uv=TRANSFORM_TEX(i.uv,_MainTex);
    float4 col=tex2D(_MainTex,uv)*float4(_Color.rgb,_alpha);
    float2 overlayUV=_Iris>.5?uv:i.uv;
    float4 under=tex2D(_Under,overlayUV);
    float4 over=tex2D(_Over,overlayUV);
    if(_UnderOn>.5){
      col.rgb=_Kind==2 ? lerp(col.rgb,under.rgb,under.a):lerp(under.rgb,col.rgb,col.a);
      col.a+=under.a*(1-col.a);
    }
    if(_OverOn>.5){
      col.rgb=lerp(col.rgb,over.rgb,over.a);
      col.a+=over.a*(1-col.a);
    }
    clip(col.a-max(.002,_Cut));
    float3 n=normalize(i.normal);
    if(n.z>0)n=-n;
    float l=dot(n,normalize(float3(0,.34,-1)));
    float3 detail=tex2D(_Detail,i.uv).rgb;
    float3 c=col.rgb;
    float edge=pow(1-saturate(abs(n.z)),4);
    if(_Kind==1){
      float3 grad=tex2D(_Gradient,i.uv).rgb;
      c=lerp(lerp(c,_Root.rgb,grad.g),_Tip.rgb,grad.b);
      float gloss=tex2D(_Gloss,i.hair).r*_Amount;
      c*=lerp(.87,1,smoothstep(.12,.22,l))*(1-.33*detail.g);
      c=lerp(c,smoothstep(.19,.98,c),.72)*float3(.89,.84,.80);
      c+=gloss*(.25+.25*saturate(l))+edge*.045;
      c+=float3(.12,.105,.085)*exp2(-105*pow(abs(n.y-.45),2))*saturate(l)*_Amount;
    }else if(_Kind==2){
      float light=smoothstep(.29,.36,l);
      if(_Face>.5)light=lerp(.79,1,light);
      c*=lerp(float3(.995,.76,.71),1,light);
      c*=1-detail.g*(_Face>.5?float3(.22,.45,.45):float3(0,.75,.66));
      c+=.045*detail.r*light;
      if(_Face>.5)c=lerp(c,min(1,c*1.11),.42);
    }else if(_Kind==3){
      c*=lerp(1,.76,_Lash);
      if(_Iris>.5){
        float3 shine=_GlintColorA*tex2D(_GlintA,uv).a+_GlintColorB*tex2D(_GlintB,uv).a;
        c=c*float3(1.10,.99,1.12)+float3(.02,0,.01)+shine;
      }
    }else if(_Kind==4){
      float shade=smoothstep(.45,.52,l);
      float low=min(min(c.r,c.g),c.b),high=max(max(c.r,c.g),c.b);
      float3 dyed=lerp(lerp(c,smoothstep(.267,.832,c),.88),lerp(c,smoothstep(.285,.987,c),.95),smoothstep(.2,.5,high-low));
      dyed=lerp(dyed,c,.91*smoothstep(.59,.89,low));
      float cool=smoothstep(.04,.14,c.b-max(c.r,c.g))*smoothstep(.06,.17,_ShadowColor.b-_ShadowColor.r);
      float3 shadeColor=lerp(float3(.70,.75,.85),_ShadowColor.rgb*.91,_Custom);
      dyed*=lerp(lerp(shadeColor,float3(.05,.04,.87),cool),1,shade);
      float trim=_Trim*smoothstep(.08,.75,detail.r);
      c=lerp(dyed,c*(1.12+.11*shade),trim);
      c*=1-saturate(detail.g*lerp(.25,1.02,trim)+detail.b*.58);
    }else{
      c*=lerp(lerp(_ShadowColor.rgb,1,.28),1,smoothstep(.12,.2,l));
      c=lerp(c,smoothstep(.19,.945,c),.76);
    }
    if(_Kind!=3) c*=1-.21*edge;
    return float4(saturate(c),col.a);
   }
   ENDCG
  }
 }
}
