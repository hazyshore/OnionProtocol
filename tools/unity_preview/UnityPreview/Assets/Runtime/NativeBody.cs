using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using UnityEngine;

#pragma warning disable 0649
[Serializable] internal class BodyComponent {
    public int owner,root,loops,selected;
    public float rate,reflect;
    public Vector3 force;
    public int[] bones;
    public BodyPattern[] patterns;
}
[Serializable] internal class BodyPattern {
    public string Name;
    public Vector3 Gravity,EndOffset;
    public float EndOffsetDamping,EndOffsetElasticity,EndOffsetStiffness,EndOffsetInert;
    public BodyParameter[] Params;
}
[Serializable] internal class BodyParameter {
    public string Name;
    public int reference;
    public bool IsRotationCalc,IsMoveLimit,IsCrush;
    public float Damping,Elasticity,Stiffness,Inert,NextBoneLength,CollisionRadius;
    public Vector3 MoveLimitMin,MoveLimitMax;
    public float KeepLengthLimitMin,KeepLengthLimitMax,CrushMoveAreaMin,CrushMoveAreaMax,CrushAddXYMin,CrushAddXYMax;
}
#pragma warning restore 0649

internal sealed partial class PluginLab {
    public NativeBody AttachBody(SceneData data,Transform[] bones){
        if(!effects||!Wants("bones")||events==null)return null;
        try{
            var script=Load("Assembly-CSharp").GetType("DynamicBone_Ver02",true);
            return new NativeBody(data,bones,script);
        }catch(Exception ex){Problem("body component",ex);return null;}
    }
}

// Ver02 profiles reference different transforms for the rest pose and the
// simulated joint. Keep the simulation on a private branch so resetting a
// component never resets the animated skeleton or another component.
internal sealed class NativeBody {
    const BindingFlags Members=BindingFlags.Instance|BindingFlags.NonPublic|BindingFlags.Public;
    // The card already contains its shaped pose. Ver02 settles against the
    // prefab's reference transforms, which can differ even when motion is zero.
    // Transfer the change from that equilibrium in the joint's parent space.
    sealed class Joint {
        public Transform target,solved;
        Vector3 restPosition,restScale;
        Quaternion restRotation;
        public void Calibrate(){
            restPosition=solved.localPosition;
            restRotation=Quaternion.Inverse(solved.localRotation);
            restScale=solved.localScale;
        }
        public float Distance=>(solved.localPosition-restPosition).magnitude;
        public void Apply(float mix){
            var delta=solved.localRotation*restRotation;
            var scale=solved.localScale;
            for(int i=0;i<3;i++)scale[i]=Mathf.Abs(restScale[i])<1e-6f?1:scale[i]/restScale[i];
            target.SetLocalPositionAndRotation(target.localPosition+(solved.localPosition-restPosition)*mix,
                Quaternion.Slerp(Quaternion.identity,delta,mix)*target.localRotation);
            target.localScale=Vector3.Scale(target.localScale,Vector3.Lerp(Vector3.one,scale,mix));
        }
    }

    sealed class Branch {
        public Component component;
        public int selected,clothed,garment;
        public readonly Dictionary<Transform,Transform> copies=new Dictionary<Transform,Transform>();
        public readonly List<Joint> joints=new List<Joint>();
        public readonly List<(Transform target,Transform driver)> bindings=new List<(Transform,Transform)>();
        public void Sync(){
            foreach(var pair in copies){
                pair.Value.SetLocalPositionAndRotation(pair.Key.localPosition,pair.Key.localRotation);
                pair.Value.localScale=pair.Key.localScale;
            }
        }
    }
    readonly List<Branch> branches=new List<Branch>();
    readonly MethodInfo awake,select,reset,step;
    readonly FieldInfo updateTime;
    int epoch=-1,lastHidden=-1;
    float clock;
    bool failed,reported;

    static IList Collection(object target,string name){
        var field=target.GetType().GetField(name,Members);
        if(field.GetValue(target) is IList list){list.Clear();return list;}
        var created=(IList)Activator.CreateInstance(field.FieldType);
        field.SetValue(target,created);
        return created;
    }

    // Only the fixed fields declared in the local data schema are copied.
    static object Append(IList list,object record){
        var type=list.GetType().GetGenericArguments()[0];
        var instance=Activator.CreateInstance(type,true);
        foreach(var field in record.GetType().GetFields()){
            var target=type.GetField(field.Name,Members);
            if(target!=null&&target.FieldType==field.FieldType)target.SetValue(instance,field.GetValue(record));
        }
        list.Add(instance);
        return instance;
    }

