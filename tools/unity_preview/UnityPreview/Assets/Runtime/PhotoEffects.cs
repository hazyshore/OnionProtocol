using System.IO;
using UnityEngine;

public sealed partial class PreviewPlayer {
    // Optional bit 65536. Values follow photoFrame in model-photo.js.
    readonly float[] photo=new float[27];
    Material photoMaterial;
    Texture2D projectionMask;
    int maskRevision;
    bool photoActive;
    void ClosePhoto(){
        if(photoMaterial)Destroy(photoMaterial);
        if(projectionMask)Destroy(projectionMask);
        maskRevision=0;
    }
    bool SetupPhoto(Matrix4x4 projection,int height){
        if(!photoMaterial){
            var shader=Resources.Load<Shader>("PhotoEffects");
            if(!shader||!shader.isSupported||shader.passCount!=5)return false;
            photoMaterial=new Material(shader);
        }
        var m=photoMaterial;
        int mode=(int)photo[12],revision=(int)photo[26];
        if(mode==4&&revision!=maskRevision){
            string file=Path.Combine(output,"projection.r8");
            if(File.Exists(file)){
                var bytes=File.ReadAllBytes(file);
                if(bytes.Length==512*512){
                    if(!projectionMask)projectionMask=new Texture2D(512,512,TextureFormat.R8,true,true){
                        wrapMode=TextureWrapMode.Repeat,filterMode=FilterMode.Trilinear};
                    projectionMask.SetPixelData(bytes,0);
                    projectionMask.Apply(true,false);
                    m.SetTexture("_MaskMap",projectionMask);
                    maskRevision=revision;
                }
            }
            if(maskRevision!=revision)mode=0;
        }
        m.SetTexture("_PhotoDepth",eyeDepth);
        Vector3 ground=displaySurface.GetVector("_Ground");
        float focus=Vector3.Dot(ground+Vector3.up*.9f-cam.transform.position,cam.transform.forward);
        m.SetFloat("_FallbackDepth",Mathf.Max(cam.nearClipPlane,focus));
        m.SetMatrix("_PhotoWorld",cam.cameraToWorldMatrix);
        m.SetVector("_View",new Vector4(projection.m00,projection.m11,cam.orthographic?projection.m03:projection.m02,projection.m12));
        m.SetVector("_Stars",new Vector4(photo[0],photo[1],photo[2],photo[3]));
        m.SetVector("_LensFx",new Vector4(photo[4],photo[5],photo[6],photo[7]));
        var source=cam.transform.InverseTransformDirection(-keyLight.transform.forward);
        var sun=new Vector2(photo[8],photo[9]);
        if(photo[10]>0){
            sun.x+=source.x*.42f/cam.aspect;
            sun.y+=source.y*.25f;
        }
        m.SetVector("_LightUV",new Vector4(sun.x,sun.y,cam.aspect,photo[11]));
        m.SetVector("_Project",new Vector4(mode,photo[13],photo[14],photo[15]));
        m.SetVector("_Character",new Vector4(photo[17],photo[18],photo[19],photo[20]));
        var accent=new Color(photo[22],photo[23],photo[24],1).linear;
        m.SetVector("_Accent",new Vector4(accent.r,accent.g,accent.b,photo[21]));
        m.SetVector("_Clock",new Vector4(photo[25],photo[25]*photo[16]*3,cam.orthographic?1:0,height));
        return true;
    }
    bool PhotoSurface=>photoActive&&(photo[12]*photo[13]+photo[17]+photo[18]+photo[19]+photo[20]>0);
    bool PhotoLens=>photoActive&&(photo[0]+photo[4]+photo[5]+photo[6]+photo[7]>0);
    void ApplyLens(RenderTexture src,RenderTexture dest){
        RenderTexture peaks=null,stars=null,tiles=null;
        try{
            if(photo[0]>0){
                int w=(src.width+1)/2,h=(src.height+1)/2;
                peaks=RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
                stars=RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.Linear);
                peaks.filterMode=stars.filterMode=FilterMode.Bilinear;
                peaks.wrapMode=stars.wrapMode=TextureWrapMode.Clamp;
                Graphics.Blit(src,peaks,photoMaterial,1);
                int radius=Mathf.CeilToInt((18*(.42f+photo[2]*src.height*.00165f)+1)/16);
                // For very long streaks or small targets the regular pass is cheaper.
                if(w>=256&&h>=128&&radius<=3&&SystemInfo.SupportsRenderTextureFormat(RenderTextureFormat.R8)){
                    tiles=RenderTexture.GetTemporary((w+15)/16,(h+15)/16,0,RenderTextureFormat.R8,RenderTextureReadWrite.Linear);
                    tiles.filterMode=FilterMode.Bilinear;
                    tiles.wrapMode=TextureWrapMode.Clamp;
                    photoMaterial.SetVector("_Tiles",new Vector4(1f/tiles.width,1f/tiles.height,radius,1));
                    Graphics.Blit(peaks,tiles,photoMaterial,4);
                    photoMaterial.SetTexture("_SparkTiles",tiles);
                }else photoMaterial.SetVector("_Tiles",Vector4.zero);
                Graphics.Blit(peaks,stars,photoMaterial,2);
                photoMaterial.SetTexture("_StarsMap",stars);
            }
            Graphics.Blit(src,dest,photoMaterial,3);
        }finally{
            photoMaterial.SetTexture("_StarsMap",null);
            photoMaterial.SetTexture("_SparkTiles",null);
            if(tiles)RenderTexture.ReleaseTemporary(tiles);
            if(peaks)RenderTexture.ReleaseTemporary(peaks);
            if(stars)RenderTexture.ReleaseTemporary(stars);
        }
    }
}
