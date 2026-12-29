using System;
using System.Linq;
using System.Reflection;
using System.IO;
using System.Text;
using UnityEngine;
using Object=UnityEngine.Object;

// The inactive native component provides the identity carried by KKAPI.
// Never activate its normal scene startup or add it to Manager.Character.
internal sealed class CharacterEvents : IDisposable {
    const BindingFlags All=BindingFlags.Instance|BindingFlags.Static|BindingFlags.Public|BindingFlags.NonPublic;
    readonly Type control,info;
    readonly MethodInfo publish;
    readonly MethodInfo reload,loadCoordinate;
    readonly EventInfo coordinateEvent;
    readonly Delegate coordinateListener;
    readonly PropertyInfo coordinateCharacter,coordinateValue,fileProperty,nowCoordinate;
    int clothes;
    readonly EventInfo reloaded;
    readonly PropertyInfo character;
    readonly Delegate listener;
    readonly object logger;
    readonly Action afterReload;
    readonly Assembly extended;
    readonly Type characterApi;
    Component activeIdentity;
    FieldInfo singleton;
    Component characterManager;
    FieldInfo sceneSingleton;
    Component previewScene;
    System.Collections.IDictionary characters;
    Actor pending;
    int delivered;
    bool disposed;
    public CharacterEvents(Assembly scripts,Assembly api,Assembly bep,Assembly ext,Action callback) {
        extended=ext;
        control=scripts.GetType("ChaControl",true);
        info=scripts.GetType("ChaInfo",true);
        var stream=characterApi=api.GetType("KKAPI.Chara.CharacterApi",true);
        reloaded=stream.GetEvent("CharacterReloaded",All);
        var args=api.GetType("KKAPI.Chara.CharaReloadEventArgs",true);
        character=args.GetProperty("ReloadedCharacter",All);
        // KKAPI 1.39 dispatches with just ChaControl. Newer builds add an event logger.
        var log=api.GetType("KKAPI.Utilities.ApiEventExecutionLogger");
        if(log!=null){
            var factory=log.GetMethod("GetEventLogger",All,null,Type.EmptyTypes,null);
            if(factory!=null){
                publish=stream.GetMethod("OnCharacterReloaded",All,null,new[]{control,log},null);
                if(publish!=null)logger=factory.Invoke(null,null);
            }
        }
        if(publish==null)publish=stream.GetMethod("OnCharacterReloaded",All,null,new[]{control},null);
        if(character==null||publish==null||reloaded==null)throw new MissingMemberException("KKAPI reload signature");
        listener=Delegate.CreateDelegate(reloaded.EventHandlerType,this,GetType().GetMethod("Receive",All));
        afterReload=callback;
        var apiLog=api.GetType("KKAPI.KoikatuAPI",true).GetProperty("Logger",BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Static|BindingFlags.DeclaredOnly);
        if(apiLog!=null&&apiLog.GetValue(null)==null)
            apiLog.SetValue(null,bep.GetType("BepInEx.Logging.Logger",true).GetMethod("CreateLogSource",All).Invoke(null,new object[]{"Onion Preview"}));
        var setting=api.GetType("KKAPI.KoikatuAPI").GetProperty("EnableDebugLoggingSetting",All);
        if(setting!=null&&setting.GetValue(null)==null){
            var path=(string)bep.GetType("BepInEx.Paths").GetProperty("ConfigPath",All).GetValue(null);
            var configType=bep.GetType("BepInEx.Configuration.ConfigFile",true);
            var cfg=Activator.CreateInstance(configType,Path.Combine(path,"OnionPreview.cfg"),false);
            var bind=configType.GetMethods().Single(m=>m.Name=="Bind"&&m.GetParameters().Length==4&&m.GetParameters()[3].ParameterType==typeof(string));
            setting.SetValue(null,bind.MakeGenericMethod(typeof(bool)).Invoke(cfg,new object[]{"KKAPI","DebugLogging",false,"Local preview event log"}));
        }
        reload=stream.GetMethod("ReloadChara",All,null,new[]{control},null);
        loadCoordinate=stream.GetMethod("OnCoordinateBeingLoaded",All,null,new[]{control,scripts.GetType("ChaFileCoordinate",true)},null);
        fileProperty=info.GetProperty("chaFile",All);
        nowCoordinate=control.GetProperty("nowCoordinate",All);
        coordinateEvent=stream.GetEvent("CoordinateLoaded",All);
        var coordArgs=api.GetType("KKAPI.Chara.CoordinateEventArgs");
        coordinateCharacter=coordArgs?.GetProperty("Character",All);
        coordinateValue=coordArgs?.GetProperty("LoadedCoordinate",All);
        reloaded.AddEventHandler(null,listener);
        // Coordinate notifications are optional. They must not take the
        // character event stream down on builds without this extension.
        if(coordinateEvent!=null&&coordinateCharacter!=null&&coordinateValue!=null&&loadCoordinate!=null){
            try{
                var handler=Delegate.CreateDelegate(coordinateEvent.EventHandlerType,this,GetType().GetMethod("ReceiveCoordinate",All));
                coordinateEvent.AddEventHandler(null,handler);
                coordinateListener=handler;
            }catch(Exception e){PluginLab.Problem("coordinate events",e);}
        }
        Debug.Log("EVENT subscribed "+api.GetName().Name);
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-shaderProbe")>=0){
            var methods=control.GetMethods(All);
            foreach(string name in new[]{"Initialize","InitializeControl","Load","LoadAsync","Reload","ChangeCoordinate","ChangeClothesTop","CreateBodyTexture","CreateFaceTexture","UpdateVisible","ReleaseObject"}){
                foreach(var method in methods.Where(m=>m.Name==name))
                    Debug.Log("PROBE ChaControl "+method.DeclaringType.Name+"."+method);
            }
            foreach(string name in new[]{"Manager.Character","Manager.Scene","Manager.Game","AssetBundleManager"}){
                var t=scripts.GetType(name);
                Debug.Log("PROBE scene "+name+" type="+(t!=null)+" loaded="+(t!=null&&typeof(Object).IsAssignableFrom(t)&&Object.FindObjectOfType(t)!=null));
            }
        }
    }
    void ReceiveCoordinate(object sender,EventArgs args){
        if(pending==null||!ReferenceEquals(coordinateCharacter.GetValue(args),pending.identity))return;
        if(!ReferenceEquals(coordinateValue.GetValue(args),nowCoordinate.GetValue(pending.identity)))return;
        clothes++;
        pending.coordinateConfirmed=true;
        Debug.Log($"EVENT coordinate={clothes} id={pending.identity.GetInstanceID()} outfit={pending.data.outfit}");
    }
    void Receive(object sender,EventArgs args){
        var actor=pending;
        if(actor==null||!ReferenceEquals(character.GetValue(args),actor.identity)||!actor.root.activeSelf)return;
        if(!ReferenceEquals(info.GetProperty("objTop",All).GetValue(actor.identity),actor.root))return;
        delivered++;
        actor.portrait?.Apply();
        afterReload();
    }
    void Bind(Actor actor){
        var host=new GameObject("Preview identity");
        host.SetActive(false);
        host.transform.SetParent(actor.root.transform,false);
        var component=host.AddComponent(control);
        if(!component)throw new InvalidOperationException("ChaControl unavailable");
        void Set(string prop,object value)=>info.GetProperty(prop,All).SetValue(component,value);
        Set("objTop",actor.root);
        if(!string.IsNullOrEmpty(actor.selectedPath)){
            try{
                using(var stream=new FileStream(actor.selectedPath,FileMode.Open,FileAccess.Read,FileShare.Read))
                {
                    if(stream.Length>384L<<20||!CardDigest.Matches(stream,actor.data.sourceHash))
                        throw new InvalidDataException("card changed");
                    stream.Position=0;
                    var fileType=control.Assembly.GetType("ChaFileControl",true);
                    var file=Activator.CreateInstance(fileType);
                    var wardrobe=fileType.BaseType.GetProperty("coordinate",All);
                    var original=wardrobe?.GetValue(file) as Array;
                    int selected=actor.data.outfit;
                    // SetCoordinateBytes only fills existing array entries.
                    // The base reader creates four slots for KKS, seven for
                    // KK. Grow the private instance before it decodes extra
                    // outfits, never substitute slot zero after the fact.
                    if(original!=null&&selected>=original.Length&&selected>=0&&
                       selected<actor.data.outfitCount&&selected<512){
                        var entry=control.Assembly.GetType("ChaFileCoordinate",true);
                        if(original.GetType().GetElementType()!=entry)throw new InvalidDataException("Unexpected coordinate type");
                        var expanded=Array.CreateInstance(entry,selected+1);
                        Array.Copy(original,expanded,original.Length);
                        for(int i=original.Length;i<expanded.Length;i++)expanded.SetValue(Activator.CreateInstance(entry),i);
                        wardrobe.SetValue(file,expanded);
                        Debug.Log($"EVENT expanded slots={original.Length}->{expanded.Length}");
                    }
                    var load=fileType.BaseType.GetMethod("LoadFile",All,null,new[]{typeof(BinaryReader),typeof(bool),typeof(bool)},null);
                    bool Read(Stream input){
                        using(var reader=new BinaryReader(input,Encoding.UTF8,true))
                            return (bool)load.Invoke(file,new object[]{reader,true,false});
                    }
                    if(!string.IsNullOrEmpty(actor.data.sourceGame)){
                        if(!PreviewPlayer.ReadEditionView(actor.cardSurface,actor.data.sourceHash,Read))
                            throw new InvalidDataException("game reader declined the converted card");
                        Debug.Log("EVENT in-memory card "+actor.data.sourceGame+" -> "+actor.data.game);
                    }else if(!Read(stream)){
                        var error=fileType.GetMethod("GetLastErrorCode",All);
                        if(!string.Equals(actor.data.game,"kk",StringComparison.OrdinalIgnoreCase)||
                           error==null||(int)error.Invoke(file,null)!=-1||
                           !LegacyHeader.TryView(stream,out var view)||!Read(view))
                            throw new InvalidDataException("game reader declined this card");
                        Debug.Log("EVENT KK legacy header accepted");
                    }
                    Set("chaFile",file);
                    var coordinates=wardrobe?.GetValue(file) as Array;
                    if(coordinates!=null&&selected>=0&&selected<coordinates.Length){
                        var status=fileType.BaseType.GetField("status",All)?.GetValue(file);
                        var index=status?.GetType().GetProperty("coordinateType",All);
                        if(index?.CanWrite==true&&index.PropertyType==typeof(int))index.SetValue(status,selected);
                        nowCoordinate.SetValue(component,coordinates.GetValue(selected));
                    }
                    actor.fileBound=ReferenceEquals(file,fileProperty.GetValue(component));
                    Debug.Log("EVENT file bound="+actor.fileBound);
                    try{
                        actor.extensions=new SavedPluginRecords(extended,file);
                        actor.extensions.Attach(actor.extensionFile,actor.data.sourceHash);
                    }catch(Exception e){
                        actor.extensions?.Dispose();actor.extensions=null;
                        Debug.LogWarning("EXTENDED fallback "+e.GetBaseException().Message);
                    }
                }
            }catch(Exception e){var cause=e.GetBaseException();Debug.LogWarning("EVENT file fallback "+cause.Message+" "+cause.StackTrace);}
        }
        Renderer Find(string role,string name){
            for(int i=0;i<actor.data.meshes.Length;i++){
                var part=actor.data.meshes[i];
                if(part.role==role&&part.name==name)return actor.parts[i];
            }
            return null;
        }
        var hair=actor.Groups("hair",4);
        var clothes=actor.Groups("clothes",9);
        var accessories=actor.Groups("accessory",20);
        Set("objRoot",actor.root);
        Set("objBodyBone",actor.RigObject("p_cf_body_bone"));
        Set("objHeadBone",actor.RigObject("cf_s_head"));
        Set("objHead",actor.Group("head",0));
        Set("objBody",actor.Group("body",0));
        Set("objHair",hair);
        Set("objClothes",clothes);
        Set("objParts",actor.Groups("clothesPart",3));
        Set("objAccessory",accessories);
        Set("rendBody",Find("body","o_body_a"));
        Set("rendFace",Find("head","cf_O_face"));
        Set("rendEye",new[]{Find("head","cf_Ohitomi_L02"),Find("head","cf_Ohitomi_R02")});
        Set("rendEyeW",new[]{Find("head","cf_Ohitomi_L"),Find("head","cf_Ohitomi_R")});
        Set("rendEyebrow",Find("head","cf_O_mayuge"));
        Set("rendEyelineUp",Find("head","cf_O_eyeline"));
        Set("rendEyelineDown",Find("head","cf_O_eyeline_low"));
        Set("rendNose",Find("head","cf_O_noseline"));
        Debug.Log($"CHARACTER slots hair={hair.Count(x=>x)} clothes={clothes.Count(x=>x)} accessories={accessories.Count(x=>x)} capacity={accessories.Length}");
        actor.identity=component;
    }
    // Scene queries during ReloadChara must see the preview, never a
    // fabricated Maker or Studio session. Do not load a game scene.
    public void PrepareScene(GameObject host){
        var type=control.Assembly.GetType("Manager.Scene");
        var field=type?.BaseType?.GetField("instance",All);
        var stack=type?.GetField("sceneStack",All);
        var data=type?.GetNestedType("Data",All);
        var name=data?.GetField("levelName",All);
        if(field==null||!field.IsStatic||field.FieldType!=type||field.GetValue(null)!=null||
           stack==null||name?.FieldType!=typeof(string))return;
        var ctor=stack.FieldType.GetConstructor(All,null,new[]{data},null);
        if(ctor==null)return;
        var current=Activator.CreateInstance(data,true);
        name.SetValue(current,"OnionPreview");
        var component=host.AddComponent(type);
        stack.SetValue(component,ctor.Invoke(new[]{current}));
        field.SetValue(null,component);
        sceneSingleton=field;previewScene=component;
    }
    // Older plugins use Singleton<Manager.Character>.Instance even while
    // decoding a card. Keep the object inactive: Awake starts game services.
    public void PrepareManager(GameObject host){
        var type=control.Assembly.GetType("Manager.Character");
        var field=type?.BaseType?.GetField("instance",All);
        var table=type?.GetProperty("dictEntryChara",All);
        if(field==null||!field.IsStatic||field.FieldType!=type||field.GetValue(null)!=null||
           table==null||!table.CanWrite||!table.PropertyType.IsGenericType||
           !table.PropertyType.GetGenericArguments().SequenceEqual(new[]{typeof(int),control})||
           !typeof(System.Collections.IDictionary).IsAssignableFrom(table.PropertyType))return;
        var component=host.AddComponent(type);
        var entries=(System.Collections.IDictionary)Activator.CreateInstance(table.PropertyType);
        table.SetValue(component,entries);
        field.SetValue(null,component);
        singleton=field;characterManager=component;characters=entries;
        Debug.Log("EVENT preview character registry ready");
    }
    public void Detach()=>SwitchIdentity(null);
    void SwitchIdentity(Component next){
        if(ReferenceEquals(activeIdentity,next))return;
        if(characters!=null){
            characters.Clear();
            if(next)characters.Add(0,next);
        }
        var all=characterApi.GetField("ChaControls",All)?.GetValue(null);
        if(all==null){activeIdentity=next;return;}
        if(!ReferenceEquals(activeIdentity,null))all.GetType().GetMethod("Remove").Invoke(all,new object[]{activeIdentity});
        activeIdentity=next;
        if(next)all.GetType().GetMethod("Add").Invoke(all,new object[]{next});
    }
    void PrepareControllers(Actor actor){
        try{
            SwitchIdentity(actor.fileBound?actor.identity:null);
            if(!actor.fileBound)return;
            var handlers=characterApi.GetProperty("RegisteredHandlers",All)?.GetValue(null) as System.Collections.IEnumerable;
            if(handlers==null)return;
            foreach(var handler in handlers.Cast<object>().ToArray()){
                try{
                    var type=(Type)handler.GetType().GetProperty("ControllerType",All).GetValue(handler);
                    var registration=type.GetProperty("ControllerRegistration",All);
                    var host=actor.identity.gameObject;
                    var prior=host.GetComponents(type);
                    if(prior.Any(c=>ReferenceEquals(registration.GetValue(c),handler)))continue;
                    handler.GetType().GetMethod("CreateInstance",All).Invoke(handler,new object[]{actor.identity});
                    var component=host.GetComponents(type).Single(c=>ReferenceEquals(registration.GetValue(c),handler));
                    type.GetMethod("Awake",All,null,Type.EmptyTypes,null)?.Invoke(component,null);
                    Debug.Log("EVENT controller "+type.FullName);
                }catch(Exception ex){PluginLab.Problem("controller",ex);}
            }
        }catch(Exception ex){PluginLab.Problem("KKAPI lookup",ex);}
    }
    public void Activate(Actor actor){
        if(!actor.identity)Bind(actor);
        PrepareControllers(actor);
        int before=delivered;
        actor.reloadConfirmed=actor.coordinateConfirmed=false;
        pending=actor;
        try{
            if(fileProperty.GetValue(actor.identity)!=null&&reload!=null){
                try{
                    reload.Invoke(null,new object[]{actor.identity});
                    if(delivered==before+1){
                        actor.reloadConfirmed=true;
                        Debug.Log("EVENT ReloadChara returned");
                        var coord=nowCoordinate.GetValue(actor.identity);
                        if(coord!=null)loadCoordinate?.Invoke(null,new[]{actor.identity,coord});
                    }
                }catch(Exception ex){Debug.LogWarning("EVENT reduced route "+ex.GetBaseException());}
            }
            if(delivered==before)publish.Invoke(null,publish.GetParameters().Length==1
                ?new object[]{actor.identity}:new object[]{actor.identity,logger});
        }
        finally{pending=null;}
        if(delivered!=before+1)throw new InvalidOperationException("Unexpected reload dispatch count");
        Debug.Log($"EVENT received={delivered} id={actor.identity.GetInstanceID()} title={actor.data.title}");
    }
    public void Dispose(){
        if(disposed)return;
        disposed=true;
        try{SwitchIdentity(null);}catch(Exception ex){PluginLab.Problem("KKAPI release",ex);}
        if(singleton!=null&&ReferenceEquals(singleton.GetValue(null),characterManager))singleton.SetValue(null,null);
        if(sceneSingleton!=null&&ReferenceEquals(sceneSingleton.GetValue(null),previewScene))sceneSingleton.SetValue(null,null);
        reloaded.RemoveEventHandler(null,listener);
        if(coordinateListener!=null)coordinateEvent.RemoveEventHandler(null,coordinateListener);
        Debug.Log("EVENT coordinate unsubscribed count="+clothes);
        Debug.Log("EVENT unsubscribed count="+delivered);
    }
}