    public NativeBody(SceneData data,Transform[] bones,Type script){
        awake=script.GetMethod("Awake",Members);
        select=script.GetMethod("setPtn",Members);
        reset=script.GetMethod("InitTransforms",Members);
        step=script.GetMethod("UpdateDynamicBones",Members);
        updateTime=script.GetField("UpdateTime",Members);
        if(awake==null||select==null||reset==null||step==null||updateTime==null)
            throw new MissingMemberException("DynamicBone_Ver02");
        foreach(var profile in data.bodyDynamics){
            var branch=new Branch{selected=profile.selected,clothed=-1,garment=-1};
            var root=bones[profile.root];
            var holder=new GameObject("Body dynamics");
            holder.SetActive(false);
            holder.transform.SetParent(bones[profile.owner],false);
            Transform Copy(Transform source){
                if(branch.copies.TryGetValue(source,out var existing))return existing;
                if(!source.IsChildOf(root))throw new InvalidOperationException("External body reference");
                var parent=source==root?root.parent:Copy(source.parent);
                var node=new GameObject(source.name+" (physics)");
                node.SetActive(false);
                node.transform.SetParent(parent,false);
                branch.copies.Add(source,node.transform);
                return node.transform;
            }
            var component=branch.component=holder.AddComponent(script);
            ((Behaviour)component).enabled=false;
            void Set(string name,object value)=>script.GetField(name,Members).SetValue(component,value);
            Set("Root",Copy(root));
            Set("UpdateRate",profile.rate);
            Set("HeavyLoopMaxCount",profile.loops);
            Set("ReflectSpeed",profile.reflect);
            Set("Force",profile.force);
            Set("PtnNo",profile.selected);
            Collection(component,"Colliders");
            Collection(component,"Particles");
            var targets=Collection(component,"Bones");
            foreach(int index in profile.bones)targets.Add(Copy(bones[index]));
            var patterns=Collection(component,"Patterns");
            foreach(var row in profile.patterns){
                var pattern=Append(patterns,row);
                Collection(pattern,"ParticlePtns");
                var values=Collection(pattern,"Params");
                foreach(var entry in row.Params){
                    var value=Append(values,entry);
                    if(entry.reference>=0)value.GetType().GetField("RefTransform",Members).SetValue(value,Copy(bones[entry.reference]));
                }
            }
            // Use an alternate only when the corresponding wardrobe slot
            // actually contains a matching garment.
            int bra=Array.FindIndex(profile.patterns,p=>p.Name=="ブラ");
            if(bra>=0&&data.meshes.Any(m=>m.role=="clothes"&&m.slot==2)){
                branch.clothed=bra;
                branch.garment=2;
            }
            foreach(int index in profile.bones)
                branch.joints.Add(new Joint{target=bones[index],solved=Copy(bones[index])});
            foreach(var link in data.driven){
                var driver=bones[link.driver];
                if(driver.IsChildOf(root))branch.bindings.Add((bones[link.index],driver));
            }
            branches.Add(branch);
        }
    }

    public void Commit(int generation,float time,float mix,int hidden){
        if(failed)return;
        if(mix<0){epoch=-1;return;}
        bool setup=generation!=epoch||time<clock||((lastHidden^hidden)&4)!=0;
        try{
            if(setup||time>clock){
                foreach(var branch in branches){
                    var component=branch.component;
                    branch.Sync();
                    if(setup){
                        updateTime.SetValue(component,0f);
                        awake.Invoke(component,null);
                        int index=branch.garment>=0&&(hidden&(1<<branch.garment))==0?branch.clothed:branch.selected;
                        select.Invoke(component,new object[]{index,true});
                    }
                    var args=new object[]{setup?1f/60:Mathf.Min(.08333333f,time-clock)};
                    int steps=setup?60:1;
                    for(int i=0;i<steps;i++){
                        reset.Invoke(component,null);
                        step.Invoke(component,args);
                    }
                    if(setup)foreach(var joint in branch.joints)joint.Calibrate();
                }
                if(setup)Debug.Log($"CHARACTER Ver02 branches={branches.Count} epoch={generation} hidden={hidden}");
                epoch=generation;clock=time;lastHidden=hidden;
            }
            if(mix==0)return;
            float peak=0;
            foreach(var branch in branches){
                foreach(var joint in branch.joints){
                    float distance=joint.Distance;
                    if(!float.IsFinite(distance)||distance>.25f)return;
                    peak=Math.Max(peak,distance);
                }
            }
            foreach(var branch in branches){
                foreach(var joint in branch.joints)joint.Apply(mix);
                foreach(var (target,driver) in branch.bindings){
                    target.SetPositionAndRotation(Vector3.Lerp(target.position,driver.position,mix),
                        Quaternion.Slerp(target.rotation,driver.rotation,mix));
                    target.localScale=Vector3.Lerp(target.localScale,driver.lossyScale,mix);
                }
            }
            if(!reported&&time>0&&peak>1e-7f){
                reported=true;
                Debug.Log($"CHARACTER Ver02 pose time={time:R} displacement={peak:R}");
            }
        }catch(Exception ex){failed=true;PluginLab.Problem("body solve",ex);}
    }
}
