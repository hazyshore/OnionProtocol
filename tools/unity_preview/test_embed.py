"""Local integration check: V3 + offscreen Unity, using the same WebView canvas for both engines."""
import argparse, os, subprocess, uuid
from pathlib import Path
import json
p=argparse.ArgumentParser()
p.add_argument("--motions",action="store_true")
p.add_argument("--mmd",type=Path,action="append",default=[])
p.add_argument("--mmd-drop",action="store_true")
p.add_argument("--mmd-folder",type=Path)
p.add_argument("--transitions",action="store_true")
p.add_argument("--layers",action="store_true")
p.add_argument("--layered-top",action="store_true")
p.add_argument("--inventory",action="store_true")
p.add_argument("--physics-plugins",action="store_true")
p.add_argument("--local-fixture",action="store_true")
p.add_argument("--bepinex-core",type=Path,help="Path to BepInEx.dll for the isolated plugin test")
p.add_argument("--plugins",action="store_true")
p.add_argument("--trial",type=Path)
p.add_argument("--lighting",action="store_true")
p.add_argument("--portrait-check",action="store_true")
p.add_argument("--diagnosis",action="store_true")
p.add_argument("--regression-host",action="store_true")
p.add_argument("--no-reference",action="store_true",help="omit the on-disk Maker library reader in an isolated regression host")
p.add_argument("--player-dir",default="native")
p.add_argument("--iris-audit",action="store_true",help="save the two isolated main maps for offline comparison")
p.add_argument("--packaged",action="store_true",help="test the adjacent staged runtime, with no path override")
p.add_argument("--bindings-dir",type=Path,help="private OnionBindings directory for isolated regression tests")
p.add_argument("--shader-probe",action="store_true")
p.add_argument("--visible",action="store_true")
p.add_argument("output",type=Path)
p.add_argument("card",type=Path)
args=p.parse_args()
if args.mmd_folder:
    assert args.mmd_folder.is_dir()
    args.mmd=sorted(path for path in args.mmd_folder.rglob("*") if path.is_file() and path.suffix.lower() in ('.vmd','.wav','.mp3','.ogg','.m4a'))
    assert args.mmd
folder=args.output.resolve()
folder.mkdir(parents=True)
if not args.card.is_file():raise FileNotFoundError(args.card)
r=Path.cwd()
tmp=folder/".overlay"
tmp.mkdir(parents=True,exist_ok=True)
prefs=r/"internal/desktop/model_unity_plugins.go"
profile=prefs.read_text(encoding="utf8").replace("a.repository.profile",'os.Getenv("QA_OUT")')
(tmp/"prefs.go").write_text(profile,encoding="utf8")
src=r/"internal/desktop/main.go"
s=src.read_text(encoding="utf8").replace('Width:            1380,','StartHidden: true, Width: 1120,').replace('app.library.restore(*folder)','_ = folder').replace('app.library.watchBrowser(ctx)','').replace('onionprotocol-v3-native','onion-preview-embed-test-host').replace('windows.Options{Theme: windows.Light}','windows.Options{Theme: windows.Light,WebviewUserDataPath:filepath.Join(os.Getenv("QA_OUT"),"profile")}')
s=s.replace('app.startPluginScans(ctx)','''runtime.EventsOn(ctx,"qa-embed",func(args ...interface{}){
    if len(args)==2 {
       key:=args[0].(string)
       if filepath.Base(key)==key{
          os.WriteFile(filepath.Join(os.Getenv("QA_OUT"),key+".json"),[]byte(args[1].(string)),0600)

       }
       if key=="done" {go runtime.Quit(ctx)}
    }
   })''').replace('go app.checkAboutUpdate(true)','''script,err:=os.ReadFile(filepath.Join(os.Getenv("QA_OUT"),"test.js"))
   if err==nil{runtime.WindowExecJS(ctx,string(script))}''')
if args.regression_host:
    s=s.replace('"onion-preview-embed-test-host"','"onion-preview-embed-test-host-"+os.Getenv("QA_SLOT")')
    s=s.replace('Height:           880,','Height:           700,')
if args.visible:s=s.replace("StartHidden: true, Width: 1120,","Width: 1380,")
elif args.transitions:s=s.replace("Width: 1120,","Width: 1380,")
(tmp/'main.go').write_text(s,encoding="utf8")
embed=r/"internal/desktop/model_embed_windows.go"
s=embed.read_text(encoding='utf8')
# A process can now serve multiple scenes. Capture one complete log at
# process exit, before the original work directory is removed.
player=r/"internal/desktop/model_player_windows.go"
marker='windows.CloseHandle(p.job)'
code=player.read_text(encoding='utf8')
assert code.count(marker)==1
(tmp/'player.go').write_text(code.replace(marker,marker+'''
 b,_:=os.ReadFile(filepath.Join(p.origin,"unity.log"))
 os.WriteFile(filepath.Join(os.Getenv("QA_OUT"),fmt.Sprintf("player-%d.log",p.cmd.Process.Pid)),b,0600)
'''),encoding="utf8")
if args.shader_probe:
    s=s.replace('"-batchmode", "-lighting"', '"-batchmode", "-shaderProbe", "yes", "-lighting"')
if args.packaged and (not args.regression_host or not args.no_reference or args.visible or args.bindings_dir or args.player_dir!="native"):
    raise ValueError("Packaged test requires isolated regression host and unmodified component paths")
if args.regression_host and not args.packaged:
    s=s.replace('base := filepath.Dir(exe)','base := filepath.Dir(exe); base = '+json.dumps(str(r)))
if not args.player_dir.replace("-","").isalnum():raise ValueError("Invalid player folder")
s=s.replace('"native", "Player", "OnionPreview.exe"',json.dumps(args.player_dir)+', "Player", "OnionPreview.exe"')
if args.layered_top or args.portrait_check or args.regression_host:
    s=s.replace('defer s.cleanWork()','''defer s.cleanWork()
 defer func(){
  b,_:=os.ReadFile(filepath.Join(work,"card1","scene.json"))
  os.WriteFile(filepath.Join(os.Getenv("QA_OUT"),"outfit.json"),b,0600)
 }()''')
if args.iris_audit:
    if not args.regression_host or not args.no_reference or args.visible:
        raise ValueError("Iris audit needs isolated regression host")
    marker='os.WriteFile(filepath.Join(os.Getenv("QA_OUT"),"outfit.json"),b,0600)'
    assert s.count(marker)==1
    s=s.replace(marker,marker+"""
  var scene struct{
   Materials []struct{ GazeSide,Main,Over,Under int }
   Textures []struct{ Offset,Size int }
  }
  if json.Unmarshal(b,&scene)!=nil{return}
  stream,err:=os.Open(filepath.Join(work,"card1","scene.bin"))
  if err!=nil{return}
  defer stream.Close()
  used:=[3]bool{}
  for _,m:=range scene.Materials{
   if m.GazeSide<1||m.GazeSide>2||m.Main<0||m.Main>=len(scene.Textures)||used[m.GazeSide]{continue}
   for label,id:=range map[string]int{"":m.Main,"Over":m.Over,"Under":m.Under}{
   if id<0||id>=len(scene.Textures){continue}
   img:=scene.Textures[id]
   if img.Size<24||img.Size>32<<20||img.Offset<0{continue}
   data:=make([]byte,img.Size)
   if _,err:=stream.ReadAt(data,int64(img.Offset));err!=nil{continue}
   os.WriteFile(filepath.Join(os.Getenv("QA_OUT"),fmt.Sprintf("iris%d%s.png",m.GazeSide-1,label)),data,0600)
   }
   used[m.GazeSide]=true
  }""")
(tmp/'model_embed_windows.go').write_text(s,encoding="utf8")
replacements={str(prefs):str(tmp/'prefs.go'),str(src):str(tmp/'main.go'),str(embed):str(tmp/'model_embed_windows.go')}
replacements[str(player)]=str(tmp/'player.go')
if args.bindings_dir:
    exe=(args.bindings_dir/'OnionBindings.exe').resolve(strict=True)
    if not args.regression_host or args.visible or not exe.is_relative_to((r/'build/unity-preview').resolve()):
        raise ValueError('Expected a project-local helper and hidden regression host')
    for name in ('model_gaze.go','model_accessory_binding.go','model_accessory_physics.go','model_coverage.go'):
        original=r/'internal/desktop'/name
        code=original.read_text(encoding='utf8')
        marker='filepath.Join(dir, "OnionBindings", "OnionBindings.exe")'
        assert marker in code
        (tmp/name).write_text(code.replace(marker,json.dumps(str(exe))),encoding='utf8')
        replacements[str(original)]=str(tmp/name)
