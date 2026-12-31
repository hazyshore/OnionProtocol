using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

internal sealed partial class Actor {
    readonly List<(Renderer view,int slot,Surface source)> azEyes=new List<(Renderer,int,Surface)>();
    readonly List<Material> eyeMats=new List<Material>();
    readonly Dictionary<(Renderer,int),Material> apertureMasks=new Dictionary<(Renderer,int),Material>();
    readonly Dictionary<(Renderer,int),(Material mat,Vector2 uv,Vector2 first,Vector2 second)> azOffsets=new Dictionary<(Renderer,int),(Material,Vector2,Vector2,Vector2)>();
    bool hasAzEye;
    CommandBuffer azAperture;
    Material BoundEye(Renderer view,int slot){
        if(!view||!view.enabled||!view.gameObject.activeInHierarchy)return null;
        view.GetSharedMaterials(eyeMats);
        return slot<eyeMats.Count?eyeMats[slot]:null;
    }
    public void LookAz(Vector4 gaze){
        if(!hasAzEye&&!azBlendDraft)return;
        foreach(var (view,slot,s) in azEyes){
            if(s.gazeSide==0)continue;
            var m=BoundEye(view,slot);
            if(!m||(m.shader.name!="Az/StandardEye"&&m.shader.name!="KKLT/Hitomi"))continue;
            var move=s.gazeSide==1?new Vector2(gaze.x,gaze.y):new Vector2(gaze.z,gaze.w);
            if(!azOffsets.TryGetValue((view,slot),out var state)||state.mat!=m){
                state=(m,m.mainTextureOffset,m.GetTextureOffset("_overtex1"),m.GetTextureOffset("_overtex2"));
                azOffsets[(view,slot)]=state;
            }
            m.mainTextureOffset=state.uv+move;
            m.SetTextureOffset("_overtex1",state.first+move);
            m.SetTextureOffset("_overtex2",state.second+move);
        }
    }
    // Draw only the missing stencil mask and its matching fallback irises.
    // Fully native eye pairs continue to use their own depth/queue ordering.
    public CommandBuffer AzAperture(){
        if(!hasAzEye&&!azBlendDraft)return null;
        bool needsIris=false,hasWhite=false;
        foreach(var (view,slot,s) in azEyes){
            var m=BoundEye(view,slot);
            if(!m)continue;
            if(s.eye==1&&m.shader.name.StartsWith("Az/",StringComparison.Ordinal))hasWhite=true;
            if(s.eye==2&&m.shader.name=="Onion/AlignedToon")needsIris=true;
        }
        if(!hasWhite||!needsIris)return null;
        azAperture??=new CommandBuffer{name="AZ eye aperture"};
        azAperture.Clear();
        foreach(var (view,slot,s) in azEyes){
            if(s.eye!=1)continue;
            var m=BoundEye(view,slot);
            if(!m||!m.shader.name.StartsWith("Az/",StringComparison.Ordinal))continue;
            var id=(view,slot);
            if(!apertureMasks.TryGetValue(id,out var mask)){
                var shader=Resources.Load<Shader>("EyeCoverage");
                if(!shader||!shader.isSupported)return null;
                mask=Keep(new Material(shader));
                apertureMasks[id]=mask;
            }
            mask.mainTexture=m.mainTexture;
            mask.mainTextureScale=m.mainTextureScale;mask.mainTextureOffset=m.mainTextureOffset;
            mask.SetFloat("_Cutoff",s.cutoff);
            azAperture.DrawRenderer(view,mask,slot,1);
        }
        foreach(var (view,slot,s) in azEyes){
            if(s.eye!=2)continue;
            var m=BoundEye(view,slot);
            if(!m||m.shader.name!="Onion/AlignedToon")continue;
            int pass=m.FindPass("ONION_BASE");
            if(pass>=0)azAperture.DrawRenderer(view,m,slot,pass);
        }
        return azAperture;
    }
}
