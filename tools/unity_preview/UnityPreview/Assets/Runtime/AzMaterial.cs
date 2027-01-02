using System;
using UnityEngine;

internal sealed partial class NativeWardrobe {
    // PBR scalar maps must stay linear. Preserve colour texture transfer
    // including explicitly linear PNGs and native Unity sampler metadata.
    internal static bool ProfileColour(string shader,string name){
        if(shader.StartsWith("KKLT/",StringComparison.Ordinal)){
            switch(name){
                case "_MainTex":case "_Main2ndTex":case "_Main3rdTex":
                case "_ShadowColorTex":case "_Shadow2ndColorTex":case "_Shadow3rdColorTex":
                case "_EmissionMap":case "_Emission2ndMap":case "_MatCapTex":case "_MatCap2ndTex":
                case "_BacklightColorTex":case "_ReflectionColorTex":case "_GlitterColorTex":
                case "_RimColorTex":case "_OutlineTex":case "_overtex1":case "_overtex2":case "_overtex3":return true;
                default:return false;
            }
        }
        if(!shader.StartsWith("Az/",StringComparison.Ordinal))return false;
        return name=="_MainTex"||name=="_OverTex"||name=="_CoverTex"||
            name.StartsWith("_overtex",StringComparison.Ordinal)||
            name.StartsWith("_AlbedoMap",StringComparison.Ordinal)||
            name.StartsWith("_MatcapTex",StringComparison.Ordinal)||
            name.StartsWith("_EmissionMap",StringComparison.Ordinal);
    }
    internal static void ProfileInputs(Actor actor,Material m,Surface s){
        bool kklt=m.shader.name.StartsWith("KKLT/",StringComparison.Ordinal);
        if(kklt){
            if(m.shader.name=="KKLT/Hair"||m.shader.name=="KKLT/HairFront"){
                void Tint(string key,float[] rgb){
                    if(m.HasProperty(key)&&rgb?.Length>=3)m.SetColor(key,new Color(rgb[0],rgb[1],rgb[2],1));
                }
                Tint("_Color",s.color);Tint("_Color2",s.root);Tint("_Color3",s.tip);
            }
            if(m.shader.name=="KKLT/Hitomi"&&s.eye==2){
                if(s.glintA>=0)m.SetTexture("_overtex1",actor.Albedo(s.glintA));
                if(s.glintB>=0)m.SetTexture("_overtex2",actor.Albedo(s.glintB));
            }
        }else actor.programs.AzDefaults(m);
        if(s.main>=0&&m.HasProperty("_MainTex")){
            var raw=actor.Albedo(s.main,s.aligned?.linearMain==true);
            m.SetTexture("_MainTex",kklt&&s.meAlbedo?actor.KkltAtlas(m.shader.name,raw,false):raw);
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
        if(s.aligned!=null&&s.aligned.normal>=0&&m.HasProperty("_NormalMap")&&(!kklt||!m.GetTexture("_NormalMap")))
            m.SetTexture("_NormalMap",actor.Map(s.aligned.normal));
        actor.FillLegacyNormals(m);
    }
    void ApplyProfile(Actor actor,SkinnedMeshRenderer view,int slot,Surface surface,PluginLab plugins){
        var spec=surface.replacement;
        var program=actor.programs?.Resolve(spec.shader);
        if(!program||!program.isSupported)return;
        var original=view.sharedMaterials[slot];
        var m=new Material(program){name=original.name};
        try{
            bool kklt=spec.shader.StartsWith("KKLT/",StringComparison.Ordinal);
            if(kklt){
                actor.programs.KkltDefaults(m);
                spec.Initialize(actor,m);
            }
            ProfileInputs(actor,m,surface);
            if(!kklt)spec.Initialize(actor,m);
            if((surface.over>=0||surface.under>=0)&&actor.portrait!=null&&m.HasProperty("_MainTex")){
                var composed=actor.portrait.FaceMap(actor,surface);
                if(composed)m.SetTexture("_MainTex",composed);
            }
            int written=0;
            // A KKLT material can exceed the plugin's 128-property call limit.
            if(kklt&&spec.props?.Length>128){
                for(int i=0;i<spec.props.Length;i+=128){
                    var batch=new WardrobeProperty[Math.Min(128,spec.props.Length-i)];
                    Array.Copy(spec.props,i,batch,0,batch.Length);
                    written+=plugins.SetWardrobeValues(m,batch);
                }
            }else written=plugins.SetWardrobeValues(m,spec.props);
            spec.ApplyKeywords(m);
            var pair=new Pair{profiled=true,custom=true,skin=spec.shader=="KKLT/Skin"||spec.shader=="KKLT/SkinTess",renderer=view,slot=slot,original=original,stock=m,raw=m.mainTexture??Texture2D.whiteTexture};
            pairs.Add(pair);
            if(spec.shader=="KKLT/Hair"){
                var coverage=Resources.Load<Shader>("NativeCoverage");
                if(coverage&&coverage.isSupported&&coverage.passCount>1){
                    pair.coverage=new Material(coverage);
                    coveragePairs.Add(pair);
                }
            }
            if(m.renderQueue>2500)NeedsOpaqueCoverage=true;
            else if(surface.blend)earlyBlend=true;
            Properties+=written;
            Debug.Log($"WARDROBE applied {view.name}[{slot}] {spec.shader} {m.name} values={written}");
            m=null;
        }finally{if(m)UnityEngine.Object.Destroy(m);}
    }
}
