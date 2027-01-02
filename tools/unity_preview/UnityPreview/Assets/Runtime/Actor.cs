using System;
using System.IO;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;
using Obj=UnityEngine.Object;

#pragma warning disable 0649
[Serializable] internal class SceneData {
    public int format,frames,clip,boneCount,bytes,parseMs,stageMs,convertMs;
    public string title,game,sourceGame,sourceHash,emblemBundle,emblemName;
    public float duration,distance;
    public float[] center,physicsSettings;
    public ImageData[] textures;
    public Surface[] materials;
    public Part[] meshes;
    public RigJoint[] rig;
    public DrivenJoint[] driven;
    public SceneLight lighting;
    public ShoePose heel;
    public HairChain[] hairChains,garmentChains;
    public HairContact[] contacts;
    public BodyComponent[] bodyDynamics;
    public TopRecovery recovery;
    public ExpressionData expressions;
    public int outfit,outfitCount;
    public bool hideGlints;
}
[Serializable] internal class SceneLight { public int ramp,shaderType;public int[] ramps;public float[] ambient,line;public float width; }
[Serializable] internal class ImageData {
    public int offset,size,width,height;
    public string uploadKey;
    public bool authored,linearSource;
    public ImageSampler sampler;
}
[Serializable] internal class ImageSampler {
    public int u,v,filter,aniso;
    public bool mipmaps;
    public void Apply(Texture2D image){
        if(u>=0&&u<=3)image.wrapModeU=(TextureWrapMode)u;
        if(v>=0&&v<=3)image.wrapModeV=(TextureWrapMode)v;
        if(filter>=0&&filter<=2)image.filterMode=(FilterMode)filter;
        image.anisoLevel=Mathf.Clamp(aniso,0,16);
    }
}
[Serializable] internal class InkSettings { public float[] colour;public float width;public bool dyed,masked; }
[Serializable] internal class AlignedSettings {
    public int ramp,trimRamp,lines,normal,capture,captureMask,dye,emissionMap;
    public bool maskedCapture,stockGloss;
    public float shellOffset;
    public float edgeExtend;
    public bool dyedCloth,tintedCloth,plusHosiery;
    public bool plusBody,plusAlbedo;
    public bool mainAlpha;
    public float rimV;
    public float alphaReduction;
    public bool insideFringe,depthFirst;
    public float fringeAlpha;
    public bool clothOverride,linearAlpha,srgbDetail,srgbNormal;
    public float[] captureMaskST,utsCapture;
    public int[] highMaps;
    public float[] highST,highMaskST;
    public float[] steps,feathers,shade2,systemShadow,reflection,dyeST,emissionST,dye2,dye3;
    public bool surface;
    public float normalScale;
    public float[] detailST,linesST,normalST,gradientST,glossST,band,skinShadow,skinGloss,skin,hair,cloth,clothSpec;
    public float[] mod,spec,emission,panner,rimColour,modRim;
    public bool native,balance,unlit,customNormal,sheer,linearMain,paintedCloth,itemMask;
    public InkSettings ink;
}
[Serializable] internal class DrawState {
    public int cull,zTest,src,dst,queue,comp,pass,read,write;
    public int @ref;
}
[Serializable] internal class Surface {
    public DrawState draw;
    public AlignedSettings aligned;
    public WardrobeOverride replacement,portrait;
    public int edits;
    public int[] bodyMasks;
    [NonSerialized] public RenderTexture layeredMask;
    public int kind,eye,main,detail,mask,garmentBit,under,over,gradient,gloss,glintA,glintB;
    public float opacity,cutoff,order,amount,trim;
    public bool blend,depthWrite,face,iris,copied,sourceCull,meAlbedo;
    public string name,alignedReason;
    public float[] color,shadow,channels,uv,root,tip,glintColorA,glintColorB;
    public int gazeSide,irisProfile;
    public float tilt;
    public float[] highlightA,highlightB;
    public float[] glintY,expressionST;
}
[Serializable] internal class RigJoint { public string name; public int parent; }
[Serializable] internal class DrivenJoint { public int index,driver; }
[Serializable] internal class Sub { public int start,count,material,sourceSlot; }
[Serializable] internal class Part {
    public bool cast,receive;
    public ShapeData[] shapes;
    public string name,bundle,prefab,role,instance;
    public int slot,eyeLayer;
    public int[] bones,eyeChannels,skinChannels;
    public Sub[] groups;
    public int bind,count,position,normal,uv,uv2,skin,weight,indices,indexCount,tangent;
}
#pragma warning restore 0649

