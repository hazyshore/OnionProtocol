using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Collections.Generic;
using System.Collections;
using System.Xml;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object=UnityEngine.Object;

// Opt-in, standalone Mono player only. An assembly is executable code.
// Never take DLL names, probing paths or hashes from a character or scene.
internal sealed partial class PluginLab {
#pragma warning disable 0649
    [Serializable] sealed class Pin {public string game,file,sha,legacy;}
    [Serializable] sealed class Index {public Pin[] files;}
#pragma warning restore 0649
    readonly string root,game;
    readonly Dictionary<string,Pin> pins;
    readonly Dictionary<string,Assembly> loaded=new Dictionary<string,Assembly>();
    readonly Dictionary<string,string> libraryDigests=new Dictionary<string,string>();
    readonly Dictionary<string,string> failures=new Dictionary<string,string>();
    const BindingFlags Any=BindingFlags.Instance|BindingFlags.Static|BindingFlags.Public|BindingFlags.NonPublic;
    Type colorType,boneEditor;
    MethodInfo applyLegacyColor;
    MonoBehaviour corrector;
    Component bloom;
    MethodInfo setTexture;
    MethodInfo setColor,setFloat;
    public bool materialReady=>setTexture!=null;
    public bool Supports(string edition)=>string.Equals(game,edition,StringComparison.OrdinalIgnoreCase);
    public bool bloomReady{get;private set;}
    bool effects;
    Action<Texture> setRamp;
    Action<float> setShadowDepth,setLineDepth,setLineWidth;
    Action<int> setShaderType;

    // Resolve only the built-in state setters from the verified local
    // assembly. The preview owns its light, camera and render targets.
    void BindLighting(){
        var type=Load("Assembly-CSharp").GetType("ChaShader",true);
        Action<T> Setter<T>(string method){
            var target=type.GetMethod(method,BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Static,
                null,new[]{typeof(T)},null);
            return (Action<T>)Delegate.CreateDelegate(typeof(Action<T>),target);
        }
        setLineWidth=Setter<float>("ChangeLineWidth");
        setLineDepth=Setter<float>("ChangeLineColor");
        setShadowDepth=Setter<float>("ChangeAmbientShaodwColor");
        if(game=="KKS")setShaderType=Setter<int>("ChangeShaderType");
        setRamp=Setter<Texture>("ChangeRampTexture");
    }

