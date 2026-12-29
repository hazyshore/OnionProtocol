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
    void DrawPick(CommandBuffer cb,int i,bool highlight){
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
            if(highlight){
                // Both passes use the same posed mesh and alpha cutout.
                cb.DrawRenderer(r,pickMaterial,j,1); // visible: R + G
                cb.DrawRenderer(r,pickMaterial,j,2); // occluded: R only
            }else cb.DrawRenderer(r,pickMaterial,j,0);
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
                    // Only full and visible coverage are needed. Keep the old
                    // format for multisampled depth and unsupported devices.
                    var format=target.antiAliasing==1&&SystemInfo.SupportsRenderTextureFormat(RenderTextureFormat.RG16)
                        ?RenderTextureFormat.RG16:RenderTextureFormat.ARGB32;
                    selectionMask=new RenderTexture(target.width,target.height,0,format,RenderTextureReadWrite.Linear){
                        antiAliasing=target.antiAliasing,wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Bilinear};
                    if(!selectionMask.Create()){ReleaseSelection();return null;}
                }
                // Reuse the actual camera depth after transparency. Clear only
                // the mask colour, never the scene depth or the source image.
                selection.SetRenderTarget(new RenderTargetIdentifier(selectionMask),new RenderTargetIdentifier(target));
                selection.ClearRenderTarget(false,true,Color.clear);
                hasSelection=true;
            }
            DrawPick(selection,i,highlight:true);
        }
        if(!hasSelection){ReleaseSelection();return null;}
        selection.SetRenderTarget(BuiltinRenderTextureType.CameraTarget);
        return selection;
    }
    void BindSelection(Material material){
        material.SetTexture("_Selection",selectionMask);
        // CSS pixel width stays constant under zoom, DPI and adaptive playback.
        material.SetVector("_SelectionStep",hasSelection?
            new Vector4(1.8f/Mathf.Max(1,pose[38]),1.8f/Mathf.Max(1,pose[39]),0,0):Vector4.zero);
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
        // The D3D11 ID pass maps the top of the canvas to readback row 0.
        // Keep the incoming top-down Y here, independent of the display blits.
        int y=(int)(((long)((packed>>16)&65535)*h)>>16);
        // Preserve the original pixel grid (including 2x supersampling) and
        // texture derivatives, but only rasterize the tile under the cursor.
        const int tile=16;
        int left=x&~(tile-1),top=y&~(tile-1);
        var crop=Matrix4x4.identity;
        crop.m00=(float)w/tile;crop.m03=(float)(w-2*left-tile)/tile;
        crop.m11=(float)h/tile;crop.m13=(float)(2*top+tile-h)/tile;
        var ids=RenderTexture.GetTemporary(tile,tile,24,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear,1);
        var commands=new CommandBuffer{name="Pick visible submesh"};
        const CameraEvent stage=CameraEvent.AfterEverything;
        try{
            pickCamera.CopyFrom(cam);pickCamera.enabled=false;
            pickCamera.transform.SetPositionAndRotation(cam.transform.position,cam.transform.rotation);
            pickCamera.cullingMask=0;pickCamera.allowHDR=false;pickCamera.allowMSAA=false;
            pickCamera.targetTexture=ids;
            pickCamera.projectionMatrix=crop*cam.projectionMatrix;
            commands.ClearRenderTarget(true,true,Color.clear);
            for(int i=0;i<current.data.meshes.Length;i++)DrawPick(commands,i,highlight:false);
            pickCamera.AddCommandBuffer(stage,commands);
            pickCamera.Render();
            RenderTexture.active=ids;
            pickPixel.ReadPixels(new Rect(x-left,y-top,1,1),0,0,false);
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
