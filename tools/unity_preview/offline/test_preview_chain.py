"""Run generated BepInEx plugins against an exported local V3 scene. No game launch."""
from pathlib import Path
import tempfile, argparse, hashlib, json, mmap, os, subprocess, time, uuid

PROBE = r'''
using System;
using BepInEx;
using BepInEx.Bootstrap;
using KKAPI.Chara;
using UnityEngine;
using HarmonyLib;
[BepInPlugin("test.base","Base","1.2.0")]
public sealed class Provider:BaseUnityPlugin {
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    public static int Value(){return 1;}
    void Awake(){
        if(Info!=Chainloader.PluginInfos["test.base"] || !Chainloader.ManagerObject)
            throw new Exception("Registry unavailable");
        Config.Bind("Checks","Probe",true,"Test");
        UnityEngine.Debug.Log("PROBE base");
    }
}
[BepInPlugin("test.consumer","Consumer","1.0.0")]
[BepInDependency("test.base","1.1.0")]
[BepInDependency("marco.kkapi")]
[BepInDependency("test.optional",BepInDependency.DependencyFlags.SoftDependency)]
[BepInProcess("Koikatu.exe"),BepInProcess("KoikatsuSunshine")]
public sealed class Consumer:BaseUnityPlugin {
    public static void After(ref int __result){__result+=1;}
    void Awake(){
        if(!Chainloader.PluginInfos["test.base"].Instance)throw new Exception("No provider");
        var api=Chainloader.PluginInfos["marco.kkapi"].Instance;
        if(!api||api.gameObject.activeInHierarchy)throw new Exception("No isolated KKAPI instance");
        if(!System.IO.Directory.Exists(System.IO.Path.Combine(Paths.GameRootPath,"abdata")))
            throw new Exception("No preview data directory");
        new Harmony("test.consumer").Patch(typeof(Provider).GetMethod("Value"),
            postfix:new HarmonyMethod(typeof(Consumer).GetMethod("After")));
        if(Provider.Value()!=2)throw new Exception("No Harmony callback");
        UnityEngine.Debug.Log("PROBE harmony");
        CharacterApi.RegisterExtraBehaviour<ProbeController>("onion.test.controller");
        CharacterApi.CharacterReloaded+=(s,e)=>UnityEngine.Debug.Log("PROBE reloaded");
        CharacterApi.CoordinateLoaded+=(s,e)=>UnityEngine.Debug.Log("PROBE coordinated");
        UnityEngine.Debug.Log("PROBE consumer");
    }
}
public sealed class ProbeController:CharaCustomFunctionController {
    protected override void OnReload(KKAPI.GameMode mode){
#if KK_TEST
        if(Manager.Scene.Instance.LoadSceneName!="OnionPreview" ||
           Manager.Character.Instance.dictEntryChara[0]!=ChaControl)
            throw new Exception("Preview registry lost active character");
        UnityEngine.Debug.Log("PROBE preview registry");
#endif
        if(ChaControl!=null && CharacterApi.FileControlToChaControl(ChaFileControl)==ChaControl && ChaControl.objTop!=null)
            UnityEngine.Debug.Log("PROBE controller");
    }
    protected override void OnCoordinateBeingLoaded(ChaFileCoordinate c){
        if(c==ChaControl.nowCoordinate)UnityEngine.Debug.Log("PROBE outfit");
    }
    protected override void OnCardBeingSaved(KKAPI.GameMode mode){}
}
[BepInPlugin("test.studio","Studio","1.0.0"),BepInProcess("CharaStudio")]
public sealed class Studio:BaseUnityPlugin {void Awake(){UnityEngine.Debug.Log("UNEXPECTED studio");}}
[BepInPlugin("test.need","Version","1.0.0"),BepInDependency("test.base","2.0.0")]
public sealed class Newer:BaseUnityPlugin {void Awake(){UnityEngine.Debug.Log("UNEXPECTED version");}}
[BepInPlugin("test.conflict","Conflict","1.0.0"),BepInIncompatibility("test.base")]
public sealed class Conflict:BaseUnityPlugin {void Awake(){UnityEngine.Debug.Log("UNEXPECTED conflict");}}
[BepInPlugin("test.a","CycleA","1.0.0"),BepInDependency("test.b")]
public sealed class CycleA:BaseUnityPlugin {void Awake(){UnityEngine.Debug.Log("UNEXPECTED a");}}
[BepInPlugin("test.b","CycleB","1.0.0"),BepInDependency("test.a")]
public sealed class CycleB:BaseUnityPlugin {void Awake(){UnityEngine.Debug.Log("UNEXPECTED b");}}
'''