internal sealed partial class Actor: IDisposable {
    public Component identity;
    public bool fileBound,reloadConfirmed,coordinateConfirmed;
    public readonly string extensionFile;
    public SavedPluginRecords extensions;
    public string selectedPath,cardSurface;
    public int look=7;
    public ExpressionRig face;
    public NativeWardrobe wardrobe;
    public readonly WardrobeShaders programs;
    public NativePortrait portrait;
    public NativeHair hair,garments;
    public NativeBody body;
    bool resumeHair;
    public void Suspend(){
        resumeHair=hair?.running==true;
        if(resumeHair)hair.Enable(false);
        root.SetActive(false);
    }
    public void Resume(bool live){
        if(live||resumeHair)hair?.Enable(true);
    }
    public Texture2D ramp;
    Texture2D defaultRamp;
    Texture2D[] rampOptions;
    Texture2D LightRamp(int id){
        if(id<0||id>=data.textures.Length)return null;
        var tex=Texture(id,null);
        tex.wrapMode=TextureWrapMode.Clamp;
        tex.filterMode=FilterMode.Bilinear;
        return tex;
    }
    // Only replace inherited maps. Explicit material ramps and the trim
    // texture keep their original sampling and MaterialEditor overrides.
    public bool SelectRamp(int index,bool refresh){
        var next=rampOptions!=null&&index>=0&&index<rampOptions.Length?rampOptions[index]:defaultRamp;
        if(!next)next=defaultRamp;
        bool changed=next!=ramp;
        if(!next||(!changed&&!refresh))return false;
        void Bind(Material m){
            if(!m||m.shader.name!="Onion/AlignedToon")return;
            var map=m.GetTexture("_Ramp");
            if(map==defaultRamp||map==ramp)m.SetTexture("_Ramp",next);
        }
        for(int i=0;i<surfaces.Length;i++)
            if(data.materials[i].aligned?.ramp==data.lighting.ramp)Bind(surfaces[i]);
        foreach(var item in draftResources)if(item is Material m)Bind(m);
        ramp=next;
        return changed;
    }
    public readonly GameObject root=new GameObject("Card");
    public readonly SceneData data;
    public readonly Vector3 center;
    public int triangles, images;
    readonly List<Obj> owned=new List<Obj>();
    readonly Dictionary<int,Texture2D> maps=new Dictionary<int,Texture2D>();
    readonly Transform[] bones;
    readonly Material[] surfaces;
    public readonly List<SkinnedMeshRenderer> parts=new List<SkinnedMeshRenderer>();
    public Transform Joint(int i)=>bones[i];
    readonly float[] track;
    byte[] buffer;
    T Keep<T>(T resource) where T:Obj {owned.Add(resource);return resource;}
    static void Require(bool ok) { if(!ok)throw new InvalidDataException("Invalid preview scene"); }
    float[] Floats(int offset,int count) {
        Require(offset>=0 && count>=0 && offset<=buffer.Length-4L*count);
        var v=new float[count];Buffer.BlockCopy(buffer,offset,v,0,count*4);return v;
    }
    static Vector3 V(float[] v,int o=0){return new Vector3(v[o],v[o+1],v[o+2]);}
    static Quaternion Q(float[] v,int o){return new Quaternion(v[o],v[o+1],v[o+2],v[o+3]);}

