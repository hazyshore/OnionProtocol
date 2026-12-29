using System;
using System.IO;
using UnityEngine;

public sealed partial class PreviewPlayer {
    // Trailer bit 8. Camera and facial data stay independent of post effects.
    readonly float[] post=new float[14];
    Material composite;
    Texture2D gameLut;
    void OpenComposite(){
        var shader=Resources.Load<Shader>("UnityComposite");
        if(!shader||!shader.isSupported||shader.passCount!=6)
            throw new InvalidOperationException("Missing Unity compositor passes");
        composite=new Material(shader);
        string file=Path.Combine(output,"grade.rgb");
        if(File.Exists(file)){
            var bytes=File.ReadAllBytes(file);
            if(bytes.Length!=1024*32*3)throw new InvalidDataException("Invalid grade");
            gameLut=new Texture2D(1024,32,TextureFormat.RGB24,false,true){
                wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Bilinear,anisoLevel=0};
            gameLut.LoadRawTextureData(bytes);
            gameLut.Apply(false,true);
            composite.SetTexture("_Lookup",gameLut);
        }
        Debug.Log("UNITY COMPOSITE passes=6 lookup="+(gameLut?1:0));
    }
    void CloseComposite(){
        if(composite)Destroy(composite);
        if(gameLut)Destroy(gameLut);
    }
    void FinishFrame(RenderTexture src,RenderTexture dest,bool linear){
        composite.SetFloat("_LinearTransfer",linear?1:0);
        bool enabled=post[0]>0,maker=enabled&&post[1]>0&&gameLut;
        float bloom=enabled?Mathf.Clamp(post[2],0,2):0;
        float radius=Mathf.Clamp(post[7],.3f,2.5f);
        float t=Mathf.Clamp(post[9],-1,1);
        composite.SetVector("_Mode",new Vector4(enabled?1:0,maker?1:0,gameLut?1:0,Mathf.Clamp01(post[6])));
        composite.SetVector("_Bloom",new Vector4(bloom,Mathf.Clamp(post[3],0,1.5f),Mathf.Clamp(post[4],0,2),Mathf.Clamp01(post[5])));
        composite.SetVector("_Tone",new Vector4(Mathf.Clamp(post[8],.25f,4),Mathf.Clamp(post[10],.5f,1.5f),Mathf.Clamp(post[11],0,2),Mathf.Clamp01(post[12])));
        composite.SetVector("_Balance",new Vector4(Mathf.Pow(2,.37f*t),Mathf.Pow(2,.035f*t),Mathf.Pow(2,-.4f*t),0));
        var format=SystemInfo.SupportsRenderTextureFormat(RenderTextureFormat.ARGBHalf)?RenderTextureFormat.ARGBHalf:RenderTextureFormat.ARGB32;
        RenderTexture Temp(int scale){
            var rt=RenderTexture.GetTemporary((src.width+scale-1)/scale,(src.height+scale-1)/scale,0,format,RenderTextureReadWrite.Linear);
            rt.filterMode=FilterMode.Bilinear;rt.wrapMode=TextureWrapMode.Clamp;
            return rt;
        }
        void Pass(RenderTexture input,RenderTexture outputRT,int pass,float x=0,float y=0,float extract=0){
            composite.SetVector("_Stride",new Vector4(x/input.width,y/input.height,extract,0));
            Graphics.Blit(input,outputRT,composite,pass);
        }
        RenderTexture scene=null,halfA=null,halfB=null,lowA=null,lowB=null;
        try{
            if(enabled&&linear&&!maker)scene=src;
            else if(enabled){
                scene=Temp(1);
                Pass(src,scene,0);
            }
            if(bloom>0){
                halfA=Temp(2);lowA=Temp(4);lowB=Temp(4);
                Pass(scene,halfA,1,.5f,.5f,maker?0:1);
                if(maker){
                    Pass(halfA,lowA,1,.5f,.5f);
                    Pass(lowA,lowB,2);
                    for(int i=2;i<=3;i++){
                        float span=lowA.height*radius*i/512;
                        Pass(lowB,lowA,3,0,span);
                        Pass(lowA,lowB,3,span,0);
                    }
                }else{
                    halfB=Temp(2);
                    float span=radius*Mathf.Clamp(post[13],.25f,2);
                    Pass(halfA,halfB,4,span,0);
                    Pass(halfB,halfA,4,0,span);
                    Pass(halfA,lowB,1,.5f,.5f);
                    Pass(lowB,lowA,4,span*2.15f,0);
                    Pass(lowA,lowB,4,0,span*2.15f);
                }
                composite.SetTexture("_NearMap",maker?lowB:halfA);
                composite.SetTexture("_FarMap",lowB);
            }
            BindSelection(composite);
            Pass(enabled?scene:src,dest,5);
        }finally{
            composite.SetTexture("_NearMap",null);composite.SetTexture("_FarMap",null);
            if(scene&&scene!=src)RenderTexture.ReleaseTemporary(scene);
            if(halfA)RenderTexture.ReleaseTemporary(halfA);
            if(halfB)RenderTexture.ReleaseTemporary(halfB);
            if(lowA)RenderTexture.ReleaseTemporary(lowA);
            if(lowB)RenderTexture.ReleaseTemporary(lowB);
        }
    }
}