if args.no_reference:
    if not args.regression_host or args.visible:raise ValueError('Requires a hidden regression host')
    maker=r/'internal/desktop/model_maker.go'
    source=maker.read_text(encoding='utf8')
    declaration=source[source.index('type makerSurface struct'):source.index('func readMakerReference(')]
    (tmp/'maker.go').write_text('package desktop\n'+declaration+
        'func readMakerReference(string,string)([]byte,[]makerSurface){return nil,nil}\n','utf8')
    replacements[str(maker)]=str(tmp/'maker.go')
if args.diagnosis:
    dialogs=r/"internal/desktop/native_dialogs.go"
    code=dialogs.read_text(encoding="utf8")
    marker="return runtime.SaveFileDialog(a.ctx, options)"
    assert marker in code
    code=code.replace(marker,"return "+json.dumps(str(folder/"diagnosis.json"))+",nil")
    (tmp/"dialogs.go").write_text(code,encoding="utf8")
    replacements[str(dialogs)]=str(tmp/"dialogs.go")
if args.mmd:
    # Only the isolated test executable can serve these explicitly supplied files.
    src=r/"internal/desktop/model_preview.go"
    marker='func (a *App) modelData(w http.ResponseWriter, r *http.Request) {'
    routes=''
    for i,path in enumerate(args.mmd):
        assert path.is_file() and path.suffix.lower() in ('.vmd','.wav','.mp3','.ogg','.m4a')
        routes+='\n if r.URL.Query().Get("qa")=="'+str(i)+'"{http.ServeFile(w,r,'+json.dumps(str(path.resolve()),ensure_ascii=False)+');return}'
    (tmp/'qa-mmd.go').write_text(src.read_text(encoding='utf8').replace(marker,marker+routes),encoding='utf8')
    replacements[str(src)]=str(tmp/'qa-mmd.go')
if args.local_fixture:
    assert args.plugins
    local=folder/"fixture"
    local.mkdir()
    managed=r/"build/unity-preview/native/Player/OnionPreview_Data/Managed"
    compiler=next(Path(os.environ["ProgramFiles"]).glob("dotnet/sdk/*/Roslyn/bincore/csc.dll"))
    if not args.bepinex_core:
        p.error("--local-fixture requires --bepinex-core")
    bep=args.bepinex_core.resolve(strict=True)
    (local/"core").mkdir()
    (local/"core"/"BepInEx.dll").write_bytes(bep.read_bytes())
    for name,dependency in [("ProbeBase",""),("ProbeChild",'[BepInDependency("test.ProbeBase")]')]:
        source=tmp/(name+".cs")
        source.write_text(f"""using BepInEx;
using UnityEngine;
[BepInPlugin("test.{name}", "{name}", "1.0.0")]
{dependency}
public sealed class {name}:BaseUnityPlugin{{
    void Awake(){{
        var registry=BepInEx.Bootstrap.Chainloader.PluginInfos;
        if(!BepInEx.Bootstrap.Chainloader.ManagerObject||registry["test.{name}"]!=Info)
            throw new System.Exception("Missing registry");
        if(Info.Metadata.GUID=="test.ProbeChild"&&!registry["test.ProbeBase"].Instance)
            throw new System.Exception("Missing dependency instance");
        Debug.Log("TEST awake {name}");
    }}
    void Start(){{Debug.Log("TEST started {name}");}}
}}""",encoding="utf8")
        refs=[bep,*[managed/(n+".dll") for n in ["mscorlib","netstandard","UnityEngine","UnityEngine.CoreModule","System","System.Core"]]]
        subprocess.run(["dotnet",compiler,"-nologo","-target:library","-nostdlib","-out:"+str(local/(name+".dll")),*["-r:"+str(x) for x in refs if x.exists()],source],check=True)
    catalog=r/"internal/desktop/model_unity_catalog.go"
    # Add the consumer only after the initial scan. Neither the stamp nor
    # the refresh path may consult the user's real plugin inventory here.
    (local/"ProbeChild.dll").rename(tmp/"Pending.dll")
    (tmp/'main.go').write_text((tmp/'main.go').read_text('utf8').replace(
        'if key=="done"', '''if key=="catalog" {
            base:=os.Getenv("QA_OUT")
            if err:=os.Rename(filepath.Join(base,".overlay","Pending.dll"),filepath.Join(base,"fixture","ProbeChild.dll"));err!=nil{panic(err)}
        }
        if key=="done"'''),'utf8')
    code=catalog.read_text(encoding="utf8").replace("inv := a.PluginInventory(game)","""dir:=filepath.Join(os.Getenv("QA_OUT"),"fixture")
    files,e:=pluginDiscover(context.Background(),dir,[]string{"."})
    if e!=nil{return PluginInventory{},e}
    rows,e:=a.pluginMetadataMode(context.Background(),dir,files,true)
    if e!=nil{return PluginInventory{},e}
    inv:=PluginInventory{Game:game,Ready:true,Scanned:true,BepInEx:dir,Records:rows}""")
    code=code.replace("if refresh || !inv.Scanned {","if !inv.Scanned {")
    begin=code.index('inv, err := a.pluginLocation(game)',code.index('func (a *App) ModelUnityPluginStamp'))
    end=code.index('\n}',begin)
    code=code[:begin]+'return unityPluginStamp(filepath.Join(os.Getenv("QA_OUT"),"fixture"))'+code[end:]
    assert 'if refresh ||' not in code and 'return unityPluginStamp(filepath.Join' in code
    (tmp/"catalog.go").write_text(code,encoding="utf8")
    assert "dir:=filepath.Join" in code
    replacements[str(catalog)]=str(tmp/"catalog.go")
if args.motions:
    # Disposable isolated pose folder. Nothing is written to the game.
    import gzip,struct
    from PIL import Image
    poses=folder/"test-poses"
    poses.mkdir()
    def msg(s):
        b=s.encode("utf8")
        assert len(b)<128
        return bytes([len(b)])+b
    frame=struct.pack("<9f",0,0,0,0,12,0,1,1,1)
    raw=msg("【pose】")+struct.pack("<ii",101,1)+msg("QA Studio")+struct.pack("<iiif",-1,-1,-1,0)
    raw+=bytes(6)+struct.pack("<i",0)+bytes([1]*8)+struct.pack("<ii",1,1)+frame+bytes(4)
    (poses/"qa.dat").write_bytes(raw)
    png=poses/"qa-legacy.png"
    Image.new("RGB",(1,1)).save(png)
    with png.open("ab") as f:f.write(b"f3p"+bytes([1])+gzip.compress(struct.pack("<i",1)+msg("cf_j_head")+frame))
    library=r/"internal/desktop/model_motion_library.go"
    code=library.read_text(encoding="utf8").replace('if kind == "loader" {','if kind=="poses"{req["poseFolder"]=filepath.Join(os.Getenv("QA_OUT"),"test-poses")}\n if kind == "loader" {')
    (tmp/"library.go").write_text(code,encoding="utf8")
    replacements[str(library)]=str(tmp/"library.go")
