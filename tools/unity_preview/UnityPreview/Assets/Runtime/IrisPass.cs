using UnityEngine;

// Koikano uses an eye layer separate from the face surface. Render both
// original iris shaders, then constrain their coverage to the animated whites.
internal sealed class IrisPass {
    const int Layer=1<<28;
    Camera camera;
    RenderTexture buffer;
    public void Render(Camera main,NativePortrait portrait){
        main.cullingMask &= ~Layer;
        if(portrait==null||!portrait.NeedsMask)return;
        if(!camera)camera=new GameObject("Iris layer").AddComponent<Camera>();
        var dest=main.targetTexture;
        if(!buffer||buffer.width!=dest.width||buffer.height!=dest.height){
            if(buffer){camera.targetTexture=null;buffer.Release();Object.Destroy(buffer);}
            buffer=new RenderTexture(dest.width,dest.height,24,RenderTextureFormat.ARGB32);
            buffer.Create();
        }
        camera.CopyFrom(main);camera.enabled=false;
        camera.transform.SetPositionAndRotation(main.transform.position,main.transform.rotation);
        camera.cullingMask=Layer;
        camera.backgroundColor=Color.clear;
        camera.clearFlags=CameraClearFlags.SolidColor;
        camera.targetTexture=buffer;
        camera.Render();
        portrait.SetIris(buffer);
    }
    public void Dispose(){
        if(camera){camera.targetTexture=null;Object.Destroy(camera.gameObject);}
        if(buffer){buffer.Release();Object.Destroy(buffer);}
    }
}
