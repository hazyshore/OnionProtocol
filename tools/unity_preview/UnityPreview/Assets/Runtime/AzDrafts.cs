using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

internal sealed partial class Actor {
    readonly Dictionary<Texture,Texture> packedNormals=new Dictionary<Texture,Texture>();
    readonly Dictionary<Texture,Texture> kkltAtlases=new Dictionary<Texture,Texture>();
    Material kkltTransfer;
    // Match the KK MaterialEditor colour upload. Use a separate view so
    // sharing this PNG with a mask or another program cannot change it.
    internal Texture KkltAtlas(string shader,Texture map,bool draft){
        // Hitomi samples the colour texture directly, just like a game iris.
        // A second gamma decode darkens only the eyes with ME overrides.
        if(shader=="KKLT/Hitomi")return map;
        if(!map||QualitySettings.activeColorSpace!=ColorSpace.Linear)return map;
        if(!kkltTransfer){
            var transfer=Resources.Load<Shader>("ClothDye");
            if(!transfer||!transfer.isSupported)return map;
            kkltTransfer=Keep(new Material(transfer));
            kkltTransfer.SetFloat("_LegacyAtlas",1);
        }
        return ConvertMap(map,draft,kkltAtlases,kkltTransfer,RenderTextureReadWrite.sRGB);
    }
    Material normalPacker;
    internal Texture PackedNormal(string property,Texture map,bool draft){
        if(!map||data.game!="kk"||property=="_VertexNormalMap"||
            (!property.Contains("NormalMap")&&property!="_BumpMap"&&property!="_Bump2ndMap"))return map;
        if(!normalPacker){
            var shader=Resources.Load<Shader>("AzNormal");
            if(!shader||!shader.isSupported)return map;
            normalPacker=Keep(new Material(shader));
        }
        return ConvertMap(map,draft,packedNormals,normalPacker,RenderTextureReadWrite.Linear);
    }
    Texture ConvertMap(Texture map,bool draft,Dictionary<Texture,Texture> cache,Material pass,RenderTextureReadWrite encoding){
        if(!draft&&cache.TryGetValue(map,out var cached))return cached;
        var rt=new RenderTexture(map.width,map.height,0,RenderTextureFormat.ARGB32,encoding){
            useMipMap=map.mipmapCount>1,autoGenerateMips=true,wrapModeU=map.wrapModeU,wrapModeV=map.wrapModeV,
            filterMode=map.filterMode,anisoLevel=map.anisoLevel,mipMapBias=map.mipMapBias};
        if(!rt.Create()){UnityEngine.Object.Destroy(rt);return map;}
        if(draft)draftResources.Add(rt);else cache[map]=Keep(rt);
        var previous=RenderTexture.active;
        try{Graphics.Blit(map,rt,pass);}finally{RenderTexture.active=previous;}
        return rt;
    }
    internal bool azBlendDraft;
    // Use the currently bound material as the base for each snapshot. Keep
    // both the native shader and unedited textures across live edits.
    Material ProfileDraft(Material source,Surface s,Surface edited,FieldEdit[] fields,List<Texture2D> images){
        if(!source||programs==null||fields==null||fields.Length==0)return null;
        var swap=Array.Find(fields,e=>e?.kind=="shader");
        string name=string.IsNullOrEmpty(swap?.shader)?source.shader.name:swap.shader;
        if(!WardrobeShaders.Profiled(name))return null;
        var shader=programs.Resolve(name);
        if(!shader||!shader.isSupported)return null;
        bool same=source.shader==shader;
        var m=same?new Material(source):new Material(shader);
        m.name=source.name;
        draftResources.Add(m);
        if(!same){
            programs.KkltDefaults(m);
            NativeWardrobe.ProfileInputs(this,m,s);
            // Match a saved shader swap: keep the original ME values shared
            // by the two programs, including channel-packed normals and UVs.
            if(WardrobeShaders.Profiled(source.shader.name)){
                var spec=s.replacement;
                foreach(var map in spec.maps??Array.Empty<WardrobeMap>()){
                    var k=map.name;
                    if(!source.HasProperty(k)||!m.HasProperty(k))continue;
                    // ProfileInputs already selected the target shader's colour
                    // view. Do not copy a converted atlas across a Hitomi swap.
                    if(k=="_MainTex"&&s.meAlbedo&&s.main>=0&&
                       (name=="KKLT/Hitomi"||source.shader.name=="KKLT/Hitomi"))continue;
                    m.SetTexture(k,source.GetTexture(k));
                    m.SetTextureScale(k,source.GetTextureScale(k));
                    m.SetTextureOffset(k,source.GetTextureOffset(k));
                }
                foreach(var field in spec.props??Array.Empty<WardrobeProperty>()){
                    int i=shader.FindPropertyIndex(field.name);
                    if(i<0)continue;
                    var type=shader.GetPropertyType(i);
                    if(type==ShaderPropertyType.Color&&field.color?.Length==4){
                        var c=field.color;
                        m.SetColor(field.name,new Color(c[0],c[1],c[2],c[3]));
                    }else if((type==ShaderPropertyType.Float||type==ShaderPropertyType.Range)&&field.color==null)
                        m.SetFloat(field.name,field.scalar);
                }
                spec.ApplyKeywords(m);
            }
            if(source.HasProperty("_MainTex")&&source.mainTexture&&m.HasProperty("_MainTex")){
                if(!source.shader.name.StartsWith("Onion/")&&!name.StartsWith("KKLT/",StringComparison.Ordinal))m.mainTexture=source.mainTexture;
                m.mainTextureScale=source.mainTextureScale;
                m.mainTextureOffset=source.mainTextureOffset;
            }
        }
        if(edited?.channels?.Length>=2&&s.mask>=0){
            if(m.HasProperty("_alpha_a"))m.SetFloat("_alpha_a",edited.channels[0]);
            if(m.HasProperty("_alpha_b"))m.SetFloat("_alpha_b",edited.channels[1]);
        }
        if(swap!=null&&(swap.queue==-1||swap.queue>=1000&&swap.queue<=5000))m.renderQueue=swap.queue;
        foreach(var e in fields){
            if(e==null||string.IsNullOrEmpty(e.property)||e.property.Length>160)continue;
            string key=e.property;
            var v=e.value;
            if(e.kind=="keyword"&&v?.Length==1&&shader.keywordSpace.FindKeyword(key).isValid){
                if(v[0]>0)m.EnableKeyword(key);else m.DisableKeyword(key);
                continue;
            }
            int i=shader.FindPropertyIndex(key);
            if(i<0)continue;
            var type=shader.GetPropertyType(i);
            if(e.kind=="float"&&v?.Length==1&&(type==ShaderPropertyType.Float||type==ShaderPropertyType.Range))
                m.SetFloat(key,v[0]);
            if(e.kind=="color"&&v?.Length==4&&type==ShaderPropertyType.Color)
                m.SetColor(key,new Color(v[0],v[1],v[2],v[3]));
            if(e.kind!="texture"||type!=ShaderPropertyType.Texture||shader.GetPropertyTextureDimension(i)!=TextureDimension.Tex2D)continue;
            if(e.image==-2)m.SetTexture(key,null);
            else if(e.image>=0&&e.image<images.Count){
                var map=DraftTexture(images[e.image],NativeWardrobe.ProfileColour(name,key));
                m.SetTexture(key,key=="_MainTex"&&name.StartsWith("KKLT/",StringComparison.Ordinal)&&edited.meAlbedo?
                    KkltAtlas(name,map,true):PackedNormal(key,map,true));
            }
            if(e.scale?.Length==2)m.SetTextureScale(key,new Vector2(e.scale[0],e.scale[1]));
            if(e.offset?.Length==2)m.SetTextureOffset(key,new Vector2(e.offset[0],e.offset[1]));
        }
        if(m.renderQueue>2500)azBlendDraft=true;
        return m;
    }
}
