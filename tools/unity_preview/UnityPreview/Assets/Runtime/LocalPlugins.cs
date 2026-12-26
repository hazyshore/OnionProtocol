using System;
using System.Collections.Generic;
using System.Collections;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using UnityEngine;

// Optional local managed plugins live only in this preview process. The
// desktop stages the user's selected inventory entries outside the game.
internal sealed partial class PluginLab {
#pragma warning disable 0649
    [Serializable] sealed class LocalItem {
        public string key,hash,kind,error,status;
        public string[] needs;
        [NonSerialized] public Assembly assembly;
        public string[] entries;
    }
    [Serializable] sealed class LocalManifest { public LocalItem[] items; }
#pragma warning restore 0649
    LocalManifest local;
    readonly List<Entry> candidates=new List<Entry>();
    readonly Dictionary<string,Entry> byType=new Dictionary<string,Entry>();
    static readonly HashSet<string> legacyHarmony=new HashSet<string>{"BepInEx.Harmony","0Harmony20","HarmonyXInterop"};
    static readonly HashSet<string> support=new HashSet<string>(legacyHarmony){"UnityEngine.Networking","UniTask","UniRx","Vectrosity","ZString",
        "Unity.Postprocessing.Runtime","Sirenix.Serialization","Obi","XUnity.Common",
        "DOTween","DOTween46","Sirenix.OdinInspector.Attributes","Sirenix.Utilities",
        "System.Memory","System.Buffers","System.Numerics.Vectors","System.Runtime.CompilerServices.Unsafe"};
    Assembly ResolveSupport(object sender,ResolveEventArgs args){
        var id=new AssemblyName(args.Name).Name;
        if(!support.Contains(id)||!pins.ContainsKey(id))return null;
        lock(loaded){
            try{return Load(id);}
            catch(Exception ex){Problem(id,ex);return null;}
        }
    }