    public bool ApplyLighting(Actor actor,float width,float depth,float lineDepth,bool initialize){
        if(setRamp==null)return false;
        try{
            if(initialize){
                var lighting=actor.data.lighting;
                setRamp(actor.ramp);
                if(lighting.shaderType>=0)setShaderType?.Invoke(lighting.shaderType);
                Debug.Log($"CHARACTER ChaShader game={game} ramp={(actor.ramp?1:0)} shaderType={lighting.shaderType}");
            }
            setLineWidth(width);
            setLineDepth(lineDepth);
            setShadowDepth(depth);
            return true;
        }catch(Exception ex){
            setRamp=null;
            Problem("lighting",ex);
            return false;
        }
    }
    readonly HashSet<string> selection;
    bool Wants(string id)=>selection==null||selection.Contains(id);
    [Serializable] sealed class PluginReport {
        public string api,material,bones,color,bpc,colliders;
    }
    public string Report(Actor actor){
        string Status(string key,bool ok,string assembly){
            if(!Wants(key))return "off";
            if(!ok||!loaded.TryGetValue(assembly,out var lib)){
                if(failures.TryGetValue("base",out var common))return "error:"+common;
                if(failures.TryGetValue(key,out var why))return "error:"+why;
                if(key!="color"&&key!="api"&&events==null)return "error:依赖未就绪";
                return "failed";
            }
            // ColorCorrector r18.2 uses the generic assembly version 1.0.
            return key=="color"&&applyLegacyColor!=null
                ?lib.GetCustomAttribute<AssemblyFileVersionAttribute>()?.Version??lib.GetName().Version.ToString()
                :lib.GetName().Version.ToString();
        }
        return JsonUtility.ToJson(new PluginReport{
            api=Status("api",events!=null,game+"API"),
            material=Status("material",materialReady,game+"_MaterialEditor"),
            bones=boneEditor!=null&&(actor.data.hairChains==null||actor.data.hairChains.Length==0)
                ?"unused":Status("bones",actor.hair!=null,game+"_DynamicBoneEditor"),
            bpc=Status("bpc",physics.parameters!=null,game=="KK"?"BreastPhysicsController":"KKS_BreastPhysicsController"),
            colliders=Status("colliders",physics.capsules.Count>0,game+"_Colliders"),
            color=Status("color",bloomReady,game=="KK"?"ColorCorrector":"KKS_ColorCorrector")
        });
    }
    CharacterEvents events;
    public void Activate(Actor actor){
        if(events!=null && Supports(actor.data.game)){
            try{events.Activate(actor);return;}
            catch(Exception ex){RecordFailure("api",game+"API reload",ex);CloseEvents();}
        }
        actor.portrait?.Apply();
        ReapplyFilter();
    }
    public void CloseEvents(){
        try{events?.Dispose();}finally{events=null;}
    }
    public void DetachCharacter(){
        events?.Detach();
        physics.parameters=null;
        physics.floor=false;
        physics.capsules.Clear();
    }
    public bool LibrariesUnchanged(){
        foreach(var pair in libraryDigests){
            using(var file=new FileStream(LibraryPath(pins[pair.Key]),FileMode.Open,FileAccess.Read,FileShare.Read)){
                if(file.Length>32<<20||!CardDigest.Matches(file,pair.Value))return false;
            }
        }
        return true;
    }
    public bool configured{get;private set;}
    public WardrobeShaders wardrobeShaders{get;private set;}
    public NativeHair AttachChains(SceneData data,Transform[] bones,HairChain[] chains,string role){
        if(!effects||!Wants("bones")||(selection!=null&&events==null)||!string.Equals(game,data.game,StringComparison.OrdinalIgnoreCase))return null;
        try{
            var db=Load("Assembly-CSharp").GetType("DynamicBone",true);
            var editor=boneEditor??Load(game+"_DynamicBoneEditor").GetType("KK_Plugins.DynamicBoneEditor.DynamicBoneData",true);
            return new NativeHair(bones,chains,data.contacts,db,editor,role);
        }catch(Exception e){RecordFailure("bones","DynamicBoneEditor",e);return null;}
    }
    public static void Problem(string stage,Exception ex){
        var why=ex.GetBaseException();
        Debug.LogWarning($"BRIDGE {stage} unavailable {why.GetType().Name}: {why.Message}\n{why.StackTrace}");
    }
    void RecordFailure(string key,string stage,Exception ex){
        var cause=ex.GetBaseException();
        const string prefix="unverified ";
        failures[key]=cause is InvalidDataException&&cause.Message.StartsWith(prefix,StringComparison.Ordinal)
            ?cause.Message.Substring(prefix.Length)+" 文件版本未验证"
            :cause is PendingTrust||cause is InvalidDataException?cause.Message
            :cause is MissingMemberException?stage+" 接口不匹配"
            :cause is FileNotFoundException||cause is DirectoryNotFoundException
                ?stage+" 缺少组件":stage+" · "+Explain(ex);
        Problem(stage,ex);
    }
    Assembly Load(string id,Action pump=null){
        if(loaded.TryGetValue(id,out var cached))return cached;
        var pin=pins[id];
        string path=LibraryPath(pin);
        if(!File.Exists(path))throw new InvalidDataException("找不到 "+id+".dll");
        Assembly assembly;
        // BepInEx.Paths inspects its own Location during initialization.
        // Keep the verified file open without write/delete sharing until
        // Mono has mapped it. Other modules need no disk probing context.
        using(var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)){
            byte[] bytes=VerifyLibrary(id,pin,path,file,out var digest);
            if(id=="Assembly-CSharp"&&game=="KK"&&selection!=null&&Wants("local")){
                var timer=System.Diagnostics.Stopwatch.StartNew();
                try{bytes=PortImageCalls(bytes,digest,pump);}
                catch(Exception ex){Problem("legacy image calls",ex);}
                if(Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1")Debug.Log("PORT_MS "+timer.ElapsedMilliseconds);
            }
            assembly=id=="BepInEx"?Assembly.LoadFile(path):Assembly.Load(bytes);
            libraryDigests[id]=digest;
        }
        Debug.Log("BRIDGE assembly "+assembly.GetName().Name+" "+assembly.GetName().Version);
        loaded.Add(id,assembly);
        return assembly;
    }
    // KK 4.x consults this public dictionary even for an existing texture.
    // Import just texture descriptors from this build's embedded definitions.
    void TextureRules(Assembly me){
        var field=me.GetType("MaterialEditorAPI.MaterialEditorPluginBase",true).GetField("XMLShaderProperties");
        if(field==null||game!="KK")return;
        var table=(IDictionary)field.GetValue(null);
        Type groupType=field.FieldType.GetGenericArguments()[1];
        var def=groupType.GetGenericArguments()[1];
        var kind=me.GetType("MaterialEditorAPI.MaterialAPI+ShaderPropertyType",true);
        // The descriptor changed within MaterialEditor 3.x. Match the
        // actual constructor, including optional texture sampling attributes.
        var ctor=def.GetConstructors().Where(c=>{
            var p=c.GetParameters();
            return p.Length>=2&&p[0].ParameterType==typeof(string)&&p[1].ParameterType==kind&&
                p.Skip(2).All(x=>x.ParameterType==typeof(string));
        }).OrderByDescending(c=>c.GetParameters().Length).FirstOrDefault();
        if(ctor==null)throw new MissingMethodException(def.FullName,".ctor");
        var parameters=ctor.GetParameters();
        var xml=new XmlDocument{XmlResolver=null};
        using(var stream=me.GetManifestResourceStream("KK_Plugins.Resources.default.xml"))xml.Load(stream);
        var texture=Enum.Parse(kind,"Texture");
        foreach(XmlElement shader in xml.SelectNodes("/MaterialEditor/Shader")){
            string key=shader.GetAttribute("Name");
            if(string.IsNullOrEmpty(key))key="default";
            var group=(IDictionary)Activator.CreateInstance(groupType);
            foreach(XmlElement p in shader.SelectNodes("Property[@Type='Texture']")){
                string n=p.GetAttribute("Name");
                object[] args=new object[parameters.Length];
                args[0]=n;args[1]=texture;
                for(int i=2;i<args.Length;i++){
                    switch(parameters[i].Name){
                        case "anisoLevel":args[i]=p.GetAttribute("AnisoLevel");break;
                        case "filterMode":args[i]=p.GetAttribute("FilterMode");break;
                        case "wrapMode":args[i]=p.GetAttribute("WrapMode");break;
                    }
                }
                group[n]=ctor.Invoke(args);
            }
            table[key]=group;
        }
        if(!table.Contains("default"))table["default"]=Activator.CreateInstance(groupType);
        Debug.Log("BRIDGE MaterialEditor XML groups="+table.Count);
    }
    public PluginLab(string root,string game,string shaderPack,string selected="",string trusted="",string pluginRoot="",Action pump=null){
        if(!string.IsNullOrEmpty(selected)){
            selection=new HashSet<string>(selected.Split(','));
            if((Wants("material")||Wants("bones")||Wants("colliders")||Wants("bpc"))&&!Wants("api"))throw new InvalidDataException("Missing preview API group");
            Debug.Log("PREVIEW plugins "+selected);
        }
        this.root=root;this.game=game;
        bepRoot=string.IsNullOrEmpty(pluginRoot)?Path.Combine(root,"BepInEx"):pluginRoot;
        if(selection!=null)approved.UnionWith(trusted.Split(','));
        pins=JsonUtility.FromJson<Index>(Resources.Load<TextAsset>("PluginPins").text).files
            .Where(p=>p.game==game).ToDictionary(p=>Path.GetFileNameWithoutExtension(p.file));
        try{
            foreach(string lib in coreLibraries)Load(lib);
            Configure();
            Load("Assembly-CSharp-firstpass");
            Load("Assembly-CSharp",pump);
            configured=true;
        }catch(Exception e){RecordFailure("base","base",e);return;}
        if(selection!=null&&Wants("api"))StartEvents();
        if(selection!=null&&events==null)return;
        if(selection!=null&&Wants("bones")){
            try{boneEditor=Load(game+"_DynamicBoneEditor").GetType("KK_Plugins.DynamicBoneEditor.DynamicBoneData",true);}
            catch(Exception ex){RecordFailure("bones","DynamicBoneEditor",ex);}
        }
        if(!Wants("material"))return;
        try{BindLighting();}catch(Exception ex){Problem("lighting setup",ex);}
        try{
            var me=Load(game+"_MaterialEditor");
            var api=me.GetType("MaterialEditorAPI.MaterialAPI",true);
            setTexture=api.GetMethod("SetTexture",new[]{typeof(GameObject),typeof(string),typeof(string),typeof(Texture)});
            if(!materialReady)throw new MissingMethodException("MaterialAPI","SetTexture");
            setColor=api.GetMethod("SetColor",new[]{typeof(GameObject),typeof(string),typeof(string),typeof(Color)});
            setFloat=api.GetMethod("SetFloat",new[]{typeof(GameObject),typeof(string),typeof(string),typeof(float)});
            if(setColor==null||setFloat==null||new[]{setColor,setFloat,setTexture}.Any(m=>!m.IsStatic||m.ReturnType!=typeof(bool)))
                throw new MissingMethodException("MaterialAPI setters");
            if(game=="KK")TextureRules(me);
            wardrobeShaders=new WardrobeShaders(root,game,shaderPack,me);
            Debug.Log("BRIDGE MaterialEditor public API resolved");
        }catch(Exception e){setTexture=setColor=setFloat=null;RecordFailure("material","MaterialEditor",e);}
    }
    string previewData;
    void Configure(){
        var bep=Load("BepInEx");
        string home=Path.Combine(Application.persistentDataPath,"PluginLab",game);
        // Concurrent QA hosts each have their own ephemeral shared-surface
        // directory. Keep BepInEx from concurrently rewriting one config.
        if(Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1"){
            string work=Path.GetFullPath(Environment.CurrentDirectory);
            if(work.StartsWith(Path.Combine(Path.GetTempPath(),"OnionUnity-"),StringComparison.OrdinalIgnoreCase))
                home=Path.Combine(work,"PluginLab",game);
        }
        string config=Path.Combine(home,"BepInEx");
        Directory.CreateDirectory(Path.Combine(config,"config"));
        if(selection!=null&&Wants("local")){
            previewData=Path.Combine(home,"UserData").Replace('\\','/')+"/";
            // Plugins probe these relative to BepInEx.Paths.GameRootPath.
            // Never link to, or change the working directory to, the game.
            foreach(string folder in new[]{"abdata","UserData","mods"})
                Directory.CreateDirectory(Path.Combine(home,folder));
        }
        var paths=bep.GetType("BepInEx.Paths",true);
        // Never fall back to a signature without an isolated config root.
        var configure=paths.GetMethods(Any).Where(m=>m.IsStatic&&m.Name=="SetExecutablePath")
            .OrderByDescending(m=>m.GetParameters().Length).FirstOrDefault(m=>{
                var p=m.GetParameters();
                return p.Length>=2&&p.Length<=4&&p.Take(3).All(x=>x.ParameterType==typeof(string))&&
                    (p.Length<4||p[3].ParameterType==typeof(string[]));
            });
        if(configure==null)throw new MissingMethodException("BepInEx.Paths","SetExecutablePath");
        var args=new object[]{Path.Combine(home,"OnionPreview.exe"),config,Path.Combine(Application.dataPath,"Managed"),Array.Empty<string>()};
        configure.Invoke(null,args.Take(configure.GetParameters().Length).ToArray());
        string actual=(string)paths.GetProperty("ConfigPath",Any).GetValue(null);
        if(!string.Equals(Path.GetFullPath(actual),Path.GetFullPath(Path.Combine(config,"config")),StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("unexpected config path");
        Debug.Log("BRIDGE config "+actual);
    }
    void StartEvents(){
        var scripts=Load("Assembly-CSharp");
        try{
            if(game=="KKS")Load("UniRx");
            var ext=Load(game=="KKS"?"KKS_ExtensibleSaveFormat":"ExtensibleSaveFormat");
            events=new CharacterEvents(scripts,Load(game+"API"),Load("BepInEx"),ext,ReapplyFilter);
        }
        catch(Exception ex){RecordFailure("api",game+"API events",ex);}
    }
    public void StartFilter(Camera cam,bool inspect){
        if(!configured)return;
        effects=true;
        var first=Load("Assembly-CSharp-firstpass");
        if(selection==null)StartEvents();
        if(inspect){
            foreach(string file in new[]{game+"API",game+"_MaterialEditor",game+"_HairAccessoryCustomizer",game+"_DynamicBoneEditor"}){
                try{
                    var asm=Load(file);
                    var entry=file.EndsWith("API")?"KKAPI.KoikatuAPI":file.EndsWith("Editor")?
                        (file.EndsWith("MaterialEditor")?"KK_Plugins.MaterialEditor.MaterialEditorPlugin":"KK_Plugins.DynamicBoneEditor.Plugin"):
                        "KK_Plugins.HairAccessoryCustomizer";
                    var type=asm.GetType(entry,true);
                    var missing=asm.GetReferencedAssemblies().Where(n=>!AppDomain.CurrentDomain.GetAssemblies().Any(a=>a.GetName().Name==n.Name));
                    Debug.Log("BRIDGE type "+type.FullName+" base="+type.BaseType+" not-loaded="+string.Join(",",missing.Select(n=>n.Name)));
                }catch(Exception e){Problem(file,e);}
            }
        }
        if(!Wants("color"))return;
        try{AttachFilter(cam,first);}
        catch(Exception ex){RecordFailure("color","ColorCorrector",ex);}
    }
    void AttachFilter(Camera cam,Assembly first){
        colorType=Load(game=="KK"?"ColorCorrector":"KKS_ColorCorrector").GetType("ColorCorrector.ColorCorrector",true);
        if(colorType.GetMethod("SetEffects",Any,null,Type.EmptyTypes,null)==null){
            applyLegacyColor=colorType.GetMethod("SetEffects",Any,null,new[]{typeof(bool),typeof(float)},null);
            if(applyLegacyColor==null)throw new MissingMethodException("ColorCorrector","SetEffects");
        }
        var bloomType=first.GetType("UnityStandardAssets.ImageEffects.BloomAndFlares",true);
        cam.gameObject.tag="MainCamera";
        bloom=cam.gameObject.AddComponent(bloomType);
        ((Behaviour)bloom).enabled=false; // legacy image effect shaders are not in this player
        corrector=(MonoBehaviour)new GameObject("ColorCorrector").AddComponent(colorType);
        if(!corrector)throw new InvalidOperationException("plugin component missing");
        Debug.Log("BRIDGE ColorCorrector attached");
    }
    PropertyInfo Option(string name,out object entry){
        entry=colorType.GetProperty(name,Any).GetValue(corrector);
        if(entry==null)throw new InvalidOperationException("plugin Start incomplete");
        return entry.GetType().GetProperty("Value");
    }
    void SetOption(string name,object value)=>Option(name,out var entry).SetValue(entry,value);
    object ReadOption(string name)=>Option(name,out var entry).GetValue(entry);
    public float SetBloom(float value){
        SetOption("BloomStrength",value);
        var result=(float)bloom.GetType().GetField("bloomIntensity",Any).GetValue(bloom);
        Debug.Log($"BRIDGE ColorCorrector requested={value} actual={result}");
        return result;
    }
    public float Strength=>bloomReady?(float)bloom.GetType().GetField("bloomIntensity",Any).GetValue(bloom):0;
    // This is the preview host's activation hook, not a game ChaControl.
    // On a cache hit, keep the camera setting and reapply it through the DLL.
    public void ReapplyFilter(){
        if(!bloomReady)return;
        try{
            if(applyLegacyColor!=null)
                applyLegacyColor.Invoke(corrector,new[]{ReadOption("SaturationEnabled"),ReadOption("BloomStrength")});
            else colorType.GetMethod("SetEffects",Any,null,Type.EmptyTypes,null).Invoke(corrector,null);
        }
        catch(Exception ex){bloomReady=false;Problem("activation",ex);}
    }
    public void VerifyFilter(Camera cam){
        try{CheckFilter(cam);}
        catch(Exception ex){bloomReady=false;RecordFailure("color","ColorCorrector",ex);}
    }
    void CheckFilter(Camera cam){
        if(!corrector)return;
        bool state=cam.enabled;
        try{
            cam.enabled=true;
            colorType.GetMethod("LevelFinishedLoading",Any).Invoke(corrector,new object[]{SceneManager.GetActiveScene(),LoadSceneMode.Single});
        }finally{cam.enabled=state;}
        // KKS defers the first scene notification. If a previous session
        // persisted 0.25, reassigning it alone emits no SettingChanged.
        if(colorType.GetProperty("OverrideBloomStrength",Any)!=null){
            SetOption("OverrideBloomStrength",false);
            SetOption("OverrideBloomStrength",true);
        }
        float a=SetBloom(.25f),b=SetBloom(.85f);
        bloomReady=Mathf.Abs(a-.25f)<.001f && Mathf.Abs(b-.85f)<.001f;
        if(!bloomReady)throw new InvalidOperationException("plugin did not control bloom");
        Debug.Log("BRIDGE ColorCorrector verified");
    }
    // Keep MaterialEditor's name-based search confined to one slot.
    // Accessing renderer.materials on the live multi-pass mesh would clone
    // all siblings and could update unrelated instances with identical names.
    public bool Replace(Material original,Texture map){
        if(!materialReady||!original||!map)return false;
        var scope=new GameObject("Texture scope");
        var renderer=scope.AddComponent<MeshRenderer>();renderer.enabled=false;
        renderer.sharedMaterial=original;
        try{
            string name=original.name.Replace(" (Instance)","");
            bool accepted=(bool)setTexture.Invoke(null,new object[]{renderer.gameObject,name,"MainTex",map});
            var m=renderer.sharedMaterial;
            if(m!=original){
                // MaterialAPI can implicitly instantiate a renderer-local copy.
                original.CopyPropertiesFromMaterial(m);
                renderer.sharedMaterial=original;Object.Destroy(m);
            }
            bool changed=accepted&&original.GetTexture("_MainTex")==map;
            Debug.Log($"BRIDGE MaterialEditor {name} accepted={accepted} verified={changed}");
            return changed;
        }catch(Exception e){Problem("MaterialEditor.SetTexture",e);return false;}
        finally{
            if(renderer.sharedMaterial&&renderer.sharedMaterial!=original)Object.Destroy(renderer.sharedMaterial);
            Object.Destroy(scope);
        }
    }
    public int SetWardrobeValues(Material target,WardrobeProperty[] values){
        if(values==null||values.Length>128)return 0;
        int count=0;
        var scope=new GameObject("Material scope");
        var r=scope.AddComponent<MeshRenderer>();r.enabled=false;r.sharedMaterial=target;
        var name=target.name.Replace(" (Instance)","");
        try{
            foreach(var p in values){
                if(string.IsNullOrEmpty(p.name)||!p.name.StartsWith("_")||!target.HasProperty(p.name))continue;
                string key=p.name.Substring(1);
                var c=p.color;
                bool color=c?.Length==4;
                object val=color?(object)new Color(c[0],c[1],c[2],c[3]):p.scalar;
                if(!(bool)(color?setColor:setFloat).Invoke(null,new[]{scope,name,key,val}))continue;
                var check=r.sharedMaterial;
                if(color?check.GetColor(p.name)==(Color)val:Mathf.Approximately(check.GetFloat(p.name),p.scalar))count++;
            }
            if(r.sharedMaterial!=target)target.CopyPropertiesFromMaterial(r.sharedMaterial);
        }finally{
            if(r.sharedMaterial&&r.sharedMaterial!=target)Object.Destroy(r.sharedMaterial);
            Object.Destroy(scope);
        }
        return count;
    }
    // Use a single material scope, so equally named materials in two outfit
    // slots never receive one another's changes.
    public int ApplyCard(Material[] materials,Surface[] data){
        if(setColor==null||setFloat==null)return 0;
        int count=0;
        var scope=new GameObject("Card material scope");
        var renderer=scope.AddComponent<MeshRenderer>();
        renderer.enabled=false;
        try{
            for(int i=0;i<materials.Length;i++){
                var s=data[i];
                if(s.edits==0)continue;
                var m=materials[i];
                renderer.sharedMaterial=m;
                void Apply(int flag,string prop,object value,MethodInfo method){
                    if((s.edits&flag)==0)return;
                    string key="_"+prop;
                    if(!m.HasProperty(key))return;
                    // Check that the DLL wrote the resolved card value.
                    bool isColor=value is Color;
                    if(isColor)m.SetColor(key,Color.clear);else m.SetFloat(key,-1);
                    bool ok=false;
                    try{
                        var name=m.name.Replace(" (Instance)","");
                        ok=(bool)method.Invoke(null,new[]{scope,name,prop,value});
                        var result=renderer.sharedMaterial;
                        if(result!=m){
                            m.CopyPropertiesFromMaterial(result);
                            renderer.sharedMaterial=m;Object.Destroy(result);
                        }
                        ok &= isColor?m.GetColor(key)==(Color)value:Mathf.Approximately(m.GetFloat(key),(float)value);
                        if(ok)count++;
                    }finally{
                        if(!ok){if(isColor)m.SetColor(key,(Color)value);else m.SetFloat(key,(float)value);}
                    }
                }
                Apply(1,"Color",m.GetColor("_Color"),setColor);
                Apply(2,"ShadowColor",m.GetColor("_ShadowColor"),setColor);
                Apply(4,"alpha",s.opacity,setFloat);
            }
        }catch(Exception e){Problem("card values",e);}
        finally{Object.Destroy(scope);}
        Debug.Log("BRIDGE MaterialEditor verified card values="+count);
        return count;
    }
}
