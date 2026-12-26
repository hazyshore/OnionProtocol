Shader "Onion/EyelidMask" {
 Properties { _Iris("Iris",2D)="black"{} }
 SubShader { Pass {
    Cull Off ZTest LEqual ZWrite Off
    Blend One OneMinusSrcAlpha
    CGPROGRAM
    #pragma vertex vert
    #pragma fragment frag
    #include "UnityCG.cginc"
    sampler2D _Iris;
    struct O{float4 pos:SV_POSITION;float4 uv:TEXCOORD0;};
    O vert(appdata_base input){
        O o;o.pos=UnityObjectToClipPos(input.vertex);
        o.uv=ComputeScreenPos(o.pos);
        return o;
    }
    fixed4 frag(O i):SV_Target{
        return tex2Dproj(_Iris,UNITY_PROJ_COORD(i.uv));
    }
    ENDCG
 }}
}