(tmp/'overlay.json').write_text(json.dumps({"Replace":replacements}))
script=r'''(async()=>{
 const by=id=>document.getElementById("model-"+id);
 const sleep=t=>new Promise(r=>setTimeout(r,t));
 const report=(key,data)=>window.runtime.EventsEmit("qa-embed",key,JSON.stringify(data));
 const nav=page=>document.querySelector('[data-module="'+page+'"]').click();
 const engine=()=>by("engine").dataset.state;
 const canvas=by("image");
 const bounds=id=>by(id).getBoundingClientRect().toJSON();
 const info=()=>({engine:engine(),notice:by("notice").textContent,hint:by("hint").textContent,card:by("name").textContent,rect:bounds("image"),stage:bounds("stage"),tools:bounds("tools"),zoom:by("zoom").value,views:bounds("views"),buttons:bounds("engine"),panel:by("page").dataset.panel,ratio:devicePixelRatio});
 const wait=async(test,limit=30000)=>{const end=performance.now()+limit;while(!test()){if(performance.now()>end)throw Error("timeout "+JSON.stringify(info()));await sleep(100);}};
 let frames=0;
 const fetchFrame=window.fetch.bind(window);
 window.fetch=async(url,opts)=>{const response=await fetchFrame(url,opts);if(opts?.method==="POST"&&String(url).includes("/model/unity"))frames++;return response;};
 const context=canvas.getContext.bind(canvas);
 canvas.getContext=(name,options)=>context(name,{...options,preserveDrawingBuffer:true});
 const shot=async id=>{
   await sleep(450);
   report(id,info());
   report(id+"-image",canvas.toDataURL("image/png"));
   if(__VISIBLE__&&["loaded","webgl","face","resized"].includes(id))await sleep(2700);
 };
 try{
 await sleep(400);nav("model");await sleep(400);report("init",info());
 by("page").dispatchEvent(new CustomEvent("onion:model-open",{detail:__CARD__}));
 await wait(()=>!canvas.hidden,50000);
 if(__LIGHT__){
   by("pause").click();
   by("blink").checked=false;by("blink").dispatchEvent(new Event("input",{bubbles:true}));
 }
 await wait(()=>["ready","webgl","error"].includes(engine()),95000);
 if(__DIAGNOSIS__){
   const check=(v,msg)=>{if(!v)throw Error(msg+" "+JSON.stringify(info()));};
   check(engine()==="ready","Unity unavailable");
   by("tab-addons").click();await sleep(440);by("diagnosis-tab").click();
   const box=by("diagnosis-rows"),section=by("diagnosis-section");
   await wait(()=>box.querySelectorAll("summary").length===8||by("diagnosis-status").textContent.includes("Error"),4000);
   const inspect=()=>{
     check(!section.hidden&&!by("native-section").offsetWidth&&!by("card-section").offsetWidth,"tab panels");
     check(box.offsetWidth>170&&section.scrollWidth<=section.clientWidth+2,"diagnostic overflow");
     check([...box.querySelectorAll("summary")].length===8,by("diagnosis-status").textContent);
     return {width:box.offsetWidth,text:box.innerText,engine:engine()};
   };
   report("initial",inspect());
   box.querySelectorAll("summary")[2].click();
   by("diagnosis-refresh").click();await sleep(150);
   check(box.querySelectorAll("details")[2].open,"expanded state lost");
   by("native-tab").click();
   by("diagnosis-tab").click();await sleep(400);
   const nativeReport=inspect();
   check(nativeReport.text.includes("原生"),"native binding count not reported");
   report("nativeInfo",nativeReport);
   by("diagnosis-save").click();await wait(()=>!by("diagnosis-save").disabled);
   check(by("diagnosis-status").textContent.includes("已保存"),by("diagnosis-status").textContent);
   by("web-mode").click();await sleep(550);
   const web=inspect();check(web.text.includes("WebGL"),"stale engine");report("web",web);
   by("card-tab").click();check(section.hidden&&!by("card-section").hidden,"card tab");
   by("native-tab").click();check(section.hidden&&!by("native-section").hidden,"native tab");
   by("stop").click();await sleep(1500);report("done",info());return;
 }
 if(__PORTRAIT__){
   if(engine()!=="ready")throw Error(JSON.stringify(info()));
   by("pause").click();
   by("tab-face").click();
   by("blink").checked=false;by("blink").dispatchEvent(new Event("input",{bubbles:true}));
   await sleep(500);
   const turn=dx=>{
     const axis=by("axis");
     axis.onpointerdown({isPrimary:true,button:0,pointerId:22,clientX:0,clientY:0,target:{setPointerCapture(){}}});
     axis.onpointermove({pointerId:22,buttons:1,clientX:dx,clientY:0});
     axis.onpointercancel();
   };
   const portrait=async suffix=>{
     await shot("front"+suffix);
     const eyes=by("eyes");
     if(!eyes.disabled){
       eyes.value=0;eyes.dispatchEvent(new Event("input",{bubbles:true}));
       await shot("closed"+suffix);
       eyes.value=100;eyes.dispatchEvent(new Event("input",{bubbles:true}));
       await sleep(350);
     }
     turn(-76);await shot("side"+suffix);turn(76);
   };
   await portrait("");
   by("web-mode").click();await wait(()=>engine()==="webgl");
   await portrait("web");
   by("stop").click();await sleep(1600);report("done",info());return;
 }
 const mmdFiles=__MMD__;
 if(mmdFiles.length){
   const check=(ok,why)=>{if(!ok)throw Error(why+" "+by("mmd-message").textContent+" "+JSON.stringify(info()))};
   check(engine()==="ready","engine");
   const orig=by("current").textContent,menu=by("motion-kind"),slider=by("mmd-seek"),camera=by("mmd-camera");
   const input=(n,value,event="input")=>{n.value=value;n.dispatchEvent(new Event(event,{bubbles:true}));};
   const launch=by("tab-mmd"),fx=by("effects"),summary=fx.querySelector("summary");
   const locks=["tab-wear","tab-face","tab-closet","tab-actions","tab-addons","compare","change","prev-card","next-card"];
   const originalLocks=locks.map(id=>by(id).disabled);
   const left=launch.getBoundingClientRect(),right=summary.getBoundingClientRect();
   check(left.width>0&&left.right<right.left&&Math.abs(left.top-right.top)<1,"MMD placement");
   if(!__MMD_DROP__){by("tab-actions").click();launch.click();}
   const transfer=new DataTransfer();
   for(const [i,name] of mmdFiles.entries()){
     const blob=await (await fetch("/model/data?qa="+i)).blob();
     const file=new File([blob],name.split("/").at(-1),{type:blob.type});
     if(__MMD_FOLDER__)Object.defineProperty(file,"webkitRelativePath",{value:name});
     transfer.items.add(file);
   }
   const dragOver=target=>target.dispatchEvent(new DragEvent("dragover",{dataTransfer:transfer,bubbles:true,cancelable:true}));
   const noOutline=()=>!by("page").matches(".wails-drop-target-active,:has(.wails-drop-target-active)")&&getComputedStyle(by("stage")).outlineStyle!=="dashed";
   if(__MMD_DROP__){
     dragOver(canvas);
     check(getComputedStyle(by("stage")).outlineStyle==="dashed","missing drag feedback");
     canvas.dispatchEvent(new DragEvent("dragleave",{dataTransfer:transfer,bubbles:true,cancelable:true}));
     check(noOutline(),"cancel retained outline");
     dragOver(canvas);
     canvas.dispatchEvent(new DragEvent("drop",{dataTransfer:transfer,bubbles:true,cancelable:true}));
     check(noOutline(),"drop retained outline");
     check(!by("mmd").hidden,"drop did not open player");
   }else{
     const file=by(__MMD_FOLDER__?"mmd-directory":"mmd-file-motion");file.files=transfer.files;file.dispatchEvent(new Event("change"));
   }
   await wait(()=>!by("mmd-start").disabled||by("mmd-message").hasAttribute("data-error"));
   check(!by("mmd-start").disabled,"file import");
   if(__MMD_FOLDER__){
     const files=by("mmd-files");
     const choices=files.querySelector('[data-mmd-slot="music"] select');
     if(mmdFiles.some(n=>n.endsWith(".wav"))&&mmdFiles.some(n=>n.endsWith(".mp3"))){
       check(!choices.hidden&&choices.title.endsWith(".wav"),"WAV default");
       const index=[...choices.options].findIndex(o=>o.text.endsWith(".mp3"));
       input(choices,String(index),"change");
       await wait(()=>!by("mmd-start").disabled);
       check(choices.title.endsWith(".mp3"),"audio variant");
     }
     report("folder",{rows:[...files.querySelectorAll("[data-mmd-slot]")].map(row=>row.querySelector("span").textContent),options:choices.options.length});
   }
   check(launch.getAttribute("aria-expanded")==="true"&&menu.value==="editor"&&by("actions").hidden,"independent MMD panel");
   check(locks.every((id,i)=>by(id).disabled===originalLocks[i]),"locked before playback");
   const send=window.fetch,shots=[];
   window.fetch=(url,opt)=>{
     const p=opt?.body;
     if(p instanceof Float32Array)shots.push([p[47],p[10],p[15],p[16],p[p.length-2]]);
     return send(url,opt);
   };
   let audio;
   const AudioClass=window.Audio;
   window.Audio=function(){audio=new AudioClass();audio.muted=true;return audio;};
   by("mmd-volume").value=0;
   by("mmd-start").click();await sleep(1400);
   const state=()=>({source:by("current").textContent,note:by("mmd-message").textContent,time:+slider.value,length:+slider.max,
     audio:audio?.currentTime,paused:audio?.paused,camera:camera.checked,frames:shots.length,last:shots.at(-1),overflow:by("mmd").scrollWidth-by("mmd").clientWidth});
   report("mmdStart",state());
   check(+slider.value>0&&shots.length>1&&engine()==="ready"&&state().overflow<3,"start");
   if(audio)check(audio.currentTime>0&&Math.abs(audio.currentTime-slider.value)<.35,"audio clock");
   check(locks.every(id=>by(id).disabled)&&!launch.disabled&&!by("tab-material").disabled,"lock scope");
   const startTime=+slider.value;
   launch.click();await sleep(360);
   check(by("panel").hidden&&+slider.value>startTime,"closing player interrupted playback");
   by("tab-actions").click();check(by("panel").hidden,"action lock");
   summary.click();await sleep(350);check(fx.open,"effects inaccessible");
   launch.click();await sleep(350);
   check(!fx.open&&!by("mmd").hidden&&by("pause").offsetWidth>0,"reopen MMD");
   by("pause").click();const paused=+slider.value;await sleep(320);
   check(paused===+slider.value&&(!audio||audio.paused),"pause");
   check(locks.every(id=>by(id).disabled)&&!by("mmd-stop").disabled,"paused locks");
   const seek=async t=>{input(slider,t);await sleep(330);};
   const sample=()=>{
     const gl=canvas.getContext("webgl2"),w=canvas.width,h=canvas.height;
     const rgba=new Uint8Array(4*w*h);gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,rgba);
     let opaque=0,sum=0;
     for(let i=3;i<rgba.length;i+=64)if(rgba[i]>200){opaque++;sum+=i;}
     return {opaque,sum};
   };
   const t=Math.min(20,+slider.max*.25);await seek(t);
   const shot=sample();report("mmdShot",{...state(),shot});
   const reset=by("tools").querySelector('[data-view="reset"]'),hasCamera=camera.checked;
   const authored=shots.at(-1),at=slider.value;
   const interfere=()=>canvas.dispatchEvent(new WheelEvent("wheel",{deltaY:-120,bubbles:true,cancelable:true}));
   if(hasCamera)check(authored[0]===1&&shot.opaque>50,"shot");
   by("axis").querySelector('[data-view="side"]').click();interfere();await sleep(450);
   check(!camera.checked&&shots.at(-1)[0]===0&&+by("zoom").value>1,"manual override");
   reset.click();await sleep(500);
   check(camera.checked===hasCamera&&+by("zoom").value===1&&slider.value===at&&(!audio||audio.paused),"paused reset");
   check(shots.at(-1).every((v,i)=>Math.abs(v-authored[i])<.001),"original Unity camera at same frame");
   if(hasCamera)camera.click();
   await seek(t);const a=sample();await seek(t+1);const b=sample();
   report("mmdManual",{...state(),a,b});
   check(a.opaque>50&&b.opaque>50&&a.sum!==b.sum&&shots.at(-1)[0]===0,"dance");
   by("web-mode").click();await wait(()=>engine()==="webgl");await seek(t);
   const web=sample();check(web.opaque>50,"webgl");
   reset.click();await sleep(300);
   check(camera.checked===hasCamera&&slider.value===at&&sample().opaque>50,"WebGL camera reset");
   input(by("speed"),"1.5","change");by("pause").click();await sleep(650);
   check(+slider.value>t+.5&&(!audio||audio.playbackRate===1.5),"speed");
   launch.click();await sleep(350);
   interfere();const resumeAt=+slider.value;reset.click();await sleep(350);
   check(by("panel").hidden&&camera.checked===hasCamera&&+slider.value>resumeAt&&(!audio||!audio.paused),"live reset with closed panel");
   launch.click();await sleep(300);
   await seek(+slider.max-.1);await sleep(450);check(+slider.value<3,"loop");
   by("mmd-loop").click();await seek(+slider.max-.1);await sleep(500);
   check(by("pause").textContent==="继续"&&(!audio||audio.paused),"non loop end");
   dragOver(by("mmd-folder").querySelector("strong"));
   by("mmd-stop").click();await sleep(220);
   check(noOutline()&&getComputedStyle(by("mmd-folder")).borderTopStyle!=="dashed","stop retained outline");
   check(locks.every((id,i)=>by(id).disabled===originalLocks[i])&&!by("page").hasAttribute("data-mmd-playing"),"unlock");
   by("tab-actions").click();await sleep(320);
   check(by("mmd").hidden&&by("actions").contains(by("pause"))&&by("pause").offsetWidth>0,"return to actions");
   check(by("current").textContent===orig&&slider.disabled&&by("speed").value==="1"&&(!audio||audio.paused),"restore");
   by("stop").click();await sleep(1400);report("done",{...info(),web});return;
 }
 if(__TRANSITIONS__){
   if(engine()!=="ready")throw Error("Expected Unity");
   const moving=!matchMedia("(prefers-reduced-motion: reduce)").matches;
   const panel=by("panel"),rail=by("tabs"),fx=by("effects"),drawer=fx.querySelector(".model-effects-panel");
   const assert=(v,msg)=>{if(!v)throw Error(msg+" "+JSON.stringify(info()))};
   const frames=[],send=window.fetch;
   window.fetch=(url,opts)=>{
     const p=opts?.body;
     if(p instanceof Float32Array&&String(url).includes("/model/unity"))frames.push([p[12],p[4],p[10],p[9],p[5],p[3]]);
     return send(url,opts);
   };
   const record=async(name,click)=>{
     frames.length=0;click();
     await sleep(520);
     const values=frames.map(a=>a.map(x=>+x.toFixed(4)));
     report(name,values);
     return values;
   };
   by("pause").click();await sleep(200);
   const opening=await record("opening",()=>by("tab-addons").click());
   assert(!panel.hidden&&!panel.inert&&by("tab-addons").getAttribute("aria-expanded")==="true","open");
   const end=opening.at(-1)[0];
   assert(end>.1&&(!moving||opening.some(([x])=>x>.01&&x<end-.01)),"no intermediate camera frame");
   const highlight=getComputedStyle(rail,"::before");
   if(moving)assert(highlight.opacity==="1"&&parseFloat(highlight.height)>0&&highlight.translate.endsWith(by("tab-addons").offsetTop+"px"),"rail highlight "+highlight.translate);
   const closing=await record("closing",()=>by("panel-close").click());
   assert(panel.hidden&&closing.at(-1)[0]===0&&(!moving||closing.some(([x])=>x>.01&&x<end-.01)),"close");
   by("tab-actions").click();await sleep(75);by("panel-close").click();await sleep(50);
   by("tab-addons").click();await sleep(55);by("tab-face").click();await sleep(500);
   assert(!panel.hidden&&!panel.inert&&!by("face").hidden&&by("page").dataset.panel==="face"&&frames.at(-1)[2]===13,"interrupt");
   const reset=await record("reset",()=>by("tab-wear").click());
   assert(reset.at(-1)[2]===23&&(!moving||reset.some(p=>p[2]>13&&p[2]<23)),"lens");
   fx.querySelector("summary").click();await sleep(450);
   assert(fx.open&&panel.hidden&&getComputedStyle(drawer).opacity==="1","effects");
   const nav=fx.querySelector(".model-effects-nav");
   const lights=by("lighting"),lightPanel=lights.querySelector(".model-effects-panel");
   const leftEdge=drawer.getBoundingClientRect().left;
   assert(nav.children.length===3&&lights.contains(by("time"))&&lights.contains(by("toon")),"lighting controls");
   assert(by("utilities").querySelectorAll(".model-effects").length===5,"preview settings entries");
   assert(by("skin-panel").contains(by("skin-enabled"))&&by("physics-panel").contains(by("physics")),"separate controls");
   lights.querySelector("summary").click();await sleep(400);
   assert(lights.open&&!fx.open&&Math.abs(lightPanel.getBoundingClientRect().left-leftEdge)<2,"lighting drawer");
   lights.querySelector('[data-time="50"]').click();
   by("defaults").click();
   assert(by("time").value==="50","picture reset changed lighting");
   by("background-panel").querySelector('[data-bg="gradient"]').click();
   by("light-defaults").click();
   assert(by("time").value==="0"&&by("background").value==="gradient","lighting reset changed background");
   lights.querySelector('[aria-controls="model-shadow-controls"]').click();
   const scroller=lights.querySelector(".model-effects-body");
   const top=lights.querySelector(".model-effects-nav").getBoundingClientRect().bottom;
   scroller.scrollTop=scroller.scrollHeight;
   assert(top<=scroller.getBoundingClientRect().top&&by("shadow-defaults").getBoundingClientRect().top>=scroller.getBoundingClientRect().bottom,"fixed settings tabs and actions");
   by("bg-reset").click();
   by("defaults").click();
   fx.querySelector("summary").click();await sleep(400);
   assert(fx.open&&!lights.open,"return to effects");
   const layerTab=nav.querySelector('[aria-controls="model-layers"]');
   layerTab.click();await sleep(300);
   if(moving)assert(getComputedStyle(nav,"::before").translate.startsWith(layerTab.offsetLeft+"px"),"settings highlight");
   fx.querySelector("summary").click();await sleep(65);
   report("effectClose",{opacity:getComputedStyle(drawer).opacity,width:drawer.offsetWidth});
   await sleep(370);
   assert(!fx.open&&frames.at(-1)[0]===0,"effects closed");
   const axis=by("axis"),arrow=name=>axis.querySelector('[data-view="'+name+'"]');
   const checkAxis=()=>{
     let visible=0;
     for(const b of axis.querySelectorAll("button")){
       const r=b.getBoundingClientRect();
       const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
       if(hit===b)visible++;
       else assert(hit?.dataset.target===b.dataset.view,"occluded axis "+b.dataset.view);
     }
     assert(visible===5,"expected a single overlapping pair");
   };
   checkAxis();
   const start=arrow("side").style.transform;
   for(const [name,yaw,pitch] of [["front",180,0],["side",90,0],["back",180,0],["top",0,90],["front",0,0]]){
     arrow(name).dispatchEvent(new MouseEvent("click",{bubbles:true,detail:1}));await sleep(620);
     const p=frames.at(-1);
     assert(Math.abs(p[3]-yaw)<.2&&Math.abs(p[4]-pitch)<.2,"axis "+name+" "+p);
     if(name==="side")assert(arrow("side").style.transform!==start,"static axis");
     checkAxis();
   }
   assert(!by("views").querySelector('[data-view="face"]'),"removed toolbar close-up");
   const compare=by("compare"),face=by("tab-face"),slider=by("zoom");
   const setZoom=n=>{slider.value=n;slider.dispatchEvent(new Event("input",{bubbles:true}));};
   const checkZoom=n=>assert(+slider.value===n,"expected zoom "+n);
   const escape=()=>window.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",cancelable:true}));
   assert(!compare.hidden,"camera test needs a card portrait");
   arrow("side").click();setZoom(1.37);await sleep(580);
   const original=frames.at(-1).slice();
   const restored=async label=>{
     await sleep(600);checkZoom(1.37);
     assert(arrow("side").getAttribute("aria-pressed")==="true","restore direction "+label);
     assert(frames.at(-1).every((v,i)=>Math.abs(v-original[i])<.002),"restore camera "+label+" "+frames.at(-1));
   };
   compare.click();checkZoom(2.1);await sleep(550);compare.click();await restored("portrait toggle");
   face.click();checkZoom(4);await sleep(550);face.click();await restored("face toggle");
   compare.click();setZoom(1.91);face.click();checkZoom(4);
   by("panel-close").click();checkZoom(1.91);escape();await restored("nested");
   face.click();setZoom(3.3);compare.click();checkZoom(2.1);escape();checkZoom(2.1);
   compare.click();await restored("out of order");
   compare.click();face.click();compare.click();checkZoom(4);
   by("tab-actions").click();checkZoom(1.37);by("panel-close").click();await restored("switch panels");
   face.click();compare.click();compare.click();checkZoom(4);escape();await restored("face escape");
   arrow("front").click();
   const tucked=id=>by(id).hasAttribute("data-tucked");
   const both=()=>tucked("tools")&&tucked("cardbar");
   const corner=right=>{
     const r=bounds("stage");
     canvas.dispatchEvent(new PointerEvent("pointermove",{bubbles:true,pointerType:"mouse",clientX:right?r.right-18:r.left+18,clientY:r.bottom-10}));
   };
   await wait(both,4000);await sleep(300);
   for(const id of ["cardbar","tools"]){
     assert(bounds(id).top>=bounds("stage").bottom-1&&getComputedStyle(by(id+"-handle")).pointerEvents==="auto","tuck "+id);
   }
   corner(false);assert(!tucked("cardbar")&&tucked("tools"),"left reveal");
   corner(true);assert(!tucked("tools"),"right reveal");
   await wait(both,4000);
   canvas.dispatchEvent(new WheelEvent("wheel",{deltaY:-80,bubbles:true,cancelable:true}));
   assert(tucked("cardbar")&&!tucked("tools"),"wheel reveal");
   // A hidden test WebView does not receive OS keyboard focus.
   if(document.hasFocus())by("change").focus({preventScroll:true});
   else by("change").dispatchEvent(new FocusEvent("focusin",{bubbles:true}));
   assert(!tucked("cardbar"),"keyboard reveal");
   by("change").blur();
   by("focus").click();await sleep(300);
   assert(!by("tools").offsetHeight&&!by("cardbar").offsetHeight,"clean view");
   by("focus").click();await sleep(300);
   assert(!tucked("tools")&&!tucked("cardbar"),"restore docks");
   by("tools").querySelector('[data-view="reset"]').click();
   by("web-mode").click();await wait(()=>engine()==="webgl");
   arrow("left").click();await sleep(670);checkAxis();
   assert(arrow("left").getAttribute("aria-pressed")==="true"&&arrow("side").style.transform!==start,"WebGL axis");
   setZoom(1.22);compare.click();compare.click();checkZoom(1.22);
   face.click();face.click();checkZoom(1.22);
   assert(arrow("left").getAttribute("aria-pressed")==="true","WebGL return direction");
   by("tab-actions").click();await sleep(420);
   assert(!panel.hidden&&!by("actions").hidden,"WebGL menu");
   by("panel-close").click();await sleep(400);
   assert(panel.hidden,"WebGL close");
   await wait(both,4000);
   by("tools-handle").click();
   assert(tucked("cardbar")&&!tucked("tools"),"WebGL handle");
   by("stop").click();await sleep(1400);report("done",info());return;
 }
 if(__MOTIONS__){
   if(engine()!=="ready")throw Error("Unity not ready "+JSON.stringify(info()));
   by("tab-actions").click();await sleep(350);
   const menu=by("motion-kind"),query=by("search"),count=()=>parseInt(by("motion-count").textContent);
   const input=(node,value,evt="input")=>{node.value=value;node.dispatchEvent(new Event(evt,{bubbles:true}));};
   const busy=()=>by("list").querySelector('button[aria-busy="true"]');
   // Hold two reads open to test out-of-order completion independently of disk speed.
   const api=window.onionDesktopApp,read=api.ModelMotion,queue=[];
   try{
     api.ModelMotion=()=>new Promise((resolve,reject)=>queue.push(reject));
     input(query,"Stand_");
     const choices=[...by("list").querySelectorAll('button[data-motion-id][aria-pressed="false"]')];
     const first=choices[0],second=choices.find(b=>b.dataset.motionId!==first.dataset.motionId);
     const height=first.offsetHeight;
     first.click();first.click();
     if(queue.length!==1||busy()!==first||first.offsetHeight!==height)throw Error("motion feedback or duplicate request");
     second.click();queue[0](Error("stale"));await sleep(40);
     if(busy()!==second||first.hasAttribute("aria-busy"))throw Error("stale read cleared current feedback");
     input(query,second.dataset.motionId);
     if(busy()?.dataset.motionId!==second.dataset.motionId)throw Error("search lost pending motion");
     queue[1](Error("expected"));await sleep(40);
     if(busy()||!by("current").textContent.includes("失败"))throw Error("motion error cleanup");
   }finally{api.ModelMotion=read;}
   const change=async kind=>{
     input(menu,kind,"change");
     await wait(()=>!by("motion-refresh").disabled||by("motion-note").hasAttribute("data-error"),230000);
     const status={engine:engine(),count:count(),note:by("motion-note").innerText};
     report(kind,status);if(by("motion-note").hasAttribute("data-error"))throw Error(JSON.stringify(status));
   };
   const play=async (name,key)=>{
     input(query,name);await sleep(220);
     const button=by("list").querySelector("button[data-motion-id]");
     if(!button)throw Error("Missing motion "+name);
     button.click();
     const bar=getComputedStyle(button,"::after");
     if(key==="cached"?busy():!button.hasAttribute("aria-busy")||bar.height!=="3px"||bar.backgroundColor==="rgba(0, 0, 0, 0)")throw Error("motion progress "+key);
     await wait(()=>button.getAttribute("aria-pressed")==="true"||by("current").textContent.includes("失败"),45000);
     if(busy())throw Error("motion feedback still visible");
     if(button.getAttribute("aria-pressed")!=="true")throw Error(by("current").textContent);
     const before=frames;
     const sample=()=>{
       const gl=canvas.getContext("webgl2"),w=canvas.width,h=canvas.height;
       const rgba=new Uint8Array(4*w*h);gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,rgba);
       let opaque=0,sum=0;
       for(let i=3;i<rgba.length;i+=64)if(rgba[i]>200){opaque++;sum+=i;}
       return {opaque,sum};
     };
     await sleep(500);const a=sample();await sleep(510);const b=sample();
     const result={name:by("current").textContent,a,b,frames:frames-before,engine:engine()};
     report(key,result);if(a.opaque<30||b.opaque<30||a.sum===b.sum||engine()!=="ready")throw Error(JSON.stringify(result));
   };
   await change("studio");await play("f_aruki_00_00_01","walk");
   await change("poses");
   for(const text of ["QA Studio","qa-legacy"]){
      input(query,text);await sleep(120);
      const b=by("list").querySelector("button[data-motion-id]");
      if(!b)throw Error("Missing pose "+text);
      b.click();await wait(()=>b.getAttribute("aria-pressed")==="true"||by("current").textContent.includes("失败"));
      if(!by("pause").disabled||b.getAttribute("aria-pressed")!=="true")throw Error(by("current").textContent);
      report(text,{engine:engine(),current:by("current").textContent});
   }
   await change("loader");await play("Moonwalk","dance");
   await change("studio");await play("f_aruki_00_00_01","cached");
   input(menu,"editor","change");await sleep(200);
   report("editor",{count:count()});
   by("stop").click();await sleep(1500);report("done",info());return;
 }
 if(__LAYERED_TOP__){
   if(engine()!=="ready")throw Error("Unity failed "+JSON.stringify(info()));
   by("pause").click();
   const measure=async()=>{
     await sleep(650);
     const gl=canvas.getContext("webgl2"),w=canvas.width,h=canvas.height;
     const rgba=new Uint8Array(4*w*h);
     gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,rgba);
     let rows=0,minWidth=w,opaque=0;
     for(let y=Math.round(h*.55);y<Math.round(h*.69);y++){
       let n=0;
       for(let x=0;x<w;x++)if(rgba[(y*w+x)*4+3]>200)n++;
       minWidth=Math.min(n,minWidth);opaque+=n;rows++;
     }
     let top=h,bottom=0;
     for(let y=0;y<h;y++)for(let x=0;x<w;x+=4)if(rgba[4*((h-1-y)*w+x)+3]>180){
       top=Math.min(top,y);bottom=Math.max(bottom,y);
     }
     const height=bottom-top;
     function median(left,right,from,to){
       const pixels=[[],[],[]];
       for(let y=top+Math.round(height*from);y<top+height*to;y++)
         for(let x=Math.round(w/2+height*left);x<w/2+height*right;x++){
           const at=4*((h-1-y)*w+x);
           if(rgba[at+3]>160)pixels.forEach((a,i)=>a.push(rgba[at+i]));
         }
       return pixels.map(a=>a.sort((a,b)=>a-b)[a.length>>1]);
     }
     return {minWidth,rows,opaque,engine:engine(),tights:median(.019,.049,.695,.907),shoes:median(-.049,-.015,.954,.991)};
   };
   const testViews=async()=>{
     const button=key=>by("axis").querySelector('[data-view="'+key+'"]');
     button("front").click();
     const front=await measure();
     const axis=by("axis");
     axis.onpointerdown({isPrimary:true,button:0,pointerId:22,clientX:0,clientY:0,target:{setPointerCapture(){}}});
     axis.onpointermove({pointerId:22,buttons:1,clientX:0,clientY:57});
     axis.onpointercancel();
     const above=await measure();
     button("side").click();
     const side=await measure();
     return {front,above,side};
   };
   report("outfitUnity",await testViews());
   by("web-mode").click();await wait(()=>engine()==="webgl");
   report("outfitWeb",await testViews());
   by("stop").click();await sleep(1800);report("done",info());return;
 }
 if(__LAYERS__){
   if(engine()!=="ready")throw Error("Unity failed "+JSON.stringify(info()));
   const layer=k=>by("layer-buttons").querySelector('[data-part="'+k+'"]');
   by("effects").open=true;
   by("effects").querySelector('[aria-controls="model-layers"]').click();
   const count=()=>{
     const pixels=canvas.getContext("webgl2"),w=canvas.width,h=canvas.height;
     const sample=new Uint8Array(4*w*h);
     pixels.readPixels(0,0,w,h,pixels.RGBA,pixels.UNSIGNED_BYTE,sample);
     let rows=0;
     for(let y=Math.floor(h*.60);y<h*.75;y++){
       let n=0;for(let x=0;x<w;x++)if(sample[(y*w+x)*4+3]>200)n++;
       if(n>w*.025)rows++;
     }
     return rows;
   };
   await sleep(600);const baseline=count();
   layer("top").click();layer("jacket").click();await sleep(850);
   const result={baseline,covered:count(),inner:layer("inner").getAttribute("aria-pressed"),height:canvas.height};
   await sleep(550);result.native=count();
   by("layer-reset").click();await sleep(450);result.reset=count();
   report("coverage",result);by("stop").click();await sleep(1700);report("done",info());return;
 }
 await shot("default");
 if(engine()!=="ready")throw Error("Default Unity failed "+JSON.stringify(info()));
 if(__PLUGINS__){
   const keys=["api","material","bones","color","bpc","colliders"];
   const check=(col,key)=>by("plugin-"+col+"-"+key);
   const state=col=>keys.filter(k=>check(col,k).checked).join(",");
   const expect=(v,msg)=>{if(!v)throw Error(msg+" "+by("plugin-feedback").textContent+" "+by("plugin-grid").innerText)};
   const dump=(key)=>report(key,{...info(),now:state("now"),defaults:state("default"),text:by("plugin-grid").innerText,count:by("native-count").innerText,scroll:by("addons").scrollWidth-by("addons").clientWidth});
   const apply=async()=>{
     if(__INVENTORY__&&!__LOCAL__&&document.querySelector('[id^="model-plugin-now-dll-"]:checked'))throw Error("Inventory QA must not execute real local plugins");
     by("plugin-apply").click();await sleep(200);
     await wait(()=>engine()==="ready"||engine()==="error",55000);
     expect(engine()==="ready","restart");await sleep(500);
   };
   by("tab-addons").click();await sleep(400);dump("plugins");
   expect(state("now")==="api,material,bones,color","defaults");
   expect(!by("native-section").hidden,"default page");
   if(__PHYSICS__){
     const records=by("addon-records").textContent;
     expect(!/breastphysicscontroller|bepinex[.]colliders/i.test(records),"fixture must not declare the plugins");
     check("now","all").click();if(state("now"))check("now","all").click();
     check("now","bpc").click();check("now","colliders").click();
     check("default","colliders").click();check("default","bpc").click();
     const param=by("physics-param-0");param.value="21";param.dispatchEvent(new Event("input"));
     expect(state("now")==="api,bpc,colliders","physics dependency");
     await apply();dump("physics");
     expect(!by("plugin-grid").innerText.includes("未加载"),"physics initialization");
     by("stop").click();await sleep(900);
     by("page").dispatchEvent(new CustomEvent("onion:model-open",{detail:__CARD__}));
     await wait(()=>!canvas.hidden&&["ready","error"].includes(engine()),65000);
     by("tab-addons").click();await sleep(470);dump("physicsReopen");
     expect(state("now")===keys.join(",")&&by("physics-param-0").value==="21","saved physics settings");
     expect(engine()==="ready","reload");
     by("stop").click();await sleep(1700);report("done",info());return;
   }
   const box=by("inventory-search"),items=by("inventory-items");
   const search=q=>{box.value=q;box.dispatchEvent(new Event("input"));};
   const list=()=>[...items.querySelectorAll(".plugin-choice")].filter(r=>!r.hidden);
   if(__INVENTORY__||__LOCAL__){
     await wait(()=>!by("inventory-refresh").disabled,60000);
     report("catalog",{count:list().length,title:by("inventory-title").textContent});
     if(__LOCAL__){
       expect(list().length===7,"fixture initial records");
       await wait(()=>list().length===8,18000);
       expect(!document.querySelector('[id^="model-plugin-now-dll-"]:checked'),"auto-discovery must not enable new files");
       const filter=by("plugin-purpose");
       filter.value="added";filter.dispatchEvent(new Event("change"));
       expect(list().length===1&&list()[0].textContent.includes("ProbeChild"),"added filter");
       filter.value="all";filter.dispatchEvent(new Event("change"));
       check("now","all").click();if(state("now"))check("now","all").click();
       search("ProbeChild");
       expect(list().length===1,"child search");
       const child=list()[0],buttons=child.querySelectorAll('input[type="checkbox"]');
       buttons[0].click();buttons[1].click();
       search("ProbeBase");
       expect([...list()[0].querySelectorAll("input")].every(e=>e.checked),"linked dependency");
       await apply();if(by("addons").hidden)by("tab-addons").click();await sleep(400);search("ProbeChild");dump("extraOn");
       expect(list()[0].textContent.includes("入口已启动"),"entry result "+list()[0].textContent);
       search("ProbeBase");list()[0].querySelector("input").click();await apply();dump("extraOff");
       expect(!buttons[0].checked&&buttons[1].checked,"disable must not change default");
       by("stop").click();await sleep(1000);
       by("page").dispatchEvent(new CustomEvent("onion:model-open",{detail:__CARD__}));
       await wait(()=>!canvas.hidden&&["ready","error"].includes(engine()),65000);
       by("tab-addons").click();await sleep(400);search("ProbeChild");dump("extraReopened");
       expect(list()[0].textContent.includes("入口已启动"),"reopen");
       by("stop").click();await sleep(1500);report("done",info());return;
     }
     expect(list().length>6,"inventory "+by("inventory-title").textContent);
     expect(list().every(row=>row.querySelectorAll('input[type="checkbox"]').length===2),"all switches");
     search("BreastPhysicsController");expect(list().length===1,"BPC search");search("Timeline Flow Control Logic");
     const found=list();
     if(found.length){
       found[0].querySelector("input").click();expect(found[0].querySelector("input").checked,"third party");
       by("plugin-discard").click();
     }
     search("");dump("inventory");
     if(__VISIBLE__){
       const row=list().find(r=>r.textContent.includes("Timel")&&r.textContent.includes("Flow"));
       if(row)items.scrollTop=row.offsetTop-list()[0].offsetTop;
       await sleep(350);dump("fullMenu");await sleep(3200);window.runtime.WindowHide();
     }
   }
   by("card-tab").click();expect(!by("card-section").hidden,"card tab");
   by("native-tab").click();
   by("plugin-links").open=true;await wait(()=>!by("link-material").hidden);
   for(const k of ["material","bones"]){
     const e=by("link-"+k);e.value="1";e.dispatchEvent(new Event("change"));
   }
   check("now","material").click();
   expect(state("now")==="api,color","linked disable");
   if(__VISIBLE__&&!__INVENTORY__){
     by("addons").scrollTop=by("addons").scrollHeight;
     await sleep(300);dump("linkView");await sleep(2400);window.runtime.WindowHide();
   }
   check("now","bones").click();check("now","api").click();
   expect(state("now")==="color","API disable");
   check("default","color").click();
   expect(state("default")==="api,material,bones","default column");
   by("plugin-links").open=false;
   await apply();dump("colorOnly");
   check("now","all").click();
   if(state("now"))check("now","all").click();
   await apply();dump("allOff");
   expect(state("now")==="","turn off all");
   check("now","bones").click();expect(state("now")==="api,material,bones","linked enable");
   await apply();dump("linked");
   by("stop").click();await sleep(1000);
   by("page").dispatchEvent(new CustomEvent("onion:model-open",{detail:__CARD__}));
   await wait(()=>!canvas.hidden&&["ready","error"].includes(engine()),65000);
   by("tab-addons").click();await sleep(450);dump("reopened");
   by("plugin-links").open=true;await wait(()=>!by("link-material").hidden);
   expect(state("now")==="api,material,bones"&&by("link-material").value==="1","persist");
   by("plugin-links").open=false;
   check("default","all").click();by("plugin-apply").click();await sleep(600);
   expect(engine()==="ready"&&state("now")==="api,material,bones","default only");
   dump("defaultOnly");
   by("stop").click();await sleep(1700);report("done",info());return;
 }
 by("web-mode").click();await shot("webgl");
 by("unity-mode").click();
 await wait(()=>["ready","webgl","error"].includes(engine()),95000);
 await shot("loaded");
 if(engine()!=="ready")throw Error("Unity failed "+JSON.stringify(info()));
 if(__LIGHT__){
   const change=(id,value)=>{by(id).value=value;by(id).dispatchEvent(new Event("input",{bubbles:true}))};
   const line=by("line").value,ao=by("occlusion").value;report("fx",{line,ao});
   change("line",0);await shot("noink");change("line",line);
   change("occlusion",0);await shot("noao");change("occlusion",100);await shot("maxao");change("occlusion",ao);
   by("tab-material").click();await shot("material");
   const me=id=>document.getElementById("me-"+id);
   const hair=Array.from(me("material").options).find(o=>o.value.startsWith("3/1/"));
   if(hair){
    me("material").value=hair.value;me("material").dispatchEvent(new Event("change"));
    me("hex").value="#197ad1";me("hex").dispatchEvent(new Event("change"));
    await shot("edited");me("compare").click();await shot("compare");me("compare").click();
    me("color-reset").click();await shot("undone");
    if(engine()!=="ready")throw Error("Material draft switched engine");
   }
   by("panel-close").click();
   await shot("original");
   by("defaults").click();await shot("restored");
   by("shadows").click();await shot("toggle");
   by("web-mode").click();await shot("toggleweb");
   by("shadows").click();
   by("unity-mode").click();await wait(()=>engine()==="ready");
 }else{
   const t=performance.now(),n=frames;await sleep(1500);report("rate",{frames:frames-n,elapsed:performance.now()-t});
 }
 by("tab-face").click();
 await shot("face");
 by("web-mode").click();await shot("faceweb");
 by("unity-mode").click();await wait(()=>engine()!=="starting");await shot("second");
 by("panel-close").click();
 by("views").querySelector('[data-view="side"]').click();await shot("side");
 by("web-mode").click();await shot("sideweb");
 by("unity-mode").click();await wait(()=>engine()==="ready");
 by("views").querySelector('[data-view="front"]').click();
 if(__LIGHT__){
   for(const [name,time,angle,gloss,shadow] of [["twilight",50,50,100,26],["night",100,-35,70,45],["flat",0,0,0,0]]){
     for(const [id,value] of Object.entries({time,angle,gloss,"shadow-depth":shadow}))by(id).value=value;
     by("time").dispatchEvent(new Event("input",{bubbles:true}));
     await shot(name);
     by("web-mode").click();await shot(name+"web");
     by("unity-mode").click();await wait(()=>engine()==="ready");
   }
 }
 window.runtime.WindowSetSize(950,730);await sleep(900);await shot("resized");
 nav("unpack");await sleep(450);report("hidden",info());
 nav("model");await sleep(900);await shot("shown");
 if(__TRIAL__){
   by("tab-closet").click();
   by("page").dispatchEvent(new CustomEvent("onion:model-drop",{detail:__TRIAL__}));
   await wait(()=>!by("trial").hidden||!!by("notice").textContent,55000);
   await wait(()=>["ready","webgl","error"].includes(engine()),55000);
   await shot("trial");
   if(by("trial").hidden||engine()!=="ready")throw Error("Trial failed "+JSON.stringify(info()));
   by("restore").click();
   await wait(()=>by("trial").hidden&&engine()==="ready",55000);await shot("return");
 }
 by("stop").click();await sleep(2000);report("done",info());
 }catch(e){report("done",{error:String(e),stack:e.stack});}
})()'''
names=[p.relative_to(args.mmd_folder.parent).as_posix() if args.mmd_folder else p.name for p in args.mmd]
script=script.replace("__PORTRAIT__",json.dumps(args.portrait_check))
script=script.replace("__DIAGNOSIS__",json.dumps(args.diagnosis))
script=script.replace("__LAYERED_TOP__",json.dumps(args.layered_top)).replace("__TRANSITIONS__",json.dumps(args.transitions)).replace("__MMD_DROP__",json.dumps(args.mmd_drop)).replace("__MMD_FOLDER__",json.dumps(bool(args.mmd_folder))).replace("__MMD__",json.dumps(names))
(folder/'test.js').write_text(script.replace("__MOTIONS__",json.dumps(args.motions)).replace("__LAYERS__",json.dumps(args.layers)).replace("__LOCAL__",json.dumps(args.local_fixture)).replace("__PHYSICS__",json.dumps(args.physics_plugins)).replace("__INVENTORY__",json.dumps(args.inventory)).replace("__PLUGINS__",json.dumps(args.plugins)).replace("__TRIAL__",json.dumps(str(args.trial.resolve()) if args.trial else None)).replace("__LIGHT__",json.dumps(args.lighting)).replace("__VISIBLE__",json.dumps(args.visible)).replace("__CARD__",json.dumps(str(args.card.resolve()))),encoding="utf8")
exe=r/"build"/("OnionEmbeddedCheck-"+uuid.uuid4().hex+".exe")
if args.regression_host:exe=folder/"OnionRegression.exe"
subprocess.run(["go","build","-overlay",tmp/"overlay.json","-tags","production","-ldflags","-s -w -H windowsgui","-o",exe,"."],env={**os.environ,"CGO_ENABLED":"0"},check=True)
if args.regression_host:raise SystemExit(0)
try:
    subprocess.run([exe],cwd=r,env={**os.environ,"QA_OUT":str(folder)},creationflags=subprocess.CREATE_NO_WINDOW,timeout=360 if args.motions else 180,check=True)
