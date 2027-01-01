using System.IO;
using UnityEngine;

public sealed partial class PreviewPlayer {
    // Trailer bit 32768. Draw into premultiplied colour before bloom,
    // without writing to the mesh depth, picking or material buffers.
    // [0..7] appearance, travel and focus; [8..17] colour, glow, spin,
    // flutter, flicker, orientation, size variation and defocus; [18] sprite ID.
    readonly float[] particles=new float[19];
    Texture2D particleSprite;
    int spriteRevision;
    void CloseParticles(){
        if(particleMaterial)Destroy(particleMaterial);
        if(particleSprite)Destroy(particleSprite);
        spriteRevision=0;
    }
    bool BindSprite(int revision){
        if(revision==0||revision==spriteRevision)return true;
        string file=Path.Combine(output,"particle.rgba");
        const int side=256;
        if(!File.Exists(file))return false;
        byte[] pixels=File.ReadAllBytes(file);
        if(pixels.Length!=side*side*4)return false;
        if(!particleSprite)particleSprite=new Texture2D(side,side,TextureFormat.RGBA32,true,true){
            wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Trilinear,anisoLevel=0};
        // Already linear and premultiplied, including transparent borders.
        particleSprite.SetPixelData(pixels,0);
        particleSprite.Apply(true,false);
        particleMaterial.SetTexture("_Sprite",particleSprite);
        spriteRevision=revision;
        return true;
    }
    Material particleMaterial;
    void DrawParticles(RenderTexture frame,Matrix4x4 projection){
        if(!particleMaterial){
            var shader=Resources.Load<Shader>("PreviewParticles");
            if(!shader||!shader.isSupported)return;
            particleMaterial=new Material(shader);
        }
        int revision=(int)particles[18];
        if(!BindSprite(revision))return;
        var tint=new Color(particles[8],particles[9],particles[10],1).linear;
        particleMaterial.SetVector("_Tint",new Vector4(tint.r,tint.g,tint.b,particles[11]));
        particleMaterial.SetVector("_Movement",new Vector4(particles[12],particles[13],particles[14],particles[15]));
        particleMaterial.SetVector("_Variation",new Vector4(particles[16],particles[17],revision>0?1:0,0));
        float focus=Mathf.Clamp(particles[7],.45f,20);
        float height=2*focus/projection.m11;
        float width=height*cam.aspect;
        var axis=cam.transform.right;axis.y=0;
        var center=cam.transform.position+cam.transform.forward*focus;
        float span=Mathf.Max(1.55f*focus,1.9f*width);
        float vertical=1.95f*height+Mathf.Abs(cam.transform.forward.y)*span;
        particleMaterial.SetVector("_ParticlesCenter",new Vector4(center.x,center.y,center.z,displaySurface.GetVector("_Ground").y));
        particleMaterial.SetVector("_ParticlesBox",new Vector4(span,vertical,span,Mathf.Clamp01(post[5])));
        // Background-only mode uses destination coverage as well as depth.
        // Even a material without a depth pass must occlude distant flakes.
        bool behind=particles[2]<=0;
        particleMaterial.SetInt("_SrcBlend",(int)(behind?UnityEngine.Rendering.BlendMode.OneMinusDstAlpha:UnityEngine.Rendering.BlendMode.One));
        particleMaterial.SetInt("_DstBlend",(int)(behind?UnityEngine.Rendering.BlendMode.One:UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha));
        particleMaterial.SetVector("_WindAxis",axis.normalized);
        particleMaterial.SetVector("_ParticlesMotion",new Vector4(particles[4],particles[5],particles[6],focus));
        particleMaterial.SetVector("_ParticlesLook",new Vector4(particles[1],particles[2],particles[3],frame.height));
        particleMaterial.SetMatrix("_ParticlesView",cam.worldToCameraMatrix);
        particleMaterial.SetMatrix("_ParticlesProjection",GL.GetGPUProjectionMatrix(projection,true));
        particleMaterial.SetTexture("_ParticlesDepth",eyeDepth);
        float volume=span*span*vertical/(width*height*focus);
        int count=Mathf.Min(12000,Mathf.RoundToInt(particles[0]*360*cam.aspect*volume));
        if(count<1)return;
        var previous=RenderTexture.active;
        try{
            Graphics.SetRenderTarget(frame);
            if(particleMaterial.SetPass(0))Graphics.DrawProceduralNow(MeshTopology.Triangles,count*6);
        }finally{RenderTexture.active=previous;}
    }
}
