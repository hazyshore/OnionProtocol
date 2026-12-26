using UnityEngine;

// The original DLL controls the legacy component's intensity. The independent
// built-in pipeline uses a local GPU implementation for the actual filter.
internal sealed class BloomOutput {
    Material material;
    public void Draw(RenderTexture target,float strength){
        if(strength<=0)return;
        if(!material)material=new Material(Resources.Load<Shader>("PreviewBloom"));
        int w=Mathf.Max(1,target.width/4),h=Mathf.Max(1,target.height/4);
        var old=RenderTexture.active;
        var a=RenderTexture.GetTemporary(w,h);
        var b=RenderTexture.GetTemporary(w,h);
        var source=RenderTexture.GetTemporary(target.width,target.height);
        try{
            Graphics.Blit(target,source);
            Graphics.Blit(source,a,material,0);
            material.SetVector("_Direction",new Vector4(1,0,0,0));
            Graphics.Blit(a,b,material,1);
            material.SetVector("_Direction",new Vector4(0,1,0,0));
            Graphics.Blit(b,a,material,1);
            material.SetTexture("_Glow",a);
            material.SetFloat("_Strength",Mathf.Clamp(strength,0,2));
            Graphics.Blit(source,target,material,2);
        }finally{
            material.SetTexture("_Glow",null);
            RenderTexture.active=old;
            RenderTexture.ReleaseTemporary(source);
            RenderTexture.ReleaseTemporary(a);
            RenderTexture.ReleaseTemporary(b);
        }
    }
    public void Dispose(){if(material)Object.Destroy(material);}
}
