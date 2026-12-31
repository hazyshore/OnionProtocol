using System;
using System.IO;
using System.Collections;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Linq;
using UnityEngine;
using UnityEngine.Profiling;
using Stopwatch=System.Diagnostics.Stopwatch;

[DefaultExecutionOrder(5000)]
public sealed partial class PreviewPlayer : MonoBehaviour {
    const int Width=720,Height=900,Capacity=2;
    readonly Dictionary<string,Actor> loaded=new Dictionary<string,Actor>();
    readonly List<string> recent=new List<string>();
    readonly Stopwatch clock=Stopwatch.StartNew();
    Camera cam;
    readonly IrisPass irises=new IrisPass();
    Actor current;
    Shader shader;
    string directory,output,error;
    string[] cards;
    string gameRoot,game;
    Light keyLight;
    bool sideLight,closeUp,expressionPanel;
    PluginLab plugins;
    readonly BloomOutput glow=new BloomOutput();
    int glowLevel;
    Texture restoreTexture;
    bool switched;
    bool liveBenchmark;
    bool streaming;
    [Serializable] class Inputs {public string[] cards;}
    string[] inputPaths;
    int requested=-1;
    double pollAt,waitingSince;
    bool lab,paused;
    int slot;
    float yaw,zoom=1,playtime,pan;
    bool dirty=true;
    RenderTexture target;
    Texture2D capture;
    GUIStyle title,button,hint;
    static string Arg(string key,string fallback){
        var args=Environment.GetCommandLineArgs();
        int i=Array.IndexOf(args,key);
        return i>=0 && i+1<args.Length?args[i+1]:fallback;
    }
    double Now=>clock.Elapsed.TotalMilliseconds;
    [StructLayout(LayoutKind.Sequential)] struct Counters {
        public uint cb, faults;
        public UIntPtr peak,workingSet,peakPaged,paged,peakNonpaged,nonpaged,pageFile,peakPageFile;
    }
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    [DllImport("psapi.dll")] static extern bool GetProcessMemoryInfo(IntPtr process,out Counters data,uint size);
    static long Memory(){
        return GetProcessMemoryInfo(GetCurrentProcess(),out var c,(uint)Marshal.SizeOf<Counters>())
            ?(long)(c.workingSet.ToUInt64()/1048576):-1;
    }
    static long UnityMB()=>Profiler.GetTotalAllocatedMemoryLong()/1048576;

