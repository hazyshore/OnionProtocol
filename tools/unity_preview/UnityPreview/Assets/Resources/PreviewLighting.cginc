// Optional linear-space lighting for the interactive preview only.
// All depths are in metres. Signed surface IDs are stripped before use.
sampler2D _RelightDepth,_MainTex;
float4 _MainTex_TexelSize,_Lens,_Step;
float4 _RelightAO;      // strength, radius, rim strength, rim width in CSS px
float4 _RelightShadow;  // strength, angular radius, half extent, inverse resolution
float4 _RelightView;    // ortho, high quality, projection centre x/y
float4x4 _ViewToSun;
float3 _RelightKey;

float3 rlPosition(float2 uv,float z){
    float2 plane=(uv*2-1+_RelightView.zw)/_Lens.xy;
    return float3(plane*lerp(z,1,_RelightView.x),-z);
}
float distanceOf(float tagged){return tagged<-128?-tagged-128:abs(tagged);}
float rlTag(float2 uv){return tex2Dlod(_MainTex,float4(uv,0,0)).r;}
float rlDepth(float2 uv){return distanceOf(rlTag(uv));}
float3 rlUnit(float3 v){return v*rsqrt(max(1e-12,dot(v,v)));}
// Reconstruct the tangent on the closer side of a depth jump. A centred
// difference would point across the gap between a fringe and the face.
float3 rlTangent(float2 uv,float3 p,float2 d){
    float za=rlDepth(uv+d),zb=rlDepth(uv-d);
    return abs(za+p.z)<abs(zb+p.z)?rlPosition(uv+d,za)-p:p-rlPosition(uv-d,zb);
}
float rlIntegral(float horizon,float tilt){
    return .25*(cos(tilt)-cos(2*horizon-tilt))+.5*horizon*sin(tilt);
}
// Integrate the cosine-weighted visible arc of each view-aligned slice.
// Keep the unoccluded horizon as the baseline, including on steep slopes.
float rlOcclusion(float2 uv,float3 p,float3 n,float3 view,float pixelSize){
    float radius=_RelightAO.y;
    float reach=clamp(radius/pixelSize,2,72);
    int slices=_RelightView.y>.5?5:3;
    int steps=_RelightView.y>.5?5:3;
    float sum=0;
    [loop] for(int j=0;j<slices;j++){
        float angle=(j+.23)*UNITY_PI/slices;
        float2 dir=float2(cos(angle),sin(angle));
        float3 tangent=rlUnit(float3(dir,0)-view*dot(view.xy,dir));
        float2 projected=float2(dot(n,view),dot(n,tangent));
        float tilt=atan2(projected.y,max(.001,projected.x));
        float weight=length(projected);
        [unroll] for(int side=-1;side<=1;side+=2){
            float theta=tilt*side;
            float base=UNITY_HALF_PI+theta;
            float clear=cos(base),horizon=clear;
            [loop] for(int k=0;k<steps;k++){
                float t=(k+.5)/steps;
                float2 offset=round(dir*side*(1.25+t*t*reach))*abs(_MainTex_TexelSize.xy);
                float2 at=uv+offset;
                float z=rlDepth(at);
                float3 v=rlPosition(at,z)-p;
                float dist2=dot(v,v);
                float fade=1-smoothstep(.06,1,dist2/(radius*radius));
                float h=dot(v,view)*rsqrt(max(1e-10,dist2))-.045;
                horizon=max(horizon,lerp(clear,h,fade));
            }
            float limit=acos(clamp(horizon,-1,1));
            sum+=weight*max(0,rlIntegral(base,theta)-rlIntegral(limit,theta));
        }
    }
    return saturate(sum/slices);
}

float rlCaster(float2 uv){
    return distanceOf(tex2Dlod(_RelightDepth,float4(uv,0,0)).r);
}
// Vogel disk. Its orientation stays fixed between frames to avoid temporal
// speckle during MMD playback and camera motion.
float2 rlDisk(int k,int count){
    float a=k*2.39996323;
    return float2(cos(a),sin(a))*sqrt((k+.5)/count);
}
float rlSoftShadow(float3 p,float3 n){
    float3 sun=mul(_ViewToSun,float4(p,1)).xyz;
    float3 normal=mul((float3x3)_ViewToSun,n);
    float facing=saturate(-normal.z);
    float extent=_RelightShadow.z*2;
    float2 uv=sun.xy/extent+.5;
    if(facing<.035||any(abs(uv-.5)>.49)||sun.z<=0)return 0;
    float texel=extent*_RelightShadow.w;
    float bias=texel*min(3,.75+.8*(1-facing)/max(.2,facing));
    float2 plane=normal.xy/max(.22,facing);
    float spread=_RelightShadow.y;
    float search=max(texel*1.6,spread*.105);
    float blocked=0,dist=0;
    int samples=_RelightView.y>.5?16:8;
    [loop] for(int i=0;i<samples;i++){
        float2 off=rlDisk(i,samples)*search;
        float gap=sun.z+dot(off,plane)-rlCaster(uv+off/extent);
        float hit=step(bias,gap);
        blocked+=hit;dist+=hit*max(0,gap-bias);
    }
    if(blocked==0)return 0;
    float width=clamp(spread*dist/blocked,texel*.9,.055);
    float shade=0;
    [loop] for(int k=0;k<2*samples;k++){
        float2 off=rlDisk(k,2*samples)*width;
        float gap=sun.z+dot(off,plane)-rlCaster(uv+off/extent);
        shade+=smoothstep(bias*.6,bias*1.4,gap);
    }
    return shade/(2*samples)*smoothstep(.035,.38,facing);
}
float rlRim(float2 uv,float z,float3 n,float3 view){
    float2 delta=_RelightAO.w*_Step.xy;
    float rim=0;
    [unroll] for(int k=0;k<8;k++){
        float a=k*.78539816;
        float2 dir=float2(cos(a),sin(a));
        float gap=rlDepth(uv+delta*dir)-z;
        float weight=.24+.76*saturate(dot(dir,_RelightKey.xy)*1.7+.45);
        rim=max(rim,weight*smoothstep(.012,.065,gap));
    }
    return rim*lerp(.14,1,pow(1-saturate(dot(n,view)),1.65));
}
float4 lightingFactors(v2f_img i):SV_Target{
    float2 uv=i.uv;
    float tag=rlTag(uv);
    float z=distanceOf(tag);
    if((tag<=0&&tag>=-128)||z<.001||z>=29.99)return 0;
    float2 d=abs(_MainTex_TexelSize.xy);
    float3 p=rlPosition(uv,z);
    float3 v=rlUnit(lerp(-p,float3(0,0,1),_RelightView.x));
    float3 n=rlUnit(cross(rlTangent(uv,p,float2(d.x,0)),rlTangent(uv,p,float2(0,d.y))));
    if(dot(n,v)<0)n=-n;
    float ao=0,shadow=0,rim=0;
    [branch] if(_RelightAO.x>0){
        float pixelSize=2*d.y*lerp(z,1,_RelightView.x)/_Lens.y;
        ao=rlOcclusion(uv,p,n,v,max(.00001,pixelSize))*_RelightAO.x;
    }
    [branch] if(_RelightShadow.x>0)shadow=rlSoftShadow(p,n)*_RelightShadow.x;
    [branch] if(_RelightAO.z>0)rim=rlRim(uv,z,n,v)*_RelightAO.z;
    return float4(ao,shadow,rim,tag<-128?-z:z);
}
