using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using UnityEngine;

internal sealed partial class PluginLab {
    [Serializable] sealed class Review {
        public string token,path,version,sha,group;
    }
    [Serializable] sealed class TrustReport {public Review[] files;}
    sealed class PendingTrust:Exception {
        public PendingTrust(string id):base(id+" 等待确认信任"){}
    }
    readonly Dictionary<string,Review> reviews=new Dictionary<string,Review>();
    readonly Dictionary<string,string> alternatives=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
    readonly HashSet<string> approved=new HashSet<string>(StringComparer.Ordinal);
    readonly string bepRoot;
    bool searched;
    static readonly string[] coreLibraries={"Mono.Cecil","MonoMod.Utils","MonoMod.RuntimeDetour","0Harmony","BepInEx"};
    static bool GameScript(string id)=>id=="Assembly-CSharp"||id=="Assembly-CSharp-firstpass";
    string Group(string id){
        if(coreLibraries.Contains(id)||GameScript(id))return "core";
        if(id==game+"API"||id==(game=="KK"?"ExtensibleSaveFormat":"KKS_ExtensibleSaveFormat"))return "api";
        if(id==game+"_MaterialEditor")return "material";
        if(id==game+"_DynamicBoneEditor")return "bones";
        if(id==(game=="KK"?"ColorCorrector":"KKS_ColorCorrector"))return "color";
        if(id==(game=="KK"?"BreastPhysicsController":"KKS_BreastPhysicsController"))return "bpc";
        if(id==game+"_Colliders")return "colliders";
        if(id=="XUnity.Common"||legacyHarmony.Contains(id))return "local";
        return null;
    }
    // Look for a moved adapter by exact filename. Do not follow directory
    // junctions or pick an arbitrary version when multiple copies exist.
    void FindAlternatives(){
        searched=true;
        var pending=new Stack<string>();
        pending.Push(Path.Combine(bepRoot,"plugins"));
        while(pending.Count>0){
            var dir=pending.Pop();
            try{
                if((File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0)continue;
                foreach(var child in Directory.EnumerateDirectories(dir))pending.Push(child);
                foreach(var file in Directory.EnumerateFiles(dir,"*.dll")){
                    string name=Path.GetFileName(file);
                    alternatives[name]=alternatives.ContainsKey(name)?null:file;
                }
            }catch(IOException){}catch(UnauthorizedAccessException){}
        }
    }
    string LibraryPath(Pin pin){
        const string prefix="BepInEx/";
        if(!pin.file.StartsWith(prefix,StringComparison.Ordinal))
            return Path.GetFullPath(Path.Combine(root,pin.file));
        string path=Path.GetFullPath(Path.Combine(bepRoot,pin.file.Substring(prefix.Length)));
        if(!File.Exists(path)&&pin.file.StartsWith("BepInEx/plugins/",StringComparison.Ordinal)){
            if(!searched)FindAlternatives();
            if(alternatives.TryGetValue(Path.GetFileName(path),out var found)){
                if(found==null)throw new InvalidDataException("多个同名插件 "+Path.GetFileName(path));
                path=found;
            }
        }
        return path;
    }
    static string Hash(SHA256 sha,byte[] bytes)=>BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","").ToLowerInvariant();
    // Read metadata with the already verified Cecil, never load the candidate
    // to inspect it. KK and KKS scripts share names and version 0.0.0.0.
    void CheckGameScript(string id,byte[] bytes){
        if(!loaded.TryGetValue("Mono.Cecil",out var cecil))throw new InvalidDataException("请先确认 Mono.Cecil");
        var definition=cecil.GetType("Mono.Cecil.ModuleDefinition",true);
        using(var input=new MemoryStream(bytes,false))
        using(var module=(IDisposable)definition.GetMethod("ReadModule",new[]{typeof(Stream)}).Invoke(null,new object[]{input})){
            string engine=game=="KK"?"UnityEngine":"UnityEngine.CoreModule";
            if(!Read<IEnumerable>(module,"AssemblyReferences").Cast<object>().Any(r=>Read<string>(r,"Name")==engine))
                throw new InvalidDataException(id+" 与 "+game+" 的 Unity 版本不匹配");
            var getType=definition.GetMethod("GetType",new[]{typeof(string)});
            var required=id=="Assembly-CSharp"?new[]{"ChaControl","ChaInfo","ChaFileCoordinate"}:
                new[]{"UnityStandardAssets.ImageEffects.BloomAndFlares"};
            foreach(string type in required)
                if(getType.Invoke(module,new object[]{type})==null)
                    throw new InvalidDataException(id+" 缺少游戏类型 "+type);
        }
    }
    byte[] VerifyLibrary(string id,Pin pin,string path,FileStream file,out string digest){
        if(file.Length>32<<20)throw new InvalidDataException("assembly too large");
        using(var reader=new BinaryReader(file,Encoding.UTF8,true))
        using(var sha=SHA256.Create()){
            byte[] bytes=reader.ReadBytes((int)file.Length);
            if(bytes.Length!=file.Length)throw new EndOfStreamException();
            digest=Hash(sha,bytes);
            if(digest==pin.sha||digest==pin.legacy)return bytes;
            string group=Group(id);
            if(selection==null||group==null||(!GameScript(id)&&!pin.file.StartsWith("BepInEx/",StringComparison.Ordinal)))
                throw new InvalidDataException("unverified "+id);
            // Read the assembly identity as metadata, before any code is loaded.
            var identity=AssemblyName.GetAssemblyName(path);
            if(!String.Equals(identity.Name,id,StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException(id+" 程序集名称不符");
            if(id=="BepInEx"&&identity.Version.Major!=5)
                throw new InvalidDataException("仅支持 BepInEx 5.x，当前 "+identity.Version);
            if(GameScript(id))CheckGameScript(id,bytes);
            string token=Hash(sha,Encoding.UTF8.GetBytes(game+"\0"+path.ToUpperInvariant()+"\0"+digest));
            reviews[id]=new Review{token=token,path=path,version=identity.Version.ToString(),sha=digest,group=group};
            if(!approved.Contains(token))throw new PendingTrust(GameScript(id)?"游戏基础库 "+id:id);
            return bytes;
        }
    }
    // Review the complete selection even when the first shared dependency
    // fails. Load always reopens and rechecks the actual bytes independently.
    public void ReportTrust(string output){
        foreach(var pair in pins){
            string id=pair.Key;
            var pin=pair.Value;
            if(loaded.ContainsKey(id)||reviews.ContainsKey(id))continue;
            string group=Group(id);
            if(group==null||group=="local"||(group!="core"&&!Wants(group)))continue;
            try{
                string path=LibraryPath(pin);
                using(var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read))
                    VerifyLibrary(id,pin,path,file,out _);
            }catch(Exception){/* Load reports failures against the corresponding adapter. */}
        }
        var report=new TrustReport{files=reviews.Values.OrderBy(r=>r.path,StringComparer.Ordinal).ToArray()};
        File.WriteAllText(Path.Combine(output,"plugin-trust.json"),JsonUtility.ToJson(report));
    }
}
