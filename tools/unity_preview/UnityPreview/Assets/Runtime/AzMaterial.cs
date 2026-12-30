using System;
using UnityEngine;

internal sealed partial class NativeWardrobe {
    // PBR scalar maps must stay linear. Preserve colour texture transfer
    // including explicitly linear PNGs and native Unity sampler metadata.
    internal static bool AzColour(string name){
        return name=="_MainTex"||name=="_OverTex"||name=="_CoverTex"||
            name.StartsWith("_overtex",StringComparison.Ordinal)||
            name.StartsWith("_AlbedoMap",StringComparison.Ordinal)||
            name.StartsWith("_MatcapTex",StringComparison.Ordinal)||
            name.StartsWith("_EmissionMap",StringComparison.Ordinal);
    }
    internal static void AzInputs(Actor actor,Material m,Surface s){
        actor.programs.AzDefaults(m);
        if(s.main>=0&&m.HasProperty("_MainTex")){
            m.SetTexture("_MainTex",actor.Albedo(s.main,s.aligned?.linearMain==true));
            if(s.uv?.Length==4){
                m.mainTextureScale=new Vector2(s.uv[0],s.uv[1]);
                m.mainTextureOffset=new Vector2(s.uv[2],s.uv[3]);
            }
        }
        if(s.mask>=0&&m.HasProperty("_AlphaMask")){
            m.SetTexture("_AlphaMask",actor.Map(s.mask));
            if(s.channels?.Length>=2){
                if(m.HasProperty("_alpha_a"))m.SetFloat("_alpha_a",s.channels[0]);
                if(m.HasProperty("_alpha_b"))m.SetFloat("_alpha_b",s.channels[1]);
            }
        }
        if(s.detail>=0&&m.HasProperty("_DetailMask"))m.SetTexture("_DetailMask",actor.Map(s.detail));
        if(s.gradient>=0&&m.HasProperty("_ColorMask"))m.SetTexture("_ColorMask",actor.Map(s.gradient));
        if(s.eye==2&&s.over<0&&m.HasProperty("_isHighLight")){
            m.SetFloat("_isHighLight",actor.data.hideGlints?0:1);
            if(!actor.data.hideGlints&&m.shader.keywordSpace.FindKeyword("_ISHIGHLIGHT_ON").isValid)m.EnableKeyword("_ISHIGHLIGHT_ON");
        }
        if(s.aligned!=null&&s.aligned.normal>=0&&m.HasProperty("_NormalMap"))m.SetTexture("_NormalMap",actor.Map(s.aligned.normal));
        actor.FillLegacyNormals(m);
    }
    void ApplyAz(Actor actor,SkinnedMeshRenderer view,int slot,Surface surface,PluginLab plugins){
        var spec=surface.replacement;
        var program=actor.programs?.Resolve(spec.shader);
        if(!program||!program.isSupported)return;
        var original=view.sharedMaterials[slot];
        var m=new Material(program){name=original.name};
        try{
            AzInputs(actor,m,surface);
            spec.Initialize(actor,m);
            if((surface.over>=0||surface.under>=0)&&actor.portrait!=null&&m.HasProperty("_MainTex")){
                var composed=actor.portrait.FaceMap(actor,surface);
                if(composed)m.SetTexture("_MainTex",composed);
            }
            int written=plugins.SetWardrobeValues(m,spec.props);
            spec.ApplyKeywords(m);
            pairs.Add(new Pair{az=true,custom=true,renderer=view,slot=slot,original=original,stock=m,raw=m.mainTexture??Texture2D.whiteTexture});
            if(m.renderQueue>2500)NeedsOpaqueCoverage=true;
            else if(surface.blend)earlyBlend=true;
            Properties+=written;
            Debug.Log($"WARDROBE applied {view.name}[{slot}] {spec.shader} {m.name} values={written}");
            m=null;
        }finally{if(m)UnityEngine.Object.Destroy(m);}
    }
}
