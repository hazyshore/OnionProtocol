using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.Rendering;
using Obj=UnityEngine.Object;

// Read materials only. No prefab is instantiated. Keep the bundle alive
// while any actor references its shaders, normal maps or detail textures.
internal sealed partial class NativeWardrobe:IDisposable {
    sealed class Package {
        public int refs;
        public AssetBundle bundle;
        public string[] names;
    }
    sealed class Pair {
        public Renderer renderer;
        public int slot;
        public bool custom,recovered,profiled,skin;
        public Material original,stock,coverage,contactDepth;
        public Texture raw;
        public float spec;
        public RenderTexture adjusted;
    }
    static readonly Dictionary<string,Package> pool=new Dictionary<string,Package>(StringComparer.OrdinalIgnoreCase);
    readonly HashSet<string> leases=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    readonly List<Pair> pairs=new List<Pair>();
    CommandBuffer coverageCommands,contactCommands;
    readonly List<Material> liveSlots=new List<Material>();
    readonly List<Pair> coveragePairs=new List<Pair>();
    readonly List<Pair> contactPairs=new List<Pair>();
    // The replacement camera only sees RenderType=Opaque. KKUTS uses
    // TransparentCutout even on solid cloth, exposing the layer underneath
    // to contact shading. Replay the cutout into depth only, never into RGB.
    void AddContactDepth(Pair pair,Surface s){
        if(s.replacement.shader!="KKUTS"||s.blend||!s.depthWrite||s.opacity!=1||s.mask>=0||
           s.draw?.zTest!=4||s.draw.comp!=8||s.draw.write!=0||pair.stock.renderQueue>2500||
           s.replacement.maps?.Any(v=>v.name=="_AlphaMask"||v.name=="_ClippingMask")==true)return;
        var shader=Resources.Load<Shader>("SurfaceDepth");
        if(!shader||!shader.isSupported)return;
        var m=pair.stock;
        var depth=pair.contactDepth=new Material(shader){mainTexture=pair.adjusted,
            mainTextureScale=m.mainTextureScale,mainTextureOffset=m.mainTextureOffset};
        depth.SetFloat("_Cut",s.cutoff);
        depth.SetInt("_Cull",s.draw.cull);
        contactPairs.Add(pair);
    }
    public CommandBuffer ContactDepth(){
        if(contactPairs.Count==0)return null;
        contactCommands??=new CommandBuffer{name="Native garment contact depth"};
        contactCommands.Clear();
        foreach(var pair in contactPairs){
            var view=pair.renderer;
            if(!view||!view.enabled||!view.gameObject.activeInHierarchy||view.shadowCastingMode==ShadowCastingMode.ShadowsOnly)continue;
            view.GetSharedMaterials(liveSlots);
            if(pair.slot>=liveSlots.Count)continue;
            var m=liveSlots[pair.slot];
            if(!m||m.shader!=pair.stock.shader||m.mainTexture!=pair.adjusted)continue;
            contactCommands.DrawRenderer(view,pair.contactDepth,pair.slot,0);
        }
        return contactCommands;
    }
    bool earlyBlend;
    // Native cloth at queues <= 2500 can lower destination alpha before
    // BeforeForwardAlpha takes its snapshot. Replay only visible opaque
    // body silhouettes, preserving the already blended RGB.
    void RestoreBodyCoverage(Actor actor){
        for(int i=0;i<actor.parts.Count;i++){
            var part=actor.data.meshes[i];
            if(part.role!="body")continue;
            var view=actor.parts[i];
            if(!view||!view.enabled||!view.gameObject.activeInHierarchy||view.shadowCastingMode==ShadowCastingMode.ShadowsOnly)continue;
            view.GetSharedMaterials(liveSlots);
            for(int j=0;j<Math.Min(part.groups.Length,liveSlots.Count);j++){
                var s=actor.data.materials[part.groups[j].material];
                var m=liveSlots[j];
                if(s.kind!=2||s.face||s.copied||s.blend||!s.depthWrite||s.opacity!=1||
                   !m||m.shader.name!="Onion/AlignedToon"||m.GetInt("_ZWrite")==0||m.GetFloat("_alpha")!=1||
                   m.GetInt("_Comp")!=(int)CompareFunction.Always||m.GetInt("_ZTest")!=(int)CompareFunction.LessEqual||
                   m.GetVector("_Flags").w!=0)continue;
                int pass=m.FindPass("ONION_BODY_COVERAGE");
                if(pass>=0)coverageCommands.DrawRenderer(view,m,j,pass);
            }
        }
    }
    public CommandBuffer Coverage(Actor actor){
        if(coveragePairs.Count==0&&!earlyBlend)return null;
        coverageCommands??=new CommandBuffer{name="Native garment coverage"};
        coverageCommands.Clear();
        if(earlyBlend)RestoreBodyCoverage(actor);
        foreach(var pair in coveragePairs){
            var view=pair.renderer;
            if(!view||!view.enabled||!view.gameObject.activeInHierarchy)continue;
            view.GetSharedMaterials(liveSlots);
            if(pair.slot>=liveSlots.Count)continue;
            var live=liveSlots[pair.slot];
            if(pair.profiled){
                // Include live ME edits, but never fill see-through bangs
                // or a material switched to transparent blending.
                if(!live||live.shader!=pair.stock.shader||live.renderQueue>2500||
                   live.HasProperty("_ZWrite")&&live.GetFloat("_ZWrite")==0||
                   live.HasProperty("_DstBlend")&&live.GetInt("_DstBlend")!=0)continue;
                coverageCommands.DrawRenderer(view,pair.coverage,pair.slot,1);
            }else if(live==pair.stock)coverageCommands.DrawRenderer(view,pair.coverage,pair.slot,0);
        }
        return coverageCommands;
    }
    readonly Dictionary<(Texture,bool,bool),RenderTexture> gradedMaps=new Dictionary<(Texture,bool,bool),RenderTexture>();
    readonly Dictionary<(int,int,int,bool),Texture> skinMaps=new Dictionary<(int,int,int,bool),Texture>();
    public int Count=>pairs.Count;
    public bool NeedsOpaqueCoverage{get;private set;}
    public int Overrides=>pairs.Count(x=>x.custom);
    public bool HasWardrobeOverride=>pairs.Any(x=>x.custom&&!x.skin);
    public int Requested{get;private set;}
    public bool Vanilla=>pairs.Any(x=>x.custom&&x.stock.shader.name.StartsWith("xukmi/",StringComparison.Ordinal));
    public int Properties{get;private set;}
    public static int Bundles=>pool.Count;
    Pair First=>pairs.Where(x=>!x.skin).OrderByDescending(x=>x.renderer.name.Contains("jacket"))
        .ThenByDescending(x=>x.stock.shader.name.EndsWith("ItemPlus",StringComparison.Ordinal))
        .ThenByDescending(x=>!x.stock.shader.name.Contains("alpha")).ThenByDescending(x=>x.raw.width*x.raw.height).FirstOrDefault();
    public Material Primary=>First?.stock;
    public Texture Raw=>First?.raw;
    static readonly Regex allow=new Regex(@"^chara/(cpo_jacket_[abc]|co_(bot|socks|shoes|top|glove))_[0-9]{2}\.unity3d\z");
    Package Lease(string path){
        if(!File.Exists(path))return null;
        if(!pool.TryGetValue(path,out var pack)){
            var b=AssetBundle.LoadFromFile(path);
            if(!b)return null;
            pool[path]=pack=new Package{bundle=b,names=b.GetAllAssetNames()};
        }
        if(leases.Add(path))pack.refs++;
        return pack;
    }
    Material Find(string root,Part part,Material fallback){
        var pack=Lease(Path.Combine(root,"abdata",part.bundle));
        if(pack==null)return null;
        string find(string suffix)=>pack.names.FirstOrDefault(n=>n.EndsWith("/"+suffix,StringComparison.OrdinalIgnoreCase));
        string mat=find(fallback.name+".mat");
        if(mat!=null)return pack.bundle.LoadAsset<Material>(mat);
        string name=find(part.prefab+".prefab");
        if(name==null)return null;
        var prefab=pack.bundle.LoadAsset<GameObject>(name);
        if(!prefab)return null;
        var renderer=prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true).FirstOrDefault(x=>x.name==part.name);
        return renderer && renderer.sharedMaterial && renderer.sharedMaterial.name==fallback.name ? renderer.sharedMaterial:null;
    }
    static void SetAlbedo(Material m,Surface surface,WardrobeOverride spec,Texture raw){
        if(m.HasProperty("_Color"))m.SetColor("_Color",new Color(surface.color[0],surface.color[1],surface.color[2],1));
        if(m.HasProperty("_ShadowColor"))m.SetColor("_ShadowColor",new Color(surface.shadow[0],surface.shadow[1],surface.shadow[2],1));
        m.SetTexture("_MainTex",raw);
        if(spec.shader.StartsWith("KKUTS",StringComparison.Ordinal)&&m.HasProperty("_BaseMap")
            &&spec.maps?.Any(v=>v.name=="_BaseMap")!=true){
            m.SetTexture("_BaseMap",raw);
            m.SetTextureScale("_BaseMap",m.GetTextureScale("_MainTex"));
            m.SetTextureOffset("_BaseMap",m.GetTextureOffset("_MainTex"));
        }
    }
    // Reuse the loaded garment's maps and graded albedo. Only the new
    // material belongs to the draft, so undo leaves the original untouched.
    internal Material SwapDraft(Actor actor,Material source,Surface original,Surface edited){
        var spec=edited.replacement;
        if(spec==null||actor.programs==null||original.replacement?.maps==null||
           original.mask>=0||original.copied||original.over>=0||original.under>=0||
           original.replacement.fabric||spec.props?.Length>128)return null;
        if(spec.shader!="KKUTS"&&spec.shader!="KKUSS"&&spec.shader!="KKUTSalpha"&&spec.shader!="KKUSSalpha")return null;
        var pair=pairs.Find(x=>x.stock==source&&x.custom&&!x.profiled);
        if(pair==null||!pair.raw||!pair.adjusted)return null;
        Material m=null;
        try{
            var shader=actor.programs.Resolve(spec.shader);
            if(!shader||!shader.isSupported)return null;
            m=new Material(shader){name=source.name};
            if(!m.HasProperty("_MainTex"))return null;
            spec.maps=original.replacement.maps;
            spec.Initialize(actor,m);
            SetAlbedo(m,edited,spec,pair.raw);
            WardrobeOverride.ApplyValues(m,spec.props);
            spec.ApplyKeywords(m);
            m.SetTexture("_MainTex",pair.adjusted);
            var ready=m;m=null;
            return ready;
        }catch(Exception ex){
            Debug.LogWarning("WARDROBE draft fallback "+ex.Message);
            return null;
        }finally{if(m)Obj.Destroy(m);}
    }
    void OverrideSlot(Actor actor,SkinnedMeshRenderer r,int slot,Surface surface,PluginLab plugins,Material dye,Part part){
        var spec=surface.replacement;
        if(WardrobeShaders.Profiled(spec?.shader)){
            ApplyProfile(actor,r,slot,surface,plugins);
            return;
        }
        if(spec==null||string.IsNullOrEmpty(spec.shader)||surface.copied)return;
        bool bodyPatch=part.role=="clothes"&&(surface.name=="DoNotEdit_cf_m_body"||surface.name=="DoNotEdit_cm_m_body");
        bool skin=(part.role=="body"||bodyPatch)&&surface.kind==2&&!surface.face&&spec.shader=="KKUTS"&&
            !surface.blend&&surface.depthWrite&&surface.opacity==1&&actor.portrait!=null;
        if(part.role=="body"&&!skin)return;
        if(!skin&&(surface.over>=0||surface.under>=0))return;
        var shader=plugins?.wardrobeShaders?.Resolve(spec.shader,skin);
        if(!shader||!shader.isSupported)return;
        Shader coverage=null;
        if(spec.restoreAlpha){
            if(actor.data.game!="kk"||!surface.depthWrite||!surface.blend||surface.mask>=0||
                spec.shader!="Shader Forge/main_alpha"||surface.opacity!=1||surface.draw==null||
                surface.draw.src!=5||surface.draw.dst!=10||surface.draw.cull!=0||surface.draw.zTest!=4)return;
            coverage=Resources.Load<Shader>("NativeCoverage");
            if(!coverage||!coverage.isSupported)return;
        }
        var original=r.sharedMaterials[slot];
        // Skin overlays belong on the base atlas. The shader's own _overtex
        // layers are independent ME inputs and must remain separate.
        bool linear=surface.aligned?.linearMain==true;
        Texture raw;
        if(skin){
            var atlas=(surface.main,surface.under,surface.over,linear);
            if(!skinMaps.TryGetValue(atlas,out raw))skinMaps[atlas]=raw=actor.portrait.FaceMap(actor,surface);
        }else raw=actor.Albedo(surface.main,linear);
        // The stock item shader defaults to a white albedo; many tint-only
        // accessories intentionally supply only a three-channel colour mask.
        if(!raw&&spec.maskDye&&surface.main<0&&surface.aligned?.itemMask==true&&
           surface.aligned.dye>=0&&actor.Map(surface.aligned.dye)&&spec.shader=="Shader Forge/main_item"){
            int index=shader.FindPropertyIndex("_MainTex");
            if(index>=0&&shader.GetPropertyTextureDefaultName(index)=="white")raw=Texture2D.whiteTexture;
        }
        if(!raw)return;
        var m=new Material(shader){name=original.name};
        try{
            if(!m.HasProperty("_MainTex"))return;
            spec.Initialize(actor,m);
            if(surface.mask>=0){
                var mask=actor.Map(surface.mask);
                if(!mask||!m.HasProperty("_AlphaMask")||!m.HasProperty("_alpha_a")||!m.HasProperty("_alpha_b"))return;
                m.SetTexture("_AlphaMask",mask);
                m.SetFloat("_alpha_a",surface.channels[0]);m.SetFloat("_alpha_b",surface.channels[1]);
            }
            SetAlbedo(m,surface,spec,raw);
            int written=plugins.SetWardrobeValues(m,spec.props);
            spec.ApplyKeywords(m);
            if(skin){
                // The portrait compositor owns the atlas. Never run skin
                // through the cloth dye curve or release it with the garment.
                pairs.Add(new Pair{renderer=r,slot=slot,original=original,stock=m,raw=raw,custom=true,skin=true});
                Properties+=written;
                Debug.Log($"WARDROBE skin {r.name}[{slot}] {spec.shader} {original.name} values={written}");
                m=null;
                return;
            }
            if(spec.maskDye&&(!m.HasProperty("_ColorMask")||!m.GetTexture("_ColorMask")))return;
            bool footwear=actor.data.game=="kk"&&part.role=="clothes"&&(part.slot==7||part.slot==8)&&
                spec.shader=="xukmi/MainOpaquePlus"&&surface.edits==0;
            bool legacy=spec.legacyAtlas&&actor.data.game=="kk"&&QualitySettings.activeColorSpace==ColorSpace.Linear;
            var key=(raw,footwear,legacy);
            if(!gradedMaps.TryGetValue(key,out var graded)){
                graded=new RenderTexture(raw.width,raw.height,0,RenderTextureFormat.ARGB32){useMipMap=true,autoGenerateMips=true,wrapMode=raw.wrapMode};
                var old=RenderTexture.active;
                try{
                    if(!graded.Create())return;
                    dye.SetFloat("_Footwear",footwear?1:0);
                    dye.SetFloat("_LegacyAtlas",legacy?1:0);
                    dye.SetFloat("_Blend",QualitySettings.activeColorSpace==ColorSpace.Linear?0:.22f);
                    Graphics.Blit(raw,graded,dye);
                    gradedMaps.Add(key,graded);
                }finally{
                    dye.SetFloat("_Footwear",0);dye.SetFloat("_LegacyAtlas",0);
                    RenderTexture.active=old;dye.SetFloat("_Blend",1);
                    if(!gradedMaps.ContainsKey(key))Obj.Destroy(graded);
                }
            }
            // Imported UTS fabric supplies both dye and a tangent-space map.
            // Keep native lighting on that slot without switching the whole
            // portrait. Retain authored alpha detail at oblique angles.
            if(spec.fabric){
                graded.anisoLevel=4;
                graded.mipMapBias=-.8f;
            }
            if((spec.fabric||legacy)&&m.HasProperty("_BaseMap")&&m.GetTexture("_BaseMap")==raw&&
                (!legacy||spec.maps?.Any(x=>x.name=="_BaseMap")!=true))m.SetTexture("_BaseMap",graded);
            var entry=new Pair{renderer=r,slot=slot,original=original,stock=m,raw=raw,adjusted=graded,custom=true};
            if(coverage){
                var pass=new Material(coverage){mainTexture=graded,mainTextureScale=m.mainTextureScale,mainTextureOffset=m.mainTextureOffset};
                entry.coverage=pass;
                coveragePairs.Add(entry);
            }
            AddContactDepth(entry,surface);
            pairs.Add(entry);
            // Native forward shaders can use SrcAlpha for the alpha channel
            // too. Their live material drafts inherit the same blend state.
            if(surface.blend&&!spec.restoreAlpha){
                if(m.renderQueue>2500)NeedsOpaqueCoverage=true;
                else earlyBlend=true;
            }
            Properties+=written;
            Debug.Log($"WARDROBE applied {r.name}[{slot}] {spec.shader} {original.name} values={written}");
            m=null;
        }finally{
            if(m)Obj.Destroy(m);
        }
    }
    internal static Texture NativeMap(Actor actor,WardrobeMap map){
        switch(map.name){
            case "_BaseMap":case "_1st_ShadeMap":case "_2nd_ShadeMap":
            case "_overtex1":case "_overtex2":case "_overtex3":
            case "_MatCap_Sampler":case "_Emissive_Tex":return actor.Albedo(map.index,map.linear);
            default:return actor.Map(map.index);
        }
    }
    // A temporary lease can be handed off to the actual wardrobe through
    // the normal pool. Never load a prefab or resolve a mod from a hint.
    internal NativeWardrobe(){}
    internal void PrepareStock(string root,string bundle,string material){
        if(leases.Count>=12||!allow.IsMatch(bundle)||!Regex.IsMatch(material,@"^[a-zA-Z0-9_-]{1,100}\z"))return;
        var pack=Lease(Path.Combine(root,"abdata",bundle));
        var name=pack?.names.FirstOrDefault(n=>n.EndsWith("/"+material+".mat",StringComparison.OrdinalIgnoreCase));
        if(name!=null)pack.bundle.LoadAsset<Material>(name);
    }
    public NativeWardrobe(Actor actor,string root,string game,PluginLab plugins){
        if(!string.Equals(actor.data.game,game,StringComparison.OrdinalIgnoreCase))return;
        var renderers=actor.parts.ToArray();
        if(renderers.Length!=actor.data.meshes.Length)return;
        var dye=new Material(Resources.Load<Shader>("ClothDye"));
        dye.SetFloat("_Blend",1);
        dye.SetFloat("_Curve",game=="KKS"?.28f:.17f);
        try {
            if(Regex.IsMatch(actor.data.emblemBundle??"",@"^mt_emblem_[0-9]{2}\.unity3d\z")&&
                Regex.IsMatch(actor.data.emblemName??"",@"^emblem_[0-9]{2,3}\z")){
                var badge=Entry<Texture2D>(Lease(Path.Combine(root,"abdata/chara",actor.data.emblemBundle)),actor.data.emblemName);
                foreach(var view in renderers.Where(x=>x.name.Contains("emblem"))){
                    if(!badge||!view.sharedMaterial)continue;
                    view.sharedMaterial.SetTexture("_MainTex",badge);
                    view.enabled=true;
                    Debug.Log("STREAM emblem="+badge.name);
                }
            }
            if(game=="KKS"&&actor.portrait!=null){
                actor.portrait.FillHair(part=>{
                    if(string.IsNullOrEmpty(part.bundle)||!Regex.IsMatch(part.bundle,@"^chara/bo_hair_[bfso]_[0-9]{2,3}\.unity3d\z"))return null;
                    var pack=Lease(Path.Combine(root,"abdata",part.bundle));
                    var prefab=Entry<GameObject>(pack,part.prefab);
                    if(!prefab)return null;
                    return prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true).FirstOrDefault(x=>x.name==part.name)?.sharedMaterial;
                });
            }
            for(int i=0;i<renderers.Length;i++){
                var r=renderers[i];
                var part=actor.data.meshes[i];
                if(part.name!=r.name)continue;
                bool overridden=false;
                for(int j=0;j<part.groups.Length;j++){
                    var candidate=actor.data.materials[part.groups[j].material];
                    if(string.IsNullOrEmpty(candidate.replacement?.shader))continue;
                    overridden=true;
                    Requested++;
                    try{OverrideSlot(actor,r,j,candidate,plugins,dye,part);}
                    catch(Exception ex){Debug.LogWarning("WARDROBE slot fallback "+ex.Message);}
                }
                if(overridden)continue;
                if(string.IsNullOrEmpty(part.bundle)||!allow.IsMatch(part.bundle)||part.groups.Length!=1||r.name!=part.name)continue;
                var surface=actor.data.materials[part.groups[0].material];
                if(surface.kind!=4||surface.copied||surface.mask>=0||surface.blend||surface.over>=0||surface.under>=0||surface.main<0)continue;
                var original=r.sharedMaterial;
                try{
                    var loaded=Find(root,part,original);
                    if(!loaded||!loaded.shader||!loaded.shader.isSupported||!loaded.HasProperty("_MainTex"))continue;
                    if(loaded.shader.name!="Shader Forge/main_opaque" && loaded.shader.name!="Koikano/main_clothes_opaque")continue;
                    var raw=actor.Albedo(surface.main,surface.aligned?.linearMain==true);
                    if(!raw)continue;
                    var adjusted=new RenderTexture(raw.width,raw.height,0,RenderTextureFormat.ARGB32){useMipMap=true,autoGenerateMips=true,wrapMode=raw.wrapMode};
                    if(!adjusted.Create()){Obj.Destroy(adjusted);continue;}
                    var m=new Material(loaded){name=original.name};
                    actor.FillLegacyNormals(m);
                    pairs.Add(new Pair{renderer=r,original=original,stock=m,raw=raw,adjusted=adjusted,
                        spec=m.HasProperty("_SpecularPower")?m.GetFloat("_SpecularPower"):0});
                    var old=RenderTexture.active;
                    try{if(QualitySettings.activeColorSpace==ColorSpace.Linear)Graphics.Blit(raw,adjusted);else Graphics.Blit(raw,adjusted,dye);}finally{RenderTexture.active=old;}
                    m.SetTexture("_MainTex",adjusted);
                    m.SetTextureScale("_MainTex",original.GetTextureScale("_MainTex"));
                    m.SetTextureOffset("_MainTex",original.GetTextureOffset("_MainTex"));
                    if(m.HasProperty("_Color"))m.SetColor("_Color",Color.white);
                    if(m.HasProperty("_AlphaMask"))m.SetTexture("_AlphaMask",Texture2D.whiteTexture);
                    Debug.Log($"NATIVE {part.name} {m.shader.name} {loaded.name}");
                }catch(Exception e){Debug.LogWarning("NATIVE fallback "+e.Message);}
            }
            if(game=="KKS"&&actor.data.recovery?.slot>2){
                try{RecoverTop(actor,root,dye);}
                catch(Exception e){Debug.LogWarning("TOP unavailable "+e.Message);}
            }
        }finally{Obj.Destroy(dye);}
    }
    public void Apply(){
        foreach(var pair in pairs){
            if(!pair.profiled&&pair.adjusted)pair.stock.SetTexture("_MainTex",pair.adjusted);
            if(pair.spec>0)pair.stock.SetFloat("_SpecularPower",0);
            if(pair.spec>0&&pair.stock.HasProperty("_SpecularColor"))
                pair.stock.SetColor("_SpecularColor",Color.black);
            var shared=pair.renderer.sharedMaterials;
            shared[pair.slot]=pair.stock;
            pair.renderer.sharedMaterials=shared;
        }
    }
    public void Dispose(){
        foreach(var pair in pairs){
            if(pair.renderer&&pair.original){
                var shared=pair.renderer.sharedMaterials;
                shared[pair.slot]=pair.original;
                pair.renderer.sharedMaterials=shared;
            }
            if(pair.contactDepth)Obj.Destroy(pair.contactDepth);
            if(pair.stock)Obj.Destroy(pair.stock);
            if(!pair.custom&&!pair.recovered&&pair.adjusted){pair.adjusted.Release();Obj.Destroy(pair.adjusted);}
        }
        foreach(var pair in coveragePairs)if(pair.coverage)Obj.Destroy(pair.coverage);
        contactPairs.Clear();contactCommands?.Release();contactCommands=null;
        coveragePairs.Clear();liveSlots.Clear();coverageCommands?.Release();coverageCommands=null;
        foreach(var map in gradedMaps.Values)if(map){map.Release();Obj.Destroy(map);}
        gradedMaps.Clear();skinMaps.Clear();
        pairs.Clear();
        foreach(var obj in extras)if(obj){if(obj is RenderTexture rt)rt.Release();Obj.Destroy(obj);}
        recovered.Clear();stockMasks.Clear();
        extras.Clear();
        foreach(var key in leases){
            var pack=pool[key];
            if(--pack.refs==0){pool.Remove(key);if(pack.bundle)pack.bundle.Unload(true);}
        }
        leases.Clear();
    }
}
