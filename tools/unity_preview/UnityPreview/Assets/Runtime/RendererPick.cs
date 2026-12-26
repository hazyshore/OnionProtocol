using System;
using System.Runtime.InteropServices;
using System.Threading;
using UnityEngine;
using UnityEngine.Rendering;

public sealed partial class PreviewPlayer {
    Material pickMaterial;
    Camera pickCamera;
    Texture2D pickPixel;
    CommandBuffer selection;
    RenderTexture selectionMask;
    bool hasSelection;
    void ReleaseSelection(){
        if(selectionMask){selectionMask.Release();Destroy(selectionMask);selectionMask=null;}
        hasSelection=false;
    }
    void ReleasePicking(){
        ReleaseSelection();
        selection?.Release();selection=null;
        if(pickMaterial)Destroy(pickMaterial);
        if(pickCamera)Destroy(pickCamera.gameObject);
        if(pickPixel)Destroy(pickPixel);
    }
    // One ID per renderer/submesh. Use the posed Unity geometry, including
    // bone simulation and heel warping. No ID texture on ordinary frames.
    void DrawPick(CommandBuffer cb,int i,int pass){
        var r=current.parts[i];
        if(!r||!r.enabled||!r.gameObject.activeInHierarchy||r.shadowCastingMode==ShadowCastingMode.ShadowsOnly)return;
        var mats=r.sharedMaterials;
        var groups=current.data.meshes[i].groups;
        for(int j=0;j<Math.Min(4096,Math.Min(groups.Length,mats.Length));j++){
            var m=mats[j];if(!m||groups[j].count<=0)continue;
            var s=current.data.materials[groups[j].material];
            if(s.opacity<=0)continue;
            int id=((i+1)<<12)|j;
            var map=m.HasProperty("_MainTex")?m.GetTexture("_MainTex"):null;
            var st=map?m.GetTextureScale("_MainTex"):Vector2.one;
            var uv=map?m.GetTextureOffset("_MainTex"):Vector2.zero;
            cb.SetGlobalTexture("_PickMap",map?map:Texture2D.whiteTexture);
            cb.SetGlobalVector("_PickST",new Vector4(st.x,st.y,uv.x,uv.y));
            float cut=s.blend?.06f:Mathf.Clamp(s.cutoff,.01f,.95f);
            cb.SetGlobalVector("_PickId",new Vector4((id&255)/255f,((id>>8)&255)/255f,((id>>16)&255)/255f,cut));
            cb.DrawRenderer(r,pickMaterial,j,pass);
        }
    }
    CommandBuffer Highlight(){
        hasSelection=false;
        if(!pickMaterial||pose==null||current==null||!target)return null;
        selection?.Clear();
        for(int i=0;i<current.data.meshes.Length;i++){
            if(pose[Header+i]!=2||!current.parts[i].enabled)continue;
            if(!hasSelection){
                selection??=new CommandBuffer{name="Selected object silhouette"};
                if(!selectionMask||selectionMask.width!=target.width||selectionMask.height!=target.height||
                    selectionMask.antiAliasing!=target.antiAliasing){
                    ReleaseSelection();
                    selectionMask=new RenderTexture(target.width,target.height,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear){
                        antiAliasing=target.antiAliasing,wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Bilinear};
                    if(!selectionMask.Create()){ReleaseSelection();return null;}
                }
                // Reuse the actual camera depth after transparency. Clear only
                // the mask colour, never the scene depth or the source image.
                selection.SetRenderTarget(new RenderTargetIdentifier(selectionMask),new RenderTargetIdentifier(target));
                selection.ClearRenderTarget(false,true,Color.clear);
                hasSelection=true;
            }
            DrawPick(selection,i,1);
        }
        if(!hasSelection){ReleaseSelection();return null;}
        selection.SetRenderTarget(BuiltinRenderTextureType.CameraTarget);
        return selection;
    }
    void DrawSelection(RenderTexture frame,RenderTexture result){
        pickMaterial.SetTexture("_Selection",selectionMask);
        // CSS pixel width stays constant under zoom, DPI and adaptive playback.
        pickMaterial.SetVector("_SelectionStep",new Vector4(1.8f/Mathf.Max(1,pose[38]),1.8f/Mathf.Max(1,pose[39]),0,0));
        Graphics.Blit(frame,result,pickMaterial,2);
    }
    int PickPixel(int packed){
        if(!target||!pickMaterial)return -1;
        if(!pickCamera){
            pickCamera=new GameObject("Object selection").AddComponent<Camera>();
            pickCamera.enabled=false;
            pickPixel=new Texture2D(1,1,TextureFormat.RGBA32,false,true);
        }
        var old=RenderTexture.active;
        int w=target.width,h=target.height;
        int x=(int)(((long)(packed&65535)*w)>>16);
        int y=h-1-(int)(((long)((packed>>16)&65535)*h)>>16);
        var ids=RenderTexture.GetTemporary(w,h,24,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear,1);
        var commands=new CommandBuffer{name="Pick visible submesh"};
        const CameraEvent stage=CameraEvent.AfterEverything;
        try{
            pickCamera.CopyFrom(cam);pickCamera.enabled=false;
            pickCamera.transform.SetPositionAndRotation(cam.transform.position,cam.transform.rotation);
            pickCamera.cullingMask=0;pickCamera.allowHDR=false;pickCamera.allowMSAA=false;
            pickCamera.targetTexture=ids;
            pickCamera.projectionMatrix=cam.projectionMatrix;
            commands.ClearRenderTarget(true,true,Color.clear);
            for(int i=0;i<current.data.meshes.Length;i++)DrawPick(commands,i,0);
            pickCamera.AddCommandBuffer(stage,commands);
            pickCamera.Render();
            RenderTexture.active=ids;
            pickPixel.ReadPixels(new Rect(x,y,1,1),0,0,false);
            var c=pickPixel.GetRawTextureData<Color32>()[0];
            return c.r|(c.g<<8)|(c.b<<16);
        }finally{
            pickCamera.RemoveCommandBuffer(stage,commands);
            commands.Release();pickCamera.targetTexture=null;
            RenderTexture.active=old;RenderTexture.ReleaseTemporary(ids);
        }
    }
    void RespondToPick(){
        Thread.MemoryBarrier();
        int hit=-1;
        try{hit=PickPixel(Marshal.ReadInt32(surface,16));}
        catch(Exception ex){Debug.LogWarning("Object selection failed "+ex.Message);}
        Marshal.WriteInt32(surface,16,hit);
        Thread.MemoryBarrier();
        if(Marshal.ReadInt32(surface)==3)Marshal.WriteInt32(surface,2);
    }
}