finally:
    exe.unlink(missing_ok=True)
def data(name):return json.loads((folder/(name+".json")).read_text(encoding="utf8"))

import base64
for f in folder.glob("*-image.json"):
    (folder/(f.stem[:-6]+".png")).write_bytes(base64.b64decode(json.loads(f.read_text()).split(",")[1]))
assert "error" not in data("done"),data("done")
if args.diagnosis:
    report=data("diagnosis")
    assert report["schema"]=="onion.preview.v1" and len(report["rows"])==8
    assert report["initialNative"]["total"]>0 and report["bindings"]
    assert str(args.card.parent).lower() not in json.dumps(report,ensure_ascii=False).replace("\\\\","\\").lower()
    print(data("initial"),data("web"))
    raise SystemExit
if args.portrait_check:
    from PIL import Image
    from statistics import median
    scene=data("outfit")
    surfaces=scene["materials"]
    for suffix,engine in [("","ready"),("web","webgl")]:
        assert data("front"+suffix)["engine"]==data("side"+suffix)["engine"]==engine
        if scene["title"]!="Shalle(kktongue)":continue
        # This fixture has no standalone whites. Its left aperture is
        # partly behind the bangs, so compare open vs closed on both sides.
        assert all(any(m["eye"]==i and m["kind"]==3 for m in surfaces) for i in (1,2))
        hair=[m for m in surfaces if m["name"] in ("Hair_front","Hair_back")]
        assert len(hair)==2 and all(m["depthWrite"] and m["aligned"]["linearMain"] for m in hair)
        def pixels(view,box):
            with Image.open(folder/(view+suffix+".png")) as image:
                roi=image.crop(tuple(round(n*image.size[i%2]) for i,n in enumerate(box)))
                rgb=roi.convert("RGB")
                return rgb.get_flattened_data() if hasattr(rgb,"get_flattened_data") else list(rgb.getdata())
        colour=[median(c) for c in zip(*pixels("front",(.246,.309,.356,.341)))]
        assert colour[0]>100 and colour[1]>165 and colour[2]>215,colour
        for x in (.226,.384):
            def blue(view):
                return sum(b>145 and b-r>50 for r,g,b in pixels(view,(x-.026,.528,x+.026,.582)))
            assert blue("front")-blue("closed")>300,(engine,x)
        print(engine,"hair",colour,"iris and blink OK")
    raise SystemExit(0)
