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
    int[] shoeMeshes,shoeJoints;
    Quaternion[] shoeRotations;
    bool wearing,manualShoe;
    float legPitch,anklePitch,toePitch,shoeLift;
    float? sole,defaultSole;
    Mesh soleScratch;
    public int ShoeSlot{get;private set;}=-1;
    public float Lift=>wearing?shoeLift:0;

    void InitShoes(){
        if(data.rig==null)return;
        var p=data.heel?.Valid()==true?data.heel:null;
        // Unprofiled shoes can be adjusted too. Only bind to an unambiguous
        // equipped pair, never a shoe-shaped accessory or a bare foot.
        int slot=p?.slot??-1;
        var slots=new System.Collections.Generic.List<int>();
        for(int i=0;i<data.meshes.Length;i++){
            var part=data.meshes[i];
            if(part.role!="clothes"||part.skin<0||(part.slot!=7&&part.slot!=8))continue;
            if(slot<0)slot=part.slot;
            if(slot==part.slot)slots.Add(i);
            else if(p==null)return;
        }
        if(slots.Count==0)return;
        var joints=new int[6];
        int next=0;
        foreach(var side in new[]{"L","R"}){
            int Find(string joint)=>Array.FindIndex(data.rig,v=>v.name=="cf_j_"+joint+"_"+side);
            int calf=Find("leg03"),foot=Find("foot"),toes=Find("toes");
            if(calf<0||foot<0||toes<0||data.rig[foot].parent!=calf||data.rig[toes].parent!=foot)return;
            joints[next++]=calf;joints[next++]=foot;joints[next++]=toes;
        }
        ShoeSlot=slot;shoe=p;shoeMeshes=slots.ToArray();shoeJoints=joints;
        if(p==null)return;
        SetShoePose(null);
        wearing=true;
        Debug.Log(FormattableString.Invariant($"SHOE slot={p.slot} source={p.source} leg={p.leg} ankle={p.ankle} toes={p.toes} lift={p.height}"));
    }

    // Snapshot absolute offsets, applied by WriteJoint after animation and IK.
    // The original mesh warp and the imported Stiletto profile stay immutable.
    public void SetShoePose(float[] values){
        if(ShoeSlot<0)return;
        if(values==null&&!manualShoe&&(shoe==null||shoeRotations!=null))return;
        float leg=values?[0]??shoe?.leg??0,ankle=values?[1]??shoe?.ankle??0;
        float toes=values?[2]??shoe?.toes??0,lift=values?[3]??shoe?.height??0;
        if(!(Mathf.Abs(leg)<=90&&Mathf.Abs(ankle)<=90&&Mathf.Abs(toes)<=90&&lift>=-.1f&&lift<=.5f))
            throw new System.IO.InvalidDataException("Invalid shoe pose");
        bool manual=values!=null;
        if(shoeRotations!=null&&manualShoe==manual&&leg==legPitch&&ankle==anklePitch&&toes==toePitch&&lift==shoeLift)return;
        if(manual!=manualShoe||leg!=legPitch||ankle!=anklePitch||toes!=toePitch)
            sole=manual?null:defaultSole;
        manualShoe=manual;legPitch=leg;anklePitch=ankle;toePitch=toes;shoeLift=lift;
        shoeRotations??=new Quaternion[data.rig.Length];
        var a=ShoePose.Pitch(leg);var b=ShoePose.Pitch(ankle);var c=ShoePose.Pitch(toes);
        for(int i=0;i<shoeJoints.Length;i+=3){
            shoeRotations[shoeJoints[i]]=a;
            shoeRotations[shoeJoints[i+1]]=b;
            shoeRotations[shoeJoints[i+2]]=c;
        }
        if(Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1")
            Debug.Log(FormattableString.Invariant($"SHOE pose manual={manual} leg={leg} ankle={ankle} toes={toes} lift={lift}"));
    }

    public void ShoeVisibility(float[] pose,int header,bool[] defaults){
        if(shoe==null&&!manualShoe){wearing=false;return;}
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
        var scratch=soleScratch??=Keep(new Mesh());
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
        if(!manualShoe)defaultSole=sole;
        if(Environment.GetEnvironmentVariable("ONION_PREVIEW_QA")=="1")
            Debug.Log(FormattableString.Invariant($"SHOE sole={low:R} ground={sole.Value:R} initial={initial:R}"));
        return sole.Value;
    }
}
