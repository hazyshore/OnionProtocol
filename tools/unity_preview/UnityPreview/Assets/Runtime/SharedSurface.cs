using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using UnityEngine;
using UnityEngine.Rendering;
using Unity.Collections.LowLevel.Unsafe;
using Unity.Collections;

// V3 owns the UI, animation clock and orbit. Render only on demand, with
// a synchronous control surface and two optional playback slots. No HWND, desktop DPI or swap-chain size involved.
public sealed partial class PreviewPlayer {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern IntPtr OpenFileMappingW(uint access,bool inherit,string name);
    [DllImport("kernel32.dll")] static extern IntPtr MapViewOfFile(IntPtr handle,uint access,uint high,uint low,UIntPtr size);
    [DllImport("kernel32.dll")] static extern bool UnmapViewOfFile(IntPtr view);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern IntPtr OpenEventW(uint access,bool inherit,string name);
    [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint ms);
    [DllImport("kernel32.dll")] static extern bool SetEvent(IntPtr handle);
    IntPtr wake,done;
    static readonly bool measureFrames=Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1" &&
        Environment.GetEnvironmentVariable("ONION_FRAME_TRACE")=="1";
    int frameNumber;
    bool supersample;
    string shared="";
    IntPtr surface;
    // Byte 12 advertises support only when the host has reserved both extra
    // slots. No offsets in the original control surface change.
    const int SlotBytes=16+3145728*4;
    bool playSlots,asyncFrames;
    int nextSlot;
    IntPtr pendingSlot;
    RenderTexture pendingFrame;
    AsyncGPUReadbackRequest transfer;
    // A slot remains owned by the player through GPU completion. The view
    // below borrows the mapping and never allocates or frees its storage.
    unsafe bool StartTransfer(IntPtr slot,RenderTexture frame){
        int bytes=checked(frame.width*frame.height*4);
        if(bytes>SlotBytes-16||slot==surface||pendingFrame)
            throw new InvalidDataException("Invalid playback destination");
        var mapped=NativeArrayUnsafeUtility.ConvertExistingDataToNativeArray<byte>(
            (byte*)slot.ToPointer()+16,bytes,Allocator.None);
        try{
            transfer=AsyncGPUReadback.RequestIntoNativeArray(ref mapped,frame,0,TextureFormat.RGBA32);
        }catch(Exception e) when(e is ArgumentException||e is InvalidOperationException||e is NotSupportedException){
            asyncFrames=false;
            Debug.LogWarning("Using synchronous preview readback: "+e.Message);
            return false;
        }
        pendingSlot=slot;
        pendingFrame=frame;
        return true;
    }
    IntPtr NextSlot()=>IntPtr.Add(surface,(1+nextSlot)*SlotBytes);
    bool HasPose()=>playSlots&&Marshal.ReadInt32(NextSlot())==1;
    void CompleteTransfer(){
        if(!pendingFrame)return;
        try{
            if(!transfer.done)transfer.WaitForCompletion();
            if(transfer.hasError){
                // Retain the original final texture until we have a valid copy.
                asyncFrames=false;
                var previous=RenderTexture.active;
                try{
                    RenderTexture.active=pendingFrame;
                    capture.ReadPixels(new Rect(0,0,capture.width,capture.height),0,0,false);
                }finally{RenderTexture.active=previous;}
                Publish(pendingSlot,capture.GetRawTextureData<byte>(),capture.width,capture.height);
            }else SignalFrame(pendingSlot);
        }finally{
            RenderTexture.ReleaseTemporary(pendingFrame);
            pendingFrame=null;
        }
    }
    bool aligned,details,pluginsChecked;
    Material displaySurface;
    RenderTexture opaqueCoverage;
    CommandBuffer saveCoverage;
    Camera depthCamera;
    Shader depthShader;
    RenderTexture eyeDepth;
    int draftVersion,previousHidden=-1;
    int Header=>details?48:aligned?40:24;
    float[] pose;
    readonly float[] shot=new float[5];
    readonly float[] eyeUV=new float[5];
    readonly float[] toonStyle=new float[3];
    readonly float[] browRate=new float[1];
    readonly float[] faceMix=new float[4];
    bool[] partDefaults;
    bool tracedFrame;
    static readonly bool traceDynamics=Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1" &&
        Environment.GetEnvironmentVariable("ONION_DYNAMIC_TRACE")=="1";
    int physicsFrame;
    void MeasurePose(int generation,float seconds){
        if(!traceDynamics||physicsFrame>=720)return;
        int bad=0,count=0;
        float angle=0,offset=0;
        foreach(var link in current.data.driven){
            var target=current.Joint(link.index);
            var source=current.Joint(link.driver);
            float a=Quaternion.Angle(target.rotation,source.rotation);
            float d=Vector3.Distance(target.position,source.position);
            count++;
            if(!float.IsFinite(a+d+target.lossyScale.sqrMagnitude)){bad++;continue;}
            angle=Mathf.Max(angle,a);
            offset=Mathf.Max(offset,d);
        }
        string hair=current.hair?.Measure()??"off",cloth=current.garments?.Measure()??"off";
        Debug.Log(FormattableString.Invariant($"TRACE_POSE frame={physicsFrame++} epoch={generation} sec={seconds:R} yaw={pose[9]:R} mix={pose[pose.Length-4]:R} proxies={count},{bad},{angle:R},{offset:R} hair={hair} cloth={cloth}"));
    }
    int clipVersion;
    CharacterMotion clip;
    float keyPower;
    double lastRequest;
    void OpenSurface(){
        var h=OpenFileMappingW(6,false,shared);
        if(h==IntPtr.Zero)throw new IOException("Cannot open V3 surface");
        bool extended=details&&Arg("-streamSlots","")=="2";
        try{surface=MapViewOfFile(h,6,0,0,extended?new UIntPtr(3u*SlotBytes):UIntPtr.Zero);}
        finally{CloseHandle(h);}
        if(surface==IntPtr.Zero)throw new IOException("Cannot map V3 surface");
        if(aligned)displaySurface=new Material(Resources.Load<Shader>("DisplaySurface"));
        if(details&&Arg("-unityComposite","")=="1")OpenComposite();
        cam.backgroundColor=Color.clear;
        wake=OpenEventW(0x100000,false,shared+"-wake");
        done=OpenEventW(2,false,shared+"-done");
        playSlots=extended&&wake!=IntPtr.Zero&&done!=IntPtr.Zero;
        asyncFrames=playSlots&&SystemInfo.supportsAsyncGPUReadback;
        if(playSlots){
            Marshal.WriteInt32(surface,12,2);
            Debug.Log($"PLAYBACK slots=2 async={asyncFrames}");
        }
        supersample=details&&SystemInfo.graphicsMemorySize>=4096;
        Application.targetFrameRate=120;
    }
    void CloseSurface(){
        CompleteTransfer();
        if(wake!=IntPtr.Zero){CloseHandle(wake);wake=IntPtr.Zero;}
        if(done!=IntPtr.Zero){CloseHandle(done);done=IntPtr.Zero;}
        ReleaseCoverage();
        ReleasePicking();
        CloseComposite();
        if(depthCamera){depthCamera.targetTexture=null;Destroy(depthCamera.gameObject);}
        if(eyeDepth){eyeDepth.Release();Destroy(eyeDepth);}
        if(displaySurface)Destroy(displaySurface);
        if(surface!=IntPtr.Zero){UnmapViewOfFile(surface);surface=IntPtr.Zero;}
    }
    void PumpSurface(){
        if(surface==IntPtr.Zero)return;
        int state=Marshal.ReadInt32(surface);
        if(state<0){Application.Quit();return;}
        // ColorCorrector initializes after the first frame. Report verified
        // state only once the interactive startup coroutine has run.
        if(current==null||!pluginsChecked)return;
        if(pose==null){
            int controls=current.data.rig?.Length>0?6:0;
            pose=new float[Header+current.parts.Count+10*current.data.boneCount+controls];
            partDefaults=current.parts.ConvertAll(p=>p.enabled).ToArray();
            keyPower=keyLight.intensity;
            if(Arg("-previewPlugins","")!=""){
                File.WriteAllText(Path.Combine(output,"physics.json"),plugins?.ReadPhysics(current)??"{}");
                plugins?.ReportLocal(output);
                plugins?.ReportTrust(output);
                File.WriteAllText(Path.Combine(output,"plugins.json"),plugins?.Report(current)??"{}");
            }
            if(details){
                if(current.wardrobe?.Recovered==true){
                    try{current.wardrobe.PublishStock(output);}
                    catch(Exception ex){Debug.LogWarning("TOP WebGL fallback "+ex.Message);}
                }
                var picker=Resources.Load<Shader>("RendererPick");
                if(picker&&picker.isSupported)pickMaterial=new Material(picker);
                File.WriteAllText(Path.Combine(output,"render-status.json"),current.RenderStatus(pickMaterial!=null));
            }
            File.WriteAllText(Path.Combine(output,"surface.ready"),controls>0?"6":composite?"4":details?"3":aligned?"2":"1");
            if(wake!=IntPtr.Zero)Application.targetFrameRate=-1;
        }
        // Sleep on the host's auto-reset event instead of waiting for the
        // next Unity tick. The mapping is authoritative even on a timeout.
        if(state!=0||!HasPose())CompleteTransfer();
        if(wake!=IntPtr.Zero&&state==0&&!HasPose()){
            WaitForSingleObject(wake,Now-lastRequest>500?50u:10u);
            state=Marshal.ReadInt32(surface);
        }
        if(state==3){RespondToPick();return;}
        IntPtr input=surface;
        if(state==0&&HasPose()){
            input=NextSlot();
            nextSlot^=1;
            state=1;
        }
        if(state!=1){
            if(wake==IntPtr.Zero&&Now-lastRequest>500&&Application.targetFrameRate!=10)Application.targetFrameRate=10;
            return;
        }
        lastRequest=Now;
        if(wake==IntPtr.Zero&&Application.targetFrameRate!=120)Application.targetFrameRate=120;
        Thread.MemoryBarrier();
        Marshal.Copy(IntPtr.Add(input,16),pose,0,pose.Length);
        int w=(int)pose[0],h=(int)pose[1];
        if(w<1||h<1||w>4096||h>4096||w*h>3145728)throw new InvalidDataException("Invalid surface dimensions");
        bool linear=aligned&&QualitySettings.activeColorSpace==ColorSpace.Linear&&SystemInfo.SupportsRenderTextureFormat(RenderTextureFormat.ARGBHalf);
        var format=linear?RenderTextureFormat.ARGBHalf:RenderTextureFormat.ARGB32;
        Shader.SetGlobalFloat("_OpLinear",linear?1:0);
        // Sample texture cutouts and painted detail at four positions per
        // output pixel. Resolve premultiplied colour before grading/readback.
        int ss=supersample&&Math.Max(w,h)*2<=SystemInfo.maxTextureSize?2:1;
        if(!target||target.width!=w*ss||target.height!=h*ss||target.format!=format||!capture||capture.width!=w||capture.height!=h){
            CompleteTransfer();
            if(target){cam.targetTexture=null;target.Release();Destroy(target);Destroy(capture);}
            for(;;){
                target=new RenderTexture(w*ss,h*ss,24,format,RenderTextureReadWrite.Linear){
                    antiAliasing=ss==2?1:4,filterMode=FilterMode.Bilinear,wrapMode=TextureWrapMode.Clamp};
                if(target.Create())break;
                Destroy(target);
                if(ss==1)throw new InvalidOperationException("Cannot allocate preview surface");
                ss=1;supersample=false;
            }
            cam.targetTexture=target;
            if(displaySurface)displaySurface.SetFloat("_Supersample",ss==2?1:0);
            capture=new Texture2D(w,h,TextureFormat.RGBA32,false,true);
            Debug.Log($"SURFACE {w}x{h} samples={ss}x{ss} msaa={target.antiAliasing}");
        }
        int flags=details?(int)pose[47]:0;
        bool cinematic=(flags&1)!=0;
        if(cinematic)Marshal.Copy(IntPtr.Add(input,16+4*pose.Length),shot,0,shot.Length);
        Vector4 gaze=Vector4.zero;
        int trailer=pose.Length+(cinematic?shot.Length:0);
        bool finish=(flags&8)!=0;
        if(finish){
            if(!composite)throw new InvalidDataException("Unity post-processing unavailable");
            Marshal.Copy(IntPtr.Add(input,16+4*trailer),post,0,post.Length);
            trailer+=post.Length;
        }
        if((flags&16)!=0){
            Marshal.Copy(IntPtr.Add(input,16+4*trailer),browRate,0,1);
            trailer++;
        }
        if((flags&4)!=0){
            Marshal.Copy(IntPtr.Add(input,16+4*trailer),faceMix,0,faceMix.Length);
            trailer+=faceMix.Length;
        }
        if((flags&2)!=0){
            Marshal.Copy(IntPtr.Add(input,16+4*trailer),eyeUV,0,eyeUV.Length);
            trailer+=eyeUV.Length;
            gaze=new Vector4(eyeUV[0],eyeUV[1],eyeUV[2],eyeUV[3]);
        }
        bool liveStyle=(flags&32)!=0;
        if(liveStyle)Marshal.Copy(IntPtr.Add(input,16+4*trailer),toonStyle,0,toonStyle.Length);
        Shader.SetGlobalVector("_OpGaze",gaze);
        Shader.SetGlobalFloat("_OpSeconds",(flags&2)!=0?eyeUV[4]:0);
        var rotation=cinematic?new Quaternion(shot[0],shot[1],shot[2],shot[3]).normalized:Quaternion.Euler(pose[5],0,0);
        cam.transform.SetPositionAndRotation(new Vector3(pose[2],pose[3],pose[4]),rotation);
        cam.nearClipPlane=cinematic?.005f:.06f;
        cam.farClipPlane=cinematic?100:30;
        cam.orthographic=cinematic&&shot[4]>0;
        cam.fieldOfView=pose[10];cam.aspect=pose[11];
        var projection=Matrix4x4.Perspective(cam.fieldOfView,cam.aspect,cam.nearClipPlane,cam.farClipPlane);
        if(cam.orthographic){
            float y=cam.orthographicSize=shot[4],x=y*cam.aspect;
            projection=Matrix4x4.Ortho(-x,x,-y,y,cam.nearClipPlane,cam.farClipPlane);
            projection.m03=-pose[12];
        }else projection.m02=pose[12];
        cam.projectionMatrix=projection;
        // The view turntable must never enter the component's motion history.
        current.root.transform.SetPositionAndRotation(Vector3.zero,Quaternion.identity);
        int start=Header+current.parts.Count;
        int nextClip=Marshal.ReadInt32(surface,8);
        if(clipVersion!=nextClip){
            clipVersion=nextClip;
            clip=null;
            try{
                var bytes=File.ReadAllBytes(Path.Combine(output,"clip.bin"));
                if(bytes.Length>0)clip=new CharacterMotion(bytes,current.data.rig.Length);
            }catch(InvalidDataException ex){
                Debug.LogWarning("CHARACTER clip fallback "+ex.Message);
            }
        }
        clip?.Apply(pose,start,pose[pose.Length-1]);
        current.ShoeVisibility(pose,Header,partDefaults);
        current.CommitPose(pose,start);
        if(current.data.rig?.Length>0){
            int epoch=(int)pose[pose.Length-6];
            float time=pose[pose.Length-5];
            current.body?.Commit(epoch,time,pose[pose.Length-3],(int)pose[46]);
            current.hair?.Commit(epoch,time,pose[pose.Length-4]);
            current.garments?.Commit(epoch,time,pose[pose.Length-2]);
            MeasurePose(epoch,time);
        }
        current.root.transform.SetPositionAndRotation(new Vector3(pose[6],pose[7]+current.Lift,pose[8]),Quaternion.Euler(0,pose[9],0));
        var face=current.face;
        face.EyeIndex=Mathf.Clamp((int)pose[13],0,Math.Max(0,face.EyeCount-1));
        face.MouthIndex=Mathf.Clamp((int)pose[14],0,Math.Max(0,face.MouthCount-1));
        face.BrowOpen=(flags&16)!=0?Mathf.Clamp01(browRate[0]):1;
        face.EyeOpen=pose[15];face.MouthOpen=pose[16];face.Update(0,false,(flags&4)!=0?faceMix:null);
        int revision=Marshal.ReadInt32(surface,4);
        bool materialChange=revision!=draftVersion;
        if(materialChange){
            current.ApplyDrafts(Path.Combine(output,"draft.json"));
            draftVersion=revision;
        }
        if(details&&(previousHidden!=(int)pose[46]||materialChange)){
            previousHidden=(int)pose[46];
            UpdateCoverage(previousHidden);
        }
        bool maker=details&&current.data.game=="kk";
        keyLight.transform.rotation=(maker?rotation:Quaternion.identity)*Quaternion.Euler(pose[21],-pose[17],0);
        keyLight.color=new Color(pose[18],pose[19],pose[20]);
        keyLight.intensity=maker?1:keyPower;
        current.portrait?.Look(gaze);
        current.LookAz(gaze);
        // Native shaders consume game width. The compatibility pass takes
        // CSS pixels instead, including the user's live outline adjustment.
        var style=current.data.lighting;
        float width=style!=null?Mathf.Clamp01(style.width):.307f;
        float baseline=Mathf.Clamp(Mathf.Round(width*55f)*.05f,0,2);
        float gameWidth=baseline>0?width*pose[34]/baseline:pose[34]/2.75f;
        if(liveStyle)gameWidth=Mathf.Clamp01(toonStyle[2]);
        float lineDepth=liveStyle?Mathf.Clamp01(toonStyle[1]):style?.line?.Length==4?1-style.line[3]:1;
        bool rampChanged=current.SelectRamp(liveStyle?(int)toonStyle[0]:-1,materialChange);
        Shader.SetGlobalFloat("_OpInkDensity",lineDepth);
        if(style==null||plugins?.ApplyLighting(current,gameWidth,pose[29],lineDepth,!tracedFrame||materialChange||rampChanged)!=true){
            Shader.SetGlobalTexture("_RampG",current.ramp);
            Shader.SetGlobalVector("_LineColorG",new Vector4(.5f,.5f,.5f,1-lineDepth));
            Shader.SetGlobalFloat("_linewidthG",gameWidth);
            if(style?.ambient?.Length==4)
                Shader.SetGlobalVector("_ambientshadowG",new Vector4(style.ambient[0],style.ambient[1],style.ambient[2],pose[29]));
        }
        if(aligned)ApplyLighting(finish);
        if(details){
            cam.depthTextureMode=DepthTextureMode.None;
            var floor=current.root.transform.TransformPoint(new Vector3(pose[41],current.ShoeGround(pose[42],pose,Header,partDefaults),pose[43]));
            displaySurface.SetVector("_Ground",floor);
            displaySurface.SetVector("_Footprint",new Vector4(pose[44],pose[45],pose[33],pose[40]));
            displaySurface.SetMatrix("_ToWorld",cam.cameraToWorldMatrix);
            displaySurface.SetVector("_Lens",new Vector4(projection.m00,projection.m11,projection.m02,projection.m12));
            displaySurface.SetVector("_Clip",new Vector4(cam.nearClipPlane,cam.farClipPlane,pose[34],pose[29]));
            displaySurface.SetFloat("_MakerComposite",maker?1:0);
            displaySurface.SetVector("_Step",new Vector4(1/Mathf.Max(1,pose[38]),1/Mathf.Max(1,pose[39]),pose[31],0));
        }
        current.CommitVisibility(pose,Header,partDefaults);
        if(!tracedFrame||materialChange){
            current.TraceMaterials(2,revision);
            tracedFrame=true;
        }
        double rigEnd=Now;
        if(details)RenderDepth(w,h);
        double depthEnd=Now;
        Render(false);
        double sceneEnd=Now,postEnd=0;
        var old=RenderTexture.active;
        RenderTexture converted=null,finished=null,outlined=null;
        try{
            if(linear||details){
                // Preserve linear premultiplied coverage through the post passes.
                // Older hosts still receive the original display-encoded surface.
                displaySurface.SetFloat("_LinearTransfer",finish&&linear?1:0);
                converted=RenderTexture.GetTemporary(w,h,0,finish&&linear?format:RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
                Graphics.Blit(target,converted,displaySurface,0);
            }
            if(finish){
                finished=RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
                FinishFrame(converted,finished,linear);
            }
            var frame=finished?finished:converted?converted:target;
            if(hasSelection){
                outlined=RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
                DrawSelection(frame,outlined);
            }
            var outputFrame=outlined?outlined:frame;
            postEnd=Now;
            if(input!=surface&&asyncFrames&&finish){
                // Submit the next camera and composite before waiting on the
                // previous GPU copy. Never reuse its target until it finishes.
                CompleteTransfer();
                if(asyncFrames&&StartTransfer(input,outputFrame)){
                    if(outlined)outlined=null;else finished=null;
                    if(measureFrames&&++frameNumber%15==0)
                        Debug.Log(FormattableString.Invariant($"PIPE rig={rigEnd-lastRequest:F2} depth={depthEnd-rigEnd:F2} scene={sceneEnd-depthEnd:F2} post={postEnd-sceneEnd:F2} wait={Now-postEnd:F2}"));
                    return;
                }
            }
            RenderTexture.active=outputFrame;
            capture.ReadPixels(new Rect(0,0,w,h),0,0,false);
        }finally{
            RenderTexture.active=old;
            if(outlined)RenderTexture.ReleaseTemporary(outlined);
            if(finished)RenderTexture.ReleaseTemporary(finished);
            if(converted)RenderTexture.ReleaseTemporary(converted);
        }
        double readEnd=Now;
        Publish(input,capture.GetRawTextureData<byte>(),w,h);
        if(measureFrames&&++frameNumber%15==0)
            Debug.Log(FormattableString.Invariant($"FRAME rig={rigEnd-lastRequest:F2} depth={depthEnd-rigEnd:F2} scene={sceneEnd-depthEnd:F2} post={postEnd-sceneEnd:F2} read={readEnd-postEnd:F2} copy={Now-readEnd:F2}"));
    }
    // The host reserves 3145728 RGBA pixels after the command header. With
    // state 1, the player owns this mapping until the publication barrier.
    unsafe void Publish(IntPtr slot,NativeArray<byte> source,int w,int h){
        int bytes=checked(w*h*4);
        if(source.Length!=bytes||bytes>3145728*4||surface==IntPtr.Zero)
            throw new InvalidDataException("Invalid RGBA readback");
        UnsafeUtility.MemCpy((byte*)slot.ToPointer()+16,
            NativeArrayUnsafeUtility.GetUnsafeReadOnlyPtr(source),bytes);
        SignalFrame(slot);
    }
    void SignalFrame(IntPtr slot){
        Thread.MemoryBarrier();
        if(Marshal.ReadInt32(slot)==1){
            Marshal.WriteInt32(slot,2);
            if(done!=IntPtr.Zero)SetEvent(done);
        }
    }
    // Keep the texture itself (including draft replacements) untouched.
    // The same mask switch is consumed by colour, ink, depth and shadows.
    void UpdateCoverage(int hidden){
        if(current.wardrobe?.Recovered==true)current.wardrobe.ShowRecovered(current,(hidden&1)==0);
        int affected=0,disabled=0;
        for(int i=0;i<current.parts.Count;i++){
            var part=current.data.meshes[i];
            Material[] materials=null;
            for(int j=0;j<part.groups.Length;j++){
                var source=current.data.materials[part.groups[j].material];
                if(source.garmentBit==0||source.mask<0)continue;
                materials??=current.parts[i].sharedMaterials;
                if(j>=materials.Length||!materials[j])continue;
                var mat=materials[j];
                bool on=(hidden&source.garmentBit)==0;
                if(mat.HasProperty("_OpCoverage"))mat.SetFloat("_OpCoverage",on?1:0);
                else if(mat.HasProperty("_AlphaMask")){
                    mat.SetFloat("_alpha_a",on?source.channels[0]:0);
                    mat.SetFloat("_alpha_b",on?source.channels[1]:0);
                }
                affected++;if(!on)disabled++;
            }
        }
        Debug.Log($"COVERAGE hidden={hidden} masks={affected} disabled={disabled}");
    }
    void ReleaseCoverage(){
        saveCoverage?.Release();saveCoverage=null;
        if(opaqueCoverage){opaqueCoverage.Release();Destroy(opaqueCoverage);opaqueCoverage=null;}
    }
    // Save actual resolved coverage, including cutouts, body masks and MSAA.
    // A depth-only pass would also cover transparent prepasses and hidden skin.
    CommandBuffer OpaqueCoverage(){
        if(current?.wardrobe?.NeedsOpaqueCoverage!=true&&current?.azBlendDraft!=true){
            ReleaseCoverage();
            displaySurface.SetTexture("_OpaqueCoverage",Texture2D.blackTexture);
            return null;
        }
        if(!opaqueCoverage||opaqueCoverage.width!=target.width||opaqueCoverage.height!=target.height){
            ReleaseCoverage();
            opaqueCoverage=new RenderTexture(target.width,target.height,0,RenderTextureFormat.R8,RenderTextureReadWrite.Linear){
                filterMode=FilterMode.Bilinear,wrapMode=TextureWrapMode.Clamp};
            if(!opaqueCoverage.Create()){
                ReleaseCoverage();
                displaySurface.SetTexture("_OpaqueCoverage",Texture2D.blackTexture);
                return null;
            }
            saveCoverage=new CommandBuffer{name="Opaque coverage before native transparency"};
            saveCoverage.Blit(BuiltinRenderTextureType.CameraTarget,opaqueCoverage,displaySurface,1);
            saveCoverage.SetRenderTarget(BuiltinRenderTextureType.CameraTarget);
        }
        return saveCoverage;
    }
    void RenderDepth(int w,int h){
        if(!depthCamera){
            depthCamera=new GameObject("Preview contact depth").AddComponent<Camera>();
            depthShader=Resources.Load<Shader>("SurfaceDepth");
        }
        if(!eyeDepth||eyeDepth.width!=w||eyeDepth.height!=h){
            if(eyeDepth){depthCamera.targetTexture=null;eyeDepth.Release();Destroy(eyeDepth);}
            eyeDepth=new RenderTexture(w,h,24,RenderTextureFormat.RFloat){filterMode=FilterMode.Point,wrapMode=TextureWrapMode.Clamp};
            eyeDepth.Create();
        }
        depthCamera.CopyFrom(cam);depthCamera.enabled=false;
        depthCamera.transform.SetPositionAndRotation(cam.transform.position,cam.transform.rotation);
        depthCamera.targetTexture=eyeDepth;depthCamera.allowMSAA=false;
        depthCamera.clearFlags=CameraClearFlags.SolidColor;
        depthCamera.backgroundColor=new Color(30,30,30,1);
        var skin=current.portrait?.FaceDepth();
        const UnityEngine.Rendering.CameraEvent stage=UnityEngine.Rendering.CameraEvent.AfterForwardOpaque;
        if(skin!=null)depthCamera.AddCommandBuffer(stage,skin);
        try{depthCamera.RenderWithShader(depthShader,"RenderType");}
        finally{if(skin!=null)depthCamera.RemoveCommandBuffer(stage,skin);}
        displaySurface.SetTexture("_EyeDepth",eyeDepth);
    }
    void ApplyLighting(bool finish){
        // Reflect Z to match the Three.js camera and share linear light multipliers.
        var key=new Vector3(pose[18],pose[19],pose[20]);
        Shader.SetGlobalVector("_OpKey",key);
        Shader.SetGlobalVector("_OpFill",new Vector3(pose[24],pose[25],pose[26]));
        Shader.SetGlobalVector("_OpLight",-keyLight.transform.forward);
        Shader.SetGlobalVector("_OpHairUp",new Vector3(pose[35],pose[36],pose[37]));
        // Word 27 retains the existing wire values for graded and ungraded inputs.
        Shader.SetGlobalFloat("_OpUseLookup",pose[27]==4?1:0);
        bool kkLookup=finish&&current.data.game=="kk"&&pose[27]==4&&post[0]>0&&post[1]>0&&gameLut;
        float grade=kkLookup?Mathf.Clamp01(post[6]):0;
        // Native programs read the full game depth. For surfaces that stay
        // on AlignedToon, compensate for the extra contrast from the KK LUT.
        Shader.SetGlobalVector("_OpShade",new Vector4(pose[28],pose[29]*(1-.5f*grade),pose[30],pose[31]));
        Shader.SetGlobalVector("_OpClothLight",new Vector4(grade,Mathf.Clamp01(pose[29]),0,0));
        Shader.SetGlobalFloat("_OpSkinShadow",pose[32]);
        var ambient=current.data.lighting?.ambient;
        Shader.SetGlobalVector("_OpAmbient",ambient!=null&&ambient.Length>=3?
            new Vector3(ambient[0],ambient[1],ambient[2]):new Vector3(.019f,.027f,.039f));
        // In Maker framing the line control is calibrated against a 900-row
        // viewport. Keep its projected width stable through DPI/size changes.
        bool maker=details&&current.data.game=="kk";
        float line=pose[34];
        float height=maker?900:Mathf.Max(1,pose[39]);
        float width=maker?height*cam.aspect:Mathf.Max(1,pose[38]);
        if(details&&!maker)line*=1.18f;
        Shader.SetGlobalVector("_OpInkPixel",new Vector4(2*line/width,2*line/height,0,0));
    }
}