if args.layered_top:
    scene=data("outfit")
    meshes={m["name"]:m for m in scene["meshes"]}
    def surface(name):return scene["materials"][meshes[name]["groups"][0]["material"]]
    assert all(name in meshes for name in ("o_cape_top_01_a","o_inner_a_0","o_top_tsyats_a"))
    assert "o_top_deco01_a_0" not in meshes
    assert surface("o_body_a")["mask"]==-1 and surface("o_bra_a")["mask"]>=0
    assert min(surface("o_top_tsyats_a")["color"])>.999
    assert surface("o_panst_00_a")["blend"] and not surface("o_panst_00_a")["depthWrite"]
    for key in ("outfitUnity","outfitWeb"):
        views=data(key);print(key,views)
        assert all(v["minWidth"]>25 for v in views.values())
        # Reference card, default lighting and game grade. Allow small framing
        # differences between the in-game screenshot and the two preview paths.
        for item,target in [("tights",(77,52,60)),("shoes",(78,35,55))]:
            assert max(abs(a-b) for a,b in zip(views["front"][item],target))<20,views["front"]
    raise SystemExit
if args.mmd:
    for key in ["mmdStart","mmdShot","mmdManual"]:print(key,data(key))
    print("WebGL",data("done")["web"])
    raise SystemExit
