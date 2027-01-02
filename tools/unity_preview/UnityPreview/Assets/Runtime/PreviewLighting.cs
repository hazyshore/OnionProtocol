using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

public sealed partial class PreviewPlayer {
    // AO strength/reach, PCSS strength/size/elevation, rim strength/width, quality.
    readonly float[] advancedLight=new float[8];
    Camera sunCamera;
    RenderTexture sunDepth,lightingDepth,lightingFactors;
    bool advancedEnabled;
    Material relightCaster;
    CommandBuffer relightDraws;
    readonly List<Material> depthSlots=new List<Material>();

    void ReleaseSun(){
        if(sunCamera){sunCamera.targetTexture=null;Destroy(sunCamera.gameObject);sunCamera=null;}
        if(sunDepth){sunDepth.Release();Destroy(sunDepth);sunDepth=null;}
        if(displaySurface)displaySurface.SetTexture("_RelightDepth",null);
    }
    void ReleaseAdvancedLighting(){
        if(advancedEnabled&&displaySurface)displaySurface.DisableKeyword("OP_ADVANCED_LIGHT");
        advancedEnabled=false;
        ReleaseSun();
        relightDraws?.Release();relightDraws=null;
        if(relightCaster){Destroy(relightCaster);relightCaster=null;}
        depthSlots.Clear();
        if(lightingDepth){lightingDepth.Release();Destroy(lightingDepth);lightingDepth=null;}
        if(lightingFactors){lightingFactors.Release();Destroy(lightingFactors);lightingFactors=null;}
        if(displaySurface)displaySurface.SetTexture("_RelightFactors",null);
    }
    // Draw the posed submeshes explicitly. Mod shaders may omit render tags,
    // or use their albedo alpha as data instead of visible coverage.
    bool PrepareRelightDraws(){
        if(!relightCaster){
            var shader=Resources.Load<Shader>("RelightCaster");
            if(!shader||!shader.isSupported)return false;
            relightCaster=new Material(shader);
            relightDraws=new CommandBuffer{name="Preview lighting depth"};
        }
        var cb=relightDraws;
        cb.Clear();
        cb.ClearRenderTarget(true,true,new Color(30,30,30,1));
        for(int i=0;i<current.parts.Count;i++){
            var r=current.parts[i];
            if(!r||!r.enabled||!r.gameObject.activeInHierarchy||r.shadowCastingMode==ShadowCastingMode.ShadowsOnly)continue;
            var groups=current.data.meshes[i].groups;
            r.GetSharedMaterials(depthSlots);
            for(int j=0;j<Math.Min(groups.Length,depthSlots.Count);j++){
                var s=current.data.materials[groups[j].material];
                var m=depthSlots[j];
                if(!m||s.copied||s.opacity<.15f||groups[j].count<=0)continue;
                bool cut=s.blend||s.kind==1||s.eye!=0||s.cutoff>0&&s.kind!=2;
                var main=cut&&m.HasProperty("_MainTex")?m.GetTexture("_MainTex"):null;
                var st=main?m.GetTextureScale("_MainTex"):Vector2.one;
                var uv=main?m.GetTextureOffset("_MainTex"):Vector2.zero;
                Texture mask=s.layeredMask?(Texture)s.layeredMask:s.mask>=0&&s.channels?.Length>=2?current.Map(s.mask):null;
                bool covered=mask&&(s.layeredMask||s.garmentBit==0||(previousHidden&s.garmentBit)==0);
                cb.SetGlobalTexture("_RLMain",main?main:Texture2D.whiteTexture);
                cb.SetGlobalTexture("_RLMask",covered?mask:Texture2D.whiteTexture);
                cb.SetGlobalVector("_RLTransform",new Vector4(st.x,st.y,uv.x,uv.y));
                cb.SetGlobalVector("_RLClip",new Vector4(covered?s.channels[0]:0,covered?s.channels[1]:0,
                    main?Mathf.Clamp(s.cutoff,.3f,.95f):0,s.face?2:s.eye!=0||s.iris?1:0));
                cb.DrawRenderer(r,relightCaster,j,0);
            }
        }
        depthSlots.Clear();
        return true;
    }
    void DrawRelightDepth(Camera camera){
        const CameraEvent stage=CameraEvent.AfterEverything;
        camera.cullingMask=0;
        camera.AddCommandBuffer(stage,relightDraws);
        try{camera.Render();}
        finally{camera.RemoveCommandBuffer(stage,relightDraws);}
    }
    // Native cutout and AZ materials don't necessarily have RenderType=Opaque.
    // Keep the original signed depth untouched for ink, alpha and eye coverage.
    bool RenderLightingDepth(){
        if(!lightingDepth||!lightingDepth.IsCreated()||!lightingFactors||!lightingFactors.IsCreated()||
           lightingDepth.width!=eyeDepth.width||lightingDepth.height!=eyeDepth.height){
            if(lightingDepth){lightingDepth.Release();Destroy(lightingDepth);}
            if(lightingFactors){lightingFactors.Release();Destroy(lightingFactors);}
            lightingDepth=new RenderTexture(eyeDepth.width,eyeDepth.height,24,RenderTextureFormat.RFloat,RenderTextureReadWrite.Linear){
                filterMode=FilterMode.Point,wrapMode=TextureWrapMode.Clamp};
            lightingFactors=new RenderTexture(eyeDepth.width,eyeDepth.height,0,RenderTextureFormat.ARGBHalf,RenderTextureReadWrite.Linear){
                filterMode=FilterMode.Point,wrapMode=TextureWrapMode.Clamp};
            if(!lightingDepth.Create()||!lightingFactors.Create())return false;
        }
        depthCamera.targetTexture=lightingDepth;
        try{DrawRelightDepth(depthCamera);}
        finally{depthCamera.targetTexture=eyeDepth;}
        return true;
    }
    // Directional light camera with a fixed footprint in character space.
    // A camera-space depth buffer alone cannot see off-screen blockers.
    bool RenderSunDepth(int resolution,float extent,float lift){
        if(!sunDepth||sunDepth.width!=resolution||!sunDepth.IsCreated()){
            ReleaseSun();
            sunDepth=new RenderTexture(resolution,resolution,24,RenderTextureFormat.RFloat,RenderTextureReadWrite.Linear){
                filterMode=FilterMode.Point,wrapMode=TextureWrapMode.Clamp};
            if(!sunDepth.Create()){ReleaseSun();return false;}
            sunCamera=new GameObject("Preview soft shadow").AddComponent<Camera>();
        }
        sunCamera.CopyFrom(cam);
        sunCamera.enabled=false;
        var rotation=keyLight.transform.rotation*Quaternion.Euler(lift,0,0);
        var center=current.root.transform.TransformPoint(current.center);
        sunCamera.transform.SetPositionAndRotation(center-rotation*Vector3.forward*4,rotation);
        sunCamera.targetTexture=sunDepth;
        sunCamera.orthographic=true;sunCamera.orthographicSize=extent;sunCamera.aspect=1;
        sunCamera.nearClipPlane=.05f;sunCamera.farClipPlane=8;
        sunCamera.allowMSAA=false;sunCamera.depthTextureMode=DepthTextureMode.None;
        sunCamera.ResetWorldToCameraMatrix();sunCamera.ResetProjectionMatrix();sunCamera.ResetCullingMatrix();
        sunCamera.clearFlags=CameraClearFlags.SolidColor;
        sunCamera.backgroundColor=new Color(30,30,30,1);
        DrawRelightDepth(sunCamera);
        displaySurface.SetTexture("_RelightDepth",sunDepth);
        displaySurface.SetMatrix("_ViewToSun",sunCamera.transform.worldToLocalMatrix*cam.cameraToWorldMatrix);
        return true;
    }
    void ConfigureAdvancedLighting(bool requested,Matrix4x4 projection){
        if(!requested){
            if(advancedEnabled)ReleaseAdvancedLighting();
            return;
        }
        if(!advancedEnabled){
            displaySurface.EnableKeyword("OP_ADVANCED_LIGHT");
            advancedEnabled=true;
        }
        if(!PrepareRelightDraws()||!RenderLightingDepth()){ReleaseAdvancedLighting();return;}
        float Value(int i)=>Mathf.Clamp01(advancedLight[i]);
        bool high=Value(7)>.5f;
        int resolution=high?2048:1024;
        const float extent=1.42f;
        float cast=pose[33]>0?Value(2):0;
        if(cast>0){
            if(!RenderSunDepth(resolution,extent,Value(4)*55))cast=0;
        }else if(sunDepth)ReleaseSun();
        displaySurface.SetVector("_RelightShadow",new Vector4(cast,.015f+Value(3)*.27f,extent,1f/resolution));
        displaySurface.SetVector("_RelightAO",new Vector4(Value(0),.006f+Value(1)*.105f,Value(5),.5f+Value(6)*7.5f));
        displaySurface.SetVector("_RelightView",new Vector4(cam.orthographic?1:0,high?1:0,
            cam.orthographic?-projection.m03:projection.m02,cam.orthographic?-projection.m13:projection.m12));
        displaySurface.SetVector("_RelightKey",cam.worldToCameraMatrix.MultiplyVector(-keyLight.transform.forward));
        var previous=RenderTexture.active;
        try{Graphics.Blit(lightingDepth,lightingFactors,displaySurface,2);}
        finally{RenderTexture.active=previous;}
        displaySurface.SetTexture("_RelightFactors",lightingFactors);
    }
}
