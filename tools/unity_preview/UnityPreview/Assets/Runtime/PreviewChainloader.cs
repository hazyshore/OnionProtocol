// BepInEx 5.4.23.5 Bootstrap/Chainloader.cs (Start), adapted to a verified
// manifest and compatible BepInEx 5 interfaces. Copyright (c) 2018 Bepis, MIT.
// See Resources/BepInEx-LICENSE.txt and ../../../CHAINLOADER.md.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using UnityEngine;

internal sealed partial class PluginLab {
    sealed class Entry {
        public LocalItem item;
        public Type type;
        public object info;
        public string guid;
        public Version version;
        public string[] conflicts,processes;
        public object[] dependencies;
        public Component instance;
        public string error;
        public string[] Requires=>dependencies.Select(x=>Read<string>(x,"DependencyGUID")).ToArray();
    }
    readonly List<Entry> registered=new List<Entry>();
    readonly Dictionary<string,Version> provided=new Dictionary<string,Version>();
    IDictionary pluginInfos;
    IList instances,dependencyErrors;
    Type chain,basePlugin;
    GameObject manager;
    FieldInfo gameContainer;
    GameObject gameControllers;
    GameObject adapterHost;
    PropertyInfo apiInstance;
    Component previewApi;
    Entry startingEntry;
    static T Read<T>(object obj,string key)=>(T)obj.GetType().GetProperty(key,Any).GetValue(obj);
    static void Write(object obj,string key,object value)=>obj.GetType().GetProperty(key,Any).SetValue(obj,value);
    static Type[] Types(Assembly a){
        try{return a.GetTypes();}
        catch(ReflectionTypeLoadException ex){return ex.Types.Where(t=>t!=null).ToArray();}
    }
    void BeginChain(){
        var bep=Load("BepInEx");
        chain=bep.GetType("BepInEx.Bootstrap.Chainloader",true);
        basePlugin=bep.GetType("BepInEx.BaseUnityPlugin",true);
        // Configure already set an isolated Paths root. Do not call Start:
        // its directory scan would ignore the desktop's per-file selection.
        var initialize=chain.GetMethods(Any).Where(m=>m.IsStatic&&m.Name=="Initialize")
            .OrderByDescending(m=>m.GetParameters().Length).FirstOrDefault(m=>{
                var p=m.GetParameters();
                return !m.ContainsGenericParameters&&p.Length>=1&&p.Length<=3&&p[0].ParameterType==typeof(string)&&
                    (p.Length<2||p[1].ParameterType==typeof(bool))&&
                    (p.Length<3||!p[2].ParameterType.IsValueType);
            });
        var loadedField=chain.GetField("_loaded",Any);
        if(initialize==null||loadedField==null||!loadedField.IsStatic||loadedField.FieldType!=typeof(bool))
            throw new MissingMemberException("BepInEx Chainloader.Initialize");
        initialize.Invoke(null,new object[]{null,false,null}.Take(initialize.GetParameters().Length).ToArray());
        // Claim the single startup pass before any component can recursively
        // trigger a second, unfiltered Chainloader.Start directory scan.
        loadedField.SetValue(null,true);
        pluginInfos=chain.GetProperty("PluginInfos",Any)?.GetValue(null) as IDictionary
            ??throw new MissingMemberException("Chainloader.PluginInfos");
        instances=chain.GetField("_plugins",Any)?.GetValue(null) as IList??new ArrayList();
        dependencyErrors=chain.GetProperty("DependencyErrors",Any)?.GetValue(null) as IList??new ArrayList();
        manager=new GameObject("BepInEx_Manager");
        manager.hideFlags=HideFlags.HideAndDontSave;
        UnityEngine.Object.DontDestroyOnLoad(manager);
        chain.GetProperty("ManagerObject",Any).SetValue(null,manager);
        Debug.Log("CHAIN initialized "+bep.GetName().Version);
    }
    Entry Describe(Type t,LocalItem item){
        var bep=basePlugin.Assembly;
        object[] Attr(string name)=>t.GetCustomAttributes(bep.GetType("BepInEx."+name,true),true);
        var meta=Attr("BepInPlugin").FirstOrDefault();
        if(meta==null)return null;
        var guid=Read<string>(meta,"GUID");
        var version=Read<Version>(meta,"Version");
        if(version==null||!Regex.IsMatch(guid??"",@"^[a-zA-Z0-9._\-]+$"))throw new FormatException("Invalid BepInPlugin");
        var info=Activator.CreateInstance(bep.GetType("BepInEx.PluginInfo",true));
        Write(info,"Metadata",meta);
        Write(info,"TypeName",t.FullName);
        Write(info,"Location",t.Assembly.Location);
        var target=info.GetType().GetProperty("TargettedBepInExVersion",Any)??info.GetType().GetProperty("TargetedBepInExVersion",Any);
        if(target?.CanWrite==true)target.SetValue(info,t.Assembly.GetReferencedAssemblies().FirstOrDefault(x=>x.Name=="BepInEx")?.Version??new Version());
        object[] Attributes(string name,string prop){
            var values=Attr(name);
            var a=Array.CreateInstance(bep.GetType("BepInEx."+name,true),values.Length);
            Array.Copy(values,a,values.Length);
            Write(info,prop,a);
            return values;
        }
        return new Entry{guid=guid,version=version,item=item,info=info,type=t,
            processes=Attributes("BepInProcess","Processes").Select(x=>Read<string>(x,"ProcessName")).ToArray(),
            dependencies=Attributes("BepInDependency","Dependencies"),
            conflicts=Attributes("BepInIncompatibility","Incompatibilities").Select(x=>Read<string>(x,"IncompatibilityGUID")).ToArray()};
    }
    bool MatchesProcess(Entry entry){
        var allowed=game=="KKS"?new[]{"KoikatsuSunshine"}:new[]{"Koikatu","Koikatsu","Koikatsu Party"};
        return entry.processes.Length==0||entry.processes.Any(p=>allowed.Contains(
            System.IO.Path.GetFileNameWithoutExtension(p),StringComparer.OrdinalIgnoreCase));
    }
    // Only advertise the actual runtime surfaces provided by the native
    // adapters. Maker/Studio modules in those same assemblies are absent.
    void Provide(string id,string guid){
        try{
            var asm=Load(id);
            foreach(var t in Types(asm).Where(t=>!t.IsAbstract&&basePlugin.IsAssignableFrom(t))){
                var e=Describe(t,null);
                if(e==null||!string.Equals(e.guid,guid,StringComparison.OrdinalIgnoreCase))continue;
                if(corrector&&corrector.GetType()==t)e.instance=corrector;
                if(guid=="marco.kkapi"||id==game+"_MaterialEditor"||id==game+"_DynamicBoneEditor"){
                    // Supply PluginInfo.Instance for integrations that reflect
                    // on KKAPI. Never invoke its game/Maker/Studio Awake.
                    pluginInfos[e.guid]=e.info;
                    try{
                        e.instance=adapterHost.AddComponent(t);
                        var prop=guid=="marco.kkapi"?t.GetProperty("Instance",Any|BindingFlags.DeclaredOnly):null;
                        if(prop?.CanWrite==true&&prop.PropertyType==t&&prop.GetSetMethod(true).IsStatic&&prop.GetValue(null)==null){
                            previewApi=e.instance;
                            prop.SetValue(null,previewApi);
                            apiInstance=prop;
                        }
                    }catch(Exception ex){Problem(id+" instance",ex);}
                }
                Write(e.info,"Instance",e.instance);
                Register(e);
                Debug.Log("CHAIN adapter "+e.guid+" "+e.version);
                return;
            }
        }catch(Exception ex){Problem("adapter "+id,ex);}
    }
    void ProvideBuiltins(){
        string prefix=game=="KK"?"":"KKS_";
        if(events!=null){
            adapterHost=new GameObject("Preview adapters");
            adapterHost.SetActive(false);
            adapterHost.transform.SetParent(manager.transform,false);
            try{events.PrepareManager(adapterHost);}catch(Exception ex){Problem("character registry",ex);}
            try{events.PrepareScene(adapterHost);}catch(Exception ex){Problem("scene registry",ex);}
            Provide(game+"API","marco.kkapi");
            Provide(prefix+"ExtensibleSaveFormat","com.bepis.bepinex.extendedsave");
            // GameAPI.RegisterExtraBehaviour needs a container. Register its
            // components without starting a play session or firing save events.
            var api=Load(game+"API").GetType("KKAPI.MainGame.GameAPI");
            var field=api?.GetField("_functionControllerContainer",Any);
            if(field?.FieldType==typeof(GameObject)&&field.GetValue(null)==null){
                gameControllers=new GameObject("Preview game controllers");
                gameControllers.transform.SetParent(manager.transform,false);
                gameControllers.SetActive(false);
                field.SetValue(null,gameControllers);
                gameContainer=field;
            }
        }
        if(materialReady)Provide(game+"_MaterialEditor","com.deathweasel.bepinex.materialeditor");
        if(boneEditor!=null)Provide(game+"_DynamicBoneEditor","com.deathweasel.bepinex.dynamicboneeditor");
        if(corrector)Provide(prefix+"ColorCorrector","com.bepis.bepinex.colorcorrector");
        if(Wants("bpc"))Provide(prefix+"BreastPhysicsController","com.snw.bepinex.breastphysicscontroller");
        if(Wants("colliders"))Provide(game+"_Colliders","com.deathweasel.bepinex.colliders");
    }
    void Register(Entry e){
        registered.Add(e);
        pluginInfos[e.guid]=e.info;
        provided[e.guid]=e.version;
        if(e.instance)instances.Add(e.instance);
    }
    void Reject(Entry e,string reason){
        e.error=reason;
        dependencyErrors.Add(e.guid+" "+reason);
        Debug.LogWarning("CHAIN skipped "+e.guid+" "+reason);
    }
    string DependencyProblem(Entry e){
        foreach(var dep in e.dependencies){
            if((Convert.ToInt32(Read<object>(dep,"Flags"))&1)==0)continue;
            var guid=Read<string>(dep,"DependencyGUID");
            var minimum=Read<Version>(dep,"MinimumVersion");
            if(!provided.TryGetValue(guid,out var v))return "依赖未就绪 "+guid;
            if(minimum!=null&&v<minimum)return "需要 "+guid+" ≥ "+minimum+"，当前 "+v;
        }
        return null;
    }
    void StartOne(Entry e){
        string problem=DependencyProblem(e);
        if(problem!=null){Reject(e,problem);return;}
        // This build stops itself during Start when its type-only companion
        // references are absent. These are NOT BepInDependency edges: some
        // companions start after JetPack and only need to be mapped here.
        if(e.guid=="madevil.JetPack"&&e.version.ToString()=="2.9.1.0"){
            var missing=new[]{"LaunchPad.LaunchPad","PlusPack.MoreOutfits","WhateverTheFuck.WhateverTheFuck"}
                .Where(type=>!local.items.Any(i=>i.assembly!=null&&i.status=="library"&&i.assembly.GetType(type)!=null))
                .Select(type=>type.Split('.')[0]).ToArray();
            if(missing.Length>0){Reject(e,"需同时勾选 "+string.Join("、",missing));return;}
        }
        try{
            startingEntry=e;
            byType[e.type.FullName]=e;
            pluginInfos[e.guid]=e.info;
            e.instance=manager.AddComponent(e.type);
            if(!e.instance)throw new InvalidOperationException("Missing component");
            if(e.error==null)StartLegacyEntry(e.type,e.instance);
            if(e.error==null){
                Write(e.info,"Instance",e.instance);
                Register(e);
                Debug.Log("CHAIN started "+e.guid+" "+e.version);
            }
        }catch(Exception ex){Reject(e,Explain(ex));Problem("entry "+e.guid,ex);}
        finally{
            startingEntry=null;
            if(e.error!=null){
                pluginInfos.Remove(e.guid);
                if(e.instance)UnityEngine.Object.Destroy(e.instance);
            }
        }
    }
    void StartChain(List<Entry> pluginInfosToLoad){
        var dependencyDict=new SortedDictionary<string,IEnumerable<string>>(StringComparer.InvariantCultureIgnoreCase);
        var pluginsByGUID=new Dictionary<string,Entry>();
        foreach(var group in pluginInfosToLoad.GroupBy(info=>info.guid)){
            foreach(var e in group.OrderByDescending(x=>x.version)){
                if(!MatchesProcess(e)){Reject(e,"仅限 "+string.Join(" / ",e.processes));continue;}
                if(pluginsByGUID.ContainsKey(e.guid)||provided.ContainsKey(e.guid)){Reject(e,"重复的插件标识 "+e.guid);continue;}
                dependencyDict[e.guid]=e.Requires;
                pluginsByGUID[e.guid]=e;
            }
        }
        foreach(var e in pluginsByGUID.Values.ToList()){
            var conflict=e.conflicts.FirstOrDefault(g=>pluginsByGUID.ContainsKey(g)||provided.ContainsKey(g));
            if(conflict==null)continue;
            pluginsByGUID.Remove(e.guid);
            dependencyDict.Remove(e.guid);
            Reject(e,"插件冲突 "+conflict);
        }
        // A cycle must not prevent unrelated chains from starting.
        IEnumerable<string> Dependencies(string key)=>dependencyDict.TryGetValue(key,out var deps)?deps:Array.Empty<string>();
        var done=new HashSet<string>();
        foreach(var root in dependencyDict.Keys){
            if(done.Contains(root))continue;
            try{
                foreach(var guid in TopologicalSort(new[]{root},Dependencies))
                    if(done.Add(guid)&&pluginsByGUID.TryGetValue(guid,out var e))StartOne(e);
            }catch(Exception ex){Reject(pluginsByGUID[root],"依赖循环");Problem("dependency sort",ex);}
        }
    }
    void EndChain(){
        if(apiInstance!=null&&ReferenceEquals(apiInstance.GetValue(null),previewApi))apiInstance.SetValue(null,null);
        if(gameContainer!=null&&ReferenceEquals(gameContainer.GetValue(null),gameControllers))gameContainer.SetValue(null,null);
        foreach(var e in registered){
            pluginInfos.Remove(e.guid);
            if(e.instance)instances.Remove(e.instance);
        }
        registered.Clear();
        if(manager){
            chain.GetProperty("ManagerObject",Any).SetValue(null,null);
            UnityEngine.Object.Destroy(manager);
        }
    }
    // BepInEx/Utility.cs (v5.4.23.5), verbatim.

		public static IEnumerable<TNode> TopologicalSort<TNode>(IEnumerable<TNode> nodes, Func<TNode, IEnumerable<TNode>> dependencySelector)
		{
			List<TNode> sorted_list = new List<TNode>();

			HashSet<TNode> visited = new HashSet<TNode>();
			HashSet<TNode> sorted = new HashSet<TNode>();

			foreach (TNode input in nodes)
			{
				Stack<TNode> currentStack = new Stack<TNode>();
				if (!Visit(input, currentStack))
				{
					throw new Exception("Cyclic Dependency:\r\n" + currentStack.Select(x => $" - {x}") //append dashes
																			   .Aggregate((a, b) => $"{a}\r\n{b}")); //add new lines inbetween
				}
			}


			return sorted_list;

			bool Visit(TNode node, Stack<TNode> stack)
			{
				if (visited.Contains(node))
				{
					if (!sorted.Contains(node))
					{
						return false;
					}
				}
				else
				{
					visited.Add(node);

					stack.Push(node);

					foreach (var dep in dependencySelector(node))
						if (!Visit(dep, stack))
							return false;


					sorted.Add(node);
					sorted_list.Add(node);

					stack.Pop();
				}

				return true;
			}
		}
}
