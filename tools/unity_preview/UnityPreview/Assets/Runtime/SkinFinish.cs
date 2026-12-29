using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;

// A transient camera pass. Never touch the actor's material array, the
// MaterialEditor draft, the source card, or the game's own resources.
public sealed partial class PreviewPlayer {
    readonly float[] skinValues=new float[13];
    readonly float[] skinScales={1,1};
    readonly List<Material> skinSlots=new List<Material>();
    CommandBuffer skinCommands;
    Shader skinShader;
    Material skinFinish,biasedFinish;
    Texture2D microNormal,studioCap,customNormal,customDirection,customCap;
    bool skinActive,mapAttempted;

    void ReleaseSkinFinish(){
        skinActive=mapAttempted=false;
        skinCommands?.Release();skinCommands=null;
        skinSlots.Clear();
        if(skinFinish)Destroy(skinFinish);
        if(biasedFinish)Destroy(biasedFinish);
        if(microNormal)Destroy(microNormal);
        if(studioCap)Destroy(studioCap);
        ReleaseSkinMaps();
    }
    void ReleaseSkinMaps(){
        if(customNormal)Destroy(customNormal);
        if(customDirection)Destroy(customDirection);
        if(customCap)Destroy(customCap);
        customNormal=customDirection=customCap=null;
    }
    void LoadSkinMaps(){
        mapAttempted=true;
        try{
            using var file=new BinaryReader(File.OpenRead(Path.Combine(output,"skin-maps.bin")));
            Texture2D Read(int size,bool linear){
                int bytes=file.ReadInt32();
                if(bytes<=0||bytes>4*1024*1024)throw new InvalidDataException("Map size");
                var raw=file.ReadBytes(bytes);
                if(raw.Length!=bytes)throw new EndOfStreamException();
                var tex=new Texture2D(2,2,TextureFormat.RGBA32,true,linear);
                if(!ImageConversion.LoadImage(tex,raw,true)||tex.width!=size||tex.height!=size){
                    Destroy(tex);
                    throw new InvalidDataException("Invalid skin map");
                }
                tex.filterMode=FilterMode.Trilinear;
                tex.wrapMode=linear?TextureWrapMode.Repeat:TextureWrapMode.Clamp;
                return tex;
            }
            customNormal=Read(1024,true);
            customDirection=Read(1024,true);
            customCap=Read(512,false);
        }catch(Exception ex){
            ReleaseSkinMaps();
            Debug.LogWarning("Skin maps unavailable, using built-in finish: "+ex.Message);
        }
    }
    // Dense, band-limited relief. Sparse circular pits read as blemishes on
    // bright toon materials, especially after colour grading clips the red.
    static Texture2D MakePores(){
        const int size=256;
        var noise=new float[size*size];
        var height=new float[size*size];
        var rng=new System.Random(8721);
        int Index(int x,int y)=>(y&(size-1))*size+(x&(size-1));
        for(int i=0;i<noise.Length;i++)noise[i]=(float)rng.NextDouble()*2-1;
        float Row(int x,int y)=>noise[Index(x-1,y)]+2*noise[Index(x,y)]+noise[Index(x+1,y)];
        for(int y=0;y<size;y++)for(int x=0;x<size;x++){
            height[Index(x,y)]=(Row(x,y-1)+2*Row(x,y)+Row(x,y+1))/16;
        }
        var pixels=new Color32[height.Length];
        for(int y=0;y<size;y++)for(int x=0;x<size;x++){
            float dx=height[Index(x-1,y)]-height[Index(x+1,y)];
            float dy=height[Index(x,y-1)]-height[Index(x,y+1)];
            float h=height[Index(x,y)];
            pixels[Index(x,y)]=new Color(.5f+dx*.52f,.5f+dy*.52f,.5f+h*.75f,1);
        }
        var tex=new Texture2D(size,size,TextureFormat.RGBA32,true,true){
            wrapMode=TextureWrapMode.Repeat,filterMode=FilterMode.Trilinear,anisoLevel=4};
        tex.SetPixels32(pixels);tex.Apply(true,true);return tex;
    }
    static Texture2D MakeStudioCap(){
        const int size=128;
        var tex=new Texture2D(size,size,TextureFormat.RGBA32,true,true){
            wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Trilinear};
        var pixels=new Color32[size*size];
        for(int i=0;i<pixels.Length;i++){
            float x=(i%size+.5f)*2/size-1,y=(i/size+.5f)*2/size-1;
            float Panel(float u,float v)=>Mathf.Exp(-u*u-v*v);
            float g=.8f*Panel((x+.38f)*5,(y-.42f)*8)+.47f*Panel((x-.59f)*9,(y-.18f)*3)
                +.26f*Panel((x+.65f)*6,(y+.28f)*4)+.09f*Panel(x*1.4f,(y-.3f)*1.8f);
            pixels[i]=new Color(g,g*.97f,g*.94f,1);
        }
        tex.SetPixels32(pixels);tex.Apply(true,true);return tex;
    }
    CommandBuffer SkinFinish(){
        if(!skinActive||!skinShader||!skinShader.isSupported)return null;
        if(!skinFinish){
            skinFinish=new Material(skinShader);
            biasedFinish=new Material(skinShader);
            biasedFinish.SetFloat("_FinishBias",1);
            skinCommands=new CommandBuffer{name="Preview skin finish"};
            microNormal=MakePores();
            studioCap=MakeStudioCap();
        }
        bool imported=skinValues[12]>.5f;
        if(imported&&!mapAttempted)LoadSkinMaps();
        imported=imported&&customNormal;
        var cb=skinCommands;
        cb.Clear();
        cb.SetGlobalTexture("_FinishPores",microNormal);
        for(int i=0;i<current.parts.Count;i++){
            var part=current.data.meshes[i];
            if(part.role!="head"&&part.role!="body")continue;
            var r=current.parts[i];
            if(!r||!r.enabled||!r.gameObject.activeInHierarchy||r.shadowCastingMode==ShadowCastingMode.ShadowsOnly)continue;
            r.GetSharedMaterials(skinSlots);
            for(int j=0;j<Math.Min(part.groups.Length,skinSlots.Count);j++){
                var slot=part.groups[j];
                var s=current.data.materials[slot.material];
                if(slot.count<=0||s.kind!=2||s.eye!=0||s.iris||s.copied||s.opacity<=0||!skinSlots[j])continue;
                if(s.face?part.role!="head":part.role!="body")continue;
                int k=s.face?6:0;
                float V(int n)=>Mathf.Clamp01(skinValues[k+n]);
                if(V(0)+V(2)+V(3)+V(4)+V(5)<=0)continue;
                // The supplied face preset has no texture slots.
                bool use=imported&&!s.face;
                cb.SetGlobalTexture("_FinishNormal",use?customNormal:microNormal);
                cb.SetGlobalFloat("_FinishScale",Mathf.Clamp(skinScales[s.face?1:0],.5f,2.5f));
                cb.SetGlobalTexture("_FinishDirection",use?customDirection:Texture2D.grayTexture);
                cb.SetGlobalTexture("_FinishCap",use?customCap:studioCap);
                cb.SetGlobalVector("_FinishSurface",new Vector4(V(0),V(1),V(2),V(3)));
                cb.SetGlobalVector("_FinishEdge",new Vector4(V(4),V(5),s.face?1:0,use?1:0));
                // Actor.MakeMaterial pushes AlignedToon bodies one unit back
                // to avoid z-fighting with tight clothing. Match that exact
                // offset rather than relaxing the depth test on masked skin.
                var original=skinSlots[j];
                bool biased=original.shader.name=="Onion/AlignedToon"&&original.GetFloat("_Offset")==1;
                cb.DrawRenderer(r,biased?biasedFinish:skinFinish,j,0);
            }
        }
        skinSlots.Clear();
        return cb;
    }
}