if args.transitions:
    for key in ["opening","closing","reset","effectClose"]:print(key,data(key))
    raise SystemExit
if args.motions:
    for key in ["studio","loader","poses","walk","dance","cached","editor"]:print(key,data(key))
    assert data("poses")["count"]==2 and data("QA Studio")["engine"]==data("qa-legacy")["engine"]=="ready"
    assert data("studio")["count"]>100 and data("loader")["count"]>100 and data("editor")["count"]>1
    raise SystemExit
if args.layers:
    row=data("coverage")
    print(row)
    assert row["inner"]=="true" and row["baseline"]>row["height"]*.13
    assert min(row["covered"],row["native"],row["reset"])>=row["baseline"]*.95
    log=next(folder.glob("player-*.log")).read_text(encoding="utf8",errors="replace")
    assert "COVERAGE hidden=1 masks=2 disabled=2" in log and "COVERAGE hidden=0 masks=2 disabled=0" in log
    print("Layer mask, native shader and reset OK");raise SystemExit
if args.plugins:
    logs=[f.read_text(encoding="utf8",errors="replace") for f in folder.glob("player-*.log")]
    if args.local_fixture:
        assert len(logs)==4,len(logs)
        for name in ["ProbeBase","ProbeChild"]:
            assert sum("TEST started "+name in log for log in logs)==2,logs[0][:350]
        print("Actual local plugin entry, dependent selection, disable and reopen OK")
        raise SystemExit(0)
    if args.physics_plugins:
        assert len(logs)==3,len(logs)
        for key in ["physics","physicsReopen"]:
            row=data(key)
            print(key,row["text"])
            assert row["engine"]=="ready" and "已绑定" in row["text"] and "已应用" in row["text"]
        assert sum("PHYSICS BreastPhysicsController parameters verified" in log for log in logs)==2
        assert sum("PHYSICS Colliders capsules=" in log for log in logs)==2
        assert all("Exception" not in log and "NATIVE quit bundles=0" in log for log in logs)
        print("Undeclared plugins, dependency, native parameters, colliders and persistence OK")
        raise SystemExit(0)
    assert len(logs)==5,len(logs)
    for log in logs:
        assert "SURFACE " in log and "NATIVE quit bundles=0" in log and "Exception" not in log
        if "PREVIEW plugins " not in log:
            assert "BRIDGE assembly " not in log
            continue
        choices=next(x.split("PREVIEW plugins ")[1] for x in log.splitlines() if "PREVIEW plugins " in x).split(",")
        for k,dll in [("api","API "),("api","ExtensibleSaveFormat "),("color","ColorCorrector "),("material","_MaterialEditor "),("bones","_DynamicBoneEditor ")]:
            loaded=any(line.startswith("BRIDGE assembly ") and dll in line for line in log.splitlines())
            assert (k in choices)==loaded,(k,dll,choices,loaded)
    for k in ("plugins","colorOnly","allOff","linked","reopened","defaultOnly"):
        row=data(k)
        print(k,row["now"],row["defaults"],row["count"])
        assert row["engine"]=="ready" and row["scroll"]<2 and "未加载，请检查" not in row["text"],row
    print("Native groups, independent loading, all off, defaults and re-entry OK")
    raise SystemExit(0)
