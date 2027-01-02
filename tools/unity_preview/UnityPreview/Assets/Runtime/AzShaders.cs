using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using UnityEngine;

internal sealed partial class WardrobeShaders {
    sealed class AzPack {
        public readonly string game,key,bundle,hash,cookie;
        public readonly string[] targets;
        public AzPack(string game,string family,string bundle,string hash,string cookie,params string[] targets){
            this.game=game;key="Az."+family;this.bundle=bundle;this.hash=hash;this.cookie=cookie;this.targets=targets;
        }
    }
    [Serializable] sealed class AzFiles { public string[] paths=Array.Empty<string>();public string shaderPack="",kkltVersion=""; }
    string kkltVersion;
    string[] azFiles=Array.Empty<string>();
    public void ConfigureAz(string directory){
        var f=new FileInfo(Path.Combine(directory,"az.json"));
        if(!f.Exists||f.Length>65536)return;
        var sources=JsonUtility.FromJson<AzFiles>(File.ReadAllText(f.FullName));
        kkltVersion=sources.kkltVersion;
        azFiles=sources.paths??Array.Empty<string>();
        if(!string.IsNullOrEmpty(sources.shaderPack))alternate=sources.shaderPack;
    }
    AzPack AzSource(string target)=>Array.Find(azPackages,p=>p.game==game&&Array.IndexOf(p.targets,target)>=0);
    // Each package is opened at most once per player, even if many
    // replacement materials refer to different programs in the same bundle.
    void OpenPackage(string key,string bundle,string digest,AzPack az=null){
        if(!attempted.Add(key))return;
        foreach(var file in azFiles){
            try{
                if(!File.Exists(file)||new FileInfo(file).Length>32<<20)continue;
                using(var zip=ZipFile.OpenRead(file)){
                    if(zip.GetEntry("abdata/"+bundle)==null)continue;
                }
                LoadPinned(key,file,bundle,digest);
                if(az!=null&&az.cookie!="")LoadCookie(file,az);
                return;
            }catch(Exception e){Debug.LogWarning("WARDROBE source "+key+" "+e.Message);}
        }
        Debug.LogWarning("WARDROBE missing compatible "+game+" "+key);
    }
    void LoadCookie(string file,AzPack pack){
        try{
            using(var zip=ZipFile.OpenRead(file))
            using(var input=zip.GetEntry("abdata/"+pack.bundle.Replace(".unity3d","_texture.unity3d")).Open())
            using(var hash=SHA256.Create()){
                byte[] data=Read(input,1<<20);
                if(BitConverter.ToString(hash.ComputeHash(data)).Replace("-","").ToLowerInvariant()!=pack.cookie)return;
                var b=AssetBundle.LoadFromMemory(data);
                if(b)bundles.Add(pack.key+".cookie",b);
            }
        }catch(Exception e){Debug.LogWarning("AZ light cookie "+e.Message);}
    }
    public void AzDefaults(Material m){
        var pack=AzSource(m.shader.name);
        if(pack==null||!m.HasProperty("_SpotDefaultCookie"))return;
        if(!bundles.TryGetValue(pack.key+".cookie",out var bundle))bundle=bundles[pack.key];
        var cookie=bundle.LoadAsset<Texture2D>("unity_spot_default_cookie");
        if(cookie)m.SetTexture("_SpotDefaultCookie",cookie);
    }
}
