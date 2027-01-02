using System;
using System.IO;
using System.IO.Compression;
using System.Xml;
using System.Linq;
using System.Reflection;
using System.Collections.Generic;
using UnityEngine;
using Obj=UnityEngine.Object;

#pragma warning disable 0649
[Serializable] internal class WardrobeProperty {public string name; public float[] color; public float scalar;}
[Serializable] internal class WardrobeMap {public string name; public float[] uv; public int index; public bool linear;}
[Serializable] internal class WardrobeKeyword {public string name; public bool on;}
[Serializable] internal class WardrobeOverride {
    public bool oldHair,fabric,contour,faceEdge,restoreAlpha,maskDye,cutout,legacyAtlas;
    public string shader;
    public WardrobeProperty[] @base;
    public string[] initialKeywords;
    public WardrobeProperty[] props;
    public WardrobeMap[] maps;
    public int queue;
    public WardrobeKeyword[] keywords;
    internal static void ApplyValues(Material material,WardrobeProperty[] values){
        foreach(var entry in values??Array.Empty<WardrobeProperty>()){
            if(string.IsNullOrEmpty(entry?.name))continue;
            int index=material.shader.FindPropertyIndex(entry.name);
            if(index<0)continue;
            var type=material.shader.GetPropertyType(index);
            if(entry.color?.Length==4){
                var c=entry.color;
                if(type==UnityEngine.Rendering.ShaderPropertyType.Color)
                    material.SetColor(entry.name,new Color(c[0],c[1],c[2],c[3]));
                else if(type==UnityEngine.Rendering.ShaderPropertyType.Vector)
                    material.SetVector(entry.name,new Vector4(c[0],c[1],c[2],c[3]));
            }else if(type==UnityEngine.Rendering.ShaderPropertyType.Float||type==UnityEngine.Rendering.ShaderPropertyType.Range)
                material.SetFloat(entry.name,entry.scalar);
        }
    }
    public void Initialize(Actor actor,Material material){
        if(queue>=1000&&queue<=5000)material.renderQueue=queue;
        // KKUTS 2.5.1 MaterialEditor defaults differ from a bare Unity
        // material. Apply them before prefab values and explicit card edits.
        if(shader=="KKUTS"){
            material.SetFloat("_HighColor_Power",0);
            material.SetFloat("_Is_SpecularToHighColor",0);
            material.SetColor("_HighColor",new Color(.2f,.2f,.2f,1));
        }
        ApplyValues(material,@base);
        foreach(string key in initialKeywords??Array.Empty<string>()){
            if(material.shader.keywordSpace.FindKeyword(key).isValid)material.EnableKeyword(key);
        }
        foreach(var entry in maps??Array.Empty<WardrobeMap>()){
            int index=material.shader.FindPropertyIndex(entry.name);
            if(index<0||material.shader.GetPropertyType(index)!=UnityEngine.Rendering.ShaderPropertyType.Texture||
               material.shader.GetPropertyTextureDimension(index)!=UnityEngine.Rendering.TextureDimension.Tex2D)continue;
            var map=NativeWardrobe.ProfileColour(shader,entry.name)?
                actor.Albedo(entry.index,entry.linear):NativeWardrobe.NativeMap(actor,entry);
            if(WardrobeShaders.Profiled(shader))map=actor.PackedNormal(entry.name,map,false);
            if(!map)continue;
            material.SetTexture(entry.name,map);
            if(entry.uv?.Length!=4)continue;
            material.SetTextureScale(entry.name,new Vector2(entry.uv[0],entry.uv[1]));
            material.SetTextureOffset(entry.name,new Vector2(entry.uv[2],entry.uv[3]));
        }
        actor.FillLegacyNormals(material);
    }
    public void ApplyKeywords(Material material){
        if(keywords==null)return;
        foreach(var key in keywords.Take(128)){
            if(key==null||string.IsNullOrEmpty(key.name)||key.name.Length>81||key.name[0]!='_'||
               key.name.Any(c=>c!='_'&&!char.IsLetterOrDigit(c)))continue;
            if(key.on)material.EnableKeyword(key.name);else material.DisableKeyword(key.name);
        }
    }
}
#pragma warning restore 0649