for key in ("loaded","second","resized","shown"):
    result=data(key)
    assert result["engine"]=="ready" and result["stage"]==result["rect"],result
from PIL import Image
def actor(name):
    image=Image.open(folder/(name+".png"))
    bounds=image.getchannel("A").point(lambda x:255 if x>120 else 0).getbbox()
    assert bounds and bounds!=(0,0,*image.size),name
    return bounds
for a,b in [("webgl","loaded"),("face","faceweb"),("faceweb","second"),("side","sideweb")]:
    print(a,actor(a),b,actor(b))
    assert max(abs(i-j) for i,j in zip(actor(a),actor(b)))<40,(a,b)
    for item in ("rect","views","buttons","tools","zoom","panel","card"):
        assert data(a).get(item)==data(b).get(item),(item,data(a),data(b))
logs=[f.read_text(encoding="utf8",errors="replace") for f in folder.glob("player-*.log")]
assert len(logs)+sum(log.count("PREVIEW resumed ") for log in logs)==(3 if args.trial else 1),len(logs)
for log in logs:assert "SURFACE " in log and "NATIVE quit bundles=0" in log and "Exception" not in log
assert data("default")["engine"]=="ready"
if args.lighting:
    from PIL import ImageChops
    def changed(a,b):
        return ImageChops.difference(*[Image.open(folder/(f+".png")).convert("RGB") for f in (a,b)]).getbbox()
    assert changed("loaded","noink"),"Outline slider has no effect"
    assert changed("noao","maxao"),"Contact shading slider has no effect"
    assert all(data(k)["engine"]=="ready" for k in ("default","material","restored","shown"))
    if args.trial:
        assert data("trial")["engine"]==data("return")["engine"]=="ready"
        assert not data("trial")["notice"] and not data("return")["notice"]
    if (folder/"edited.png").exists():
        assert changed("material","edited") and changed("edited","compare")
        assert any("DRAFT slots=" in log for log in logs)
if not args.lighting:print("Frame sample",data("rate"))
print("Shared preview, camera, resize, visibility, warm switch and release OK")