def compile_probe(player,root,game,folder):
    managed=player.parent/'OnionPreview_Data/Managed'
    game_data=root/('Koikatu_Data' if game=='KK' else 'KoikatsuSunshine_Data')/'Managed'
    compiler=next(Path(os.environ['ProgramFiles']).glob('dotnet/sdk/*/Roslyn/bincore/csc.dll'))
    refs=[root/'BepInEx/core/BepInEx.dll',root/'BepInEx/core/0Harmony.dll',root/f'BepInEx/plugins/{game}API.dll',game_data/'Assembly-CSharp.dll',game_data/'Assembly-CSharp-firstpass.dll']
    refs.extend(managed/(n+'.dll') for n in ['mscorlib','netstandard','UnityEngine','UnityEngine.CoreModule','System','System.Core'] if (managed/(n+'.dll')).exists())
    source=folder/'Probe.cs'
    source.write_text(PROBE,encoding='utf8')
    dll=folder/'Probe.dll'
    subprocess.run(['dotnet',compiler,'-nologo','-target:library','-nostdlib','-define:'+game+'_TEST','-out:'+str(dll),*['-r:'+str(x) for x in refs],source],check=True)
    return dll

def launch(player,root,game,scene,out,paths,kinds=None,*,trusted=(),expect_config=True):
    assert player.name=='OnionPreview.exe' and player.is_file()
    assert (scene/'card1.ready').is_file()
    (out/'local-plugins').mkdir()
    items=[]
    for p in paths:
        data=p.read_bytes()
        sha=hashlib.sha256(data).hexdigest()
        key='dll-'+sha
        (out/'local-plugins'/(key+'.dll')).write_bytes(data)
        items.append(dict(key=key,hash=sha,kind=(kinds or {}).get(p.name,'plugin'),needs=[]))
    (out/'local-plugins.json').write_text(json.dumps(dict(items=items)),'utf8')
    name='Local\\OnionPreview-'+uuid.uuid4().hex
    log=out/'unity.log'
    args=[player,'-batchmode','-force-d3d11','-lighting','v3','-surface',name,'-nativeRoot',root,'-edition',game,'-logFile',log,'-results',out,'-plugins','effects','-previewPlugins','api,material,bones,color,local','-stream','yes','-sceneRoot',scene,'-cards','card1']
    if trusted:args.extend(['-previewTrust',','.join(trusted)])
    with tempfile.TemporaryDirectory(prefix="OnionUnity-") as work, mmap.mmap(-1,32*1024*1024,tagname=name) as mm:
        proc=subprocess.Popen(args,cwd=work,env={**os.environ,'ONION_PREVIEW_QA':'1'},creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            end=time.monotonic()+55
            while not (out/'surface.ready').exists():
                if proc.poll()!=None or time.monotonic()>end:raise RuntimeError(str(log))
                time.sleep(.08)
        finally:
            mm[:4]=b'\xff'*4
            try:proc.wait(7)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        if expect_config:assert (Path(work)/'PluginLab'/game/'BepInEx'/'config').is_dir(),log
    assert proc.returncode==0,log
    return log.read_text('utf8',errors='replace'),json.loads((out/'local-status.json').read_text('utf8'))['items']

def check_game_trust(a,probe):
    """Only approve generated variations of pinned game files in a temporary root."""
    pins=Path(__file__).resolve().parents[1]/'UnityPreview/Assets/Resources/PluginPins.json'
    with tempfile.TemporaryDirectory(prefix='OnionTrust-') as tmp:
        root=Path(tmp)
        scripts={}
        for pin in json.loads(pins.read_text('utf8'))['files']:
            if pin['game']!=a.game:continue
            src=a.root/pin['file']
            if not src.is_file():continue
            data=src.read_bytes()
            if hashlib.sha256(data).hexdigest() not in (pin['sha'],pin.get('legacy')):continue
            dest=root/pin['file']
            dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.stem in ('Assembly-CSharp','Assembly-CSharp-firstpass'):
                scripts[dest.stem]=dest
                data+=b'Onion test variant'
            dest.write_bytes(data)

        def run(name,tokens=()):
            out=a.out/name
            out.mkdir()
            log,_=launch(a.player,root,a.game,a.scene,out,[probe],trusted=tokens)
            files=json.loads((out/'plugin-trust.json').read_text('utf8'))['files']
            status=json.loads((out/'plugins.json').read_text('utf8'))
            if name!='approved':
                assert 'BRIDGE assembly Assembly-CSharp ' not in log and 'PROBE base' not in log
            return log,status,{Path(f['path']).stem:f['token'] for f in files if f['group']=='core'}

        log,status,tokens=run('pending')
        assert len(scripts)==2 and tokens.keys()==scripts.keys() and '等待确认信任' in status['api']
        assert 'BRIDGE assembly Assembly-CSharp-firstpass ' not in log
        main=scripts['Assembly-CSharp']
        first='Assembly-CSharp-firstpass'
        _,status,_=run('partial',[tokens[first]])
        assert 'Assembly-CSharp 等待确认信任' in status['api']
        log,status,_=run('approved',tokens.values())
        assert 'PROBE reloaded' in log and 'PROBE harmony' in log,status
        if a.game=='KK':assert 'CHAIN Unity 5 image calls mapped=' in log
        run('revoked')
        main.write_bytes(main.read_bytes()+b'changed')
        _,status,new=run('replaced',tokens.values())
        assert new['Assembly-CSharp']!=tokens['Assembly-CSharp'] and '等待确认信任' in status['api']
        main.write_bytes(scripts[first].read_bytes())
        _,status,new=run('wrong-identity',tokens.values())
        assert 'Assembly-CSharp' not in new and '程序集名称不符' in status['api']
        print(a.game,'game library trust checks OK')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('game',choices=['KK','KKS'])
    p.add_argument('--legacy-kk',action='store_true',help='Check the KK 5.4.22 / KKAPI 1.39 preview adapters')
    p.add_argument('--check-game-trust',action='store_true',help='Exercise script approvals on temporary copies of pinned files')
    p.add_argument('--trust',action='append',default=[],metavar='TOKEN',help='Explicitly reviewed adapter token from plugin-trust.json')
    for field in ['player','root','scene','out']:p.add_argument(field,type=lambda x:Path(x).resolve())
    a=p.parse_args()
    a.out.mkdir(parents=True)
    dll=compile_probe(a.player,a.root,a.game,a.out)
    log,rows=launch(a.player,a.root,a.game,a.scene,a.out,[dll],trusted=a.trust)
    print(rows,flush=True)
    checks=['PROBE '+k for k in ['base','harmony','consumer','controller','reloaded','outfit','coordinated']]
    assert all(log.count(k)==1 for k in checks) and 'UNEXPECTED' not in log,log[-2300:]
    assert sorted(checks,key=log.index)==checks
    if a.game=='KK':assert 'PROBE preview registry' in log
    assert rows[0]['status'].startswith('partial:2/7')
    if a.legacy_kk:
        status=json.loads((a.out/'plugins.json').read_text('utf8'))
        assert a.game=='KK' and 'CHAIN initialized 5.4.22.0' in log
        assert status['api']=='1.39.0.0' and status['material']=='3.5.0.0',status
        assert status['bones'] in ('1.0.5.0','unused') and status['color']=='18.2',status
        assert 'BRIDGE ColorCorrector verified' in log and 'EVENT ReloadChara returned' in log
    for value in ['CharaStudio','2.0.0','插件冲突','依赖循环']:assert value in str(rows)
    print(a.game,'registry, version, conflict, process, cycle, controller and events OK')
    if a.check_game_trust:check_game_trust(a,dll)