    public int pluginValues;
    public Texture2D Map(int id)=>maps.TryGetValue(id,out var t)?t:null;
    // Legacy KK forward passes unpack the tangent normal from alpha and green.
    // The 2022 fallback has alpha=1, tilting the entire surface to one side.
    Texture2D neutralNormal;
    // Apply after original maps and edits. Inspect the actual shader rather
    // than guessing which texture a custom shader uses for its second normal.
    public void FillLegacyNormals(Material material){
        if(data.game!="kk")return;
        var program=material.shader;
        for(int i=0;i<program.GetPropertyCount();i++){
            if(program.GetPropertyType(i)!=UnityEngine.Rendering.ShaderPropertyType.Texture||
               program.GetPropertyTextureDimension(i)!=UnityEngine.Rendering.TextureDimension.Tex2D||
               program.GetPropertyTextureDefaultName(i)!="bump")continue;
            if(program.GetPropertyName(i)=="_NormalMapForMatCap")continue;
            int id=program.GetPropertyNameId(i);
            if(!material.GetTexture(id))material.SetTexture(id,LegacyNeutralNormal());
        }
    }
    Texture2D LegacyNeutralNormal(){
        if(!neutralNormal){
            neutralNormal=Keep(new Texture2D(1,1,TextureFormat.RGBAHalf,false,true){name="Onion flat AG"});
            neutralNormal.SetPixel(0,0,new Color(1,.5f,1,.5f));
            neutralNormal.Apply(false,true);
        }
        return neutralNormal;
    }
    // Native shaders expect sRGB colour textures. Keep masks and linear
    // atlases raw, including the explicit decoders in AlignedToon.
    readonly Dictionary<int,Texture2D> colourMaps=new Dictionary<int,Texture2D>();
    public Texture2D Albedo(int id,bool linear=false){
        var raw=Map(id);
        // UnityFS linear maps have already been decoded. They are distinct
        // from legacy PNGs with a gAMA hint, even with identical pixels.
        if(!raw||linear||data.textures[id].linearSource||QualitySettings.activeColorSpace!=ColorSpace.Linear)return raw;
        if(colourMaps.TryGetValue(id,out var colour))return colour;
        colour=Keep(new Texture2D(raw.width,raw.height,raw.format,raw.mipmapCount>1,false){
            wrapModeU=raw.wrapModeU,wrapModeV=raw.wrapModeV,anisoLevel=raw.anisoLevel,filterMode=raw.filterMode,mipMapBias=raw.mipMapBias});
        colour.Apply(false,true);
        Graphics.CopyTexture(raw,colour);
        colourMaps[id]=colour;
        return colour;
    }
    PreviewPlayer.TextureFeed feed;
    // One player handoff, built-in adapters only. prepare.mjs derives the
    // key from the exact PNG bytes, sampler and linear-source flag. Never
    // reuse editable textures, live materials or legacy gamma variants.
    internal sealed class Uploads : IDisposable {
        static (TextureWrapMode,TextureWrapMode,FilterMode,int,float) Sampler(Texture2D img)=>
            (img.wrapModeU,img.wrapModeV,img.filterMode,img.anisoLevel,img.mipMapBias);
        sealed class Entry {
            public (TextureWrapMode,TextureWrapMode,FilterMode,int,float) sampler;
            public Texture2D image;
            public uint version;
        }
        readonly Dictionary<string,Entry> rows=new Dictionary<string,Entry>();
        readonly int limit=(SystemInfo.graphicsMemorySize>=8192&&SystemInfo.systemMemorySize>=16384?128:
            SystemInfo.graphicsMemorySize>=6144?40:16)<<20;
        int pixels;
        public int hits;
        public void Remember(ImageData e,Texture2D image){
            int n=image.width*image.height;
            if(e.uploadKey?.Length!=64||rows.Count>=128||pixels+n>limit||image.isReadable||rows.ContainsKey(e.uploadKey))return;
            rows.Add(e.uploadKey,new Entry{image=image,version=image.updateCount,sampler=Sampler(image)});
            pixels+=n;
        }
        public void Detach(List<Obj> owned){
            foreach(var item in new List<KeyValuePair<string,Entry>>(rows)){
                var row=item.Value;
                if(!row.image||row.image.updateCount!=row.version||!owned.Remove(row.image))rows.Remove(item.Key);
            }
        }
        public void Retain(ImageData[] textures){
            if(rows.Count==0)return;
            var needed=new HashSet<string>();
            foreach(var e in textures)if(e?.uploadKey!=null)needed.Add(e.uploadKey);
            foreach(string key in new List<string>(rows.Keys)){
                if(needed.Contains(key))continue;
                if(rows[key].image)Obj.Destroy(rows[key].image);
                rows.Remove(key);
            }
        }
        public Texture2D Take(ImageData e,bool mip){
            if(e.uploadKey==null||!rows.TryGetValue(e.uploadKey,out var row))return null;
            var img=row.image;
            var dims=OutputSize(e.width,e.height);
            if(!img||img.updateCount!=row.version||img.width!=dims.x||img.height!=dims.y||
               (img.mipmapCount>1)!=mip)return null;
            (img.wrapModeU,img.wrapModeV,img.filterMode,img.anisoLevel,img.mipMapBias)=row.sampler;
            rows.Remove(e.uploadKey);
            return img;
        }
        public bool HasItems=>rows.Count>0;
        public void Clear(){
            foreach(var row in rows.Values)if(row.image)Obj.Destroy(row.image);
            rows.Clear();pixels=0;
        }
        public void Dispose()=>Clear();
    }
    public Uploads DetachUploads(){
        var saved=uploads;
        saved?.Detach(owned);
        uploads=null;
        return saved;
    }
    Uploads previous;
    Uploads uploads;
    public Actor(string dir,Shader shader,PluginLab plugins=null,PreviewPlayer.TextureFeed feed=null,Uploads previous=null) {
        this.feed=feed;
        this.previous=previous;
        if(previous!=null)uploads=new Uploads();
        programs=plugins?.wardrobeShaders;
        extensionFile=Path.Combine(dir,"extensions.json");
        var timer=Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1"?System.Diagnostics.Stopwatch.StartNew():null;
        try {
            Require(new FileInfo(Path.Combine(dir,"scene.json")).Length<16<<20);
            data=JsonUtility.FromJson<SceneData>(File.ReadAllText(Path.Combine(dir,"scene.json")));
            Require(data.format==2 && data.bytes>0 && data.bytes<=512<<20 && data.boneCount>0 && data.boneCount<=8192 &&
                data.duration>0 && data.frames>=2 && data.frames<=480 && data.meshes.Length<=2048 && data.materials.Length<=4096);
            root.name=data.title;
            center=V(data.center);
            var file=Path.Combine(dir,"scene.bin");
            Require(new FileInfo(file).Length==data.bytes);
            buffer=File.ReadAllBytes(file);
            track=Floats(data.clip,data.frames*data.boneCount*10);
            bones=BuildSkeleton();
            InitShoes();
            Animate(0);
            long rigMs=timer?.ElapsedMilliseconds??0;
            previous?.Retain(data.textures);
            PrepareLegacyColors();
            surfaces=Array.ConvertAll(data.materials,m=>MakeMaterial(m,shader));
            if(data.recovery?.edits!=null)foreach(var edit in data.recovery.edits){
                if(edit.map<0)continue;
                try{Texture(edit.map,null);}
                catch(Exception e){Debug.LogWarning("TOP optional texture "+e.Message);}
            }
            if(plugins!=null&&!plugins.Supports(data.game))plugins=null;
            if(plugins?.materialReady==true){
                foreach(var surface in data.materials){
                    var desc=surface.replacement?.maps!=null?surface.replacement:surface.portrait;
                    if(desc?.maps==null)continue;
                    foreach(var extra in desc.maps){
                        try{Texture(extra.index,null);}
                        catch(Exception e){Debug.LogWarning("WARDROBE map unavailable "+extra.name+" "+e.Message);}
                    }
                }
            }
            pluginValues=plugins?.ApplyCard(surfaces,data.materials)??0;
            if(data.lighting!=null && data.lighting.ramp>=0){
                defaultRamp=ramp=LightRamp(data.lighting.ramp);
                if(data.lighting.ramps!=null)rampOptions=Array.ConvertAll(data.lighting.ramps,LightRamp);
            }
            if(data.expressions?.eyes!=null)foreach(var row in data.expressions.eyes)
                if(row.map>=0&&row.map<data.textures.Length&&!string.IsNullOrEmpty(row.pose))
                    Texture(row.map,null);
            face=new ExpressionRig(data.expressions);
            long materialMs=timer?.ElapsedMilliseconds??0;
            foreach(var part in data.meshes) MakePart(part,surfaces);
            long meshMs=timer?.ElapsedMilliseconds??0;
            face.Update(0,false);
            InitEyeLayers();
            if(plugins?.wardrobeShaders!=null)portrait=new NativePortrait(this,plugins);
            if(data.hairChains?.Length>0)hair=plugins?.AttachChains(data,bones,data.hairChains,"hair");
            if(data.garmentChains?.Length>0)garments=plugins?.AttachChains(data,bones,data.garmentChains,"clothes");
            if(data.bodyDynamics?.Length>0)body=plugins?.AttachBody(data,bones);
            images=maps.Count;
            if(timer!=null)Debug.Log($"ACTOR_MS rig={rigMs} materials={materialMs-rigMs} mesh={meshMs-materialMs} adapters={timer.ElapsedMilliseconds-meshMs} images={images} prepared={feed?.used??0} reused={uploads?.hits??0}");
            this.feed=null;
            this.previous=null;
            buffer=null;
        } catch { Dispose(); throw; }
    }
    // KK 5.6 and KKS 2019 decode tagged linear card PNGs with legacy gamma
    // before sampling. The same PNG can also be used as a raw data mask.
    // Give the colour view its own cache key while sharing the encoded bytes.
    int legacyStart;
    void PrepareLegacyColors(){
        legacyStart=data.textures.Length;
        List<ImageData> images=null;
        var remap=new Dictionary<int,int>();
        foreach(var s in data.materials){
            if(s.main<0||s.aligned?.linearMain!=true)continue;
            Require(s.main<legacyStart);
            if(!remap.TryGetValue(s.main,out int id)){
                images??=new List<ImageData>(data.textures);
                id=images.Count;
                remap.Add(s.main,id);
                images.Add(data.textures[s.main]);
            }
            s.main=id;
            s.aligned.linearMain=false;
        }
        if(images!=null){
            data.textures=images.ToArray();
            Debug.Log("PNG legacy colour views="+remap.Count);
        }
    }
    static bool LoadTexture(Texture2D image,byte[] data,bool legacy){
        if(!legacy)return ImageConversion.LoadImage(image,data,true);
        bool previous=ImageConversion.EnableLegacyPngGammaRuntimeLoadBehavior;
        try{
            ImageConversion.EnableLegacyPngGammaRuntimeLoadBehavior=true;
            return ImageConversion.LoadImage(image,data,true);
        }finally{
            ImageConversion.EnableLegacyPngGammaRuntimeLoadBehavior=previous;
        }
    }
    static Vector2Int OutputSize(int w,int h){
        float ratio=Math.Min(1f,2048f/Math.Max(w,h));
        return new Vector2Int(Math.Max(1,(int)(w*ratio)),Math.Max(1,(int)(h*ratio)));
    }
    // Preloads and normal loads use exactly the same colour space, GPU
    // reduction and mip levels. Only the reduced texture survives the upload.
    internal static Texture2D DecodeTexture(byte[] raw,int w,int h,bool mipmaps,bool legacy){
        var dims=OutputSize(w,h);
        bool reduce=dims.x!=w||dims.y!=h;
        var img=new Texture2D(2,2,TextureFormat.RGBA32,!reduce&&mipmaps,true);
        try{
            Require(LoadTexture(img,raw,legacy)&&img.width==w&&img.height==h);
            if(!reduce)return img;
            var rt=RenderTexture.GetTemporary(dims.x,dims.y,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
            var before=RenderTexture.active;
            Texture2D small=null;
            try{
                Graphics.Blit(img,rt);
                RenderTexture.active=rt;
                small=new Texture2D(rt.width,rt.height,TextureFormat.RGBA32,mipmaps,true);
                small.ReadPixels(new Rect(0,0,rt.width,rt.height),0,0,false);
                small.Apply(true,true);
                Obj.Destroy(img);
                return small;
            }catch{if(small)Obj.Destroy(small);throw;}
            finally{RenderTexture.active=before;RenderTexture.ReleaseTemporary(rt);}
        }catch{Obj.Destroy(img);throw;}
    }
    Texture2D Texture(int id,Texture2D fallback){
        if(id<0)return fallback;
        if(maps.TryGetValue(id,out var old))return old;
        var e=data.textures[id];
        Require(e.offset>=0 && e.size>=24 && e.offset<=buffer.Length-e.size && e.width>0 && e.height>0 && (long)e.width*e.height<=33554432);
        int dimension(int n){int i=e.offset+n;return (buffer[i]<<24)|(buffer[i+1]<<16)|(buffer[i+2]<<8)|buffer[i+3];}
        Require(buffer[e.offset]==137 && buffer[e.offset+1]==80 && dimension(16)==e.width && dimension(20)==e.height);
        bool mipmaps=!e.authored||e.sampler.mipmaps;
        bool common=id<legacyStart&&e.width*e.height>=65536;
        var img=common?previous?.Take(e,mipmaps):null;
        if(img)uploads.hits++;
        if(common&&!img)img=feed?.Take(buffer,e,mipmaps);
        try {
            if(!img){
                byte[] raw=new byte[e.size];Buffer.BlockCopy(buffer,e.offset,raw,0,e.size);
                img=DecodeTexture(raw,e.width,e.height,mipmaps,id>=legacyStart);
            }
            Keep(img);
            if(e.authored)e.sampler.Apply(img);
            else{
                img.anisoLevel=4;
                // ME supplies a base level, so Unity synthesizes the entire
                // mip chain. A small bias keeps fine fabric and lash detail
                // through downsampling without overriding authored samplers.
                if(img.mipmapCount>1&&Math.Max(img.width,img.height)>=1024){
                    img.filterMode=FilterMode.Trilinear;
                    img.mipMapBias=-.65f;
                }
            }
            if(common)uploads?.Remember(e,img);
            maps.Add(id,img);return img;
        }catch{Obj.Destroy(img);throw;}
    }
    Material maskMultiply;
    // The first mask keeps its original RG channels. Additional garment
    // masks are scalar visibility maps. Rebuild only on a clothing toggle.
    public Texture CombinedMask(Surface s,int hidden){
        if(!s.layeredMask||!maskMultiply)return null;
        var old=RenderTexture.active;
        try{
            RenderTexture.active=s.layeredMask;
            GL.Clear(false,true,Color.white);
            if((s.garmentBit&hidden)==0)Graphics.Blit(Map(s.mask),s.layeredMask,maskMultiply);
            for(int i=0;i<s.bodyMasks.Length;i+=2){
                var map=Map(s.bodyMasks[i+1]);
                if(map&&(s.bodyMasks[i]&hidden)==0)Graphics.Blit(map,s.layeredMask,maskMultiply);
            }
        }finally{RenderTexture.active=old;}
        return s.layeredMask;
    }
    Material MakeMaterial(Surface s,Shader shader,bool draft=false){
        var m=new Material(shader){name=s.name};
        if(draft)draftResources.Add(m);else Keep(m);
        m.SetTexture("_MainTex",Texture(s.main,Texture2D.whiteTexture));
        m.SetTextureScale("_MainTex",new Vector2(s.uv[0],s.uv[1]));
        m.SetTextureOffset("_MainTex",new Vector2(s.uv[2],s.uv[3]));
        var primaryMask=Texture(s.mask,Texture2D.whiteTexture);
        m.SetTexture("_Mask",primaryMask);
        if(!draft&&s.mask>=0&&s.bodyMasks?.Length>0&&!s.layeredMask){
            Require(s.bodyMasks.Length<=18&&s.bodyMasks.Length%2==0);
            int w=primaryMask.width,h=primaryMask.height;
            for(int i=1;i<s.bodyMasks.Length;i+=2){
                var extra=Texture(s.bodyMasks[i],Texture2D.whiteTexture);
                w=Math.Max(w,extra.width);h=Math.Max(h,extra.height);
            }
            var multiply=Resources.Load<Shader>("GarmentMask");
            if(multiply&&multiply.isSupported){
                if(!maskMultiply)maskMultiply=Keep(new Material(multiply));
                var rt=Keep(new RenderTexture(Math.Min(w,2048),Math.Min(h,2048),0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear));
                if(rt.Create())s.layeredMask=rt;
            }
        }
        var detail=Texture(s.detail,Texture2D.blackTexture);
        m.SetTexture("_Detail",s.detail>=0&&s.aligned?.srgbDetail==true?Albedo(s.detail):detail);
        m.SetTexture("_Under",Texture(s.under,Texture2D.blackTexture));
        m.SetTexture("_Over",Texture(s.over,Texture2D.blackTexture));
        m.SetTexture("_Gradient",Texture(s.gradient,Texture2D.blackTexture));
        m.SetTexture("_Gloss",Texture(s.gloss,Texture2D.blackTexture));
        m.SetTexture("_GlintA",Texture(s.glintA,Texture2D.blackTexture));
        m.SetTexture("_GlintB",Texture(s.glintB,Texture2D.blackTexture));
        m.SetVector("_GlintColorA",s.glintA<0?Vector3.zero:V(s.glintColorA));
        m.SetVector("_GlintColorB",s.glintB<0?Vector3.zero:V(s.glintColorB));
        m.SetFloat("_Iris",s.iris?1:0);
        if(shader.name=="Onion/AlignedToon"){
            m.SetFloat("_GazeSide",s.gazeSide);
            if(data.game=="kk"&&s.irisProfile>0){
                m.SetVector("_IrisProfile",new Vector4(s.irisProfile,s.tilt,s.glintA>=0?1:0,s.glintB>=0?1:0));
                Vector4 Color4(float[] c)=>c?.Length==4?new Vector4(c[0],c[1],c[2],c[3]):Vector4.zero;
                m.SetVector("_HighlightA",Color4(s.highlightA));
                m.SetVector("_HighlightB",Color4(s.highlightB));
            }
            if(s.glintY?.Length==2)m.SetVector("_GlintY",new Vector4(s.glintY[0],s.glintY[1],0,0));
        }
        m.SetFloat("_Custom",s.order!=0||s.copied?1:0);
        m.SetVector("_Channels",new Vector4(s.channels[0],s.channels[1],0,0));
        m.SetColor("_Color",new Color(s.color[0],s.color[1],s.color[2],1));
        m.SetFloat("_alpha",s.opacity);
        m.SetVector("_Root",V(s.root));m.SetVector("_Tip",V(s.tip));
        m.SetColor("_ShadowColor",new Color(s.shadow[0],s.shadow[1],s.shadow[2],1));
        m.SetFloat("_UnderOn",s.under<0?0:1);m.SetFloat("_OverOn",s.over<0?0:1);
        m.SetFloat("_Face",s.face?1:0);m.SetFloat("_Lash",s.name.Contains("eyeline")?1:0);
        m.SetFloat("_Kind",s.kind);m.SetFloat("_Trim",s.trim);
        m.SetFloat("_Cut",s.cutoff);m.SetFloat("_Amount",s.amount);
        m.SetInt("_ZWrite",s.depthWrite && s.eye!=2?1:0);
        if((s.copied&&!s.depthWrite)||s.name.Contains("emblem"))m.SetFloat("_Offset",-1);
        else if(s.kind==2&&!s.face)m.SetFloat("_Offset",1);
        m.renderQueue=s.blend?Mathf.Clamp(3000+(int)(s.order*100),3000,3900):2000;
        if(s.eye!=0){
            m.SetInt("_Ref",1);m.renderQueue=2440+s.eye;
            if(s.eye==1)m.SetInt("_Pass",(int)StencilOp.Replace);
            else {m.SetInt("_Comp",(int)CompareFunction.Equal);m.SetInt("_ZTest",(int)CompareFunction.Always);}
        }
        if(shader.name=="Onion/AlignedToon")SetAligned(m,s);
        return m;
    }
    void SetAligned(Material m,Surface s){
        m.SetFloat("_OpEyeSurface",data.game=="kk"&&(s.eye!=0||s.gazeSide!=0)?1:0);
        if(s.draw!=null){
            var d=s.draw;
            m.renderQueue=Mathf.Clamp(d.queue,1000,5000);
            m.SetInt("_Cull",Mathf.Clamp(d.cull,0,2));
            m.SetInt("_ZTest",Mathf.Clamp(d.zTest,0,8));
            m.SetInt("_Src",Mathf.Clamp(d.src,0,10));
            m.SetInt("_Dst",Mathf.Clamp(d.dst,0,10));
            m.SetInt("_Ref",d.@ref&255);
            m.SetInt("_Comp",Mathf.Clamp(d.comp,0,8));
            m.SetInt("_Pass",Mathf.Clamp(d.pass,0,7));
            m.SetInt("_ReadMask",d.read&255);
            m.SetInt("_WriteMask",d.write&255);
        }
        var a=s.aligned;
        if(a==null)throw new InvalidDataException("请更新预览组件并重新转换角色卡");
        m.SetVector("_OverlayParams",new Vector4(a.clothOverride?1:0,a.linearAlpha?1:0,1-Mathf.Clamp01(a.alphaReduction),0));
        m.SetFloat("_OpFringeAlpha",a.insideFringe?Mathf.Clamp01(a.fringeAlpha):-1);
        m.SetFloat("_OpDepthFirst",a.depthFirst?1:0);
        if(a.shellOffset!=0){
            m.SetFloat("_OpShellOffset",Mathf.Clamp(a.shellOffset,-.03f,.03f));
            m.SetFloat("_Offset",0);
        }
        bool emblem=data.game=="kk"&&s.replacement?.shader=="Shader Forge/main_emblem_clothes";
        m.SetFloat("_OpEmblem",emblem?1:0);
        if(emblem){
            m.SetInt("_Cull",2);
            m.SetFloat("_Cut",Mathf.Pow(.5f,1f/.3f));
        }
        Vector4 Vec(float[] f)=>f==null||f.Length<3?Vector4.zero:new Vector4(f[0],f[1],f[2],f.Length>3?f[3]:0);
        void MapUV(string prop,float[] uv){
            m.SetTextureScale(prop,new Vector2(uv[0],uv[1]));
            m.SetTextureOffset(prop,new Vector2(uv[2],uv[3]));
        }
        m.SetTexture("_Ramp",Texture(a.ramp,Texture2D.whiteTexture));
        m.SetTexture("_TrimRamp",Texture(a.trimRamp,Texture2D.whiteTexture));
        m.SetTexture("_Lines",Texture(a.lines,Texture2D.blackTexture));
        m.SetTexture("_NormalTex",Texture(a.normal,Texture2D.normalTexture));
        m.SetFloat("_SrgbNormal",a.srgbNormal?1:0);
        MapUV("_NormalTex",a.normalST);MapUV("_Detail",a.detailST);MapUV("_Lines",a.linesST);
        MapUV("_Gradient",a.gradientST);MapUV("_Gloss",a.glossST);
        m.SetVector("_Band",Vec(a.band));
        m.SetFloat("_EdgeExtend",a.edgeExtend);
        m.SetFloat("_DyedCloth",a.dyedCloth?1:0);
        m.SetFloat("_TintedCloth",a.tintedCloth?1:0);
        m.SetVector("_Maps",new Vector4(a.ramp>=0?1:0,a.trimRamp>=0?1:0,a.normal>=0?a.normalScale:0,a.customNormal?1:0));
        m.SetVector("_Flags",new Vector4(a.native?1:0,a.balance?1:0,a.unlit?1:0,s.blend?1:0));
        m.SetFloat("_LinearMain",a.linearMain?1:0);
        m.SetFloat("_StockGloss",a.stockGloss?1:0);
        m.SetFloat("_Sheer",a.sheer?1:0);
        m.SetFloat("_PlusHosiery",a.plusHosiery?1:0);
        m.SetFloat("_PlusBody",a.plusBody?1:0);
        m.SetFloat("_PlusAlbedo",a.plusAlbedo?1:0);
        m.SetFloat("_PaintedCloth",a.paintedCloth?1:0);
        m.SetFloat("_AlphaRimV",a.mainAlpha?Mathf.Clamp01(a.rimV):-1f);
        m.SetVector("_Skin",Vec(a.skin));m.SetVector("_SkinShadow",Vec(a.skinShadow));
        m.SetVector("_SkinGloss",Vec(a.skinGloss));m.SetVector("_Hair",Vec(a.hair));
        m.SetVector("_Cloth",Vec(a.cloth));m.SetVector("_ClothSpec",Vec(a.clothSpec));
        m.SetVector("_Ink",Vec(a.ink?.colour));m.SetFloat("_InkWidth",a.ink?.width??0);
        m.SetFloat("_MaskInk",a.ink?.masked==true?1:0);
        m.SetFloat("_DyeInk",a.ink?.dyed==true?1:0);
        m.SetVector("_Mod",Vec(a.mod));m.SetVector("_ModSpec",Vec(a.spec));
        m.SetVector("_EmissionTint",Vec(a.emission));m.SetVector("_RimColour",Vec(a.rimColour));
        var motion=Vec(a.panner);motion.w=a.panner?.Length==3?1:0;m.SetVector("_Panner",motion);
        if(a.steps?.Length==2&&a.feathers?.Length==2)
            m.SetVector("_UTS",new Vector4(a.steps[0],a.steps[1],a.feathers[0],a.feathers[1]));
        m.SetVector("_Shade2",Vec(a.shade2));
        if(a.systemShadow?.Length==2)m.SetVector("_SystemShadow",new Vector4(a.systemShadow[0],a.systemShadow[1],1,0));
        m.SetVector("_Reflect",Vec(a.reflection));
        if(a.highMaps?.Length==2){
            m.SetTexture("_HighMap",Texture(a.highMaps[0],Texture2D.whiteTexture));
            m.SetTexture("_HighMask",Texture(a.highMaps[1],Texture2D.whiteTexture));
            if(a.highST?.Length==4)MapUV("_HighMap",a.highST);
            if(a.highMaskST?.Length==4)MapUV("_HighMask",a.highMaskST);
        }
        m.SetVector("_UtsCapture",a.utsCapture?.Length==4?Vec(a.utsCapture):new Vector4(1,1,1,-1));
        m.SetVector("_Features",new Vector4(a.surface?1:0,a.capture>=0?1:0,a.dye<0?0:a.itemMask?2:1,a.emissionMap>=0?1:0));
        m.SetTexture("_MatCap",Texture(a.capture,Texture2D.blackTexture));
        m.SetTexture("_MatCapMask",a.maskedCapture?Texture(a.captureMask,Texture2D.whiteTexture):Texture2D.whiteTexture);
        if(a.maskedCapture)MapUV("_MatCapMask",a.captureMaskST);
        m.SetTexture("_DyeTex",Texture(a.dye,Texture2D.blackTexture));
        m.SetTexture("_EmitTex",Texture(a.emissionMap,Texture2D.blackTexture));
        m.SetVector("_Dye2",Vec(a.dye2));m.SetVector("_Dye3",Vec(a.dye3));
        MapUV("_DyeTex",a.dyeST);MapUV("_EmitTex",a.emissionST);
        var rim=Vec(a.modRim);rim.w=a.mod?.Length==4?1:0;m.SetVector("_ModRim",rim);
    }
    void MakePart(Part p,Material[] surfaces){
        Require(p.count>0 && p.count<=2000000 && p.indexCount>0 && p.indexCount<=12000000 && p.bones.Length>0 && p.bones.Length<=8192);
        var mesh=Keep(new Mesh{name=p.name,indexFormat=IndexFormat.UInt32});
        Vector3[] Positions(int off){
            var src=Floats(off,p.count*3);var dst=new Vector3[p.count];
            for(int i=0;i<p.count;i++) dst[i]=new Vector3(src[i*3],src[i*3+1],-src[i*3+2]);
            return dst;
        }
        Vector2[] UV(int off){
            var dst=new Vector2[p.count];if(off<0)return dst;
            var src=Floats(off,p.count*2);
            for(int i=0;i<p.count;i++)dst[i]=new Vector2(src[2*i],src[2*i+1]);
            return dst;
        }
        mesh.vertices=Positions(p.position);
        if(p.normal>=0)mesh.normals=Positions(p.normal);
        mesh.uv=UV(p.uv);if(p.uv2>=0)mesh.uv2=UV(p.uv2);
        if(p.skinChannels?.Length==2){
            // Skin detail maps use local UV islands. A copied garment
            // patch with no nail UV must not implicitly sample its atlas.
            if(p.uv2<0)mesh.uv2=UV(-1);
            mesh.uv3=UV(p.skinChannels[0]);mesh.uv4=UV(p.skinChannels[1]);
        }
        if(p.eyeChannels!=null&&p.eyeChannels.Length>=2){
            mesh.uv2=UV(p.eyeChannels[0]);mesh.uv3=UV(p.eyeChannels[1]);
        }else if(Array.Exists(p.groups,g=>data.materials[g.material].irisProfile>0)){
            // Unavailable channels must not sample (0,0) across the eye.
            mesh.uv2=mesh.uv;mesh.uv3=mesh.uv;
        }
        if(Array.Exists(p.groups,g=>data.materials[g.material].gazeSide!=0))
            mesh.uv4=p.eyeChannels?.Length==3?UV(p.eyeChannels[2]):mesh.uv;
        var weights=new BoneWeight[p.count];
        if(p.skin>=0){
            float[] ids=Floats(p.skin,p.count*4),w=Floats(p.weight,p.count*4);
            int id(int k){int x=(int)ids[k];Require(x>=0 && x<p.bones.Length);return x;}
            for(int i=0;i<p.count;i++){
                int j=i*4;
                weights[i]=new BoneWeight{boneIndex0=id(j),boneIndex1=id(j+1),boneIndex2=id(j+2),boneIndex3=id(j+3),
                    weight0=w[j],weight1=w[j+1],weight2=w[j+2],weight3=w[j+3]};
            }
        }else for(int i=0;i<p.count;i++)weights[i].weight0=1;
        mesh.boneWeights=weights;
        var matrices=new Matrix4x4[p.bones.Length];var bind=Floats(p.bind,p.bones.Length*16);
        // Three to Unity: reflect Z on both sides of each bind matrix.
        for(int i=0;i<matrices.Length;i++)for(int n=0;n<16;n++)
            matrices[i][n]=bind[i*16+n]*((n%4==2)^(n/4==2)?-1:1);
        WarpShoes(p,matrices);
        mesh.bindposes=matrices;
        var idx=new int[p.indexCount];Buffer.BlockCopy(buffer,p.indices,idx,0,p.indexCount*4);
        // Reflecting the Z axis reverses triangle winding. The preview shader
        // is double sided, but the game's one-sided passes depend on it.
        bool garment=!string.IsNullOrEmpty(p.bundle)||Array.Exists(p.groups,g=>data.materials[g.material].sourceCull||!string.IsNullOrEmpty(data.materials[g.material].replacement?.shader)||!string.IsNullOrEmpty(data.materials[g.material].portrait?.shader));
        if(garment)for(int k=0;k+2<idx.Length;k+=3)(idx[k+1],idx[k+2])=(idx[k+2],idx[k+1]);
        mesh.subMeshCount=p.groups.Length;
        var mats=new Material[p.groups.Length];
        for(int j=0;j<p.groups.Length;j++){
            var sub=p.groups[j]; Require(sub.start>=0 && sub.count>=0 && sub.start<=idx.Length-sub.count);
            mats[j]=surfaces[sub.material];
            mesh.SetTriangles(idx,sub.start,sub.count,j,false);
            triangles+=sub.count/3;
        }
        if(p.normal<0)mesh.RecalculateNormals();
        if(data.rig?.Length>0&&p.tangent>=0){
            var values=Floats(p.tangent,p.count*4);
            var tangents=new Vector4[p.count];
            for(int i=0;i<p.count;i++){
                int j=4*i;
                tangents[i]=new Vector4(values[j],values[j+1],-values[j+2],-values[j+3]);
            }
            mesh.tangents=tangents;
        }else if(garment)mesh.RecalculateTangents();
        mesh.RecalculateBounds();
        var go=new GameObject(p.name);
        go.transform.SetParent(Group(p.role,p.slot,true).transform,false);
        var r=go.AddComponent<SkinnedMeshRenderer>();
        parts.Add(r);
        r.quality=SkinQuality.Bone4;r.updateWhenOffscreen=true;
        r.rootBone=root.transform;
        r.bones=Array.ConvertAll(p.bones,i=>bones[i]);
        r.sharedMesh=mesh;r.sharedMaterials=mats;
        if(!string.IsNullOrEmpty(data.emblemBundle)&&p.name.Contains("emblem"))r.enabled=false;
        r.localBounds=new Bounds(center,Vector3.one*6);
        r.shadowCastingMode=ShadowCastingMode.Off;
        if(p.shapes!=null&&p.shapes.Length>0)face.Bind(p.shapes,mesh,r,buffer);
        mesh.UploadMeshData(true);
    }
    // Each layer belongs to this actor. Never edit a shared prefab material.
    readonly List<int> eyeLayers=new List<int>();
    readonly List<(Renderer renderer,int index,Vector4 transform)> pupils=new List<(Renderer,int,Vector4)>();
    readonly MaterialPropertyBlock eyeBlock=new MaterialPropertyBlock();
    ExpressionOption lastEye;
    Material irisPainter;
    readonly Dictionary<Texture,RenderTexture> markedEyes=new Dictionary<Texture,RenderTexture>();
    Texture MarkIris(Texture source,Texture image,Vector4 uv){
        // Some native eye variants don't sample the expression layer.
        // Bake only on selection, retaining the original coverage and gaze.
        if(!irisPainter)irisPainter=Keep(new Material(Resources.Load<Shader>("PortraitMix")));
        if(!markedEyes.TryGetValue(source,out var rt)){
            rt=Keep(new RenderTexture(Math.Min(2048,source.width),Math.Min(2048,source.height),0,
                RenderTextureFormat.ARGB32){useMipMap=true,autoGenerateMips=true,wrapMode=TextureWrapMode.Clamp});
            if(!rt.Create())throw new InvalidOperationException("Expression texture allocation");
            markedEyes[source]=rt;
        }
        irisPainter.SetTexture("_Symbol",image);
        irisPainter.SetFloat("_DrawSymbol",1);
        irisPainter.SetVector("_SymbolUV",uv);
        var previous=RenderTexture.active;
        try{Graphics.Blit(source,rt,irisPainter);}finally{RenderTexture.active=previous;}
        return rt;
    }
    void InitEyeLayers(){
        for(int i=0;i<parts.Count;i++){
            Part p=data.meshes[i];
            if(p.role!="head")continue;
            if(p.eyeLayer!=0)eyeLayers.Add(i);
            for(int j=0;j<p.groups.Length;j++){
                Surface s=data.materials[p.groups[j].material];
                if(s.gazeSide!=0||s.eye==2){
                    var st=s.expressionST;
                    pupils.Add((parts[i],j,st?.Length==4?new Vector4(st[0],st[1],st[2],st[3]):new Vector4(1,1,0,0)));
                }
                if(s.eye!=0){
                    azEyes.Add((parts[i],j,s));
                    if(WardrobeShaders.Profiled(s.replacement?.shader))hasAzEye=true;
                }
                if(p.eyeLayer>0){
                    var mat=surfaces[p.groups[j].material];
                    mat.renderQueue=s.draw!=null&&s.draw.queue>=2450?s.draw.queue:2902;
                    mat.SetInt("_ZWrite",0);
                    mat.SetInt("_Cull",0);
                    mat.SetInt("_Src",5);
                    mat.SetInt("_Dst",10);
                }
            }
        }
    }
    public bool EyeVisible(int index){
        var option=face.CurrentEye;
        int layer=data.meshes[index].eyeLayer;
        if(layer>0)return option!=null&&layer==option.layer&&Map(option.map);
        if(layer<0&&option!=null)return !option.hideBase&&(layer!=-2||!option.hidePupil);
        return true;
    }
    public void ApplyEyeLayers(bool streamed){
        var option=face.CurrentEye;
        if(option==null)return;
        if(!streamed)foreach(int i in eyeLayers)parts[i].enabled=EyeVisible(i);
        if(lastEye==option)return;
        lastEye=option;
        Texture2D image=string.IsNullOrEmpty(option.pose)?null:Map(option.map);
        eyeBlock.Clear();
        bool overlay=image&&option.layer==0;
        foreach(var slot in pupils){
            if(!overlay){slot.renderer.SetPropertyBlock(null,slot.index);continue;}
            var materials=slot.renderer.sharedMaterials;
            if(slot.index>=materials.Length)continue;
            var active=materials[slot.index];
            if(!active)continue;
            eyeBlock.Clear();
            if(active.shader.name=="Onion/AlignedToon"){
                eyeBlock.SetTexture("_expression",image);
                eyeBlock.SetFloat("_exppower",1);
                eyeBlock.SetVector("_expression_ST",slot.transform);
            }else if(active.HasProperty("_MainTex")&&active.GetTexture("_MainTex") is Texture tex){
                var symbol=Albedo(option.map);
                eyeBlock.SetTexture("_MainTex",MarkIris(tex,symbol,slot.transform));
                eyeBlock.SetFloat("_exppower",0);
            }
            slot.renderer.SetPropertyBlock(eyeBlock,slot.index);
        }
        foreach(int i in eyeLayers){
            int layer=data.meshes[i].eyeLayer;
            if(layer<=0||layer!=option.layer||!image)continue;
            eyeBlock.Clear();
            eyeBlock.SetTexture("_MainTex",image);
            var tiles=option.tiles;
            eyeBlock.SetVector("_OpEyeTiles",tiles?.Length==3?new Vector4(tiles[0],tiles[1],tiles[2],1):Vector4.one);
            if(option.motion?.Length==4)eyeBlock.SetVector("_OpEyeAnim",new Vector4(option.motion[0],option.motion[1],option.motion[2],option.motion[3]));
            parts[i].SetPropertyBlock(eyeBlock);
        }
    }
    public void Animate(float seconds){
        float t=Mathf.Repeat(seconds,data.duration)/data.duration*data.frames;
        int f=Mathf.Min((int)t,data.frames-1),a=f*bones.Length*10,b=(f+1)%data.frames*bones.Length*10;
        float u=t-f;
        for(int i=0;i<bones.Length;i++) {
            WriteJoint(i,Vector3.Lerp(V(track,a),V(track,b),u),Quaternion.Slerp(Q(track,a+3),Q(track,b+3),u),
                Vector3.Lerp(V(track,a+7),V(track,b+7),u));
            a+=10;b+=10;
        }
    }
    public void Dispose(){
        azAperture?.Release();
        ClearDrafts();
        if(root)root.SetActive(false);
        extensions?.Dispose();
        wardrobe?.Dispose();
        portrait?.Dispose();
        if(root)Obj.Destroy(root);
        foreach(var r in owned)if(r)Obj.Destroy(r);
        owned.Clear();maps.Clear();buffer=null;
    }
}