// KK's reader stops immediately after an unknown length-prefixed marker.
// Only recognize the two known KK variants at that exact position. Map
// logical offsets to the already verified file without rewriting its PNG,
// payload, extended data or digest, or allocating a second copy of the card.
internal sealed class LegacyHeader : Stream {
    static readonly byte[] canonical=Marker("【KoiKatuChara】");
    static byte[] Marker(string tag){
        var text=Encoding.UTF8.GetBytes(tag);
        var field=new byte[text.Length+1];
        field[0]=(byte)text.Length;
        Buffer.BlockCopy(text,0,field,1,text.Length);
        return field;
    }
    readonly Stream source;
    readonly long start;
    readonly int skipped;
    long pos;
    LegacyHeader(Stream file,long offset,int delta){source=file;start=offset;skipped=delta;}
    public static bool TryView(Stream file,out Stream view){
        view=null;
        long end=file.Position;
        foreach(var alias in new[]{"【KoiKatuCharaSP】","【KoiKatuCharaS】"}){
            var tag=Marker(alias);
            if(end<tag.Length+4)continue;
            file.Position=end-tag.Length;
            bool match=true;
            foreach(byte b in tag)if(file.ReadByte()!=b){match=false;break;}
            if(match){
                view=new LegacyHeader(file,end-tag.Length,tag.Length-canonical.Length);
                return true;
            }
        }
        file.Position=end;
        return false;
    }
    public override long Length=>source.Length-skipped;
    public override long Position {get=>pos;set=>Seek(value,SeekOrigin.Begin);}
    public override bool CanRead=>true;
    public override bool CanSeek=>true;
    public override bool CanWrite=>false;
    public override int Read(byte[] buffer,int offset,int count){
        int total=0;
        while(count>0&&pos<Length){
            int n;
            if(pos>=start&&pos<start+canonical.Length){
                n=(int)Math.Min(count,start+canonical.Length-pos);
                Buffer.BlockCopy(canonical,(int)(pos-start),buffer,offset,n);
            }else{
                long physical=pos<start?pos:pos+skipped;
                if(source.Position!=physical)source.Position=physical;
                n=source.Read(buffer,offset,pos<start?(int)Math.Min(count,start-pos):count);
                if(n==0)break;
            }
            total+=n;offset+=n;count-=n;pos+=n;
        }
        return total;
    }
    public override long Seek(long offset,SeekOrigin origin){
        long target=checked((origin==SeekOrigin.End?Length:origin==SeekOrigin.Current?pos:0)+offset);
        if(target<0)throw new IOException("Negative position");
        return pos=target;
    }
    public override void Flush(){}
    public override void SetLength(long length)=>throw new NotSupportedException();
    public override void Write(byte[] data,int offset,int count)=>throw new NotSupportedException();
}
