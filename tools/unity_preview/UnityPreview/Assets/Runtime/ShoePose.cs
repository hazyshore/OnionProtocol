using System;
using UnityEngine;

#pragma warning disable 0649
[Serializable] internal sealed class ShoePose {
    public int slot;
    public string source;
    public float height,ankle,toes,leg,angle;
    public float[] scale,translate,shear;

    public bool Valid(){
        bool Range(float n,float low,float high)=>n>=low&&n<=high;
        return (slot==7||slot==8)&&Range(height,-.1f,.5f)&&Range(ankle,-90,90)&&Range(toes,-90,90)&&
            Range(leg,-90,90)&&Range(angle,-75,75)&&scale?.Length==3&&translate?.Length==2&&shear?.Length==2&&
            Array.TrueForAll(scale,v=>Range(v,.25f,2))&&Array.TrueForAll(translate,v=>Range(v,-.2f,.2f))&&
            Array.TrueForAll(shear,v=>Range(v,-75,75));
    }

    // The imported rig mirrors X and the player mirrors Z. Rotate about
    // the reflected local X axis, keeping Y up and reversing forward Z.
    public static Quaternion Pitch(float degrees)=>Quaternion.AngleAxis(-degrees,Vector3.right);

    public Matrix4x4 Warp(){
        var skew=Matrix4x4.identity;
        skew.m12=-Mathf.Tan(shear[0]*Mathf.Deg2Rad);
        skew.m21=-Mathf.Tan(shear[1]*Mathf.Deg2Rad);
        return Matrix4x4.Rotate(Pitch(-ankle-leg))*skew*
            Matrix4x4.Translate(new Vector3(0,translate[0],-translate[1]))*
            Matrix4x4.Scale(new Vector3(scale[0],scale[1],scale[2]))*
            Matrix4x4.Rotate(Pitch(ankle+leg+angle));
    }
}
#pragma warning restore 0649

internal sealed partial class Actor {
    ShoePose shoe;
    int[] shoeMeshes;
    Quaternion[] shoeRotations;
    bool wearing;
    float? sole;
    public float Lift=>wearing?shoe.height:0;

    void InitShoes(){
        var p=data.heel;
        if(p==null||!p.Valid()||data.rig==null)return;
        var slots=new System.Collections.Generic.List<int>();
        for(int i=0;i<data.meshes.Length;i++){
            var part=data.meshes[i];
            if(part.role=="clothes"&&part.slot==p.slot&&part.skin>=0)slots.Add(i);
        }
        if(slots.Count==0)return;
        var rotations=new Quaternion[data.rig.Length];
        foreach(var side in new[]{"L","R"}){
            int Find(string joint)=>Array.FindIndex(data.rig,v=>v.name=="cf_j_"+joint+"_"+side);
            int calf=Find("leg03"),foot=Find("foot"),toes=Find("toes");
            if(calf<0||foot<0||toes<0||data.rig[foot].parent!=calf||data.rig[toes].parent!=foot)return;
            rotations[calf]=ShoePose.Pitch(p.leg);
            rotations[foot]=ShoePose.Pitch(p.ankle);
            rotations[toes]=ShoePose.Pitch(p.toes);
        }
        shoe=p;shoeMeshes=slots.ToArray();shoeRotations=rotations;wearing=true;
        Debug.Log(FormattableString.Invariant($"SHOE slot={p.slot} source={p.source} leg={p.leg} ankle={p.ankle} toes={p.toes} lift={p.height}"));
    }

    public void ShoeVisibility(float[] pose,int header,bool[] defaults){
        if(shoe==null)return;
        bool active=false;
        foreach(int i in shoeMeshes)active|=defaults[i]&&pose[header+i]!=0;
        if(wearing!=active)Debug.Log("SHOE active="+active);
        wearing=active;
    }

    // The per-renderer bind matrix is created only once. Never warp body
    // or sock geometry and never accumulate edits as the user changes poses.
    void WarpShoes(Part part,Matrix4x4[] matrices){
        if(shoe==null||part.role!="clothes"||part.slot!=shoe.slot||part.skin<0)return;
        var warp=shoe.Warp();
        for(int i=0;i<matrices.Length;i++){
            int id=part.bones[i];
            if(id<0||id>=bones.Length)continue;
            var name=bones[id].name;
            if(name=="cf_j_foot_L"||name=="cf_j_foot_R")matrices[i]=warp*matrices[i];
        }
    }

    public float ShoeGround(float initial,float[] pose,int header,bool[] defaults){
        if(!wearing)return initial;
        if(sole.HasValue)return sole.Value;
        // Calibrate once in actor space. A lifted foot during a later pose
        // must not move the ground, nor should a camera turn change it.
        var scratch=new Mesh();
        try{
            float low=float.PositiveInfinity;
            foreach(int i in shoeMeshes){
                if(!defaults[i]||pose[header+i]==0)continue;
                parts[i].BakeMesh(scratch);
                if(scratch.vertexCount==0)continue;
                scratch.RecalculateBounds();
                low=Mathf.Min(low,scratch.bounds.min.y);
            }
            if(float.IsFinite(low)&&Mathf.Abs(low-initial)<.6f)sole=low-.002f;
            else sole=initial-Lift;
            if(Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1")
                Debug.Log(FormattableString.Invariant($"SHOE sole={low:R} ground={sole.Value:R} initial={initial:R}"));
        }finally{UnityEngine.Object.Destroy(scratch);}
        return sole.Value;
    }
}