// Per-player shader sources. Never use a card value as a file path, assembly
// name or shader source. Each shader must also match its actual Unity name.
internal sealed partial class WardrobeShaders : IDisposable {
    // Only paired manifest and bundle digests from KkltPackages are trusted.
    const string KkltBundle="shader/kklt/kklt.unity3d";
    readonly Dictionary<string,WardrobeProperty[]> kkltDefaults=new Dictionary<string,WardrobeProperty[]>();
    public void KkltDefaults(Material m){
        if(kkltDefaults.TryGetValue(m.shader.name,out var defaults))WardrobeOverride.ApplyValues(m,defaults);
    }
    // Older manifests override Unity defaults. Newer editions can nest the
    // same properties inside Category/Subcategory and omit DefaultValue.
    static WardrobeProperty[] ManifestDefaults(XmlElement shader){
        var fields=new List<WardrobeProperty>();
        foreach(XmlElement p in shader.SelectNodes(".//Property[@DefaultValue]")){
            string raw=p.GetAttribute("DefaultValue");
            if(raw.Length==0)continue;
            var values=Array.ConvertAll(raw.Split(','),v=>float.Parse(v,System.Globalization.CultureInfo.InvariantCulture));
            var field=new WardrobeProperty{name="_"+p.GetAttribute("Name")};
            if(values.Length==4)field.color=values;
            else if(values.Length==1)field.scalar=values[0];
            else continue;
            fields.Add(field);
        }
        return fields.ToArray();
    }
    public static bool Profiled(string name)=>name!=null&&(name.StartsWith("Az/",StringComparison.Ordinal)||name.StartsWith("KKLT/",StringComparison.Ordinal));
    readonly string root,game;
    string alternate;
    readonly Assembly editor;
    readonly Dictionary<string,AssetBundle> bundles=new Dictionary<string,AssetBundle>();
    readonly Dictionary<string,string> names=new Dictionary<string,string>();
    readonly Dictionary<string,Shader> shaders=new Dictionary<string,Shader>();
    readonly HashSet<string> attempted=new HashSet<string>();
    public int Count=>bundles.Count;
    public WardrobeShaders(string root,string game,string alternate,Assembly editor){
        this.root=root;this.game=game;this.editor=editor;this.alternate=alternate;
    }
    // Indexed by exact local distribution and Unity shader name. No card-
    // supplied string is used as a bundle path, name or content digest.
    sealed class Source {
        public readonly string game,target,path,bundle,hash;
        public Source(string game,string target,string path,string bundle,string hash){
            this.game=game;this.target=target;this.path=path;this.bundle=bundle;this.hash=hash;
        }
    }
    static readonly Source[] sources={
        new Source("KK","IBL_Shader","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader.unity3d","3ce9032477ea0db914636ebed9e17f5933cc0341e4971d23a199721ea3488516"),
        new Source("KK","IBL_Shader_cutoff","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_cutoff.unity3d","6ea3d96c46c11a886968ef099297688a6f6507fc8e7f2b7dc6732ac6ef7fc33e"),
        new Source("KK","IBL_Shader_alpha","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_alpha.unity3d","ec2f04c0f475b17926aabc0570255615b474e89b4bc0c63a8068c312f12feb34"),
        new Source("KK","IBL_Shader_specular","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_specular.unity3d","171438e285ec895267c6a74b5672a906425db04dd52780f6958e92fa9cd121bf"),
        new Source("KK","KKUSS","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkuss.unity3d","36faf55b9d9abcbb2cdb153a2d4c0cec32f7c7380c253cfc5d6394d309a83cff"),
        new Source("KK","KKUSSitem","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkussitem.unity3d","0a1fc1d7ad7e73479ccadc1aec0ae4dbef0b2ed3d3abd6d1f09943e87363963f"),
        new Source("KK","KKUSSalpha","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkussalpha.unity3d","c759bfe2afb25abee854b28dd293c3694decf9f22523de7d889df3ec80ed7865"),
        new Source("KK","KKUSShair","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkusshair.unity3d","84c300f4401f94da34e6efdfc656df4dda6899eb30fb1635ba648c77adfc8a11"),
        new Source("KK","KKUTS","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkuts.unity3d","f2478e57a64e04fd564a04197b4c2477a1d25d0eb2f99d2c9e06c0be45dac072"),
        new Source("KK","KKUTSitem","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutsitem.unity3d","8c20be3560b5648d7c74b65952de78d782b35281c820e2ea99168f63edf09bfc"),
        new Source("KK","KKUTSalpha","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutsalpha.unity3d","e293a9dec109b5dc59593096cfee34c7b0702dccf6faa26969a96e53f49e8a08"),
        new Source("KK","KKUTShair","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutshair.unity3d","fde67c7ebdba6fc21386d9c36a3e2ff21e79c8f027272193588352d1dc552fba"),
        new Source("KK","KKUTSeye","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutseye.unity3d","58a5618cc343ef67c42a226e5b0d9af506107680d07512280363ce2ccd223c1b"),
        new Source("KK","KKUTSeyew","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutseyew.unity3d","9656afd48c8c782a0b0efd7a711d25db8db878dc577e07c35b3636e06d767f86"),
        new Source("KK","KKUTS_Tess","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutstess.unity3d","aa514efdacc2eaf98021513fdc3b813493c81e714b067531c4c57cbed31825c5"),
        new Source("KK","KKUTSitem_Tess","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutsitemtess.unity3d","23d4da5b178d3cb3cf250a3cd2d7e30f11b6ec7b207aee7d7d80f13afa9d4c3a"),
        new Source("KK","KKUTSalpha_Tess","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutsalphatess.unity3d","68f0fa2d27fef8663ac91c26cb50a7acacd4ad4d5ba0da87d9bd455a5a4fff46"),
        new Source("KK","KKUTShair_Tess","Sideloader Modpack - KK_MaterialEditor/[Pizdatyi] KKUTS 2.5.1B.zipmod","chara/kkutshairtess.unity3d","db0a589205db8432728fbba556c8d1612819e5928d00296539f1b90434e1030d"),
        new Source("KKS","KKUTS","ForCharactersLoading/nHaruka/[nHaruka] KKSUTS v2.2.zipmod","chara/kkuts.unity3d","3e9e9f1767f0b5fa363bdab49765ca4f721b44e982acf0bb85a001ec13265129"),
        new Source("KKS","KKUTS","ForCharactersLoading/nHaruka/KKSUTS.zipmod","chara/kkuts.unity3d","cf3b1f3ab1fe60d7231ea86e66500edbe90ceffee9c610247833ea61d95e1607"),
        new Source("KKS","KKUTSitem","ForCharactersLoading/nHaruka/[nHaruka] KKSUTS v2.2.zipmod","chara/kkutsitem.unity3d","f3c6befe54ca4a392fb7bcdc1985579085be4a827c394a8aa1dac6a0bc51afc3"),
        new Source("KKS","KKUTSalpha","ForCharactersLoading/nHaruka/[nHaruka] KKSUTS v2.2.zipmod","chara/kkutsalpha.unity3d","522c798aa71547262ab6171b4cba57ae195804df77fd3ecbf04f1b9d3552a257"),
        new Source("KKS","KKUTShair","ForCharactersLoading/nHaruka/[nHaruka] KKSUTS v2.2.zipmod","chara/kkutshair.unity3d","646228092db2244fa6d86ce7ffa5435ea16b9758b9925d9ca17264fbc096527c"),
        new Source("KKS","IBL_Shader","BasisAndShaders/[nashi] IBL Shader v1.1.zipmod","chara/IBLShader.unity3d","3599fdb0704f13c635e4f501004d46378d6436cdb8c35c2687c47cfb22eab7c0"),
        new Source("KKS","IBL_Shader_cutoff","BasisAndShaders/[nashi] IBL Shader v1.1.zipmod","chara/IBLShader_cutoff.unity3d","37a5c7959297427f8b6b6526b0ebdba573e28066f3771d489277b93ac02cfa8d"),
        new Source("KKS","IBL_Shader_alpha","BasisAndShaders/[nashi] IBL Shader v1.1.zipmod","chara/IBLShader_alpha.unity3d","3e144f4afbecd184f8d7f9fdc72897e93febffe88194de099ae72a1b95857348"),
        new Source("KKS","IBL_Shader_specular","BasisAndShaders/[nashi] IBL Shader v1.1.zipmod","chara/IBLShader_specular.unity3d","c7fa6e7f944c4ed36cd098034069bed3bc2c4b2958cf7f091a8e4113c844fc55"),
        new Source("KKS","KKUSS","BasisAndShaders/[nHaruka] KKUSS v1.10.zipmod","chara/kkuss.unity3d","d584e7876f729af79c40a60461893d2315ae6cb5048c5a54ec545a87aadc4a55"),
        new Source("KKS","KKUSSitem","BasisAndShaders/[nHaruka] KKUSS v1.10.zipmod","chara/kkussitem.unity3d","c9359ee20742dfe64928023b15eff54cb7136a1036c5795e87bfe5509b751156"),
        new Source("KKS","KKUSSalpha","BasisAndShaders/[nHaruka] KKUSS v1.10.zipmod","chara/kkussalpha.unity3d","b321f1d7ee77ffc7678e2be3bd70b81366894267053b914cc3ce6a243e2f4a50"),
        new Source("KKS","KKUSShair","BasisAndShaders/[nHaruka] KKUSS v1.10.zipmod","chara/kkusshair.unity3d","c56f4d2cae7b9371afb6476938a0323f77771ada98f04a0cb4b901e323365a2d"),
        new Source("KKS","IBL_Shader","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader.unity3d","3ce9032477ea0db914636ebed9e17f5933cc0341e4971d23a199721ea3488516"),
        new Source("KKS","IBL_Shader_cutoff","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_cutoff.unity3d","6ea3d96c46c11a886968ef099297688a6f6507fc8e7f2b7dc6732ac6ef7fc33e"),
        new Source("KKS","IBL_Shader_alpha","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_alpha.unity3d","ec2f04c0f475b17926aabc0570255615b474e89b4bc0c63a8068c312f12feb34"),
        new Source("KKS","IBL_Shader_specular","Sideloader Modpack - KK_MaterialEditor/[nashi]IBL Shader v1.1.zipmod","chara/IBLShader_specular.unity3d","171438e285ec895267c6a74b5672a906425db04dd52780f6958e92fa9cd121bf"),
        new Source("KKS","KKUSS","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkuss.unity3d","36faf55b9d9abcbb2cdb153a2d4c0cec32f7c7380c253cfc5d6394d309a83cff"),
        new Source("KKS","KKUSSitem","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkussitem.unity3d","0a1fc1d7ad7e73479ccadc1aec0ae4dbef0b2ed3d3abd6d1f09943e87363963f"),
        new Source("KKS","KKUSSalpha","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkussalpha.unity3d","c759bfe2afb25abee854b28dd293c3694decf9f22523de7d889df3ec80ed7865"),
        new Source("KKS","KKUSShair","Sideloader Modpack - KK_MaterialEditor/[nHaruka] KKUSS v1.10.zipmod","chara/kkusshair.unity3d","84c300f4401f94da34e6efdfc656df4dda6899eb30fb1635ba648c77adfc8a11"),
    };
    void LoadPinned(string key,string path,string name,string digest){
        if(!File.Exists(path)||new FileInfo(path).Length>32<<20)throw new InvalidDataException("Missing "+key);
        using(var zip=ZipFile.OpenRead(path))
        using(var xml=(zip.GetEntry("manifest.xml")??throw new InvalidDataException("Manifest absent")).Open())
        using(var input=(zip.GetEntry("abdata/"+name)??throw new InvalidDataException("Shader asset absent")).Open()){
            var manifest=Read(xml,2<<20);
            string version=null;
            if(key=="KKLT"){
                if(!KkltPackages.TryGetValue(CardDigest.Hex(manifest),out var pin)||
                   !string.IsNullOrEmpty(kkltVersion)&&pin.version!=kkltVersion)
                    throw new InvalidDataException("KKLT manifest mismatch");
                version=pin.version;
                digest=pin.bundle;
            }
            byte[] data=Read(input,key=="KKLT"?24<<20:8<<20);
            if(CardDigest.Hex(data)!=digest)throw new InvalidDataException(key+" version mismatch");
            if(key=="KKLT")Debug.Log("WARDROBE KKLT "+version);
            Register(key,manifest,data,name);
        }
    }
    public void Probe(){
        if(game=="KK"){
            OpenPackage("KKLT",KkltBundle,null);
            foreach(var id in names.Keys.Where(k=>k.StartsWith("KKLT|",StringComparison.Ordinal)).ToArray()){
                var name=id.Substring(5);
                Debug.Log("PROBE shader "+name+" supported="+(Resolve(name)!=null));
            }
        }
        foreach(var name in sources.Where(s=>s.game==game).Select(s=>s.target).Distinct()
            .Concat(azPackages.Where(s=>s.game==game).SelectMany(s=>s.targets))
            .Concat(new[]{"xukmi/HairPlus","xukmi/EyePlus","Shader Forge/main_opaque","Shader Forge/main_alpha"})){
            try{Debug.Log("PROBE shader "+name+" supported="+(Resolve(name)!=null));}
            catch(Exception e){Debug.LogWarning("PROBE shader "+name+" "+e.GetBaseException().Message);}
        }
    }
    static byte[] Read(Stream s,int limit){
        using(var bytes=new MemoryStream()){
            var chunk=new byte[65536];
            int n;
            while((n=s.Read(chunk,0,chunk.Length))>0){
                if(bytes.Length+n>limit)throw new InvalidDataException("Shader package limit");
                bytes.Write(chunk,0,n);
            }
            return bytes.ToArray();
        }
    }
    void Register(string key,byte[] manifest,byte[] data,string bundleName){
        var doc=new XmlDocument{XmlResolver=null};
        using(var input=new MemoryStream(manifest))
        using(var reader=XmlReader.Create(input,new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null}))
            doc.Load(reader);
        string section=game=="KKS"?"//MaterialEditor/Shader | //KKS_MaterialEditor/Shader":"//MaterialEditor/Shader";
        foreach(XmlElement entry in doc.SelectNodes(section)){
            if(!string.Equals(entry.GetAttribute("AssetBundle"),bundleName,StringComparison.OrdinalIgnoreCase))continue;
            var shader=entry.GetAttribute("Name");
            names[key+"|"+shader]=entry.GetAttribute("Asset");
            if(key=="KKLT")kkltDefaults[shader]=ManifestDefaults(entry);
        }
        var bundle=AssetBundle.LoadFromMemory(data);
        if(!bundle)throw new InvalidDataException("Shader bundle rejected");
        bundles.Add(key,bundle);
        Debug.Log($"WARDROBE source={key} assets={bundle.GetAllAssetNames().Length}");
    }
    void Open(string key){
        if(!attempted.Add(key))return;
        try{
            foreach(var src in sources.Where(s=>s.game==game&&s.target==key)){
                var local=Path.Combine(root,"mods",src.path);
                if(!File.Exists(local))continue;
                try{LoadPinned(key,local,src.bundle,src.hash);return;}
                catch(Exception e){Debug.LogWarning("WARDROBE candidate "+key+" "+e.Message);}
            }
            if(key!="MaterialEditor"&&key!="EC"&&key!="VanillaPlus"&&!(key=="KKUTS"&&game=="KK"))return;
            if(key=="MaterialEditor"||key=="EC"){
                var name="Resources."+(key=="EC"?"EC":game)+"_Shaders.unity3d";
                using(var xml=editor.GetManifestResourceStream("KK_Plugins.Resources.default.xml"))
                using(var bundle=editor.GetManifestResourceStream("KK_Plugins."+name)){
                    if(xml==null||bundle==null)throw new InvalidDataException("Resources absent");
                    Register(key,Read(xml,4<<20),Read(bundle,32<<20),name);
                }
            }else{
                bool kk=game=="KK";
                string rel=kk?"Sideloader Modpack - Exclusive KK/xukmi/[xukmi][KK] Vanilla Plus v1.7.2.zipmod":"ForCharactersLoading/xukmi/[xukmi][KKS] Vanilla Plus v1.3.1.zipmod";
                string path=string.IsNullOrEmpty(alternate)?Path.Combine(root,"mods",rel):alternate;
                string digest=kk?"b03fac4f46bdd0d13e1d484538571de098970afadc0b156120e98e8bff66df92":"e64f9547bbfffe364b5bde5498cf30005afa0a606dcd973544e5faeab97a35a1";
                string name="chara/xukmi/shaders/vanillaplus.unity3d";
                if(key=="KKUTS"){
                    path=Path.Combine(root,"mods","Sideloader Modpack - Exclusive KK/Pizdatyi/[Pizdatyi] KKUTS v2.5.1.zipmod");
                    digest="f2478e57a64e04fd564a04197b4c2477a1d25d0eb2f99d2c9e06c0be45dac072";
                    name="chara/kkuts.unity3d";
                }
                LoadPinned(key,path,name,digest);
            }
        }catch(Exception ex){Debug.LogWarning("WARDROBE unavailable "+key+" "+ex.Message);}
    }
    public Shader Resolve(string target,bool body=false){
        if(string.IsNullOrEmpty(target))return null;
        // KKSUTS has different defaults from KKUTS. The KKS skin adapter
        // supplies those defaults. Keep unrelated face and fabric passes intact.
        if(game=="KKS"&&target=="KKUTS"&&!body)return null;
        if(shaders.TryGetValue(target,out var cached))return cached;
        string key;
        switch(target){
            case "KKUTS" when game=="KK":key="KKUTS";break;
            case "Shader Forge/toon_eye_lod0":case "Shader Forge/toon_eyew_lod0":
            case "Koikano/main_eye":case "Koikano/main_eyew":
            case "Shader Forge/main_opaque":case "Shader Forge/main_alpha":case "Shader Forge/main_item_emission":
            case "Shader Forge/main_emblem_clothes" when game=="KK":
            case "Shader Forge/main_texture":case "Shader Forge/toon_glasses_lod0":
            case "Shader Forge/main_hair":case "Shader Forge/main_hair_front":case "Shader Forge/main_skin":
            case "Koikano/hair_main_sun":case "Koikano/hair_main_sun_front":case "Koikano/main_skin":
            case "Shader Forge/main_item": case "Shader Forge/main_item_studio_alpha":
            case "Shader Forge/main_item_alpha":case "Shader Forge/main_item_studio":
                key="MaterialEditor";break;
            case "xukmi/HairPlusTess":case "xukmi/HairPlusReflect":case "xukmi/HairPlusTessReflect":
            case "xukmi/HairFrontPlusTess":case "xukmi/EyePlusTess":case "xukmi/EyeWPlusTess":
            case "xukmi/MainItemStudioPlus":case "xukmi/MainItemStudioPlusTess":
            case "xukmi/MainItemStudioAlphaPlus":case "xukmi/MainItemStudioAlphaPlusTess":
            case "xukmi/EyePlus":case "xukmi/EyeWPlus":
            case "xukmi/SkinPlusTess":case "xukmi/SkinPlusTessReflect":
            case "xukmi/SkinPlus":case "xukmi/SkinPlusReflect":case "xukmi/HairFrontPlusReflect":
            case "xukmi/HairFrontPlusTessReflect":case "xukmi/HairPlus":case "xukmi/HairFrontPlus":
            case "xukmi/MainItemPlus":case "xukmi/MainOpaquePlus":case "xukmi/MainAlphaPlus":
            case "xukmi/MainItemAlphaPlus":
            case "xukmi/MainAlphaPlusTess": case "xukmi/MainOpaquePlusTess":
            case "xukmi/MainItemPlusTess":case "xukmi/MainItemAlphaPlusTess":
                key="VanillaPlus";break;
            default:
                if(target.StartsWith("Az/",StringComparison.Ordinal)){
                    var pack=AzSource(target);
                    if(pack==null)return null;
                    key=pack.key;
                    OpenPackage(pack.key,pack.bundle,pack.hash,pack);
                }else if(game=="KK"&&target.StartsWith("KKLT/",StringComparison.Ordinal)){
                    key="KKLT";
                    OpenPackage(key,KkltBundle,null);
                }else{
                    if(!sources.Any(s=>s.target==target&&s.game==game))return null;
                    key=target;
                }
                break;
        }
        if(key=="MaterialEditor"&&game=="KKS"&&target.StartsWith("Shader Forge/"))key="EC";
        Open(key);
        if(!bundles.TryGetValue(key,out var bundle)||!names.TryGetValue(key+"|"+target,out string asset))return null;
        var obj=string.IsNullOrEmpty(asset)?bundle.LoadAllAssets<Shader>().FirstOrDefault(x=>x.name==target):bundle.LoadAsset(asset);
        var shader=obj as Shader;
        if(obj is Material material)shader=material.shader;
        if(obj is GameObject prefab)shader=prefab.GetComponentInChildren<Renderer>(true)?.sharedMaterial?.shader;
        if(!shader||shader.name!=target||!shader.isSupported){
            Debug.LogWarning($"WARDROBE unresolved {target} asset={asset} type={obj?.GetType()} shader={shader?.name}");
            return shaders[target]=null;
        }
        Debug.Log($"WARDROBE shader={target} asset={asset} passes={shader.passCount}");
        return shaders[target]=shader;
    }
    public void Dispose(){
        foreach(var b in bundles.Values)if(b)b.Unload(true);
        bundles.Clear();shaders.Clear();names.Clear();attempted.Clear();
    }
}