    void StartupError(string message,string trace,LogType type){
        if(type!=LogType.Exception&&type!=LogType.Error)return;
        var item=startingEntry;
        if(item==null&&trace!=null){
            foreach(var pair in byType)if(trace.Contains(pair.Key+".")){item=pair.Value;break;}
        }
        var reason=Failure(message,"初始化异常");
        // Some Mono loader exceptions have no stack. Only attribute them
        // when one registered entry references the missing assembly.
        if(item==null&&reason.StartsWith("无法加载组件 ",StringComparison.Ordinal)){
            string name=reason.Substring("无法加载组件 ".Length);
            var owners=registered.Where(e=>e.item!=null&&e.item.assembly.GetReferencedAssemblies()
                .Any(r=>r.Name==name)).Take(2).ToArray();
            if(owners.Length==1)item=owners[0];
        }
        if(item!=null&&item.error==null)item.error=reason;
    }
    static string Failure(string message,string fallback){
        // Return an assembly name only. Paths and stack traces stay in the player log.
        var match=System.Text.RegularExpressions.Regex.Match(message??"",
            @"Could not load file or assembly '([A-Za-z0-9_. -]{1,100})[',]");
        if(match.Success)return "无法加载组件 "+match.Groups[1].Value;
        match=System.Text.RegularExpressions.Regex.Match(message??"",
            @"(?:Invalid type |Could not load type ')([A-Za-z0-9_.+]{1,100})");
        if(match.Success)return "游戏类型不可用 "+match.Groups[1].Value;
        match=System.Text.RegularExpressions.Regex.Match(message??"",
            @"(?:Method not found: |Field not found: )([A-Za-z0-9_.:+ ]{1,110})");
        if(match.Success)return "接口不匹配 "+match.Groups[1].Value;
        if((message??"").Contains("Cannot deserialize type"))return "XML 数据结构不兼容";
        if((message??"").Contains("NullReferenceException"))return "初始化时缺少运行对象";
        return fallback;
    }
    static string Explain(Exception ex){
        var cause=ex.GetBaseException();
        if(cause is FileNotFoundException||cause is FileLoadException)return Failure(cause.Message,"依赖项无法加载");
        if(cause is BadImageFormatException)return "程序集格式不兼容";
        if(cause is MissingMemberException)return "插件接口不匹配";
        if(cause is TypeLoadException||cause is ReflectionTypeLoadException)return Failure(cause.Message,"类型不兼容或缺少游戏组件");
        return "初始化失败 · "+cause.GetType().Name;
    }
    static void StartLegacyEntry(Type entry,Component component){
        // Older versions search for an English culture name equal to a
        // Unity enum. ChineseSimplified, for example, has no such match.
        if(entry.FullName=="KK_CoordinateLoadOption.KK_CoordinateLoadOption"){
            var resources=entry.Assembly.GetType("KK_CoordinateLoadOption.StringResources.StringResourcesManager");
            var ui=resources?.GetProperty("UICulture",BindingFlags.Static|BindingFlags.Public|BindingFlags.NonPublic);
            if(ui?.PropertyType==typeof(System.Globalization.CultureInfo)&&ui.CanWrite&&ui.GetValue(null)==null)
                ui.SetValue(null,System.Globalization.CultureInfo.CurrentUICulture);
        }
        // Unity 2022 does not call the old KK Main message. Only handle this
        // known entry shape, and never call it twice if Unity already did.
        if(entry.FullName!="KK_Plugins.UncensorSelector"||entry.Assembly.GetName().Name!="KK_UncensorSelector")return;
        const BindingFlags flags=Any|BindingFlags.DeclaredOnly;
        var main=entry.GetMethod("Main",flags,null,Type.EmptyTypes,null);
        var logger=entry.GetField("Logger",flags);
        if(main==null||main.IsStatic||main.ReturnType!=typeof(void)||logger==null||!logger.IsStatic||
            entry.GetMethod("Awake",flags)!=null||entry.GetMethod("Start",flags)!=null)return;
        if(logger.GetValue(null)==null)main.Invoke(component,null);
        if(logger.GetValue(null)==null)throw new InvalidOperationException("Legacy entry did not initialize");
        Debug.Log("LOCAL initialized "+entry.FullName+".Main");
    }
    // Unity 2022's XmlSerializer requires a public setter on XML elements.
    // Adapt only the unsigned legacy mask DTO in the verified memory copy.
    Assembly LoadMaskData(FileStream stream,AssemblyName identity){
        if(identity.Name!="KK_ChaAlphaMask"||identity.GetPublicKeyToken()?.Length>0)return null;
        var definition=Load("Mono.Cecil").GetType("Mono.Cecil.ModuleDefinition",true);
        stream.Position=0;
        using(var module=(IDisposable)definition.GetMethod("ReadModule",new[]{typeof(Stream)}).Invoke(null,new object[]{stream}))
        using(var output=new MemoryStream()){
            var type=definition.GetMethod("GetType",new[]{typeof(string)}).Invoke(module,new object[]{"KK_ChaAlphaMask.MaskProperty"});
            if(type==null)return null;
            int changed=0;
            foreach(var property in Read<IEnumerable>(type,"Properties")){
                var setter=Read<object>(property,"SetMethod");
                if(setter==null||!Read<bool>(setter,"IsPrivate")||Read<bool>(setter,"IsStatic"))continue;
                if(!Read<IEnumerable>(property,"CustomAttributes").Cast<object>().Any(a=>
                    Read<string>(Read<object>(a,"AttributeType"),"FullName")=="System.Xml.Serialization.XmlElementAttribute"))continue;
                Write(setter,"IsPublic",true);
                changed++;
            }
            if(changed==0)return null;
            definition.GetMethod("Write",new[]{typeof(Stream)}).Invoke(module,new object[]{output});
            Debug.Log("CHAIN legacy XML elements="+changed);
            return Assembly.Load(output.ToArray());
        }
    }
    // Only follow references into explicitly supported, verified libraries.
    // Legacy Harmony has a multi-hop shim chain outside the plugin catalog.
    void ResolveReferences(Assembly assembly,HashSet<string> visited){
        foreach(var reference in assembly.GetReferencedAssemblies()){
            string id=reference.Name;
            if(!support.Contains(id)||!pins.ContainsKey(id)||!visited.Add(id))continue;
            try{ResolveReferences(Load(id),visited);}
            catch(Exception ex){
                if(legacyHarmony.Contains(id)||id=="XUnity.Common")throw;
                Problem(id,ex);
            }
        }
    }
    // An unapproved support library must also hold back its consumers.
    // Use only the selected dependency graph, not optional DLL references.
    void PropagatePending(){
        var consumers=new Dictionary<string,List<LocalItem>>();
        var pending=new Queue<LocalItem>();
        foreach(var item in local.items){
            if(item.status.Contains("等待确认信任"))pending.Enqueue(item);
            foreach(var key in item.needs??Array.Empty<string>()){
                if(!consumers.TryGetValue(key,out var list))consumers[key]=list=new List<LocalItem>();
                list.Add(item);
            }
        }
        while(pending.Count>0){
            var dependency=pending.Dequeue();
            if(!consumers.TryGetValue(dependency.key,out var list))continue;
            foreach(var item in list)if(item.status=="library"){
                item.status=dependency.status;
                pending.Enqueue(item);
            }
        }
    }
    public void LoadLocal(string output){
        if(selection==null||!Wants("local"))return;
        local=JsonUtility.FromJson<LocalManifest>(File.ReadAllText(Path.Combine(output,"local-plugins.json")));
        if(local?.items==null)throw new InvalidDataException("Invalid local plugin selection");
        // Harmony inspects game UI fields during Awake even without a Maker scene.
        // Use the game's pinned TMP identity, never probe arbitrary Managed files.
        if(configured){
            AppDomain.CurrentDomain.AssemblyResolve+=ResolveSupport;
            try{Load(game=="KK"?"TextMeshPro-1.0.55.56.0b12":"Unity.TextMeshPro");}
            catch(Exception ex){Problem("TextMeshPro",ex);}
            // Harmony resolves async signatures in Assembly-CSharp even
            // when the plugin has no direct reference to UniTask.
            foreach(var id in new[]{"UniTask","System.Buffers","System.Numerics.Vectors","System.Runtime.CompilerServices.Unsafe",
                "System.Memory","ZString","DOTween","DOTween46","Sirenix.Utilities","Sirenix.OdinInspector.Attributes","Sirenix.Serialization"})
                if(pins.ContainsKey(id)&&!AppDomain.CurrentDomain.GetAssemblies().Any(a=>a.GetName().Name==id))
                    try{Load(id);}catch(Exception ex){Problem(id,ex);}
        }
        foreach(var item in local.items){
            if(!System.Text.RegularExpressions.Regex.IsMatch(item.key??"","^dll-[a-f0-9]{64}$"))throw new InvalidDataException("Invalid local plugin key");
            if(!string.IsNullOrEmpty(item.error)){item.status="error:"+item.error;continue;}
            if(!configured){item.status="error:"+(failures.TryGetValue("base",out var reason)?reason:"运行环境未就绪");continue;}
            try{
                string file=Path.Combine(output,"local-plugins",item.key+".dll");
                using(var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read))
                using(var sha=SHA256.Create()){
                    if(stream.Length>128<<20||BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant()!=item.hash)
                        throw new InvalidDataException("Local dependency changed");
                    var identity=AssemblyName.GetAssemblyName(file);
                    if(AppDomain.CurrentDomain.GetAssemblies().Any(a=>string.Equals(a.GetName().Name,identity.Name,StringComparison.OrdinalIgnoreCase))){
                        item.status="error:同名程序集已存在";continue;
                    }
                    item.assembly=LoadMaskData(stream,identity)??Assembly.LoadFrom(file);
                    item.status="library";
                }
            }catch(Exception ex){item.status="error:"+Explain(ex);Problem("Local assembly",ex);}
        }
        if(!configured)return;
        // Resolve only referenced game support libraries from verified pins.
        // Other plugin DLLs still require explicit selection by content hash.
        foreach(var item in local.items.Where(i=>i.assembly!=null)){
            try{ResolveReferences(item.assembly,new HashSet<string>());}
            catch(Exception ex){
                item.status="error:"+(ex is PendingTrust||ex is InvalidDataException?ex.Message:Explain(ex));
                Problem("plugin dependency",ex);
            }
        }
        PropagatePending();
        try{
            BeginChain();
            ProvideBuiltins();
            Application.logMessageReceived+=StartupError;
            foreach(var item in local.items){
                if(item.assembly==null||item.status.StartsWith("error:"))continue;
                try{
                    var types=Types(item.assembly);
                    string typeError=null;
                    foreach(var t in types){
                        try{
                            if(t.IsAbstract||!basePlugin.IsAssignableFrom(t))continue;
                            var e=Describe(t,item);
                            if(e==null)continue;
                            candidates.Add(e);
                            if(item.assembly.GetName().Name==game+"_OverlayMods"&&
                               (e.guid=="KSOX_GUI"||e.guid=="KCOX_GUI"))Reject(e,"需要 Maker 界面");
                        }catch(Exception ex){typeError=Explain(ex);Problem("metadata "+t.FullName,ex);}
                    }
                    if(item.kind=="plugin"&&!candidates.Any(e=>e.item==item))
                        item.status="error:"+(typeError??"未找到兼容入口或缺少游戏组件");
                }catch(Exception ex){item.status="error:"+Explain(ex);Problem("metadata",ex);}
            }
            StartChain(candidates.Where(e=>e.error==null&&!e.item.status.StartsWith("error:")).ToList());
        }catch(Exception ex){
            Problem("chainloader",ex);
            foreach(var item in local.items)if(item.assembly!=null&&item.kind=="plugin"&&item.status=="library")
                item.status="error:BepInEx · "+Explain(ex);
        }
    }
    public void ReportLocal(string output){
        if(local==null)return;
        Application.logMessageReceived-=StartupError;
        // Start and the first KKAPI callbacks can fail after Awake. Propagate
        // hard failures without treating optional dependencies as mandatory.
        foreach(var e in registered){
            if(e.item==null)continue;
            if(e.error==null&&(!e.instance||!e.instance.gameObject.activeInHierarchy))e.error="插件已自行停止";
            if(e.error==null)e.error=DependencyProblem(e);
            if(e.error!=null){
                provided.Remove(e.guid);
                pluginInfos.Remove(e.guid);
                if(e.instance is Behaviour behaviour&&behaviour){
                    try{behaviour.enabled=false;}catch(Exception ex){Problem("disable "+e.guid,ex);}
                }
            }
        }
        foreach(var item in local.items){
            var entries=candidates.Where(e=>e.item==item).ToArray();
            if(entries.Length>0&&!item.status.StartsWith("error:")){
                item.entries=entries.Select(e=>e.guid+" · "+(e.error??"入口已启动")).ToArray();
                var ok=entries.Count(e=>e.error==null);
                var reason=entries.FirstOrDefault(e=>e.error!=null)?.error;
                item.status=ok==0?"error:"+reason:ok==entries.Length?"started":"partial:"+ok+"/"+entries.Length+" · "+reason;
                foreach(var row in item.entries)Debug.Log("CHAIN result "+row);
            }
            Debug.Log("LOCAL "+item.key+" "+item.status);
        }
        File.WriteAllText(Path.Combine(output,"local-status.json"),JsonUtility.ToJson(local));
    }
    public void CloseLocal(){
        AppDomain.CurrentDomain.AssemblyResolve-=ResolveSupport;
        Application.logMessageReceived-=StartupError;
        if(local==null)return;
        EndChain();
        local=null;
    }
}
