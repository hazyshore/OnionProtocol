// Injected into an isolated test player only. No vertex or bone data leaves
// the player, only residuals between CPU skinning and Unity's baked mesh.
using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;
using Object=UnityEngine.Object;

internal static class LiveRigProbe {
    static readonly HashSet<string> seen=new HashSet<string>();
    static bool Wanted(int tick){return tick==0||tick==14||tick==38||tick==56||tick==70||tick==94;}
    public static void Measure(Actor actor,float time,float open){
        int tick=Mathf.RoundToInt(time*60f);
        if(!Wanted(tick)||!seen.Add(tick+"/"+(open>.01f)))return;
        var baked=new Mesh();
        try{
            foreach(var renderer in actor.parts){
                var mesh=renderer.sharedMesh;
                string name=mesh.name;
                if(name!="cf_O_face"&&!name.StartsWith("cf_Ohitomi_")&&!name.StartsWith("cf_O_eyeline"))continue;
                var vertices=mesh.vertices;
                var delta=new Vector3[vertices.Length];
                int shapes=0;
                for(int j=0;j<mesh.blendShapeCount;j++){
                    float weight=renderer.GetBlendShapeWeight(j);
                    if(weight==0)continue;
                    mesh.GetBlendShapeFrameVertices(j,0,delta,null,null);
                    for(int i=0;i<vertices.Length;i++)vertices[i]+=delta[i]*(weight/100);
                    shapes++;
                }
                var bones=renderer.bones;
                var palette=mesh.bindposes;
                var inv=renderer.transform.worldToLocalMatrix;
                for(int i=0;i<bones.Length;i++)palette[i]=inv*bones[i].localToWorldMatrix*palette[i];
                renderer.BakeMesh(baked);
                var sample=baked.vertices;
                if(sample.Length!=vertices.Length)throw new InvalidDataException(name);
                var weights=mesh.boneWeights;
                float peak=0;
                double squared=0;
                for(int i=0;i<vertices.Length;i++){
                    var w=weights[i];var p=vertices[i];
                    var expected=palette[w.boneIndex0].MultiplyPoint3x4(p)*w.weight0;
                    // Some authored head meshes contain negative influences whose sum is still one.
                    if(w.weight1!=0)expected+=palette[w.boneIndex1].MultiplyPoint3x4(p)*w.weight1;
                    if(w.weight2!=0)expected+=palette[w.boneIndex2].MultiplyPoint3x4(p)*w.weight2;
                    if(w.weight3!=0)expected+=palette[w.boneIndex3].MultiplyPoint3x4(p)*w.weight3;
                    float d=Vector3.Distance(expected,sample[i]);
                    if(float.IsNaN(d)||float.IsInfinity(d))throw new InvalidDataException(name);
                    peak=Math.Max(peak,d);
                    squared+=(double)d*d;
                }
                Debug.Log(string.Format(CultureInfo.InvariantCulture,
                    "RIGTEST {0} {1} {2} {3} {4} {5:R} {6:R}",tick,open,name,vertices.Length,shapes,peak,
                    Math.Sqrt(squared/vertices.Length)));
                baked.Clear();
            }
        }finally{Object.Destroy(baked);}
    }
}