    void Start(){
        bool timing=Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1";
        shared=Arg("-surface","");
        lab=Array.IndexOf(Environment.GetCommandLineArgs(),"-measure")>=0;
        var probe=Arg("-probeBundle","");
        if(probe!=""){
            ProbeBundle(probe);
            return;
        }
        try{
            directory=Path.GetFullPath(Arg("-sceneRoot",Path.Combine(Application.dataPath,"..","Scenes")));
            output=Arg("-results",Path.Combine(directory,"Results"));
            cards=Arg("-cards","chika,deep,victoria").Split(',');
            if(Arg("-stream","")=="yes"){
                inputPaths=JsonUtility.FromJson<Inputs>(File.ReadAllText(Path.Combine(directory,"request.json"))).cards;
                if(inputPaths==null||inputPaths.Length!=cards.Length)throw new InvalidDataException("Invalid input selection");
            }
            foreach(string id in cards)
                if(!System.Text.RegularExpressions.Regex.IsMatch(id,@"^[A-Za-z0-9_-]{1,64}$"))throw new ArgumentException("Invalid card key");
            details=shared!=""&&Arg("-lighting","")=="v3";
            aligned=details||(shared!=""&&Arg("-lighting","")=="v2");
            shader=Resources.Load<Shader>(aligned?"AlignedToon":"PreviewToon");
            if(!shader || !shader.isSupported)throw new Exception("Preview shader unavailable");
            cam=new GameObject("Portrait").AddComponent<Camera>();
            cam.clearFlags=CameraClearFlags.SolidColor;
            cam.backgroundColor=new Color32(230,242,251,255);
            cam.nearClipPlane=.06f;cam.farClipPlane=30;cam.fieldOfView=23;
            cam.allowHDR=false;cam.enabled=false;
            QualitySettings.vSyncCount=0;
            QualitySettings.antiAliasing=4;
            Application.targetFrameRate=lab?-1:60;
            Application.runInBackground=lab;
            gameRoot=Arg("-nativeRoot","");
            game=Arg("-edition","KK");
            var feedId=Arg("-textureFeed","");
            if(shared!=""&&feedId.Length>0)feed=new TextureFeed(feedId,game=="KK"?gameRoot:null);
            if(gameRoot!=""){
                keyLight=new GameObject("Wardrobe Key").AddComponent<Light>();
                keyLight.type=LightType.Directional;
                keyLight.intensity=1;
                RenderSettings.ambientMode=UnityEngine.Rendering.AmbientMode.Flat;
                SetLighting();
                string dll=Arg("-plugins","off");
                if(dll=="material"||dll=="effects"||dll=="inspect"){
                    try{
                        plugins=new PluginLab(gameRoot,game,Arg("-shaderPack",""),Arg("-previewPlugins",""),Arg("-previewTrust",""),Arg("-previewBepRoot",""),feed==null?null:(Action)PumpHints);
                        if(Arg("-lateAz","")!="1")plugins.wardrobeShaders?.ConfigureAz(output);
                        if(Arg("-shaderProbe","")=="yes")plugins.wardrobeShaders?.Probe();
                        if(dll!="material")plugins.StartFilter(cam,dll=="inspect");
                    }catch(Exception ex){PluginLab.Problem("start",ex);}
                }
            }
            if(lab) {
                Directory.CreateDirectory(output);
                target=new RenderTexture(Width,Height,24,RenderTextureFormat.ARGB32){antiAliasing=4};
                target.Create();
                cam.targetTexture=target;
                capture=new Texture2D(Width,Height,TextureFormat.RGB24,false);
                StartCoroutine(BeginLab());
            } else {
                streaming=Arg("-stream","")=="yes";
                string verify=Arg("-verifyUI","");
                Application.runInBackground=shared!=""||!string.IsNullOrEmpty(verify);
                if(shared!=""){
                    OpenSurface();
                    if(Arg("-awaitLocal","")=="1"){
                        // Booting Unity may overlap discovery. Do not load any
                        // selected assembly before staging and validation finish.
                        var ready=Path.Combine(output,"local.ready");
                        double deadline=Now+30000;
                        while(!File.Exists(ready)){
                            if(Now>=deadline)throw new TimeoutException("等待本机插件校验超时");
                            System.Threading.Thread.Sleep(8);
                        }
                    }
                    double before=Now;
                    plugins?.LoadLocal(output);
                    if(timing)Debug.Log($"PLUGIN_MS base={(int)before} local={(int)(Now-before)}");
                }
                if(feed!=null&&game=="KK"&&plugins?.wardrobeShaders!=null){
                    // Warm the common portrait shaders from the same verified
                    // MaterialEditor bundle while waiting for the first scene.
                    foreach(var name in new[]{"main_skin","toon_eyew_lod0","toon_eye_lod0","main_hair","main_hair_front"}){
                        try{plugins.wardrobeShaders.Resolve("Shader Forge/"+name);}
                        catch(Exception ex){Debug.LogWarning("Portrait shader preload: "+ex.Message);}
                    }
                }
                Change(0);
                StartCoroutine(BeginInteractive());
            }
        }catch(Exception ex){Fail(ex);}
    }
    void VerifyPlugins(){
        try{plugins?.VerifyFilter(cam);}catch(Exception e){PluginLab.Problem("filter",e);}
    }
    IEnumerator BeginLab(){
        yield return null;
        VerifyPlugins();
        liveBenchmark=Arg("-live","")=="yes";
        if(liveBenchmark)SetGlow(1);
        if(Arg("-nativeTest","")=="yes")yield return NativeTest();
        else yield return Measure();
    }
    IEnumerator BeginInteractive(bool resumed=false){
        yield return null;
        if(!resumed)VerifyPlugins();
        if(Arg("-previewPlugins","").Split(',').Contains("local"))yield return null;
        if(shared!=""){
            // The reader and local plugin Start routines run independently.
            // Dispatch only when both have completed, then let coordinate
            // handlers finish their deferred work before taking the snapshot.
            while(current==null&&error==null)yield return null;
            if(current==null)yield break;
            plugins?.Activate(current);
            yield return null;
            yield return null;
        }
        pluginsChecked=true;
        if(shared=="")SetGlow(1);
        var verify=Arg("-verifyUI","");
        if(verify!=""){
            while(current==null&&error==null)yield return null;
            if(error==null)yield return VerifyUI(verify);
        }
    }
    void SetGlow(int level){
        glowLevel=0;
        if(plugins?.bloomReady!=true)return;
        try{
            plugins.SetBloom(level==0?0:level==1?.25f:.85f);
            glowLevel=level;dirty=true;
        }catch(Exception e){PluginLab.Problem("bloom",e);}
    }
    void ToggleTexture(){
        var primary=current?.wardrobe?.Primary;
        if(!primary||plugins?.materialReady!=true)return;
        if(!switched)restoreTexture=primary.GetTexture("_MainTex");
        if(plugins.Replace(primary,switched?restoreTexture:current.wardrobe.Raw)){
            switched=!switched;dirty=true;
        }
    }
    void OnDestroy(){plugins?.CloseLocal();CloseSurface();plugins?.CloseEvents();irises.Dispose();glow.Dispose();Clear();plugins?.wardrobeShaders?.Dispose();}
    void OnApplicationQuit(){
        plugins?.CloseEvents();
        Clear();
        plugins?.wardrobeShaders?.Dispose();
        Debug.Log("WARDROBE quit sources="+(plugins?.wardrobeShaders?.Count??0));
        Debug.Log("NATIVE quit bundles="+NativeWardrobe.Bundles);
    }
    // Optional diagnostic on the user's stock game assets. No scripts,
    // GameObjects, scenes or plugin assemblies are instantiated here.
    void ProbeBundle(string file){
        lab=true;
        AssetBundle bundle=null;
        int code=2;
        try {
            bundle=AssetBundle.LoadFromFile(file);
            if(!bundle)throw new InvalidDataException("Bundle rejected");
            var names=bundle.GetAllAssetNames();
            Debug.Log("PROBE entries="+names.Length);
            if(Arg("-inspect","")=="mesh"){
                string partName=Arg("-part","p_o_top_jacket06");
                var prefabName=names.FirstOrDefault(n=>n.EndsWith("/"+partName+".prefab",StringComparison.OrdinalIgnoreCase))
                    ??names.FirstOrDefault(n=>n.Contains("jacket06")&&n.EndsWith(".prefab"))
                    ??names.FirstOrDefault(n=>n.EndsWith(".prefab"));
                Debug.Log("PROBE prefab="+prefabName);
                if(prefabName==null)throw new InvalidDataException("No jacket prefab");
                var prefab=bundle.LoadAsset<GameObject>(prefabName);
                if(!prefab)throw new InvalidDataException("Prefab rejected");
                var renderers=prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true);
                if(Arg("-part","")!=""){
                    foreach(var r in renderers){
                        Debug.Log($"PROBE renderer={r.name} active={r.gameObject.activeSelf}/{r.enabled} root={r.rootBone?.name} readable={r.sharedMesh?.isReadable} mats={string.Join(",",r.sharedMaterials.Select(m=>m?.name))} parent={r.transform.parent?.name} parent2={r.transform.parent?.parent?.name}");
                        Debug.Log("PROBE joints="+string.Join(",",r.bones.Select(b=>b?.name??"null")));
                    }
                    Debug.Log("PROBE texture entries="+string.Join(",",names.Where(n=>n.Contains(Arg("-pattern","jtanktop"))).Take(20)));
                }
                var meshes=renderers.Select(r=>r.sharedMesh).Where(m=>m).Distinct().ToArray();
                var mats=renderers.SelectMany(r=>r.sharedMaterials).Where(m=>m).Distinct().ToArray();
                var jacket=meshes.FirstOrDefault(m=>m.name.Contains("jacket06"));
                Debug.Log($"PROBE meshes={meshes.Length} vertices={meshes.Sum(m=>m.vertexCount)} skinned={meshes.Count(m=>m.bindposeCount>0)}");
                Debug.Log($"PROBE sample={jacket?.name} vertices={jacket?.vertexCount} poses={jacket?.bindposeCount}");
                Debug.Log($"PROBE materials={mats.Length} shaders={string.Join(",",mats.Select(m=>m.shader?m.shader.name:"missing").Distinct())}");
                foreach(var r in renderers) Debug.Log($"PROBE part={r.name} verts={r.sharedMesh?.vertexCount} shader={r.sharedMaterial?.shader?.name} supported={r.sharedMaterial?.shader?.isSupported}");
                if(Arg("-compare","")!="")
                    JacketLab.Compare(renderers,Arg("-sceneRoot",""),Arg("-compare",""));
                code=meshes.Length>0?0:3;
                return;
            }
            var image=bundle.LoadAsset<Texture2D>(Arg("-texture","emblem_08"));
            if(!image)throw new InvalidDataException("Requested texture unavailable");
            Debug.Log("PROBE loaded="+image.name+" size="+image.width+"x"+image.height);
            string outFile=Arg("-png","");
            if(outFile!=""){
                var rt=RenderTexture.GetTemporary(image.width,image.height);
                var old=RenderTexture.active;
                Graphics.Blit(image,rt);RenderTexture.active=rt;
                var copy=new Texture2D(image.width,image.height,TextureFormat.RGBA32,false);
                copy.ReadPixels(new Rect(0,0,image.width,image.height),0,0);
                RenderTexture.active=old;RenderTexture.ReleaseTemporary(rt);
                File.WriteAllBytes(outFile,ImageConversion.EncodeToPNG(copy));Destroy(copy);
            }
            code=0;
        }catch(Exception e){Debug.LogError("PROBE "+e);}
        finally{if(bundle)bundle.Unload(true);Application.Quit(code);}
    }
    void Fail(Exception ex){
        error=ex.Message;
        Debug.LogException(ex);
        if(shared!="")File.WriteAllText(Path.Combine(output,"failed.txt"),error);
        if(shared!=""||lab||Arg("-verifyUI","")!="")Application.Quit(2);
    }
    IEnumerator VerifyUI(string folder){
        Directory.CreateDirectory(folder);
        yield return new WaitForEndOfFrame();
        File.WriteAllText(Path.Combine(folder,"visible.txt"),DateTimeOffset.UtcNow.ToUnixTimeMilliseconds().ToString());
        for(int i=0;i<cards.Length;i++){
            if(i>0)Change(i);
            while(requested>=0&&error==null)yield return null;
            if(error!=null){Application.Quit(2);yield break;}
            yield return null;
            yield return new WaitForEndOfFrame();
            // Read only the portrait surface. A hidden Windows swap chain
            // can return an empty back buffer even with a valid scene.
            var old=RenderTexture.active;RenderTexture.active=target;
            var t=new Texture2D(target.width,target.height,TextureFormat.RGB24,false);
            t.ReadPixels(new Rect(0,0,target.width,target.height),0,0,false);
            RenderTexture.active=old;
            File.WriteAllBytes(Path.Combine(folder,cards[i]+".png"),ImageConversion.EncodeToPNG(t));Destroy(t);
            if(error!=null){Application.Quit(2);yield break;}
            if(current.face.Count>0){
                expressionPanel=true;dirty=true;
                current.face.Select("winkl","egao",1,.6f);yield return null;
                current.face.Cycle(true,1);current.face.Cycle(false,1);dirty=true;yield return null;
                current.face.Reset();expressionPanel=false;dirty=true;
            }
            if(keyLight){
                if(plugins!=null&&current.portrait!=null){
                    CloseUp();yield return null;CloseUp();
                }
                if(current.wardrobe?.Count>0 && plugins?.materialReady==true){
                    ToggleTexture();yield return null;ToggleTexture();yield return null;
                }
                SetGlow(2);yield return null;SetGlow(1);
                current.hair?.Enable(true);yield return null;
                yaw=12;yield return null;yaw=0;yield return null;
                current.hair?.Enable(false);
            }
        }
        Application.Quit();
    }
    bool Select(int index){
        string key=cards[index]; bool cached=loaded.TryGetValue(key,out var next);
        if(!cached){
            // Validate the replacement before evicting a working scene.
            next=new Actor(Path.Combine(directory,key),shader,plugins,feed,previousUploads);
            previousUploads?.Dispose();previousUploads=null;
            if(inputPaths!=null)next.selectedPath=inputPaths[index];
            next.cardSurface=shared;
            if(gameRoot!=""){
                try{next.wardrobe=new NativeWardrobe(next,gameRoot,game,plugins);}
                catch(Exception ex){Debug.LogWarning("NATIVE fallback "+ex.Message);}
            }
            if(next.data.recovery?.slot>2&&next.wardrobe?.Recovered!=true){
                next.Dispose();
                throw new InvalidDataException("未能载入 KKS 上衣，请检查游戏资源和衣装编号 "+next.data.recovery.slot);
            }
            if(recent.Count>=Capacity){
                var stale=recent[0];recent.RemoveAt(0);
                loaded[stale].Dispose();loaded.Remove(stale);
            }
            loaded.Add(key,next);
        }
        recent.Remove(key);recent.Add(key);
        Deactivate();
        slot=index;current=next;error=null;

        current.root.SetActive(true);
        if(keyLight)SetLighting();
        dirty=true;
        pan=yaw=playtime=0;zoom=1;
        Pose(0);
        current.Resume(liveBenchmark);
        if(shared=="")plugins?.Activate(current);
        if(keyLight)Debug.Log($"WARDROBE active={key} cached={cached} modSlots={current.wardrobe?.Overrides}/{current.wardrobe?.Requested} values={current.wardrobe?.Properties} recovered={current.wardrobe?.Recovered}");
        return cached;
    }
    void Deactivate(){
        if(current==null)return;
        if(switched){
            ToggleTexture();
            if(switched)current.wardrobe.Apply();
        }
        restoreTexture=null;switched=false;
        current.Suspend();
    }
    void Pose(float t){
        current.Animate(t);
        current.face.Update(t,!lab);
        var center=current.center;
        var q=Quaternion.Euler(0,yaw,0);
        current.root.transform.SetPositionAndRotation(center-q*center+Vector3.up*current.Lift,q);
        float fit=lab?1:Mathf.Max(1,Screen.height*.8f/Screen.width)*1.14f;
        cam.transform.position=center+Vector3.back*(current.data.distance*fit/zoom)+Vector3.up*pan;
        if(closeUp&&current.portrait!=null&&current.portrait.Center!=Vector3.zero)
            cam.transform.position=current.root.transform.TransformPoint(current.portrait.Center)+Vector3.up*(.025f+pan)+Vector3.back*(.96f*fit/zoom);
        if(liveBenchmark)current.hair?.Apply(1f/60);
    }
    void Clear(){
        Deactivate();
        foreach(var a in loaded.Values)a.Dispose();
        loaded.Clear();recent.Clear();current=null;
    }
    void Render(bool sync) {
        current?.ApplyEyeLayers(shared!="");
        irises.Render(cam,current?.portrait);
        var eyes=details?current?.portrait?.EyeCoverage():null;
        const UnityEngine.Rendering.CameraEvent stage=UnityEngine.Rendering.CameraEvent.AfterForwardAlpha;
        var outline=details?current?.portrait?.OpaqueSupport(eyeDepth):null;
        const UnityEngine.Rendering.CameraEvent opaque=UnityEngine.Rendering.CameraEvent.AfterForwardOpaque;
        var cloth=details?current?.wardrobe?.Coverage(current):null;
        var aperture=details?current?.AzAperture():null;
        const UnityEngine.Rendering.CameraEvent beforeAlpha=UnityEngine.Rendering.CameraEvent.BeforeForwardAlpha;
        var coverage=details?OpaqueCoverage():null;
        var finish=details?SkinFinish():null;
        var highlight=details?Highlight():null;
        try{
            if(outline!=null)cam.AddCommandBuffer(opaque,outline);
            if(finish!=null)cam.AddCommandBuffer(beforeAlpha,finish);
            if(coverage!=null)cam.AddCommandBuffer(beforeAlpha,coverage);
            if(cloth!=null)cam.AddCommandBuffer(stage,cloth);
            if(eyes!=null)cam.AddCommandBuffer(stage,eyes);
            if(aperture!=null)cam.AddCommandBuffer(stage,aperture);
            if(highlight!=null)cam.AddCommandBuffer(stage,highlight);
            cam.Render();
            if(coverage!=null)displaySurface.SetTexture("_OpaqueCoverage",opaqueCoverage);
        }
        finally{
            if(outline!=null)cam.RemoveCommandBuffer(opaque,outline);
            if(finish!=null)cam.RemoveCommandBuffer(beforeAlpha,finish);
            if(coverage!=null)cam.RemoveCommandBuffer(beforeAlpha,coverage);
            if(highlight!=null)cam.RemoveCommandBuffer(stage,highlight);
            if(eyes!=null)cam.RemoveCommandBuffer(stage,eyes);
            if(aperture!=null)cam.RemoveCommandBuffer(stage,aperture);
            if(cloth!=null)cam.RemoveCommandBuffer(stage,cloth);
        }
        if(glowLevel!=0)glow.Draw(target,plugins.Strength);
        if(sync){
            var old=RenderTexture.active;
            RenderTexture.active=target;
            capture.ReadPixels(new Rect(0,0,Width,Height),0,0,false);
            RenderTexture.active=old;
        }
    }
    [Serializable] class Result {
        public int liveChains,nativeMaterials,pluginValues,overrideSlots,overrideValues;
        public float bloom;
        public string key;
        public bool hit;
        public double buildMs,firstMs,avgMs,p95Ms,rate;
        public int meshes,triangles,textures,cached;
        public long rssMiB,unityMiB,utc;
    }
    [Serializable] class Run {
        public string gpu,driver,engine;
        public bool recovered;
        public long readyUtc,initialMiB,finalMiB,finalUnityMiB;
        public List<Result> samples=new List<Result>();
    }
    IEnumerator Measure(){
        // The runner reports completed GPU work, without the editor, GUI or VSync.
        var report=new Run{gpu=SystemInfo.graphicsDeviceName,driver=SystemInfo.graphicsDeviceVersion,engine=Application.unityVersion,
            readyUtc=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),initialMiB=Memory()};
        File.WriteAllText(Path.Combine(output,"ready.txt"),report.readyUtc.ToString());
        var plan=new List<int>();
        bool stress=Array.IndexOf(Environment.GetCommandLineArgs(),"-stress")>=0;
        if(stress) {
            int[] cycle={0,1,0,1,2};
            for(int i=0;i<=100;i++)plan.Add(cycle[i%5]);
        } else {
        for(int i=0;i<cards.Length;i++)plan.Add(i);
        plan.Add(0); // cold again when LRU capacity is exceeded
        plan.Add(0); // same resident scene
        if(cards.Length>1)plan.Add(cards.Length-1); // actual warm switch
        }
        foreach(int index in plan){
            if(stress && report.samples.Count==4){
                // Both resident slots are occupied and the next scene is a miss.
                var previous=current;
                var saved=directory;
                directory=Path.Combine(output,"invalid");
                bool rejected=false;
                try{Select(index);}
                catch(InvalidDataException){rejected=true;}
                catch(FileNotFoundException){rejected=true;}
                catch(DirectoryNotFoundException){rejected=true;}
                finally{directory=saved;}
                if(!rejected || previous!=current || !current.root.activeSelf || loaded.Count!=Capacity){
                    Fail(new Exception("Failed recovery check"));yield break;
                }
                report.recovered=true;
            }
            var result=new Result{key=cards[index]};
            double start=Now;
            try{
                result.hit=Select(index);
                result.buildMs=Now-start;
            }catch(Exception e){Fail(e);yield break;}
            yield return null;
            Render(true);result.firstMs=Now-start;
            string name=Path.Combine(output,result.key);
            if(report.samples.TrueForAll(r=>r.key!=result.key))
                File.WriteAllBytes(name+".png",ImageConversion.EncodeToPNG(capture));
            int warmup=stress?2:12;
            for(int i=0;i<warmup;i++){Pose(i/60f);yield return null;Render(i==warmup-1);}
            var times=new double[stress?20:120];
            double before=Now;
            for(int i=0;i<times.Length;i++){
                Pose((i+1)/60f);
                yield return null;
                Render(true);
                double after=Now;times[i]=after-before;before=after;
            }
            if(report.samples.TrueForAll(r=>r.key!=result.key))
                File.WriteAllBytes(name+"-motion.png",ImageConversion.EncodeToPNG(capture));
            Array.Sort(times);
            result.avgMs=times.Average();result.p95Ms=times[(times.Length*95-1)/100];result.rate=1000/result.avgMs;
            result.utc=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            result.meshes=current.data.meshes.Length;result.triangles=current.triangles;
            result.textures=current.images;result.cached=loaded.Count;
            result.rssMiB=Memory();result.unityMiB=UnityMB();
            result.liveChains=current.hair?.running==true?current.hair.Count:0;
            result.nativeMaterials=current.wardrobe?.Count??0;
            result.overrideSlots=current.wardrobe?.Overrides??0;
            result.overrideValues=current.wardrobe?.Properties??0;
            result.pluginValues=current.pluginValues;
            result.bloom=glowLevel>0?plugins.Strength:0;
            report.samples.Add(result);
            File.WriteAllText(Path.Combine(output,"unity.json"),JsonUtility.ToJson(report,true));
            Debug.Log("Measured "+result.key+" hit="+result.hit+" first="+result.firstMs);
        }
        Clear();
        yield return null;
        yield return Resources.UnloadUnusedAssets();
        GC.Collect();
        yield return null;
        report.finalMiB=Memory();report.finalUnityMiB=UnityMB();
        Debug.Log("NATIVE remaining bundles="+NativeWardrobe.Bundles);
        File.WriteAllText(Path.Combine(output,"unity.json"),JsonUtility.ToJson(report,true));
        Application.Quit(0);
    }
    void Change(int i){
        requested=i;error=null;waitingSince=Now;
        PollScene();
    }
    bool warmedKKUTS;
    void PumpHints(){
        try{
            feed?.Pump();
            if(!warmedKKUTS&&game=="KK"&&feed?.WantsKKUTS==true&&plugins?.wardrobeShaders!=null){
                warmedKKUTS=true;
                plugins.wardrobeShaders.Resolve("KKUTS");
            }
        }
        catch(Exception ex){
            Debug.LogWarning("Texture preload skipped: "+ex.Message);
            feed?.Dispose();feed=null;
        }
    }
    void PollScene(){
        if(requested<0)return;
        pollAt=Now+(shared!=""?10:80);
        try{
            if(streaming&&!File.Exists(Path.Combine(directory,cards[requested]+".ready"))){
                PumpHints();
                string failure=Path.Combine(directory,"failed.txt");
                if(File.Exists(failure))throw new InvalidDataException(File.ReadAllText(failure));
                if(Now-waitingSince>150000*(requested+1))throw new TimeoutException("角色准备超时");
                return;
            }
            int i=requested;requested=-1;
            double start=Now;
            if(Arg("-lateAz","")=="1")plugins?.wardrobeShaders?.ConfigureAz(output);
            Select(i);
            feed?.Dispose();feed=null;
            if(shared!=""&&Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1")
                Debug.Log($"SELECT_MS wait={(int)(start-waitingSince)} build={(int)(Now-start)}");
        }catch(Exception e){requested=-1;Fail(e);}
    }
    void SetLighting(){
        switched=false;restoreTexture=null;
        var lighting=current?.data.lighting;
        bool full=lighting!=null;
        Vector4 Value(float[] v)=>v!=null && v.Length==4 ? new Vector4(v[0],v[1],v[2],v[3]):Vector4.zero;
        Shader.SetGlobalTexture("_RampG",full?current.ramp:null);
        Shader.SetGlobalVector("_ambientshadowG",full?Value(lighting.ambient):Vector4.zero);
        Shader.SetGlobalVector("_LineColorG",full?Value(lighting.line):Vector4.zero);
        Shader.SetGlobalFloat("_linewidthG",0);
        RenderSettings.ambientLight=Color.white;
        if(details&&game=="KK"){
            RenderSettings.ambientMode=UnityEngine.Rendering.AmbientMode.Flat;
            RenderSettings.ambientLight=new Color(.15570933f,.19675454f,.29411763f);
            RenderSettings.ambientIntensity=1.3f;
        }
        var wardrobe=current?.wardrobe;
        // A native skin and its clothing patches do not need fabric lighting.
        keyLight.intensity=wardrobe?.HasWardrobeOverride==true?(wardrobe.Vanilla?.93f:.72f):
            game=="KKS"?1.15f:1.07f;
        keyLight.transform.rotation=Quaternion.Euler(20,sideLight?65:0,0);
        current?.wardrobe?.Apply();dirty=true;
    }
    void Snap(string id){
        Render(true);
        File.WriteAllBytes(Path.Combine(output,id+".png"),capture.EncodeToPNG());
    }
    IEnumerator PortraitTests(string id){
        var portrait=current.portrait;
        if(portrait==null)yield break;
        var face=current.root.GetComponentsInChildren<SkinnedMeshRenderer>().FirstOrDefault(r=>r.name=="cf_O_face");
        if(!face)yield break;
        var mesh=new Mesh();
        face.BakeMesh(mesh);mesh.RecalculateBounds();
        Vector3 point=face.transform.TransformPoint(mesh.bounds.center);
        Destroy(mesh);
        Debug.Log($"PORTRAIT ready {id} hair={portrait.Hair} face={portrait.Face} total={portrait.Wanted} active={portrait.Mode}");
        cam.transform.position=point+Vector3.up*.025f+Vector3.back*.96f;
        yield return null;Snap(id+"-look");
        var expression=current.face;
        Debug.Log($"EXPRESSION {id} eyes={expression.EyeCount} mouths={expression.MouthCount} meshes={expression.Count} optics={portrait.Eyes}");
        if(expression.Count>0&&expression.EyeCount>0&&expression.MouthCount>0){
            yield return null;Snap(id+"-iris");
            expression.Select("egao","egao",1,.78f);expression.Update(0,false);
            yield return null;Snap(id+"-smile");
            expression.Select("def","def",0,0);expression.Update(0,false);
            yield return null;Snap(id+"-shut");
            expression.Select("winkl","bisyou",1,.38f);expression.Update(0,false);
            yield return null;Snap(id+"-wink");
            expression.Reset();expression.Update(0,false);yield return null;Snap(id+"-neutral");
        }
        if(Arg("-study","")=="yes"){
            keyLight.transform.rotation=Quaternion.Euler(-20,180,0);Snap(id+"-reverse");
            keyLight.transform.rotation=Quaternion.Euler(0,0,0);Snap(id+"-flat");
            Shader.SetGlobalTexture("_RampG",Texture2D.whiteTexture);Snap(id+"-white");
            SetLighting();
        }
        Pose(0);yield return null;
    }
    IEnumerator NativeTest(){
        foreach(int index in Enumerable.Range(0,cards.Length)){
            double begin=Now;
            try{Select(index);}catch(Exception e){Fail(e);yield break;}
            yield return null;
            Render(true);
            string id=cards[index];
            Debug.Log($"NATIVE card={id} first={Now-begin:F2} mats={current.wardrobe?.Count} pool={NativeWardrobe.Bundles} rss={Memory()}");
            yield return PortraitTests(id);
            sideLight=true;SetLighting();yield return null;Snap(id+"-light");
            sideLight=false;SetLighting();Pose(.66f);yield return null;Snap(id+"-pose");
            Pose(0);yield return null;
            var primary=current.wardrobe?.Primary;
            if(plugins!=null&&primary){
                ToggleTexture();
                if(switched){
                    yield return null;Snap(id+"-plugin");
                    ToggleTexture();
                    yield return null;Snap(id+"-restored");
                }
            }
            if(plugins?.bloomReady==true){
                SetGlow(1);yield return null;Snap(id+"-soft");
                SetGlow(2);yield return null;Snap(id+"-bloom");
                SetGlow(0);yield return null;Snap(id+"-off");
            }
            if(current.hair!=null){
                Time.captureFramerate=60;
                current.hair.Enable(true);
                for(int k=0;k<28;k++){
                    yaw=k<14?15*Mathf.Sin(k*Mathf.PI/14):0;
                    Pose(0);current.hair.Apply(1f/60);yield return null;
                    if(k==14)Snap(id+"-hair");
                }
                Debug.Log($"BRIDGE DynamicBone peakAngle={current.hair.delta:F3}");
                current.hair.Enable(false);Time.captureFramerate=0;
                yaw=0;Pose(0);
            }
        }
        if(cards.Length>1&&plugins?.materialReady==true&&current.wardrobe?.Primary){
            int last=slot;
            var resident=current;
            var original=current.wardrobe.Primary.GetTexture("_MainTex");
            ToggleTexture();
            bool changed=switched;
            resident.hair?.Enable(true);
            bool otherHit=Select(last-1);
            yield return null;
            bool detached=!resident.root.activeSelf&&resident.hair?.running!=true&&resident.wardrobe.Primary.GetTexture("_MainTex")==original;
            bool hit=Select(last);
            yield return null;Render(true);
            if(!otherHit||!hit||!detached||resident!=current||switched||resident.hair?.running==false){
                Fail(new InvalidOperationException("Card lifecycle did not reset"));yield break;
            }
            Debug.Log($"WARDROBE lifecycle restored=True changed={changed}");
        }
        Clear();yield return null;
        yield return Resources.UnloadUnusedAssets();
        Debug.Log($"NATIVE clear pool={NativeWardrobe.Bundles} rss={Memory()}");
        File.WriteAllText(Path.Combine(output,"complete.txt"),"OK");
        Application.Quit(0);
    }
    void LateUpdate(){
        if(lab||cam==null||current==null||shared!="")return;
        int w=Mathf.Clamp(Screen.width,1,3840), h=Mathf.Clamp(Screen.height,1,2160);
        if(!target||target.width!=w||target.height!=h){

            if(target){cam.targetTexture=null;target.Release();Destroy(target);}
            target=new RenderTexture(w,h,24,RenderTextureFormat.ARGB32){antiAliasing=4};
            target.Create();
            cam.targetTexture=target;
            dirty=true;
        }
        if(dirty||!paused){
            Pose(playtime);current.hair?.Apply(Time.deltaTime);Render(false);dirty=false;

        }
    }
    void CloseUp(){closeUp=!closeUp;pan=0;zoom=1;dirty=true;}
    void Update(){
        if(lab||cam==null||cards==null)return;
        if(requested>=0&&Now>=pollAt)PollScene();
        if(shared!=""){
            try{PumpSurface();}catch(Exception ex){Fail(ex);}
            return;
        }
        if(Input.GetKeyDown(KeyCode.Escape)){
            if(expressionPanel)expressionPanel=false;
            else if(closeUp)CloseUp();
            else Application.Quit();
        }
        if(Input.GetKeyDown(KeyCode.RightArrow))Change((slot+1)%cards.Length);
        if(Input.GetKeyDown(KeyCode.LeftArrow))Change((slot+cards.Length-1)%cards.Length);
        if(Input.GetKeyDown(KeyCode.Space))paused=!paused;
        if(current==null)return;
        if(Input.GetKeyDown(KeyCode.E))expressionPanel=!expressionPanel;
        if(Input.GetKeyDown(KeyCode.C)&&current.portrait!=null)CloseUp();
        if(keyLight && Input.GetKeyDown(KeyCode.L)){sideLight=!sideLight;SetLighting();}
        if(Input.GetKeyDown(KeyCode.B))SetGlow((glowLevel+1)%3);
        if(Input.GetKeyDown(KeyCode.M))ToggleTexture();
        if(Input.GetKeyDown(KeyCode.D)&&current.hair!=null){current.hair.Enable(!current.hair.running);dirty=true;}
        float prevYaw=yaw,prevZoom=zoom,prevPan=pan;
        if(Input.GetMouseButton(0)&&Input.mousePosition.y>80&&(!keyLight||Input.mousePosition.x>225||Input.mousePosition.y<Screen.height-422)
           &&(Input.mousePosition.x<Screen.width-269||Input.mousePosition.y<Screen.height-(expressionPanel?377:102)))yaw-=Input.GetAxisRaw("Mouse X")*4;
        if(Input.GetMouseButton(1))pan=Mathf.Clamp(pan-Input.GetAxisRaw("Mouse Y")*.03f/zoom,-1,1);
        zoom=Mathf.Clamp(zoom*Mathf.Exp(Input.mouseScrollDelta.y*.10f),.6f,3);
        if(Input.GetKeyDown(KeyCode.R)){pan=yaw=0;zoom=1;closeUp=false;dirty=true;}
        if(!paused)playtime+=Time.deltaTime;
        dirty|=prevYaw!=yaw||prevZoom!=zoom||prevPan!=pan;
        Application.targetFrameRate=paused&&!dirty?20:60;
    }
    void OnGUI(){
        if(lab || shared!="" || cards==null || cards.Length==0)return;
        if(target)GUI.DrawTexture(new Rect(0,0,Screen.width,Screen.height),target,ScaleMode.StretchToFill,false);
        if(title==null){
            var font=Font.CreateDynamicFontFromOSFont(new[]{"Microsoft YaHei UI","Microsoft YaHei","Arial"},16);
            title=new GUIStyle(GUI.skin.label){font=font,fontSize=18,richText=false,alignment=TextAnchor.MiddleLeft};
            title.normal.textColor=new Color32(23,50,79,255);
            button=new GUIStyle(title){fontSize=15,alignment=TextAnchor.MiddleCenter};
            hint=new GUIStyle(title){fontSize=13,alignment=TextAnchor.MiddleRight};
            hint.normal.textColor=new Color32(74,101,126,255);
        }
        float width=Screen.width,mid=width*.5f,y=Screen.height-48;
        void Fill(Rect r,Color c,float radius){
            GUI.DrawTexture(r,Texture2D.whiteTexture,ScaleMode.StretchToFill,true,0,c,0,radius);
        }
        if(!target)Fill(new Rect(0,0,width,Screen.height),new Color32(230,242,251,255),0);
        if(requested>=0){
            var rect=new Rect(mid-158,Screen.height*.5f-32,316,64);
            Fill(rect,new Color32(255,255,255,240),12);
            GUI.Label(new Rect(rect.x+18,rect.y+5,290,48),$"正在准备角色   {requested+1} / {cards.Length}     {(Now-waitingSince)/1000:F1} 秒",title);
            Fill(new Rect(rect.x+18,rect.y+50,280,3),new Color32(218,234,246,255),1);
            Fill(new Rect(rect.x+18+210*Mathf.PingPong((float)Now/1450,1),rect.y+50,70,3),new Color32(27,130,195,255),1);
        }
        Fill(new Rect(0,0,width,48),new Color32(255,255,255,235),0);
        Fill(new Rect(18,14,4,20),new Color32(37,127,194,255),2);
        GUI.Label(new Rect(30,0,width-45,48),error??(current==null?"Onion Preview":$"{current.data.title}   ·   {slot+1} / {cards.Length}"),title);
        if(keyLight && current!=null&&(!expressionPanel||width>=790)){
            int count=current.wardrobe?.Count??0;
            bool ActionButton(int row,string caption,bool available=true){
                var rect=new Rect(14,60+(row-1)*36,210,31);
                Fill(rect,new Color32(250,253,255,235),8);
                GUI.enabled=available;
                var pressed=GUI.Button(rect,caption,button);
                GUI.enabled=true;
                return pressed;
            }
            button.normal.textColor=new Color32(26,67,99,255);
            if(ActionButton(1,"L    "+(sideLight?"侧光":"正光"),count>0)){
                sideLight=!sideLight;SetLighting();
            }
            if(plugins!=null&&!plugins.configured)ActionButton(2,"DLL 版本不匹配或缺失",false);
            else if(plugins!=null){
                bool canSwap=plugins.materialReady&&count>0;
                if(ActionButton(2,canSwap?(switched?"M    DLL · 恢复配色":"M    DLL · 试换贴图"):$"DLL · {current.pluginValues} 项材质参数",canSwap))ToggleTexture();
                if(ActionButton(3,plugins.bloomReady?"B    Bloom · "+(glowLevel==0?"关":glowLevel==1?"柔和":"明亮"):"Bloom · 未加载",plugins.bloomReady))SetGlow((glowLevel+1)%3);
                if(current.hair!=null&&ActionButton(4,current.hair.running?$"D    实时发丝 · {current.hair.Count} 条":"D    发丝 · 预采样")){
                    current.hair.Enable(!current.hair.running);dirty=true;
                }
            }
            var cloth=current.wardrobe;
            var portrait=current.portrait;
            if(portrait!=null){
                if(ActionButton(6,closeUp?"C    返回全身":"C    面部特写",portrait.Center!=Vector3.zero))CloseUp();
            }
            if(cloth!=null&&(cloth.Requested>0||cloth.Recovered)){
                bool ok=cloth.Overrides==cloth.Requested;
                string text=cloth.Recovered?(ok?"已从 KKS 资源包补回上衣":"已补回上衣 · 部分材质回退"):
                    ok?$"Mod 材质 {cloth.Overrides} 项 · 参数 {cloth.Properties} 项":
                    plugins==null?"DLL 已关闭，沿用兼容材质":$"已回退 {cloth.Requested-cloth.Overrides} 项 · 检查着色器包";
                var area=new Rect(14,60+(current.hair!=null?4:plugins!=null?3:1)*36,210,31);
                Fill(area,ok?new Color32(223,244,239,246):new Color32(254,242,217,246),8);
                GUI.Label(area,text,button);
            }
        }
        if(current!=null&&current.face.Count>0){
            var f=current.face;
            float x=width-250;
            button.normal.textColor=new Color32(26,67,99,255);
            bool FaceButton(float dx,float top,float w,string text,bool on=false){
                var rect=new Rect(x+dx,top,w,31);
                Fill(rect,on?new Color32(187,221,249,255):new Color32(245,250,255,255),7);
                return GUI.Button(rect,text,button);
            }
            if(FaceButton(113,60,123,expressionPanel?"E    收起表情":"E    表情",expressionPanel))expressionPanel=!expressionPanel;
            if(expressionPanel&&f.EyeCount>0&&f.MouthCount>0){
                Fill(new Rect(x,99,236,264),new Color32(255,255,255,246),12);
                void Choice(bool eye,int y0,string name,int index,int count,ref float amount){
                    if(FaceButton(12,y0,32,"‹")){f.Cycle(eye,-1);dirty=true;}
                    if(FaceButton(192,y0,32,"›")){f.Cycle(eye,1);dirty=true;}
                    GUI.Label(new Rect(x+45,y0,146,31),$"{name}  {index+1}/{count}",button);
                    GUI.Label(new Rect(x+12,y0+34,212,24),(eye?"睁眼":"张嘴")+$"    {Mathf.RoundToInt(amount*100)}%",hint);
                    float next=GUI.HorizontalSlider(new Rect(x+14,y0+60,208,22),amount,0,1);
                    if(!Mathf.Approximately(amount,next)){amount=next;dirty=true;}
                }
                Choice(true,111,f.EyeName,f.EyeIndex,f.EyeCount,ref f.EyeOpen);
                Choice(false,198,f.MouthName,f.MouthIndex,f.MouthCount,ref f.MouthOpen);
                if(FaceButton(12,282,64,"微笑")){f.Select("bisyou","bisyou",1,.35f);dirty=true;}
                if(FaceButton(85,282,66,"眨眼")){f.Select("winkl","egao",1,.5f);dirty=true;}
                if(FaceButton(160,282,64,"惊讶")){f.Select("aseri","odoro",1,.95f);dirty=true;}
                if(FaceButton(12,320,116,f.Blink?"自动眨眼 · 开":"自动眨眼 · 关",f.Blink)){f.Blink=!f.Blink;dirty=true;}
                if(FaceButton(137,320,87,"还原")){f.Reset();dirty=true;}
            }
        }
        if(width>=720 && error==null)GUI.Label(new Rect(width-410,0,390,48),"左键旋转    右键平移    滚轮缩放    空格暂停",hint);
        float cell=Mathf.Min(100,(width-16)/4f);
        bool Press(int n,string text,bool primary=false){
            Rect r=new Rect(mid-2*cell+cell*n+3,y,cell-6,34);
            bool hover=r.Contains(Event.current.mousePosition);
            Fill(r,primary?new Color32(30,110,171,255):hover?new Color32(192,219,240,255):Color.white,8);
            button.normal.textColor=primary?Color.white:title.normal.textColor;
            return GUI.Button(r,text,button);
        }
        if(Press(0,"上一张"))Change((slot+cards.Length-1)%cards.Length);
        if(Press(1,paused?"播放":"暂停"))paused=!paused;
        if(Press(2,"复位")){zoom=1;pan=yaw=0;closeUp=false;dirty=true;}
        if(Press(3,"下一张",true))Change((slot+1)%cards.Length);
    }
}
